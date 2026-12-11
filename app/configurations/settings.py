from __future__ import annotations

from datetime import time
from functools import lru_cache
from pathlib import Path
from typing import Literal, SupportsInt
from urllib.parse import quote_plus

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    root_path: str = Field(
        default="",
        validation_alias="ROOT_PATH",
    )

    app_name: str = Field(default="Customer Calling Application", alias="APP_NAME")
    app_debug: bool = Field(default=False, alias="APP_DEBUG")
    app_version: str = Field(default="1.0.0", alias="APP_VERSION")

    db_host: str = Field(default="localhost", alias="DB_HOST")
    db_port: int = Field(default=5432, alias="DB_PORT")
    db_name: str = Field(default="customercalling", alias="DB_NAME")
    db_user: str = Field(default="postgres", alias="DB_USER")
    db_password: str = Field(default="", alias="DB_PASSWORD")

    db_pool_pre_ping: bool = Field(default=True, alias="DB_POOL_PRE_PING")
    db_pool_size: int = Field(default=15, alias="DB_POOL_SIZE")
    db_max_overflow: int = Field(default=10, alias="DB_MAX_OVERFLOW")
    db_pool_timeout: int = Field(default=30, alias="DB_POOL_TIMEOUT")
    db_pool_recycle: int = Field(default=1800, alias="DB_POOL_RECYCLE")

    email_template_dir: Path = Field(
        default=Path("app") / "templates" / "email",
        alias="EMAIL_TEMPLATE_DIR",
    )

    # Default USER_ROLE lookup codes used when a request omits role_id.
    default_user_role_code: str = Field(default="AGENT", alias="DEFAULT_USER_ROLE_CODE")
    default_admin_role_code: str = Field(default="ADMIN", alias="DEFAULT_ADMIN_ROLE_CODE")

    # Explicit ADMIN role config, used by admin-register so the ADMIN lookup row
    # (USER_ROLE.code == ADMIN) is resolved once and never reaches the INSERT.
    admin_role_code: str = Field(default="ADMIN", alias="ADMIN_ROLE_CODE")

    jwt_secret_key: str = Field(default="", alias="JWT_SECRET_KEY")
    jwt_refresh_secret_key: str = Field(default="", alias="JWT_REFRESH_SECRET_KEY")
    jwt_access_token_expire_days: int = Field(
        default=7,
        alias="JWT_ACCESS_TOKEN_EXPIRE_DAYS",
    )
    jwt_refresh_token_expire_days: int = Field(
        default=30,
        alias="JWT_REFRESH_TOKEN_EXPIRE_DAYS",
    )

    # AES encryption (request/response middleware)
    app_cipher: str = Field(default="AES-256-CBC", alias="APP_CIPHER")
    aes_encryption_enabled: bool = Field(default=False, alias="AES_ENCRYPTION_ENABLED")
    default_aes_encryption_key: str = Field(
        default="",
        alias="DEFAULT_AES_ENCRYPTION_KEY",
    )
    default_aes_encryption_iv: str = Field(
        default="",
        alias="DEFAULT_AES_ENCRYPTION_IV",
    )

    aes_secret_key: str = Field(
        default="",
        alias="AES_SECRET_KEY"
    )

    loan_document_encryption_keys: SecretStr = Field(
        default=SecretStr(""),
        alias="LOAN_DOCUMENT_ENCRYPTION_KEYS",
    )
    loan_document_active_key_version: int = Field(
        default=1,
        alias="LOAN_DOCUMENT_ACTIVE_KEY_VERSION",
        gt=0,
        le=65535,
    )
    loan_document_legacy_key: SecretStr = Field(
        default=SecretStr(""),
        alias="LOAN_DOCUMENT_LEGACY_KEY",
    )
    loan_document_max_file_size_mb: int = Field(
        default=25,
        alias="LOAN_DOCUMENT_MAX_FILE_SIZE_MB",
        gt=0,
    )
   
    # ---------------------------------------------------------------
    # CSV upload / calling-batch defaults
    # Every value is read from .env so deployments can be retuned without a
    # code change. The defaults below are the documented fallbacks.
    # ---------------------------------------------------------------
    # Maximum call attempts allowed per customer in a batch.
    upload_max_attempts: int = Field(default=5, alias="UPLOAD_MAX_ATTEMPTS")

    # Minutes to wait before retrying a call attempt (default 24 hours).
    upload_retry_after_minutes: int = Field(
        default=1440, alias="UPLOAD_RETRY_AFTER_MINUTES"
    )

    # Daily calling window applied to batches created by the upload API.
    upload_calling_start_time: time = Field(
        default=time(9, 0), alias="UPLOAD_CALLING_START_TIME"
    )
    upload_calling_end_time: time = Field(
        default=time(17, 0), alias="UPLOAD_CALLING_END_TIME"
    )

    # Base directory prefixed to ``calling_batches.source_file``. An absolute
    # path is stored as-is; a relative one resolves from the working directory.
    # Leave empty to store just "<date>\\<file_name>".
    upload_source_base_dir: str = Field(
        default="", alias="UPLOAD_SOURCE_BASE_DIR"
    )

    # Hard cap on the size of an accepted CSV, in megabytes.
    upload_max_file_size_mb: int = Field(default=10, alias="UPLOAD_MAX_FILE_SIZE_MB")

    # Number of error records returned per page by the upload API.
    upload_error_page_size: int = Field(default=10, alias="UPLOAD_ERROR_PAGE_SIZE")

    storage_dir: Path = Field(
        default=Path("storage"),
        alias="STORAGE_DIR",
    )
    
    # -------------------------------------------------------------------
    # Timezone
    # -------------------------------------------------------------------
    # Calling windows (calling_start_time / calling_end_time) are stored as
    # naive wall-clock times and are meant to be read in this timezone. The
    # scheduler previously compared them against UTC, so a 09:00-17:00 IST
    # window was evaluated as 03:30-11:30 UTC and batches were skipped for
    # most of the working day.
    app_timezone: str = Field(default="Asia/Kolkata", alias="APP_TIMEZONE")

    # -------------------------------------------------------------------
    # Phone numbers
    # -------------------------------------------------------------------
    # Customer phone numbers are stored and validated in E.164 form, i.e.
    # country code first: "+91" followed by the 10 digit national number.
    # India for now; change this to support other markets.
    default_country_code: str = Field(
        default="91", alias="DEFAULT_COUNTRY_CODE"
    )
    mailer: str = Field(default="smtp", alias="MAILER")
    mail_host: str | None = Field(default=None, alias="MAIL_HOST")
    mail_port: int = Field(default=587, alias="MAIL_PORT")
    mail_username: str | None = Field(default=None, alias="MAIL_USERNAME")
    mail_password: str | None = Field(default=None, alias="MAIL_PASSWORD")
    mail_encryption: str = Field(default="tls", alias="MAIL_ENCRYPTION")
    smtp_use_tls: bool = Field(default=True, alias="SMTP_USE_TLS")
    mail_from: str = Field(default="", alias="MAIL_FROM")
    mail_from_name: str | None = Field(default=None, alias="MAIL_FROM_NAME")

    teams_tenant_id: str = Field(default="", alias="TEAMS_TENANT_ID")
    teams_client_id: str = Field(default="", alias="TEAMS_CLIENT_ID")
    teams_client_secret: str = Field(default="", alias="TEAMS_CLIENT_SECRET")
    teams_api_token: str = Field(default="", alias="TEAMS_API_TOKEN")

    otp_length: int = Field(default=4, alias="OTP_LENGTH")
    alphanumeric_otp_length: int = Field(default=6, alias="ALPHANUMERIC_OTP_LENGTH")
    otp_expiry_minutes: int = Field(default=10, alias="OTP_EXPIRY_MINUTES")
    dummy_otp: str = Field(default="0", alias="DUMMY_OTP")
    otp_hash_secret: str = Field(default="change-me-otp-secret", alias="OTP_HASH_SECRET")
    require_email_verified_for_login: bool = Field(default=True, alias="REQUIRE_EMAIL_VERIFIED_FOR_LOGIN")

    log_dir: Path = Field(default=Path("logs"), alias="LOG_DIR")
    log_filename: str = Field(
        default="customer_calling.log",
        validation_alias="LOG_FILENAME",
    )
    # Separate log file for the APScheduler batch processor.
    scheduler_log_filename: str = Field(
        default="scheduler.log", alias="SCHEDULER_LOG_FILENAME"
    )
    log_max_bytes: int = Field(
        default=10 * 1024 * 1024,
        validation_alias="LOG_MAX_BYTES",
    )
    log_backup_count: int = Field(
        default=20,
        validation_alias="LOG_BACKUP_COUNT",
    )

    log_level: Literal[
        "DEBUG",
        "INFO",
        "WARNING",
        "ERROR",
        "CRITICAL",
    ] = Field(
        default="INFO",
        validation_alias="LOG_LEVEL",
    )

    log_to_console: bool = Field(
        default=True,
        validation_alias="LOG_TO_CONSOLE",
    )


    @field_validator("log_level", mode="before")
    @classmethod
    def normalize_log_level(cls, value: str) -> str:
        if isinstance(value, str):
            return value.upper()
        return value

    strava_client_id: str | None = Field(default=None, validation_alias="STRAVA_CLIENT_ID")
    strava_client_secret: str | None = Field(default=None, validation_alias="STRAVA_CLIENT_SECRET")

    @field_validator("strava_client_id", mode="before")
    @classmethod
    def _normalize_strava_client_id(cls, v: object) -> str | None:
        if v is None or v == "":
            return None
        return str(v)

    @field_validator("strava_client_secret", mode="before")
    @classmethod
    def _normalize_strava_client_secret(cls, v: object) -> str | None:
        if v is None or v == "":
            return None
        return str(v)

    @field_validator("db_port", mode="before")
    @classmethod
    def normalize_db_port(cls, value: object) -> int:
        if value == "" or value is None:
            return 5432
        if isinstance(value, int):
            return value
        if isinstance(value, str):
            return int(value)
        # For any other type implementing __int__ or __index__
        if isinstance(value, SupportsInt):
            return int(value)
        return 5432

    @property
    def upload_max_file_size_bytes(self) -> int:
        """Accepted CSV size in bytes."""
        return max(0, int(self.upload_max_file_size_mb)) * 1024 * 1024

    @property
    def database_url_async(self) -> str:
        return f"postgresql+asyncpg://{self.db_user}:{quote_plus(self.db_password)}@{self.db_host}:{self.db_port}/{self.db_name}"

    @property
    def database_url_sync(self) -> str:
        return f"postgresql://{self.db_user}:{quote_plus(self.db_password)}@{self.db_host}:{self.db_port}/{self.db_name}"

    # @property
    # def redis_url(self) -> str:
    #     return f"redis://{self.redis_host}:{self.redis_port}/{self.redis_db}"


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
