from __future__ import annotations

import logging
import os
import tempfile
import uuid
from pathlib import Path
from typing import Annotated, Optional

from fastapi import APIRouter, Depends, status, HTTPException, File, UploadFile, Form

from app.configurations.settings import get_settings
from app.dbmodels.users import User
from app.dependencies.auth import get_current_user
from app.dependencies.services import get_email_service
from app.services.email_service import EmailService
from app.utils.api_response import success_response

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/support", tags=["Support"])


def _render_template(template_name: str, context: dict) -> tuple[str, str]:
    """Render HTML and text templates using simple placeholder replacement."""
    template_dir = Path(get_settings().email_template_dir)
    html_path = template_dir / f"{template_name}.html"
    text_path = template_dir / f"{template_name}.txt"

    html_content = html_path.read_text(encoding="utf-8") if html_path.exists() else ""
    text_content = text_path.read_text(encoding="utf-8") if text_path.exists() else ""

    for key, value in context.items():
        placeholder = f"{{{{ {key} }}}}"
        html_content = html_content.replace(placeholder, str(value))
        text_content = text_content.replace(placeholder, str(value))

    return html_content, text_content


@router.post("/send-support-request", response_model=dict, summary="Send support request")
async def send_support_request(
    current_user: Annotated[User, Depends(get_current_user)],
    email_service: EmailService = Depends(get_email_service),
    title: str = Form(..., min_length=1, max_length=250, description="Subject/title of the email"),
    description: str = Form(..., min_length=1, max_length=2000, description="Detailed description or message body"),
    from_email: Optional[str] = Form(default=None, description="Sender's email address; falls back to the logged-in user's email"),
    to_email: str = Form(default="support@overtideasandsolutions.in", description="Recipient email address"),
    attachments: Optional[list[UploadFile]] = File(default=None, description="List of files to attach"),
):
    """
    Send a support request email with file attachments.

    This endpoint accepts multipart/form-data with file uploads.
    """
    temp_file_paths = []
    try:
        sender_email = from_email or getattr(current_user, "email", None)
        if not sender_email:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="from_email is required or the logged-in user must have an email address",
            )

        max_size = get_settings().upload_max_file_size_mb * 1024 * 1024
        total_size = 0
        for uploaded_file in attachments or []:
            if not uploaded_file.filename:
                continue
            content = await uploaded_file.read()
            total_size += len(content)
            if total_size > max_size:
                raise HTTPException(
                    status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                    detail="Total attachments size exceeds the allowed limit",
                )
            safe_name = os.path.basename(uploaded_file.filename)
            temp_path = os.path.join(tempfile.gettempdir(), f"{uuid.uuid4().hex}_{safe_name}")
            with open(temp_path, "wb") as f:
                f.write(content)
            temp_file_paths.append(temp_path)
            logger.info("Saved attachment: %s to %s", uploaded_file.filename, temp_path)

        user_name = getattr(current_user, "user_name", sender_email.split("@")[0])

        context = {
            "subject": title,
            "from_email": sender_email,
            "to_email": to_email,
            "user_name": user_name,
            "description": description,
            "current_year": __import__("datetime").datetime.now().year,
        }

        html_body, text_body = _render_template("support_request", context)

        success = await email_service.send_email(
            to_email=to_email,
            to_name=None,
            subject=f"[Support Request] {title}",
            html_body=html_body,
            text_body=text_body,
            attachments=temp_file_paths or None,
        )

        if not success:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Failed to send support request. Please try again later.",
            )

        return success_response(
            message="Support request sent successfully",
            data={"email_sent_to": to_email},
            status_code=status.HTTP_200_OK,
        )
    except ValueError as ve:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(ve),
        )
    finally:
        for temp_path in temp_file_paths:
            try:
                if os.path.exists(temp_path):
                    os.remove(temp_path)
                    logger.info(f"Cleaned up temp file: {temp_path}")
            except Exception as exc:
                logger.warning("Failed to clean up temp file %s: %s", temp_path, exc)
