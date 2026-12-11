from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Optional

from sqlalchemy import case, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.configurations.security import create_access_token, create_refresh_token
from app.configurations.settings import get_settings
from app.dbmodels.users import User
from app.dbmodels.password_reset import PasswordResetToken
from app.dbmodels.audit_logs import AuditLog
from app.dbmodels.lookup_values import LookupValue
from app.dependencies.auth import _decode_token
from app.dbmodels.auth_token import AuthToken
from app.schemas.auth import (
    UserRegisterRequest,
    AdminRegisterRequest,
    LoginRequest,
    ForgotPasswordRequest,
    ResetPasswordRequest,
    UserResponse,
    TokenResponse,
    AdminUserCountResponse,
    LogoutRequest,
    LogoutResponse,
)
from app.services.email_service import EmailService
from app.utils.password import hash_password, verify_password
from app.utils.otp import generate_otp, hash_otp
from app.utils.logger import get_logger
from app.utils.token_blacklist import blacklist_token, revoke_token_in_db
import hmac
import hashlib

logger = get_logger(__name__)
settings = get_settings()

# Admin role is identified the same way as app.dependencies.auth.get_current_admin_user:
# a USER_ROLE lookup value whose code is ADMIN.
USER_ROLE_LOOKUP_TYPE = "USER_ROLE"
ADMIN_ROLE_CODE = "ADMIN"


