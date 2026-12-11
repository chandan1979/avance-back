from __future__ import annotations

from datetime import datetime
from typing import Literal, Optional

from pydantic import BaseModel, EmailStr, Field


class UserRegisterRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=150)
    email: EmailStr
    phone: Optional[str] = Field(None, max_length=20)
    password: str = Field(..., min_length=8)
    # Optional: when omitted (or sent as 0) the role is resolved from
    # DEFAULT_USER_ROLE_CODE (USER_ROLE lookup value).
    role_id: Optional[int] = Field(default=None, ge=0)


class AdminRegisterRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=150)
    email: EmailStr
    phone: Optional[str] = Field(None, max_length=20)
    password: str = Field(..., min_length=8)
    # Admins always get the ADMIN role from USER_ROLE lookup values, so the
    # request body no longer accepts a role_id.


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(..., min_length=1)


class ForgotPasswordRequest(BaseModel):
    email: EmailStr


class ResetPasswordRequest(BaseModel):
    email: EmailStr
    otp: str = Field(..., min_length=1)
    new_password: str = Field(..., min_length=8)


class VerifyOTPRequest(BaseModel):
    email: EmailStr
    otp: str = Field(..., min_length=1)


class UserResponse(BaseModel):
    user_id: int
    user_name: str
    email: str
    phone: Optional[str] = None
    role_id: int
    role_name: str
    is_admin: bool
    is_active: bool
    created_by: Optional[int] = None
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None

    class Config:
        from_attributes = True


class TokenResponse(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    blacklisted_token: Optional[str] = None
    logged_out_at: Optional[datetime] = None
    user: UserResponse


class RefreshTokenRequest(BaseModel):
    refresh_token: str
    device_id: Optional[str] = None
    expired_at: Optional[datetime] = None


class LogoutRequest(BaseModel):
    access_token: Optional[str] = None


class LogoutResponse(BaseModel):
    logout: Literal[True]
    logged_out_at: datetime
    user_id: int
    token_version: int
    revoked_access_token_hash: Optional[str] = None
    revoked_at: datetime


class AdminUserCountResponse(BaseModel):
    admin_user_present: bool
    admin_user_count: int
    active_admin_user_count: int
