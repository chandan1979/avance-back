from __future__ import annotations

import smtplib
from datetime import datetime
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from pathlib import Path
from typing import Optional
from email.mime.base import MIMEBase
from email import encoders

from app.configurations.settings import get_settings
from app.utils.logger import get_logger

logger = get_logger(__name__)
settings = get_settings()


class EmailService:
    """Helper class for sending emails via SMTP."""

    def __init__(self) -> None:
        self.mailer = settings.mailer
        self.host = settings.mail_host
        self.port = settings.mail_port
        self.username = settings.mail_username
        self.password = settings.mail_password
        self.encryption = settings.mail_encryption
        self.use_tls = settings.smtp_use_tls
        self.from_email = settings.mail_from
        self.from_name = settings.mail_from_name

    def _get_smtp_server(self) -> smtplib.SMTP:
        if self.host is None:
            raise ValueError("SMTP host is not configured")
        server = smtplib.SMTP(self.host, self.port)
        if self.use_tls:
            server.starttls()
        if self.username and self.password:
            server.login(self.username, self.password)
        return server

    def _render_template(self, template_name: str, context: dict) -> str:
        template_dir = Path(settings.email_template_dir)
        template_path = template_dir / template_name
        if not template_path.exists():
            logger.warning("Template not found: %s, using fallback", template_path)
            return self._fallback_render(template_name, context)
        template_content = template_path.read_text(encoding="utf-8")
        for key, value in context.items():
            template_content = template_content.replace("{{" + key + "}}", str(value))
        return template_content

    def _fallback_render(self, template_name: str, context: dict) -> str:
        if template_name == "forgot_password.html":
            return f"Hello {context.get('name', 'User')},\n\nYour password reset OTP is: {context.get('otp', '0000')}\n\nThis OTP will expire in {context.get('expiry_minutes', '10')} minutes.\n\nIf you did not request this, please ignore this email.\n\nBest regards,\n{self.from_name or 'The Team'}"
        elif template_name == "reset_password.html":
            return f"Hello {context.get('name', 'User')},\n\nYour password has been reset successfully.\n\nIf you did not make this change, please contact support immediately.\n\nBest regards,\n{self.from_name or 'The Team'}"
        return "Email template not available"

    async def send_email(
        self,
        to_email: str,
        to_name: Optional[str],
        subject: str,
        html_body: str,
        text_body: Optional[str] = None,
        attachments: Optional[list[str]] = None,
    ) -> bool:
        if self.host is None:
            logger.error("Cannot send email: SMTP host is not configured")
            return False

        sender_name = self.from_name or self.from_email or "noreply@example.com"
        sender_email = self.from_email or "noreply@example.com"

        msg = MIMEMultipart("alternative")
        msg["Subject"] = subject
        msg["From"] = f"{sender_name} <{sender_email}>"
        msg["To"] = f"{to_name} <{to_email}>" if to_name else to_email

        if text_body is None:
            text_body = html_body

        msg.attach(MIMEText(text_body, "plain", "utf-8"))
        msg.attach(MIMEText(html_body, "html", "utf-8"))

        # Attach files
        if attachments:
            for file_path in attachments:
                try:
                    with open(file_path, "rb") as f:
                        part = MIMEBase("application", "octet-stream")
                        part.set_payload(f.read())
                    encoders.encode_base64(part)
                    filename = Path(file_path).name
                    part.add_header("Content-Disposition", f"attachment; filename={filename}")
                    msg.attach(part)
                except Exception as exc:
                    logger.warning("Failed to attach file %s: %s", file_path, exc)

        try:
            server = self._get_smtp_server()
            server.sendmail(sender_email, to_email, msg.as_string())
            server.quit()
            logger.info("Email sent to %s subject=%s", to_email, subject)
            return True
        except Exception as exc:
            logger.exception("Failed to send email to %s error=%s", to_email, exc)
            return False

    async def send_forgot_password_email(
        self,
        to_email: str,
        to_name: Optional[str],
        otp: str,
        expiry_minutes: int,
    ) -> bool:
        context = {
            "name": to_name or "User",
            "otp": otp,
            "expiry_minutes": str(expiry_minutes),
            "app_name": settings.app_name,
            "from_name": self.from_name or "The Team",
            "year": str(datetime.now().year),
        }
        html_body = self._render_template("forgot_password.html", context)
        subject = f"Password Reset OTP - {settings.app_name}"
        return await self.send_email(to_email, to_name, subject, html_body)

    async def send_reset_password_email(
        self,
        to_email: str,
        to_name: Optional[str],
    ) -> bool:
        context = {
            "name": to_name or "User",
            "app_name": settings.app_name,
            "from_name": self.from_name or "The Team",
            "year": str(datetime.now().year),
        }
        html_body = self._render_template("reset_password.html", context)
        subject = f"Password Reset Successful - {settings.app_name}"
        return await self.send_email(to_email, to_name, subject, html_body)

def get_email_service() -> EmailService:
    return EmailService()