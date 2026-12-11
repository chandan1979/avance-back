from __future__ import annotations

from datetime import UTC, datetime
from typing import Optional

from fastapi import APIRouter, Depends, status
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession
from app.dependencies.auth import get_current_user,get_current_admin_user
from app.configurations.database import get_db
from app.schemas.auth import (
    UserRegisterRequest,
    AdminRegisterRequest,
    LoginRequest,
    ForgotPasswordRequest,
    ResetPasswordRequest,
    VerifyOTPRequest,
    UserResponse,
    TokenResponse,
    LogoutRequest,
    LogoutResponse,
)
from app.services.auth_service import AuthService
from app.utils.api_response import success_response
from app.utils.logger import get_logger

logger = get_logger(__name__)
router = APIRouter(prefix="/auth", tags=["Auth"])


@router.post("/user-register", response_model=dict, status_code=status.HTTP_201_CREATED, summary="Register new user")
async def user_register(
    payload: UserRegisterRequest,
    db: AsyncSession = Depends(get_db),
    current_user=Depends(get_current_admin_user),
) -> JSONResponse:
    logger.info("API user-register called email=%s", payload.email)
    try:
        service = AuthService(db)
        user = await service.user_register(payload, created_by_user_id=current_user.user_id)
        logger.info("API user-register succeeded user_id=%s", user.user_id)
        return success_response(message="User registered successfully", data=user.model_dump(), status_code=status.HTTP_201_CREATED)
    except ValueError as exc:
        logger.warning("API user-register validation error email=%s error=%s", payload.email, exc)
        raise
    except Exception as exc:
        logger.exception("API user-register failed email=%s error=%s", payload.email, exc)
        raise


@router.post("/admin-register", response_model=dict, status_code=status.HTTP_201_CREATED, summary="Register new admin")
async def admin_register(
    payload: AdminRegisterRequest,
    db: AsyncSession = Depends(get_db),
) -> JSONResponse:
    logger.info("API admin-register called email=%s", payload.email)
    try:
        service = AuthService(db)
        user = await service.admin_register(payload)
        logger.info("API admin-register succeeded user_id=%s", user.user_id)
        return success_response(message="Admin registered successfully", data=user.model_dump(), status_code=status.HTTP_201_CREATED)
    except ValueError as exc:
        logger.warning("API admin-register validation error email=%s error=%s", payload.email, exc)
        raise
    except Exception as exc:
        logger.exception("API admin-register failed email=%s error=%s", payload.email, exc)
        raise


@router.post("/login", response_model=dict, summary="Login and get tokens")
async def login(
    payload: LoginRequest,
    db: AsyncSession = Depends(get_db),
) -> JSONResponse:
    logger.info("API login called email=%s", payload.email)
    try:
        service = AuthService(db)
        token_response = await service.authenticate(payload)
        data = {"token_type": "bearer", "user": token_response.user.model_dump()}
        if token_response.access_token:
            data["access_token"] = token_response.access_token
        if token_response.refresh_token:
            data["refresh_token"] = token_response.refresh_token
        logger.info("API login succeeded user_id=%s", token_response.user.user_id)
        return success_response(
            message="Login successful",
            data=data,
            status_code=status.HTTP_200_OK,
        )
    except ValueError as exc:
        logger.warning("API login validation error email=%s error=%s", payload.email, exc)
        raise
    except Exception as exc:
        logger.exception("API login failed email=%s error=%s", payload.email, exc)
        raise


@router.post("/forgot-password", response_model=dict, summary="Request password reset OTP")
async def forgot_password(
    payload: ForgotPasswordRequest,
    db: AsyncSession = Depends(get_db),
    # current_user=Depends(get_current_user),
) -> JSONResponse:
    logger.info("API forgot-password called email=%s", payload.email)
    try:
        service = AuthService(db)
        await service.forgot_password(payload)
        logger.info("API forgot-password succeeded email=%s", payload.email)
        return success_response(message="Password reset OTP sent to your email", status_code=status.HTTP_200_OK)
    except ValueError as exc:
        logger.warning("API forgot-password validation error email=%s error=%s", payload.email, exc)
        raise
    except Exception as exc:
        logger.exception("API forgot-password failed email=%s error=%s", payload.email, exc)
        raise


