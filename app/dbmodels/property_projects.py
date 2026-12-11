from sqlalchemy import BigInteger, Boolean, CheckConstraint, String, UniqueConstraint, true
from sqlalchemy.orm import Mapped, mapped_column

from app.dbmodels.base import Base, TimestampMixin


class PropertyProject(Base, TimestampMixin):
    """A Hyderabad property development that can be assigned to calling batches."""

    __tablename__ = "property_projects"

    property_project_id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    project_code: Mapped[str] = mapped_column(String(50), nullable=False)
    project_name: Mapped[str] = mapped_column(String(150), nullable=False)
    locality: Mapped[str] = mapped_column(String(100), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=true())

    __table_args__ = (
        UniqueConstraint("project_code", name="uq_property_projects_project_code"),
        CheckConstraint(
            "project_code ~ '^[A-Z0-9][A-Z0-9_-]*$'", name="ck_property_projects_project_code"
        ),
    )
