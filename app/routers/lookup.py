from __future__ import annotations

from datetime import UTC, datetime
from typing import Optional

from fastapi import APIRouter, Depends, status
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.dependencies.auth import get_current_user
from app.dependencies.services import get_lookup_service
from app.schemas.lookup import LookupValueResponse, LookupValuesRequest
from app.services.lookup_service import LookupService
from app.utils.api_response import success_response
from app.utils.logger import get_logger

logger = get_logger(__name__)
router = APIRouter(prefix="/lookups", tags=["Lookups"])


@router.post("/fetch-values", response_model=dict, summary="Get active lookup values by type")
async def get_lookup_values(
    payload: LookupValuesRequest,
    service: LookupService = Depends(get_lookup_service),
    current_user=Depends(get_current_user),
) -> JSONResponse:
    logger.info("API get_lookup_values called type=%s", payload.lookup_type)
    try:
        values = await service.get_lookup_values_by_type(payload.lookup_type)
        data = [LookupValueResponse.model_validate(v).model_dump() for v in values]
        logger.info("API get_lookup_values succeeded type=%s count=%d", payload.lookup_type, len(data))
        return success_response(
            message="Lookup values fetched successfully",
            data=data,
            status_code=status.HTTP_200_OK,
        )
    except ValueError as exc:
        logger.warning("API get_lookup_values validation error type=%s error=%s", payload.lookup_type, exc)
        raise
    except Exception as exc:
        logger.exception("API get_lookup_values failed type=%s error=%s", payload.lookup_type, exc)
        raise


@router.post("/fetch-types", response_model=dict, summary="Get all distinct active lookup types")
async def list_lookup_types(
    service: LookupService = Depends(get_lookup_service),
    current_user=Depends(get_current_user),
) -> JSONResponse:
    logger.info("API list_lookup_types called actor_user_id=%s", current_user.user_id)
    try:
        types = await service.get_distinct_lookup_types(actor_user_id=current_user.user_id)
        logger.info("API list_lookup_types succeeded count=%d", len(types))
        return success_response(
            message="Lookup types fetched successfully",
            data=types,
            status_code=status.HTTP_200_OK,
        )
    except Exception as exc:
        logger.exception("API list_lookup_types failed error=%s", exc)
        raise

