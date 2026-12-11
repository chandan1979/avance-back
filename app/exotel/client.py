"""Low-level asynchronous client for Exotel Voice v1."""

from __future__ import annotations

import re
from dataclasses import dataclass
from html import unescape
from urllib.parse import quote, urlsplit

import httpx

from app.exotel.settings import ExotelSettings, get_exotel_settings
from app.exotel.schemas import ExotelCallResult, ExotelStatusEvent


def _provider_error_message(response: httpx.Response) -> str:
    """Extract Exotel's error field without including raw response data."""
    try:
        payload = response.json()
    except ValueError:
        match = re.search(r"<Message>([^<]*)</Message>", response.text[:8192], re.I)
        return unescape(match.group(1)) if match else ""
    if not isinstance(payload, dict):
        return ""
    error = payload.get("RestException", payload)
    if not isinstance(error, dict):
        return ""
    message = error.get("Message") or error.get("message")
    return message if isinstance(message, str) else ""


class ExotelConfigurationError(RuntimeError):
    """Raised when required Exotel settings have not been configured."""


class ExotelConnectivityError(RuntimeError):
    """Raised when communication with Exotel fails."""


class ExotelAPIError(RuntimeError):
    """Raised for an unsuccessful Exotel API response."""


class ExotelCallRejected(ExotelAPIError):
    """Exotel explicitly declined to initiate the call."""

    def __init__(self, message: str, *, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code


# For timeouts, server errors, and unreadable success responses, Exotel may
# already have accepted the call even though we did not receive a Call SID.
_DEFINITE_REJECTIONS = frozenset({400, 401, 403, 404, 405, 415, 422, 429})


@dataclass(frozen=True)
class ExotelCredentialCheck:
    """Non-sensitive result of a successful credential check."""

    endpoint_host: str
    status_code: int


class ExotelClient:
    """Authenticate and make provider-specific Voice v1 requests."""

    def __init__(
        self,
        settings: ExotelSettings | None = None,
        *,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        self.settings = settings or get_exotel_settings()
        self._http_client = http_client

    def _credentials(self) -> tuple[str, str, str]:
        account_sid = self.settings.account_sid.strip()
        api_key = self.settings.api_key.strip()
        api_token = self.settings.api_token.get_secret_value().strip()

        missing = [
            name
            for name, value in (
                ("EXOTEL_ACCOUNT_SID", account_sid),
                ("EXOTEL_API_KEY", api_key),
                ("EXOTEL_API_TOKEN", api_token),
            )
            if not value
        ]
        if missing:
            raise ExotelConfigurationError(
                "Missing required Exotel settings: " + ", ".join(missing)
            )
        return account_sid, api_key, api_token

    def _calls_url(self, account_sid: str) -> str:
        base_url = self.settings.voice_api_base_url.strip().rstrip("/")
        self._validate_url("EXOTEL_VOICE_API_BASE_URL", base_url, schemes=("https",))
        safe_sid = quote(account_sid, safe="")
        return f"{base_url}/v1/Accounts/{safe_sid}/Calls.json"

    @staticmethod
    def _validate_url(name: str, value: str, *, schemes: tuple[str, ...]) -> None:
        try:
            parsed = urlsplit(value)
            valid = (
                parsed.scheme in schemes
                and parsed.hostname is not None
                and parsed.username is None
                and not parsed.fragment
                and not any(character.isspace() for character in value)
            )
            _ = parsed.port  # Reject malformed or out-of-range ports.
        except ValueError:
            valid = False
        if not valid:
            raise ExotelConfigurationError(f"{name} must be a valid {' or '.join(schemes).upper()} URL")

    def validate_flow_configuration(self, *, caller_id: str | None = None) -> str:
        """Validate outbound settings locally without making a provider request."""
        account_sid, _, _ = self._credentials()
        if not re.fullmatch(r"[A-Za-z0-9_-]+", account_sid):
            raise ExotelConfigurationError("EXOTEL_ACCOUNT_SID must be an Exotel account ID")
        self._calls_url(account_sid)

        exophone = self.settings.exophone.strip() if caller_id is None else caller_id
        caller_id_label = "EXOTEL_EXOPHONE" if caller_id is None else "Batch outbound caller ID"
        flow_url = self.settings.flow_url.strip()
        status_callback = self.settings.status_callback_url.strip()
        missing = [
            name for name, value in (
                (caller_id_label, exophone),
                ("EXOTEL_FLOW_URL", flow_url),
                ("EXOTEL_STATUS_CALLBACK_URL", status_callback),
            ) if not value
        ]
        if missing:
            raise ExotelConfigurationError(
                "Missing required Exotel call settings: " + ", ".join(missing)
            )
        if not re.fullmatch(r"\+?[0-9]{7,15}", exophone):
            raise ExotelConfigurationError(f"{caller_id_label} must be a valid caller ID number")
        self._validate_url("EXOTEL_FLOW_URL", flow_url, schemes=("http", "https"))
        self._validate_url("EXOTEL_STATUS_CALLBACK_URL", status_callback, schemes=("https",))
        return exophone

    async def verify_credentials(self) -> ExotelCredentialCheck:
        """Verify credentials using a GET request that cannot place a call."""
        account_sid, api_key, api_token = self._credentials()
        url = self._calls_url(account_sid)
        owns_client = self._http_client is None
        client = self._http_client or httpx.AsyncClient(timeout=15.0)

        try:
            response = await client.get(
                url,
                params={"PageSize": 1},
                auth=httpx.BasicAuth(api_key, api_token),
                headers={"Accept": "application/json"},
            )
        except httpx.HTTPError as exc:
            raise ExotelConnectivityError(
                "Could not connect to the configured Exotel API endpoint"
            ) from exc
        finally:
            if owns_client:
                await client.aclose()

        if response.status_code != httpx.codes.OK:
            reason = {
                401: "credentials were rejected",
                403: "credentials lack permission",
                404: "account SID or regional endpoint is incorrect",
                429: "Exotel rate limit was reached",
            }.get(response.status_code, "Exotel returned an unexpected response")
            raise ExotelConnectivityError(
                f"Exotel credential check failed ({response.status_code}): {reason}"
            )

        return ExotelCredentialCheck(
            endpoint_host=httpx.URL(url).host,
            status_code=response.status_code,
        )

    async def get_call_details(self, call_sid: str) -> ExotelStatusEvent:
        """Fetch the current call status and available call metadata."""
        account_sid, api_key, api_token = self._credentials()
        calls_path = self._calls_url(account_sid).removesuffix(".json")
        url = f"{calls_path}/{quote(call_sid, safe='')}.json"
        client = self._http_client or httpx.AsyncClient(timeout=15.0)
        try:
            response = await client.get(
                url,
                params={"details": "true"},
                auth=httpx.BasicAuth(api_key, api_token),
                headers={"Accept": "application/json"},
            )
        except httpx.HTTPError as exc:
            raise ExotelConnectivityError("Could not fetch Exotel call details") from exc
        finally:
            if self._http_client is None:
                await client.aclose()

        if response.status_code != httpx.codes.OK:
            raise ExotelAPIError(
                f"Exotel call details failed with HTTP {response.status_code}"
            )
        try:
            return ExotelStatusEvent.from_call_details(response.json(), call_sid)
        except ValueError as exc:
            raise ExotelAPIError("Exotel returned invalid call details") from exc

    async def initiate_flow_call(
        self,
        customer_phone: str,
        *,
        custom_field: str,
        caller_id: str | None = None,
    ) -> ExotelCallResult:
        """Start one outbound call connected to the configured dashboard flow."""
        exophone = self.validate_flow_configuration(caller_id=caller_id)
        account_sid, api_key, api_token = self._credentials()

        owns_client = self._http_client is None
        client = self._http_client or httpx.AsyncClient(timeout=20.0)
        try:
            response = await client.post(
                self._calls_url(account_sid).replace("Calls.json", "Calls/connect.json"),
                data={
                    "From": customer_phone,
                    "CallerId": exophone,
                    "Url": self.settings.flow_url.strip(),
                    "StatusCallback": self.settings.status_callback_url.strip(),
                    "CustomField": custom_field[:128],
                    "TimeLimit": str(self.settings.call_time_limit_seconds),
                    "TimeOut": str(self.settings.agent_ring_timeout_seconds),
                    "Record": str(self.settings.record_calls).lower(),
                },
                auth=httpx.BasicAuth(api_key, api_token),
                headers={"Accept": "application/json"},
            )
        except httpx.HTTPError as exc:
            raise ExotelConnectivityError(
                "Could not connect to Exotel while initiating a call"
            ) from exc
        finally:
            if owns_client:
                await client.aclose()

        if response.status_code not in (httpx.codes.OK, httpx.codes.CREATED):
            detail = _provider_error_message(response)
            for secret in (
                api_key,
                api_token,
                self.settings.webhook_secret.get_secret_value().strip(),
            ):
                if secret:
                    detail = detail.replace(secret, "[redacted]")
            detail = re.sub(
                r"https?://\S+|[\w.+-]+@[\w.-]+|\+?\d(?:[ .()\-]*\d){7,}|[A-Za-z0-9_-]{24,}",
                "[redacted]",
                detail,
                flags=re.I,
            )
            detail = re.sub(r"[\x00-\x1f\x7f]", " ", detail).strip()[:300]
            suffix = f": {detail}" if detail else ""
            message = f"Exotel call initiation failed with HTTP {response.status_code}{suffix}"
            if response.status_code in _DEFINITE_REJECTIONS:
                raise ExotelCallRejected(message, status_code=response.status_code)
            raise ExotelAPIError(message)
        try:
            payload = response.json()
            if not isinstance(payload, dict):
                raise ValueError("Exotel call response is not an object")
            return ExotelCallResult.from_response(payload)
        except (ValueError, TypeError) as exc:
            raise ExotelAPIError("Exotel returned an invalid call response") from exc