class AuthService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def _safe_rollback(self) -> None:
        """Roll back a broken transaction so audit logging can still persist."""
        try:
            await self.db.rollback()
        except Exception as exc:  # defensive: never mask the original error
            logger.warning("Rollback failed error=%s", exc)

    async def _write_failure_audit(self, action: str, actor_user_id: Optional[int], details: str) -> None:
        """Best effort failure audit log; never masks the original exception."""
        try:
            await self._create_audit_log(
                actor_user_id=actor_user_id,
                action=action,
                target_type="user",
                target_id=None,
                details=details,
                is_success=False,
            )
            await self.db.commit()
        except Exception as audit_exc:
            logger.error("Failed to write failure audit log action=%s error=%s", action, audit_exc)

    @staticmethod
    def _friendly_db_error(exc: Exception) -> Optional[str]:
        """Translate a DB integrity violation into a client friendly message."""
        if isinstance(exc, IntegrityError):
            detail = getattr(getattr(exc, "orig", None), "__str__", lambda: "")() or str(exc)
            if "fk_users_role_id" in detail or "role_id" in detail:
                return "Invalid role_id: the selected role does not exist in USER_ROLE lookup values"
            if "email" in detail:
                return "Email already registered"
            return "Database constraint violation: the submitted data is not valid"
        return None

    async def _resolve_registration_role(
        self, role_id: Optional[int], fallback_code: Optional[str]
    ) -> LookupValue:
        """Return the active USER_ROLE lookup for registration.

        ``payload.role_id`` may be omitted (None) or provided by the client. When
        it is 0, negative, or None we treat it as omitted and fall back to the
        configured default role so the foreign key ``fk_users_role_id_lookup_values``
        can never be violated with role_id=0.
        """
        if role_id is not None:
            try:
                role_id = int(role_id)
            except (TypeError, ValueError):
                role_id = None
        if role_id is not None and role_id > 0:
            result = await self.db.execute(
                select(LookupValue).where(
                    LookupValue.lookup_id == role_id,
                    LookupValue.lookup_type == USER_ROLE_LOOKUP_TYPE,
                    LookupValue.is_active.is_(True),
                )
            )
            resolved = result.scalar_one_or_none()
            if resolved is not None:
                return resolved
            logger.warning(
                "role_id=%s does not reference an active USER_ROLE lookup value; "
                "resolving the configured default instead",
                role_id,
            )

        code = (fallback_code or ADMIN_ROLE_CODE).strip().upper()
        result = await self.db.execute(
            select(LookupValue)
            .where(
                LookupValue.lookup_type == USER_ROLE_LOOKUP_TYPE,
                LookupValue.is_active.is_(True),
                func.upper(func.trim(LookupValue.code)) == code,
            )
            .order_by(LookupValue.lookup_id)
            .limit(1)
        )
        resolved = result.scalar_one_or_none()
        if resolved is not None:
            return resolved

        raise ValueError(
            f"Default role '{code}' is not configured in {USER_ROLE_LOOKUP_TYPE} lookup values"
        )

    @staticmethod
    def _registration_response(user: User, role: LookupValue) -> UserResponse:
        return UserResponse(
            user_id=user.user_id,
            user_name=user.user_name,
            email=user.email,
            phone=user.phone,
            role_id=user.role_id,
            role_name=role.lookup_name,
            is_admin=role.code.strip().upper() == ADMIN_ROLE_CODE,
            is_active=user.is_active,
            created_by=user.created_by,
            created_at=user.created_at,
            updated_at=user.updated_at,
        )

    async def _create_audit_log(self, actor_user_id: Optional[int], action: str, target_type: Optional[str] = None, target_id: Optional[int] = None, details: Optional[str] = None, is_success: bool = True) -> None:
        audit = AuditLog(
            actor_user_id=actor_user_id,
            action=action,
            target_type=target_type,
            target_id=target_id,
            details=details,
            is_success=is_success,
        )
        self.db.add(audit)

    def _admin_role_ids(self):
        """Subquery with the lookup ids of the ADMIN role (USER_ROLE.code == ADMIN)."""
        return select(LookupValue.lookup_id).where(
            LookupValue.lookup_type == USER_ROLE_LOOKUP_TYPE,
            func.upper(func.trim(LookupValue.code)) == ADMIN_ROLE_CODE,
            LookupValue.is_active.is_(True),
        )

    async def _validate_role_by_code(self, code: str) -> LookupValue:
        """Return the active USER_ROLE lookup row whose code matches `code`.

        Raises ValueError if the code is not found or the role is inactive.
        """
        code_val = code.strip().upper()
        result = await self.db.execute(
            select(LookupValue).where(
                LookupValue.lookup_type == USER_ROLE_LOOKUP_TYPE,
                func.upper(func.trim(LookupValue.code)) == code_val,
                LookupValue.is_active.is_(True),
            )
        )
        role = result.unique().scalar_one_or_none()
        if role is None:
            raise ValueError(
                f"Role '{code_val}' is not configured in {USER_ROLE_LOOKUP_TYPE} lookup values"
            )
        return role

    async def _count_admin_users(self) -> int:
        """Count the admin users already present in the DB."""
        result = await self.db.execute(
            select(func.count(User.user_id)).select_from(User).where(User.role_id.in_(self._admin_role_ids()))
        )
        return int(result.scalar_one() or 0)

    async def user_register(self, payload: UserRegisterRequest, created_by_user_id: Optional[int] = None) -> UserResponse:
        logger.info("Registering new user email=%s role_id=%s", payload.email, payload.role_id)
        try:
            role = await self._resolve_registration_role(payload.role_id, settings.default_user_role_code)

            result = await self.db.execute(select(User).where(func.lower(func.trim(User.email)) == func.lower(func.trim(payload.email))))
            existing = result.unique().scalar_one_or_none()
            if existing is not None:
                logger.warning("Registration failed: email already exists email=%s", payload.email)
                await self._create_audit_log(
                    actor_user_id=created_by_user_id,
                    action="register",
                    target_type="user",
                    target_id=None,
                    details=f"User registration failed: email already registered email={payload.email} at {datetime.now(UTC).isoformat()}",
                    is_success=False,
                )
                await self.db.commit()
                raise ValueError("Email already registered")

            user = User(
                user_name=payload.name.strip(),
                email=payload.email.strip().lower(),
                phone=payload.phone.strip() if payload.phone else None,
                password_hash=hash_password(payload.password),
                role_id=role.lookup_id,
                is_active=True,
                created_by=created_by_user_id,
            )
            self.db.add(user)
            await self.db.flush()
            response = self._registration_response(user, role)

            await self._create_audit_log(
                actor_user_id=user.user_id,
                action="register",
                target_type="user",
                target_id=user.user_id,
                details=f"User {user.user_name} registered successfully with email={payload.email} at {datetime.now(UTC).isoformat()}",
                is_success=True,
            )
            await self.db.commit()

            logger.info("User registered successfully user_id=%s with email=%s", user.user_id, payload.email)

            return response
        except ValueError:
            await self._safe_rollback()
            raise
        except Exception as exc:
            logger.exception("register failed email=%s error=%s", payload.email, exc)
            # A failed flush leaves the session unusable; roll back first so the
            # failure audit log can still be persisted instead of raising
            # PendingRollbackError and masking the real error.
            await self._safe_rollback()
            await self._write_failure_audit(
                action="register",
                actor_user_id=created_by_user_id,
                details=f"User registration failed for email={payload.email} error={str(exc)} at {datetime.now(UTC).isoformat()}",
            )
            friendly = self._friendly_db_error(exc)
            if friendly:
                raise ValueError(friendly) from exc
            raise

    async def admin_register(self, payload: AdminRegisterRequest) -> UserResponse:
        logger.info("Registering new admin email=%s", payload.email)
        try:
            # Admins always use the ADMIN role from USER_ROLE lookup values.
            # role_id is no longer accepted from the request, so we resolve it
            # here so the insert can never hit fk_users_role_id_lookup_values.
            role = await self._validate_role_by_code(settings.admin_role_code)
            role_id = role.lookup_id

            result = await self.db.execute(select(User).where(func.lower(func.trim(User.email)) == func.lower(func.trim(payload.email))))
            existing = result.unique().scalar_one_or_none()
            if existing is not None:
                logger.warning("Admin registration failed: email already exists email=%s", payload.email)
                await self._create_audit_log(
                    actor_user_id=None,
                    action="admin_register",
                    target_type="user",
                    target_id=None,
                    details=f"Admin registration failed: email already registered email={payload.email} at {datetime.now(UTC).isoformat()}",
                    is_success=False,
                )
                await self.db.commit()
                raise ValueError("Email already registered")

            # First admin in the DB: nobody exists yet to author the record, so the
            # admin is treated as self-created and created_by is filled with its own
            # user_id (available only after flush, since the PK is generated).
            existing_admin_count = await self._count_admin_users()
            is_first_admin = existing_admin_count == 0

            user = User(
                user_name=payload.name.strip(),
                email=payload.email.strip().lower(),
                phone=payload.phone.strip() if payload.phone else None,
                password_hash=hash_password(payload.password),
                role_id=role_id,
                is_active=True,
                created_by=None,
            )
            self.db.add(user)
            await self.db.flush()

            if is_first_admin:
                user.created_by = user.user_id
                await self.db.flush()
                # The UPDATE expires updated_at (server-side onupdate); reload it now
                # so nothing later triggers a lazy (async-unsafe) load.
                await self.db.refresh(user)
                logger.info("First admin registered - created_by set to own user_id=%s", user.user_id)

            created_by = user.created_by
            response = self._registration_response(user, role)

            await self._create_audit_log(
                actor_user_id=user.user_id,
                action="admin_register",
                target_type="user",
                target_id=user.user_id,
                details=f"Admin {user.user_name} registered successfully with email={payload.email} first_admin={is_first_admin} created_by={created_by} at {datetime.now(UTC).isoformat()}",
                is_success=True,
            )
            await self.db.commit()

            logger.info("Admin registered successfully user_id=%s with email=%s", user.user_id, payload.email)

            return response
        except ValueError:
            await self._safe_rollback()
            raise
        except Exception as exc:
            logger.exception("admin_register failed email=%s error=%s", payload.email, exc)
            await self._safe_rollback()
            await self._write_failure_audit(
                action="admin_register",
                actor_user_id=None,
                details=f"Admin registration failed for email={payload.email} error={str(exc)} at {datetime.now(UTC).isoformat()}",
            )
            friendly = self._friendly_db_error(exc)
            if friendly:
                raise ValueError(friendly) from exc
            raise

    async def authenticate(self, payload: LoginRequest) -> TokenResponse:
        logger.info("Authenticating user email=%s", payload.email)
        try:
            email_lower = payload.email.lower().strip()
            result = await self.db.execute(select(User).where(func.lower(func.trim(User.email)) == func.lower(func.trim(email_lower)), User.is_active.is_(True)))
            user = result.unique().scalar_one_or_none()
            if user is None or not verify_password(payload.password, user.password_hash):
                logger.warning("Authentication failed: Invalid credentials for email=%s", payload.email)
                await self._create_audit_log(
                    actor_user_id=None,
                    action="login",
                    target_type="user",
                    target_id=None,
                    details=f"Login failed: invalid credentials for email={payload.email} at {datetime.now(UTC).isoformat()}",
                    is_success=False,
                )
                await self.db.commit()
                raise ValueError("Invalid credentials")

            await self._create_audit_log(
                actor_user_id=user.user_id,
                action="login",
                target_type="user",
                target_id=user.user_id,
                details=f"User {user.user_name} logged in successfully with email={payload.email} at {datetime.now(UTC).isoformat()}",
                is_success=True,
            )
            await self.db.commit()

            logger.info("User authenticated successfully user_id=%s with email=%s", user.user_id, user.email)

            access_token = create_access_token(subject=str(user.user_id), email=user.email)
            refresh_token = create_refresh_token(subject=str(user.user_id), email=user.email)

            return TokenResponse(
                access_token=access_token,
                refresh_token=refresh_token,
                user=UserResponse(
                    user_id=user.user_id,
                    user_name=user.user_name,
                    email=user.email,
                    phone=user.phone,
                    role_id=user.role_id,
                    role_name=user.role.lookup_name if user.role is not None else None,
                    is_admin=True if (user.role is not None and user.role.code.upper() == "ADMIN") else False,
                    is_active=user.is_active,
                    created_at=user.created_at,
                    updated_at=user.updated_at,
                ),
            )
        except ValueError:
            raise
        except Exception as exc:
            logger.exception("authenticate failed email=%s error=%s", payload.email, exc)
            await self._safe_rollback()
            await self._create_audit_log(
                actor_user_id=None,
                action="login",
                target_type="user",
                target_id=None,
                details=f"Login failed for email={payload.email} error={str(exc)} at {datetime.now(UTC).isoformat()}",
                is_success=False,
            )
            await self.db.commit()
            raise

    async def _send_otp(self, email: str) -> None:
        email_key = email.strip().lower()
        result = await self.db.execute(select(User).where(func.lower(func.trim(User.email)) == email_key))
        user = result.unique().scalar_one_or_none()
        if user is None:
            logger.warning("OTP request failed: user not found email=%s", email)
            raise ValueError("User not found for the given email")

        otp = generate_otp(settings.otp_length)
        otp_hash = hash_otp(otp)
        expires_at = datetime.now(UTC) + timedelta(minutes=settings.otp_expiry_minutes)

        token = PasswordResetToken(
            email=email_key,
            otp_hash=otp_hash,
            expires_at=expires_at,
            is_used=False,
        )
        self.db.add(token)
        await self.db.flush()

        logger.info("Password reset OTP generated for email=%s", email)
        logger.info("OTP for %s: %s", email, otp)

        # Send OTP email
        email_service = EmailService()
        await email_service.send_forgot_password_email(
            to_email=user.email,
            to_name=user.user_name,
            otp=otp,
            expiry_minutes=settings.otp_expiry_minutes,
        )

        await self.db.commit()

    async def _validate_otp(self, email: str, otp: str) -> PasswordResetToken:
        email_key = email.strip().lower()
        result = await self.db.execute(
            select(PasswordResetToken)
            .where(
                PasswordResetToken.email == email_key,
                PasswordResetToken.is_used.is_(False),
                PasswordResetToken.expires_at >= datetime.now(UTC),
            )
            .order_by(PasswordResetToken.created_at.desc())
            .limit(1)
        )
        token = result.scalar_one_or_none()
        if token is None or not hmac.compare_digest(token.otp_hash, hash_otp(otp)):
            raise ValueError("Invalid or expired OTP")
        return token

    async def verify_otp(self, email: str, otp: str) -> PasswordResetToken:
        logger.info("Verifying OTP for email=%s", email)
        try:
            token = await self._validate_otp(email, otp)
            logger.info("OTP verified successfully for email=%s token_id=%s", email, token.token_id)
            await self._create_audit_log(
                actor_user_id=None,
                action="verify_otp",
                target_type="password_reset_token",
                target_id=token.token_id,
                details=f"OTP verified successfully for email={email} at {datetime.now(UTC).isoformat()}",
                is_success=True,
            )
            await self.db.commit()
            return token
        except ValueError:
            await self._create_audit_log(
                actor_user_id=None,
                action="verify_otp",
                target_type="password_reset_token",
                target_id=None,
                details=f"OTP verification failed for email={email} error=invalid or expired OTP at {datetime.now(UTC).isoformat()}",
                is_success=False,
            )
            await self.db.commit()
            raise
        except Exception as exc:
            logger.exception("verify_otp failed email=%s error=%s", email, exc)
            await self._safe_rollback()
            await self._create_audit_log(
                actor_user_id=None,
                action="verify_otp",
                target_type="password_reset_token",
                target_id=None,
                details=f"OTP verification failed for email={email} error={str(exc)} at {datetime.now(UTC).isoformat()}",
                is_success=False,
            )
            await self.db.commit()
            raise

    async def forgot_password(self, payload: ForgotPasswordRequest) -> None:
        logger.info("Processing forgot password for email=%s", payload.email)
        try:
            await self._send_otp(payload.email)
            logger.info("Forgot password OTP sent for email=%s", payload.email)
            await self._create_audit_log(
                actor_user_id=None,
                action="forgot_password",
                target_type="user",
                target_id=None,
                details=f"Forgot password OTP sent successfully for email={payload.email} at {datetime.now(UTC).isoformat()}",
                is_success=True,
            )
            await self.db.commit()
        except ValueError:
            await self._create_audit_log(
                actor_user_id=None,
                action="forgot_password",
                target_type="user",
                target_id=None,
                details=f"Forgot password failed for email={payload.email} error=invalid request at {datetime.now(UTC).isoformat()}",
                is_success=False,
            )
            await self.db.commit()
            raise
        except Exception as exc:
            logger.exception("forgot_password failed email=%s error=%s", payload.email, exc)
            await self._safe_rollback()
            await self._create_audit_log(
                actor_user_id=None,
                action="forgot_password",
                target_type="user",
                target_id=None,
                details=f"Forgot password failed for email={payload.email} error={str(exc)} at {datetime.now(UTC).isoformat()}",
                is_success=False,
            )
            await self.db.commit()
            raise

    async def reset_password(self, payload: ResetPasswordRequest) -> None:
        logger.info("Resetting password for email=%s", payload.email)
        try:
            if len(payload.new_password) < 8:
                await self._create_audit_log(
                    actor_user_id=None,
                    action="reset_password",
                    target_type="user",
                    target_id=None,
                    details=f"Password reset failed for email={payload.email} error=new password too short at {datetime.now(UTC).isoformat()}",
                    is_success=False,
                )
                await self.db.commit()
                raise ValueError("New password must be at least 8 characters long")

            token = await self._validate_otp(payload.email, payload.otp)

            result = await self.db.execute(select(User).where(func.lower(func.trim(User.email)) == func.lower(func.trim(payload.email))))
            user = result.unique().scalar_one_or_none()
            if user is None:
                await self._create_audit_log(
                    actor_user_id=None,
                    action="reset_password",
                    target_type="user",
                    target_id=None,
                    details=f"Password reset failed for email={payload.email} error=user not found at {datetime.now(UTC).isoformat()}",
                    is_success=False,
                )
                await self.db.commit()
                raise ValueError("User not found")

            token.is_used = True
            user.password_hash = hash_password(payload.new_password)
            await self.db.flush()

            await self._create_audit_log(
                actor_user_id=user.user_id,
                action="reset_password",
                target_type="user",
                target_id=user.user_id,
                details=f"User {user.user_name} reset their password at {datetime.now(UTC).isoformat()}",
                is_success=True,
            )
            await self.db.commit()

            # Send confirmation email
            email_service = EmailService()
            await email_service.send_reset_password_email(
                to_email=user.email,
                to_name=user.user_name,
            )

            logger.info("Password reset successfully user_id=%s", user.user_id)
        except ValueError:
            raise
        except Exception as exc:
            logger.exception("reset_password failed email=%s error=%s", payload.email, exc)
            await self._safe_rollback()
            await self._create_audit_log(
                actor_user_id=None,
                action="reset_password",
                target_type="user",
                target_id=None,
                details=f"Password reset failed for email={payload.email} error={str(exc)} at {datetime.now(UTC).isoformat()}",
                is_success=False,
            )
            await self.db.commit()
            raise

    async def logout(self, user_id: int, access_token: Optional[str] = None) -> LogoutResponse:
        logger.info("Logout user_id=%s", user_id)
        revoked_at = datetime.now(UTC)
        token_version: int = 1
        revoked_hash: Optional[str] = None

        if access_token:
            blacklist_token(access_token, ttl_seconds=settings.jwt_access_token_expire_days * 86400)
            try:
                revoked_row = await revoke_token_in_db(
                    self.db,
                    access_token,
                    "access",
                    user_id,
                    revoked_at=revoked_at,
                )
                if revoked_row is not None:
                    revoked_hash = revoked_row.access_token_hash
                    token_version = int(revoked_row.access_token_version or 1)
            except Exception as exc:
                logger.warning("DB token revocation skipped for user_id=%s error=%s", user_id, exc)
                await self._safe_rollback()

        try:
            await self._create_audit_log(
                actor_user_id=user_id,
                action="logout",
                target_type="auth",
                target_id=None,
                details=f"User logged out user_id={user_id} revoked_at={revoked_at.isoformat()}",
                is_success=True,
            )
            await self.db.commit()

            logger.info("Logout succeeded user_id=%s revoked_at=%s", user_id, revoked_at.isoformat())

            return LogoutResponse(
                logout=True,
                logged_out_at=revoked_at,
                user_id=user_id,
                token_version=token_version,
                revoked_access_token_hash=revoked_hash,
                revoked_at=revoked_at,
            )
        except Exception as exc:
            logger.exception("logout failed user_id=%s error=%s", user_id, exc)
            await self._safe_rollback()
            await self._write_failure_audit(
                action="logout",
                actor_user_id=user_id,
                details=f"Logout failed for user_id={user_id} error={str(exc)} at {datetime.now(UTC).isoformat()}",
            )
            raise

    async def get_admin_user_count(self, actor_user_id: Optional[int] = None) -> AdminUserCountResponse:
        """Count the admin users present in the DB.

        An admin is a user whose role points at the USER_ROLE lookup value with
        code ADMIN - the same definition used by get_current_admin_user.
        """
        logger.info("Checking admin users present in DB actor_user_id=%s", actor_user_id)
        try:
            admin_role_ids = self._admin_role_ids()

            result = await self.db.execute(
                select(
                    func.count(User.user_id).label("admin_user_count"),
                    func.count(case((User.is_active.is_(True), User.user_id))).label("active_admin_user_count"),
                )
                .select_from(User)
                .where(User.role_id.in_(admin_role_ids))
            )
            row = result.one()
            admin_user_count = int(row.admin_user_count or 0)
            active_admin_user_count = int(row.active_admin_user_count or 0)

            response = AdminUserCountResponse(
                admin_user_present=active_admin_user_count > 0,
                admin_user_count=admin_user_count,
                active_admin_user_count=active_admin_user_count,
            )

            await self._create_audit_log(
                actor_user_id=actor_user_id,
                action="check_admin_user",
                target_type="user",
                target_id=None,
                details=(
                    f"Admin user check successful: admin_user_count={admin_user_count} "
                    f"active_admin_user_count={active_admin_user_count} "
                    f"admin_user_present={response.admin_user_present} "
                    f"by actor_user_id={actor_user_id} at {datetime.now(UTC).isoformat()}"
                ),
                is_success=True,
            )
            await self.db.commit()

            logger.info(
                "Admin user check successful admin_user_count=%d active_admin_user_count=%d admin_user_present=%s",
                admin_user_count,
                active_admin_user_count,
                response.admin_user_present,
            )
            return response
        except Exception as exc:
            logger.exception("check_admin_user failed actor_user_id=%s error=%s", actor_user_id, exc)
            await self._safe_rollback()
            await self._create_audit_log(
                actor_user_id=actor_user_id,
                action="check_admin_user",
                target_type="user",
                target_id=None,
                details=f"Admin user check failed error={str(exc)} at {datetime.now(UTC).isoformat()}",
                is_success=False,
            )
            await self.db.commit()
            raise