@router.post("/reset-password", response_model=dict, summary="Reset password using OTP")
async def reset_password(
    payload: ResetPasswordRequest,
    db: AsyncSession = Depends(get_db),
    # current_user=Depends(get_current_user),
) -> JSONResponse:
    logger.info("API reset-password called email=%s", payload.email)
    try:
        service = AuthService(db)
        await service.reset_password(payload)
        logger.info("API reset-password succeeded email=%s", payload.email)
        return success_response(message="Password reset successfully", status_code=status.HTTP_200_OK)
    except ValueError as exc:
        logger.warning("API reset-password validation error email=%s error=%s", payload.email, exc)
        raise
    except Exception as exc:
        logger.exception("API reset-password failed email=%s error=%s", payload.email, exc)
        raise


# @router.post("/verify-otp", response_model=dict, summary="Verify OTP for password reset")
# async def verify_otp(
#     payload: VerifyOTPRequest,
#     db: AsyncSession = Depends(get_db),
# ) -> JSONResponse:
#     logger.info("API verify-otp called email=%s", payload.email)
#     try:
#         service = AuthService(db)
#         token = await service.verify_otp(payload.email, payload.otp)
#         logger.info("API verify-otp succeeded email=%s", payload.email)
#         return success_response(
#             message="OTP verified successfully",
#             data={"verified": True, "token_id": token.token_id},
#             status_code=status.HTTP_200_OK,
#         )
#     except ValueError as exc:
#         logger.warning("API verify-otp validation error email=%s error=%s", payload.email, exc)
#         raise
#     except Exception as exc:
#         logger.exception("API verify-otp failed email=%s error=%s", payload.email, exc)
#         raise


@router.post("/check-admin-user", response_model=dict, status_code=status.HTTP_200_OK, operation_id="check-admin-user", summary="Check admin user present and get count")
async def check_admin_user(
    db: AsyncSession = Depends(get_db),
) -> JSONResponse:
    # Intentionally unauthenticated, like /admin-register: it is used during
    # first-time setup to decide whether an admin must be created, which is the
    # one situation where no admin token can exist yet.
    logger.info("API check-admin-user called")
    try:
        service = AuthService(db)
        result = await service.get_admin_user_count()
        logger.info(
            "API check-admin-user succeeded admin_user_count=%d admin_user_present=%s",
            result.admin_user_count,
            result.admin_user_present,
        )
        return success_response(
            message="Admin user check completed successfully",
            data=result.model_dump(),
            status_code=status.HTTP_200_OK,
        )
    except ValueError as exc:
        logger.warning("API check-admin-user validation error error=%s", exc)
        raise
    except Exception as exc:
        logger.exception("API check-admin-user failed error=%s", exc)
        raise


@router.post("/logout", response_model=dict, status_code=status.HTTP_200_OK, operation_id="logout", summary="Logout current user")
async def logout(
    payload: LogoutRequest,
    db: AsyncSession = Depends(get_db),
    current_user=Depends(get_current_user),
) -> JSONResponse:
    logger.info("API logout called user_id=%s", current_user.user_id)
    try:
        service = AuthService(db)
        logged_out = await service.logout(current_user.user_id, payload.access_token)
        logger.info(
            "API logout succeeded user_id=%s logged_out_at=%s revoked_at=%s",
            logged_out.user_id,
            logged_out.logged_out_at,
            logged_out.revoked_at,
        )
        return success_response(
            message="Logout successful",
            data=logged_out.model_dump(),
            status_code=status.HTTP_200_OK,
        )
    except ValueError as exc:
        logger.warning("API logout validation error user_id=%s error=%s", current_user.user_id, exc)
        raise
    except Exception as exc:
        logger.exception("API logout failed user_id=%s error=%s", current_user.user_id, exc)
        raise

