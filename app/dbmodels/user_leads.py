from __future__ import annotations

from sqlalchemy import BigInteger, ForeignKey
from sqlalchemy.orm import Mapped, mapped_column

from app.dbmodels.base import Base


class UserLead(Base):
    __tablename__ = "user_leads"

    users_lead_id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    user_id: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("users.user_id"), nullable=True)
    lead_id: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("leads.lead_id"), nullable=True)
