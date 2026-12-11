"""User management: create, update, soft delete, fetch and lookups.

Deliberately free of HTTP concerns so the rules can be reused. The two
duplicate/availability checks are module level functions so other features can
call them directly:

* :func:`is_email_duplicate` - blocks create and update, and is the one place
  the "same email is allowed when the user did not change it" rule lives.
* :func:`user_name_exists` - informational only. ``users.user_name`` has no
  unique constraint, so this never blocks anything.
"""

from __future__ import annotations

from typing import Any, Optional

from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.dbmodels.users import User
from app.dbmodels.user_leads import UserLead
from app.dbmodels.leads import Lead
from app.dbmodels.calls import Call
from app.schemas.user import (
    CreateUserRequest,
    UserNameCheckResponse,
    UserResponse,
    UpdateUserRequest,
)
from app.utils.audit_logger import create_audit_log
from app.utils.constants import UserConstants
from app.utils.crud import resolve_lookup_id, resolve_lookup_id_by_id, get_lookup_name_by_id
from app.utils.duplicates import duplicate_exists
from app.utils.logger import get_logger
from app.utils.messages import UserMessages
from app.utils.password import hash_password
from app.utils.pagination import PaginatedResult

logger = get_logger(__name__)


# ---------------------------------------------------------------------------
# Duplicate / existence checks (reusable, points 1 and 2)
# ---------------------------------------------------------------------------
async def is_email_duplicate(
    db: AsyncSession,
    email: str,
    *,
    exclude_user_id: Optional[int] = None,
) -> bool:
    """Return ``True`` when another user already uses this email.

    Shared by create and update. On update the caller passes the user being
    edited as ``exclude_user_id``, so re-submitting the same email does not
    stop the update. Soft-deleted rows are ignored, so an address freed by a
    deleted user can be reused.

    The matching is delegated to
    :func:`~app.utils.duplicates.duplicate_exists`, shared with the other
    feature-level duplicate checks; email comparison is trimmed and
    case-insensitive.
    """
    return await duplicate_exists(
        db,
        User.email,
        email,
        deleted_at_column=User.deleted_at,
        exclude_column=User.user_id,
        exclude_value=exclude_user_id,
    )


async def user_name_exists(db: AsyncSession, user_name: str) -> bool:
    """Return ``True`` when any active user already uses this value as email.

    The ``check-user-name`` UI endpoint sends a value that is matched against
    ``users.email`` (trimmed and case-insensitive), not against ``user_name``.
    ``users.email`` has a unique constraint, so this is effectively an exact
    match. Soft-deleted rows are ignored, via the shared
    :func:`~app.utils.duplicates.duplicate_exists`.
    """
    return await duplicate_exists(
        db,
        User.email,
        user_name,
        deleted_at_column=User.deleted_at,
    )


