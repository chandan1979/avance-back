from __future__ import annotations

from datetime import datetime
from typing import Optional

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

from app.utils.constants import UserConstants


class CreateUserRequest(BaseModel):
    """Create a user. Role and is_active are supplied by the UI."""

    user_name: str = Field(
        ..., min_length=1, max_length=UserConstants.USER_NAME_MAX_LENGTH
    )
    email: EmailStr
    phone: Optional[str] = Field(
        default=None, max_length=UserConstants.PHONE_MAX_LENGTH
    )
    password: str = Field(..., min_length=UserConstants.PASSWORD_MIN_LENGTH)
    # USER_ROLE lookup id. Validated as an active lookup value.
    role_id: int = Field(..., gt=0)
    is_active: bool = Field(default=True)


class UpdateUserRequest(BaseModel):
    """Update a user. Only the fields supplied are changed.

    Sending back the current email is allowed - the duplicate check excludes
    the user being edited. An omitted password leaves the existing hash alone.
    """

    user_id: int = Field(..., gt=0)
    user_name: Optional[str] = Field(
        default=None, min_length=1, max_length=UserConstants.USER_NAME_MAX_LENGTH
    )
    email: Optional[EmailStr] = None
    phone: Optional[str] = Field(
        default=None, max_length=UserConstants.PHONE_MAX_LENGTH
    )
    password: Optional[str] = Field(
        default=None, min_length=UserConstants.PASSWORD_MIN_LENGTH
    )
    role_id: Optional[int] = Field(default=None, gt=0)
    is_active: Optional[bool] = None


    @field_validator("user_name", "phone", "password", mode="before")
    @classmethod
    def _empty_to_none(cls, v):
        if isinstance(v, str) and v.strip() == "":
            return None
        return v

    @field_validator("email", mode="before")
    @classmethod
    def _empty_email_to_none(cls, v):
        if isinstance(v, str) and v.strip() == "":
            return None
        return v

    @field_validator("email")
    @classmethod
    def _validate_email(cls, v):
        return v

class UserIdRequest(BaseModel):
    """Identifies a single user by id."""

    user_id: int = Field(..., gt=0)


class ListUsersRequest(BaseModel):
    """Page of users. Every field is optional.

    An empty body returns the first page with no filters applied.
    """

    page: int = Field(default=1, ge=1)
    limit: int = Field(
        default=UserConstants.LIST_PAGE_SIZE,
        ge=1,
        le=UserConstants.LIST_PAGE_SIZE_MAX,
    )
    search: Optional[str] = None
    is_active: Optional[bool] = None
    role_id: Optional[int] = Field(default=None, gt=0)


class CheckUserNameRequest(BaseModel):
    """Check whether a value is already in use as a user email.

    The field is still named ``user_name`` for backwards compatibility with the
    client, but the value is matched against ``users.email`` (trimmed,
    case-insensitive). Informational only.
    """

    user_name: str = Field(
        ..., min_length=1, max_length=UserConstants.USER_NAME_MAX_LENGTH
    )


class UserResponse(BaseModel):
    """A user record."""

    user_id: int
    user_name: str
    email: str
    phone: Optional[str] = None
    role_id: int
    role_name: Optional[str] = None
    is_active: bool
    created_by: Optional[int] = None
    updated_by: Optional[int] = None
    deleted_by: Optional[int] = None
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None

    model_config = ConfigDict(from_attributes=True)


class UserNameCheckResponse(BaseModel):
    """Result of the username availability check."""

    user_name: str
    exists: bool
    message: str
