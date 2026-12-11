"""Typed configuration for the Exotel integration."""

from __future__ import annotations

from functools import lru_cache
from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class ExotelSettings(BaseSettings):
    """Load the dedicated Exotel section from environment variables."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    account_sid: str = Field(default="", alias="EXOTEL_ACCOUNT_SID")
    api_key: str = Field(default="", alias="EXOTEL_API_KEY")
    api_token: SecretStr = Field(default=SecretStr(""), alias="EXOTEL_API_TOKEN")
    voice_api_base_url: str = Field(
        default="https://api.exotel.com", alias="EXOTEL_VOICE_API_BASE_URL"
    )
    programmable_voice_base_url: str = Field(
        default="https://cpaas-api.exotel.com",
        alias="EXOTEL_PROGRAMMABLE_VOICE_BASE_URL",
    )
    exophone: str = Field(default="", alias="EXOTEL_EXOPHONE")
    flow_url: str = Field(default="", alias="EXOTEL_FLOW_URL")

    public_base_url: str = Field(default="", alias="EXOTEL_PUBLIC_BASE_URL")
    event_webhook_url: str = Field(default="", alias="EXOTEL_EVENT_WEBHOOK_URL")
    status_callback_url: str = Field(
        default="", alias="EXOTEL_STATUS_CALLBACK_URL"
    )
    dtmf_callback_url: str = Field(default="", alias="EXOTEL_DTMF_CALLBACK_URL")
    webhook_allowed_ips: str = Field(default="", alias="EXOTEL_WEBHOOK_ALLOWED_IPS")
    webhook_secret: SecretStr = Field(
        default=SecretStr(""), alias="EXOTEL_WEBHOOK_SECRET"
    )

    agent_phone_number: str = Field(default="", alias="EXOTEL_AGENT_PHONE_NUMBER")
    agent_ring_timeout_seconds: int = Field(
        default=30, alias="EXOTEL_AGENT_RING_TIMEOUT_SECONDS", gt=0
    )
    call_time_limit_seconds: int = Field(
        default=600, alias="EXOTEL_CALL_TIME_LIMIT_SECONDS", gt=0, le=14400
    )

    dtmf_timeout_seconds: int = Field(
        default=10, alias="EXOTEL_DTMF_TIMEOUT_SECONDS", gt=0
    )
    tts_language: str = Field(default="en-IN", alias="EXOTEL_TTS_LANGUAGE")
    tts_voice: str = Field(default="", alias="EXOTEL_TTS_VOICE")
    call_message: str = Field(default="", alias="EXOTEL_CALL_MESSAGE")
    ack_interested: str = Field(default="", alias="EXOTEL_ACK_INTERESTED")
    ack_callback: str = Field(default="", alias="EXOTEL_ACK_CALLBACK")
    ack_not_interested: str = Field(default="", alias="EXOTEL_ACK_NOT_INTERESTED")
    ack_talk_to_agent: str = Field(default="", alias="EXOTEL_ACK_TALK_TO_AGENT")
    ack_agent_unavailable: str = Field(
        default="", alias="EXOTEL_ACK_AGENT_UNAVAILABLE"
    )
    ack_invalid_input: str = Field(default="", alias="EXOTEL_ACK_INVALID_INPUT")
    ack_timeout: str = Field(default="", alias="EXOTEL_ACK_TIMEOUT")

    record_calls: bool = Field(default=False, alias="EXOTEL_RECORD_CALLS")
    recording_channels: Literal["single", "dual"] = Field(
        default="single", alias="EXOTEL_RECORDING_CHANNELS"
    )
    scheduler_enabled: bool = Field(default=False, alias="EXOTEL_SCHEDULER_ENABLED")
    max_concurrent_calls: int = Field(
        default=1, alias="EXOTEL_MAX_CONCURRENT_CALLS", ge=1
    )
    max_call_starts_per_minute: int = Field(
        default=60, alias="EXOTEL_MAX_CALL_STARTS_PER_MINUTE", ge=1, le=200
    )
    batch_poll_interval_seconds: int = Field(
        default=60, alias="EXOTEL_BATCH_POLL_INTERVAL_SECONDS", gt=0
    )
    batch_idle_sleep_start: str = Field(
        default="22:00", alias="EXOTEL_BATCH_IDLE_SLEEP_START"
    )
    batch_idle_wake_time: str = Field(
        default="08:00", alias="EXOTEL_BATCH_IDLE_WAKE_TIME"
    )


@lru_cache(maxsize=1)
def get_exotel_settings() -> ExotelSettings:
    return ExotelSettings()