# ---------------------------------------------------------------------------
# Service
# ---------------------------------------------------------------------------
class UserService:
    """Business rules for the user management endpoints."""

    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------
    @staticmethod
    def _clean(value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        cleaned = str(value).strip()
        return cleaned or None

    @staticmethod
    def _validate_password(password: Optional[str], *, required: bool) -> Optional[str]:
        """Validate a raw password and return its hash, or ``None`` to skip.

        ``required`` is False on update, where an omitted password means
        "leave the existing hash alone".
        """
        if password is None or str(password) == "":
            if required:
                raise ValueError(UserMessages.PASSWORD_REQUIRED)
            return None
        if len(str(password)) < UserConstants.PASSWORD_MIN_LENGTH:
            raise ValueError(
                UserMessages.PASSWORD_TOO_SHORT.format(
                    min_length=UserConstants.PASSWORD_MIN_LENGTH
                )
            )
        return hash_password(str(password))

    async def _resolve_role_id(self, role_id: Optional[int]) -> int:
        """Validate a USER_ROLE lookup id supplied by the UI."""
        if role_id is None:
            raise ValueError(UserMessages.INVALID_ROLE.format(role_id=role_id))
        try:
            resolved = await resolve_lookup_id_by_id(
                self.db, UserConstants.ROLE_LOOKUP_TYPE, int(role_id)
            )
        except ValueError as exc:
            raise ValueError(
                UserMessages.INVALID_ROLE.format(role_id=role_id)
            ) from exc
        if resolved is None:
            raise ValueError(UserMessages.INVALID_ROLE.format(role_id=role_id))
        return resolved

    async def _get_role_name(self, role_id: int) -> Optional[str]:
        """Fetch role name from lookup_values for a given role_id."""
        return await get_lookup_name_by_id(self.db, UserConstants.ROLE_LOOKUP_TYPE, role_id)

    async def _get_active_user(self, user_id: int) -> User:
        """Fetch a user that is not soft deleted."""
        result = await self.db.execute(
            select(User).where(
                User.user_id == int(user_id),
                User.deleted_at.is_(None),
            )
        )
        user = result.scalars().first()
        if user is None:
            raise ValueError(UserMessages.USER_NOT_FOUND)
        return user

    async def _audit(
        self,
        action: str,
        target_id: Optional[int],
        actor_user_id: Optional[int],
        details: str,
    ) -> None:
        """Record an audit row in this session, so it commits with the write."""
        await create_audit_log(
            self.db,
            action=action,
            actor_user_id=actor_user_id,
            target_type=UserConstants.AUDIT_TARGET_TYPE,
            target_id=target_id,
            details=details,
        )

    # ------------------------------------------------------------------
    # Create
    # ------------------------------------------------------------------
    async def create_user(
        self, payload: CreateUserRequest, actor_user_id: Optional[int] = None
    ) -> UserResponse:
        """Create a user.

        The role and ``is_active`` flag come from the UI. The password is
        required and hashed here, never stored as sent. The email is checked
        with the shared :func:`is_email_duplicate`.

        Flushed but not committed, so the caller owns the transaction.
        """
        user_name = self._clean(payload.user_name)
        if not user_name:
            raise ValueError(UserMessages.USER_NAME_REQUIRED)

        email = self._clean(payload.email)
        if not email:
            raise ValueError(UserMessages.EMAIL_REQUIRED)

        if await is_email_duplicate(self.db, email):
            raise ValueError(UserMessages.EMAIL_ALREADY_EXISTS.format(email=email))

        password_hash = self._validate_password(payload.password, required=True)
        role_id = await self._resolve_role_id(payload.role_id)

        user = User(
            user_name=user_name,
            email=email.lower(),
            phone=self._clean(payload.phone),
            password_hash=password_hash,
            role_id=role_id,
            is_active=bool(payload.is_active),
            created_by=actor_user_id,
        )
        self.db.add(user)
        await self.db.flush()
        await self.db.refresh(user)

        await self._audit(
            UserConstants.AUDIT_ACTION_CREATE,
            user.user_id,
            actor_user_id,
            f"User {user.user_name} created, email={user.email}, role_id={user.role_id}",
        )

        logger.info("User created user_id=%s email=%s", user.user_id, user.email)
        user_resp = UserResponse.model_validate(user)
        user_resp.role_name = await self._get_role_name(user.role_id)
        return user_resp

    # ------------------------------------------------------------------
    # Update
    # ------------------------------------------------------------------
    async def update_user(
        self,
        user_id: int,
        payload: UpdateUserRequest,
        actor_user_id: Optional[int] = None,
    ) -> UserResponse:
        """Update a user. Only the fields supplied in the payload change.

        The email duplicate check excludes this user, so sending back the same
        email does not stop the update. An omitted password leaves the existing
        hash untouched.

        Omitting a key leaves that field alone, while sending an explicit
        ``null`` clears it - so a nullable field such as ``phone`` can be
        emptied from the UI.
        """
        user = await self._get_active_user(user_id)
        # Distinguishes "key not sent" from "key sent as null".
        supplied = payload.model_fields_set

        if "user_name" in supplied:
            user_name = self._clean(payload.user_name)
            if not user_name:
                raise ValueError(UserMessages.USER_NAME_REQUIRED)
            user.user_name = user_name

        if "email" in supplied:
            email = self._clean(payload.email)
            if not email:
                raise ValueError(UserMessages.EMAIL_REQUIRED)
            # Excluding this user means an unchanged email is accepted.
            if await is_email_duplicate(self.db, email, exclude_user_id=user.user_id):
                raise ValueError(UserMessages.EMAIL_ALREADY_EXISTS.format(email=email))
            user.email = email.lower()

        if "phone" in supplied:
            user.phone = self._clean(payload.phone)

        password_hash = self._validate_password(payload.password, required=False)
        if password_hash:
            user.password_hash = password_hash

        if payload.role_id is not None:
            user.role_id = await self._resolve_role_id(payload.role_id)

        if payload.is_active is not None:
            user.is_active = bool(payload.is_active)

        user.updated_by = actor_user_id

        await self.db.flush()
        await self.db.refresh(user)

        changed = ",".join(sorted(supplied - {"user_id"})) or "none"
        await self._audit(
            UserConstants.AUDIT_ACTION_UPDATE,
            user.user_id,
            actor_user_id,
            f"User {user.user_id} updated, changed={changed}",
        )

        logger.info("User updated user_id=%s", user.user_id)
        user_resp = UserResponse.model_validate(user)
        user_resp.role_name = await self._get_role_name(user.role_id)
        return user_resp

    # ------------------------------------------------------------------
    # Soft delete
    # ------------------------------------------------------------------
    async def delete_user(
        self, user_id: int, actor_user_id: Optional[int] = None
    ) -> UserResponse:
        """Soft delete a user.

        Sets ``deleted_at``/``deleted_by`` and deactivates the account. The row
        survives so the foreign keys from ``leads``, ``calls`` and
        ``audit_logs`` keep pointing at a real user.
        """
        from datetime import UTC, datetime

        user = await self._get_active_user(user_id)

        user.deleted_at = datetime.now(UTC)
        user.deleted_by = actor_user_id
        user.updated_by = actor_user_id
        user.is_active = False

        # Release this user's assigned leads/calls so they can be reassigned.
        await self.db.execute(delete(UserLead).where(UserLead.user_id == user.user_id))
        await self.db.execute(
            update(Lead).where(Lead.assigned_agent_id == user.user_id).values(assigned_agent_id=None)
        )
        await self.db.execute(
            update(Call).where(Call.agent_user_id == user.user_id).values(agent_user_id=None)
        )

        await self.db.flush()
        await self.db.refresh(user)

        await self._audit(
            UserConstants.AUDIT_ACTION_DELETE,
            user.user_id,
            actor_user_id,
            f"User {user.user_name} soft deleted, email={user.email}",
        )

        logger.info("User soft deleted user_id=%s actor_user_id=%s", user_id, actor_user_id)
        return UserResponse.model_validate(user)

    # ------------------------------------------------------------------
    # Read
    # ------------------------------------------------------------------
    async def get_user_by_id(self, user_id: int) -> UserResponse:
        """Return one user, excluding soft-deleted rows."""
        user = await self._get_active_user(user_id)
        user_resp = UserResponse.model_validate(user)
        user_resp.role_name = await self._get_role_name(user.role_id)
        return user_resp

    async def list_users(
        self,
        *,
        page: int = 1,
        limit: int = UserConstants.LIST_PAGE_SIZE,
        search: Optional[str] = None,
        is_active: Optional[bool] = None,
        role_id: Optional[int] = None,
    ) -> tuple[list[UserResponse], int]:
        """Return one page of users plus the total count.

        Soft-deleted rows are always excluded. ``search`` matches the user name
        or email. Uses the shared :class:`~app.utils.pagination.PaginatedResult`
        helpers so the shape matches every other list endpoint.
        """
        conditions: list[Any] = [User.deleted_at.is_(None)]

        if search and str(search).strip():
            pattern = f"%{str(search).strip().lower()}%"
            conditions.append(
                or_(
                    func.lower(User.user_name).like(pattern),
                    func.lower(User.email).like(pattern),
                    func.lower(User.phone).like(pattern),
                )
            )
        if is_active is not None:
            conditions.append(User.is_active.is_(bool(is_active)))
        if role_id is not None:
            conditions.append(User.role_id == int(role_id))

        base_query = select(User).where(*conditions)
        total_count = await PaginatedResult.get_total_count(self.db, base_query)

        result = await self.db.execute(
            PaginatedResult.apply_pagination(
                base_query.order_by(User.user_id.asc()), page, limit
            )
        )
        users = result.scalars().all()

        # Fetch role names for all unique role_ids in the result
        role_names = {}
        unique_role_ids = {user.role_id for user in users}
        for rid in unique_role_ids:
            role_names[rid] = await self._get_role_name(rid)

        user_responses = []
        for user in users:
            user_resp = UserResponse.model_validate(user)
            user_resp.role_name = role_names.get(user.role_id)
            user_responses.append(user_resp)

        return user_responses, total_count

    async def list_active_agents(self) -> list[UserResponse]:
        """Return all active (non-deleted, is_active=True) users whose role is AGENT."""
        agent_role_id = await resolve_lookup_id(
            self.db, UserConstants.ROLE_LOOKUP_TYPE, "AGENT", required=False
        )
        if agent_role_id is None:
            return []

        conditions = [
            User.deleted_at.is_(None),
            User.is_active.is_(True),
        ]
        if agent_role_id is not None:
            conditions.append(User.role_id == int(agent_role_id))

        result = await self.db.execute(
            select(User).where(*conditions).order_by(User.user_id.asc())
        )
        users = result.scalars().all()

        role_names = {}
        for rid in {u.role_id for u in users}:
            role_names[rid] = await self._get_role_name(rid)

        responses = []
        for user in users:
            resp = UserResponse.model_validate(user)
            resp.role_name = role_names.get(user.role_id)
            responses.append(resp)
        return responses


    # ------------------------------------------------------------------
    # Username availability
    # ------------------------------------------------------------------
    async def check_user_name(self, user_name: str) -> UserNameCheckResponse:
        """Report whether a value is already in use as a user email.

        Informational only: the value supplied by the UI is matched against
        ``users.email`` (trimmed, case-insensitive). ``user_name`` is kept as
        the request field name for backwards compatibility with the client.
        """
        cleaned = self._clean(user_name)
        if not cleaned:
            raise ValueError(UserMessages.USER_NAME_REQUIRED)

        exists = await user_name_exists(self.db, cleaned)
        return UserNameCheckResponse(
            user_name=cleaned,
            exists=exists,
            message=(
                UserMessages.USER_NAME_EXISTS.format(user_name=cleaned)
                if exists
                else UserMessages.USER_NAME_AVAILABLE.format(user_name=cleaned)
            ),
        )
