"""Generic, reusable CRUD building blocks.

Every module that exposes create / list / update / delete endpoints for a
single table should reuse :class:`BaseCrudService` (and the helpers in this
module) instead of re-implementing audit logging, soft-delete handling,
pagination, search, rollback and database error translation.

Example subclass::

    class BankService(BaseCrudService[Bank, BankResponse]):
        model = Bank
        response_schema = BankResponse
        primary_key = "bank_id"
        entity_label = "Bank"
        audit_target_type = "bank"
        audit_action_prefix = "bank"
        searchable_columns = ("bank_name", "code")
        soft_delete_field = "is_active"      # boolean soft delete
        soft_delete_by_field = None
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any, ClassVar, Generic, Optional, TypeVar

from sqlalchemy import Boolean, Select, and_, func, inspect as sa_inspect, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.dbmodels.audit_logs import AuditLog
from app.dbmodels.lookup_values import LookupValue
from app.utils.logger import get_logger
from app.utils.pagination import PaginatedResult

logger = get_logger(__name__)

RecordT = TypeVar("RecordT")
ResponseT = TypeVar("ResponseT")


async def resolve_lookup_id(
    db: AsyncSession,
    lookup_type: str,
    code: str,
    *,
    required: bool = True,
) -> Optional[int]:
    """Resolve an active ``lookup_values.lookup_id`` by ``lookup_type`` + ``code``.

    Generic helper reused by every service that turns a business code (for
    example ``BATCH_STATUS`` = ``DRAFT``) into the FK value stored on a table.
    Comparison is trimmed and case-insensitive and only active lookup rows are
    considered.
    """
    if not lookup_type or not code:
        if required:
            raise ValueError("lookup_type and code are required")
        return None

    result = await db.execute(
        select(LookupValue.lookup_id).where(
            func.upper(func.trim(LookupValue.lookup_type)) == str(lookup_type).strip().upper(),
            func.upper(func.trim(LookupValue.code)) == str(code).strip().upper(),
            LookupValue.is_active.is_(True),
        )
    )
    lookup_id = result.scalars().first()
    if lookup_id is None:
        if required:
            raise ValueError(
                f"Lookup value {lookup_type}='{code}' not found (or inactive)"
            )
        return None
    return int(lookup_id)


async def resolve_lookup_id_by_id(
    db: AsyncSession,
    lookup_type: str,
    lookup_id: int,
    *,
    required: bool = True,
) -> Optional[int]:
    """Validate that ``lookup_id`` is an active lookup row of ``lookup_type``.

    Used when a request sends the lookup id directly (e.g. ``status_id``) so a
    clear 400 is raised instead of letting the foreign key blow up as a 500.
    """
    result = await db.execute(
        select(LookupValue.lookup_id).where(
            LookupValue.lookup_id == int(lookup_id),
            func.upper(func.trim(LookupValue.lookup_type)) == str(lookup_type).strip().upper(),
            LookupValue.is_active.is_(True),
        )
    )
    resolved = result.scalars().first()
    if resolved is None:
        if required:
            raise ValueError(
                f"Invalid lookup id: no active {lookup_type} lookup value exists with id={lookup_id}"
            )
        return None
    return int(resolved)


async def get_lookup_name_by_id(
    db: AsyncSession,
    lookup_type: str,
    lookup_id: int,
) -> Optional[str]:
    """Return the lookup_name for an active lookup value by its ID."""
    result = await db.execute(
        select(LookupValue.lookup_name).where(
            LookupValue.lookup_id == int(lookup_id),
            func.upper(func.trim(LookupValue.lookup_type)) == str(lookup_type).strip().upper(),
            LookupValue.is_active.is_(True),
        )
    )
    return result.scalars().first()


class BaseCrudService(Generic[RecordT, ResponseT]):
    """Generic, reusable CRUD service for one SQLAlchemy model.

    Subclasses only declare configuration (model, response schema, column
    names) and override the small hooks when needed. Everything mechanical -
    soft-delete filtering, search, ordering, pagination, audit logging,
    rollback handling and friendly database errors - is implemented once here
    and reused by every module.

    Hooks available to subclasses:

    * ``search_fields``                        -> payload field -> column map for searches
    * ``_apply_filters(query, params)``        -> extra list conditions
    * ``_prepare_create_values(payload)``      -> dict of values for the INSERT
    * ``_prepare_update_values(record, payload)`` -> dict of values to UPDATE
    * ``_additional_response_values(record)``  -> derived response fields
    * ``_to_response(record)``                 -> full response mapping
    """

    # ------------------------------------------------------------------
    # Configuration - subclasses override these
    # ------------------------------------------------------------------
    model: ClassVar[type]
    response_schema: ClassVar[type]
    primary_key: ClassVar[str] = "id"
    # Name of the id field on the request payload (defaults to primary_key).
    payload_id_field: ClassVar[Optional[str]] = None
    # Human readable label used in messages / logs, e.g. "Calling batch".
    entity_label: ClassVar[str] = "Record"
    # audit_logs.target_type, e.g. "calling_batch".
    audit_target_type: ClassVar[str] = "record"
    # audit_logs.action prefix, e.g. "calling_batch" -> "create_calling_batch".
    audit_action_prefix: ClassVar[str] = "record"
    # Columns used by the generic search (case-insensitive LIKE).
    searchable_columns: ClassVar[tuple[str, ...]] = ()
    # Fields used by ``search_records``: payload field name -> column name, e.g.
    # {"batch_name": "batch_name", "source_file": "source_file"}.
    search_fields: ClassVar[dict[str, str]] = {}
    default_sort_field: ClassVar[str] = "created_at"
    # Soft delete: use a timestamp column ("deleted_at") or a boolean column
    # ("is_active"). Set to None for hard deletes.
    soft_delete_field: ClassVar[Optional[str]] = "deleted_at"
    soft_delete_by_field: ClassVar[Optional[str]] = "deleted_by"
    updated_by_field: ClassVar[Optional[str]] = "updated_by"
    created_by_field: ClassVar[Optional[str]] = "created_by"

    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    # ------------------------------------------------------------------
    # Shared helpers
    # ------------------------------------------------------------------
    @staticmethod
    def _now() -> str:
        return datetime.now(UTC).isoformat()

    def _action(self, suffix: str) -> str:
        """Build the audit action name, e.g. ``create_calling_batch``."""
        return f"{suffix}_{self.audit_action_prefix}"

    def _column(self, name: Optional[str]) -> Any:
        if not name:
            return None
        return getattr(self.model, name, None)

    @property
    def _pk_column(self) -> Any:
        column = getattr(self.model, self.primary_key, None)
        if column is None:
            raise ValueError(
                f"{self.model.__name__} has no primary key column '{self.primary_key}'"
            )
        return column

    def _payload_id(self, payload: Any) -> int:
        field = self.payload_id_field or self.primary_key
        value = getattr(payload, field, None)
        if value is None and isinstance(payload, dict):
            value = payload.get(field)
        if value is None:
            raise ValueError(f"{self.entity_label} id is required")
        return int(value)

    async def _create_audit_log(
        self,
        actor_user_id: Optional[int],
        action: str,
        target_type: Optional[str] = None,
        target_id: Optional[int] = None,
        details: Optional[str] = None,
        is_success: bool = True,
    ) -> None:
        self.db.add(
            AuditLog(
                actor_user_id=actor_user_id,
                action=action,
                target_type=target_type or self.audit_target_type,
                target_id=target_id,
                details=details,
                is_success=is_success,
            )
        )

    async def _safe_rollback(self) -> None:
        try:
            await self.db.rollback()
        except Exception as exc:  # pragma: no cover - defensive
            logger.warning("Rollback failed error=%s", exc)

    async def _write_failure_audit(
        self,
        action: str,
        actor_user_id: Optional[int],
        details: str,
        target_type: Optional[str] = None,
        target_id: Optional[int] = None,
    ) -> None:
        try:
            await self._create_audit_log(
                actor_user_id=actor_user_id,
                action=action,
                target_type=target_type or self.audit_target_type,
                target_id=target_id,
                details=details,
                is_success=False,
            )
            await self.db.commit()
        except Exception as audit_exc:  # pragma: no cover - defensive
            logger.error("Failed to write failure audit log action=%s error=%s", action, audit_exc)

    @staticmethod
    def _friendly_db_error(exc: Exception) -> Optional[str]:
        """Translate low level DB errors into a client friendly message."""
        if isinstance(exc, IntegrityError):
            detail = str(exc).lower()
            if "duplicate key" in detail or "unique" in detail:
                return "A record with the same unique value already exists"
            if "foreign key" in detail:
                return "Referenced lookup or configuration value does not exist"
            return "Database constraint violation: the submitted data is not valid"
        return None

    # ------------------------------------------------------------------
    # Query building (generic)
    # ------------------------------------------------------------------
    def _base_query(self, *, include_deleted: bool = False) -> Select:
        """Build ``select(model)`` and hide soft-deleted rows by default.

        Supports both soft-delete styles:

        * timestamp column (``deleted_at``) -> ``deleted_at IS NULL``
        * boolean flag (``is_active``)      -> ``is_active IS TRUE``
        """
        query = select(self.model)
        if include_deleted:
            return query
        soft_delete_column = self._column(self.soft_delete_field)
        if soft_delete_column is None:
            return query
        if isinstance(soft_delete_column.type, Boolean):
            return query.where(soft_delete_column.is_(True))
        return query.where(soft_delete_column.is_(None))

    def _apply_search(self, query: Select, term: str) -> Select:
        """Case-insensitive search across ``searchable_columns``."""
        columns = [self._column(name) for name in self.searchable_columns]
        columns = [column for column in columns if column is not None]
        if not columns:
            return query
        pattern = f"%{str(term).strip().lower()}%"
        return query.where(or_(*[func.lower(column).like(pattern) for column in columns]))

    def _like_condition(self, column_name: str, term: Any) -> Any:
        """Case-insensitive "contains" condition for a single column."""
        column = self._column(column_name)
        if column is None:
            raise ValueError(
                f"Unknown search column '{column_name}' for {self.entity_label}"
            )
        return func.lower(column).like(f"%{str(term).strip().lower()}%")

    def _search_conditions(self, params: Any) -> list[Any]:
        """One ``LIKE`` condition per ``search_fields`` member present on the payload.

        Fields that are missing, ``None`` or blank are skipped, so a caller can
        supply only the filters it needs (see :meth:`search_records`).
        """
        conditions: list[Any] = []
        for field_name, column_name in self.search_fields.items():
            value = getattr(params, field_name, None)
            if value is None or not str(value).strip():
                continue
            conditions.append(self._like_condition(column_name, value))
        return conditions

    def _apply_filters(self, query: Select, params: Any) -> Select:
        """Hook: add entity specific list conditions (e.g. ``status_id``)."""
        return query

    def _apply_ordering(self, query: Select, params: Any) -> Select:
        # Payloads may be minimal (``page`` / ``limit`` only), so the sort hints
        # are read defensively and fall back to the entity defaults. Descending
        # by the default sort field (``created_at``) puts the latest row on top.
        field_name = str(
            getattr(params, "sort_by", None) or self.default_sort_field or ""
        ).strip()
        column = self._column(field_name)
        if column is None:
            raise ValueError(f"Invalid sort_by '{field_name}' for {self.entity_label}")
        descending = str(getattr(params, "sort_order", None) or "desc").lower() != "asc"
        # Unknown values (e.g. a NULL timestamp) always sink to the bottom so the
        # newest record is reliably on top.
        if descending:
            query = query.order_by(column.desc().nullslast())
            # Stable pagination: break ties (e.g. identical timestamps) on the PK.
            if field_name != self.primary_key:
                query = query.order_by(self._pk_column.desc())
            return query
        query = query.order_by(column.asc().nullslast())
        if field_name != self.primary_key:
            query = query.order_by(self._pk_column.desc())
        return query

    async def get_by_id(
        self, record_id: int, *, include_deleted: bool = False
    ) -> Optional[RecordT]:
        """Fetch a single record by primary key (soft-deleted hidden by default)."""
        query = self._base_query(include_deleted=include_deleted).where(
            self._pk_column == int(record_id)
        )
        result = await self.db.execute(query)
        return result.unique().scalar_one_or_none()

    # ------------------------------------------------------------------
    # Single record lookups (generic)
    # ------------------------------------------------------------------
    def _lookup_condition(self, name: str, value: Any) -> Any:
        """Build the SQL condition used by :meth:`get_one_by` for one field.

        Default: ``column == value``. Override when a column needs a different
        match (for example a case-insensitive name lookup).
        """
        column = self._column(name)
        if column is None:
            raise ValueError(f"Invalid lookup field '{name}' for {self.entity_label}")
        return column == value

    async def get_one_by(
        self, *, include_deleted: bool = False, **filters: Any
    ) -> Optional[RecordT]:
        """Fetch a single record using field equality filters.

        Returns ``None`` when nothing matches. Several matches never raise:
        rows are ordered by primary key descending (newest first) and only the
        first one is returned, so callers always get a deterministic row.
        """
        if not filters:
            raise ValueError(f"At least one lookup field is required for {self.entity_label}")
        query = self._base_query(include_deleted=include_deleted)
        for name, value in filters.items():
            query = query.where(self._lookup_condition(name, value))
        query = query.order_by(self._pk_column.desc()).limit(1)
        result = await self.db.execute(query)
        return result.unique().scalar_one_or_none()

    async def fetch_record(
        self,
        *,
        actor_user_id: Optional[int] = None,
        action_suffix: str = "get",
        not_found_message: Optional[str] = None,
        include_deleted: bool = False,
        **filters: Any,
    ) -> ResponseT:
        """Audited single-record lookup behind the ``get-*-by-*`` style APIs.

        Reused by every module so get-by-id / get-by-name endpoints share the
        same logging, audit trail, rollback and not-found behaviour. Raises
        ``ValueError`` (mapped to HTTP 400 by the global error handler, exactly
        like the other modules) when no record matches.
        """
        action = self._action(action_suffix)
        description = ", ".join(f"{name}={value!r}" for name, value in filters.items())
        logger.info(
            "Fetching %s (%s) actor_user_id=%s", self.entity_label, description, actor_user_id
        )
        try:
            record = await self.get_one_by(include_deleted=include_deleted, **filters)
            if record is None:
                logger.warning("Fetch %s failed: not found (%s)", self.entity_label, description)
                await self._create_audit_log(
                    actor_user_id=actor_user_id,
                    action=action,
                    target_id=filters.get(self.payload_id_field or self.primary_key),
                    details=(
                        f"Get {self.entity_label.lower()} failed: not found ({description}) "
                        f"at {self._now()}"
                    ),
                    is_success=False,
                )
                await self.db.commit()
                raise ValueError(not_found_message or f"{self.entity_label} not found")

            # Build the response before committing: the audit commit expires the
            # ORM instance and no further lazy IO may be triggered afterwards.
            response = self._to_response(record)
            record_id = getattr(record, self.primary_key, None)
            await self._create_audit_log(
                actor_user_id=actor_user_id,
                action=action,
                target_id=record_id,
                details=(
                    f"{self.entity_label} fetched successfully id={record_id} ({description}) "
                    f"by actor_user_id={actor_user_id} at {self._now()}"
                ),
                is_success=True,
            )
            await self.db.commit()
            logger.info("%s fetched successfully id=%s", self.entity_label, record_id)
            return response
        except ValueError:
            await self._safe_rollback()
            raise
        except Exception as exc:
            logger.exception(
                "fetch_%s failed (%s) error=%s", self.audit_action_prefix, description, exc
            )
            await self._safe_rollback()
            await self._write_failure_audit(
                action=action,
                actor_user_id=actor_user_id,
                details=(
                    f"Get {self.entity_label.lower()} failed ({description}) error={exc} "
                    f"at {self._now()}"
                ),
            )
            raise

    async def list_records(
        self,
        params: Any,
        *,
        include_deleted: bool = False,
        actor_user_id: Optional[int] = None,
        extra_conditions: Optional[list[Any]] = None,
        match_all: bool = True,
        action_suffix: str = "list",
        past_tense: str = "Listed",
    ) -> dict:
        """Paginated listing of active rows, newest first.

        ``params`` only needs ``page`` / ``limit``; ``search`` and the
        ``sort_by`` / ``sort_order`` hints are honoured when the payload defines
        them and otherwise fall back to the entity defaults (for a
        ``created_at`` default sort that means the latest record on top).

        ``extra_conditions`` are additional SQLAlchemy conditions (see
        :meth:`search_records`); they are combined with ``AND`` when
        ``match_all`` is true and with ``OR`` otherwise. ``action_suffix`` /
        ``past_tense`` only affect the audit entry, so a thin wrapper such as
        :meth:`search_records` reuses this whole pipeline and still audits
        itself as ``search_<entity>``.

        Soft-deleted rows are excluded unless ``include_deleted=True`` is passed
        explicitly -- the flag is never read from the payload, so a list API can
        guarantee "active rows only" even if a client sends extra keys.

        Returns the standard paginated envelope built by
        :class:`~app.utils.pagination.PaginatedResult`, i.e.
        ``{"items": [...], "pagination": {...}}``.
        """
        search = getattr(params, "search", None)
        logger.info(
            "Listing %s actor_user_id=%s page=%d limit=%d search=%s",
            self.entity_label,
            actor_user_id,
            params.page,
            params.limit,
            search,
        )
        try:
            query = self._base_query(include_deleted=include_deleted)
            if search:
                query = self._apply_search(query, search)
            query = self._apply_filters(query, params)
            if extra_conditions:
                query = query.where(
                    and_(*extra_conditions) if match_all else or_(*extra_conditions)
                )
            query = self._apply_ordering(query, params)

            total_count = await PaginatedResult.get_total_count(self.db, query)
            page_query = PaginatedResult.apply_pagination(query, params.page, params.limit)
            result = await self.db.execute(page_query)
            records = list(result.scalars().unique().all())

            await self._create_audit_log(
                actor_user_id=actor_user_id,
                action=self._action(action_suffix),
                target_type=self.audit_target_type,
                target_id=None,
                details=(
                    f"{past_tense} {len(records)} of {total_count} {self.entity_label.lower()} record(s) "
                    f"by actor_user_id={actor_user_id} at {self._now()}"
                ),
                is_success=True,
            )
            await self.db.commit()

            logger.info(
                "%s %d of %d %s record(s) actor_user_id=%s",
                past_tense,
                len(records),
                total_count,
                self.entity_label,
                actor_user_id,
            )
            return PaginatedResult.paginate_response(
                items=[self._to_response(record).model_dump() for record in records],
                total_count=total_count,
                page=params.page,
                limit=params.limit,
            )
        except ValueError:
            await self._safe_rollback()
            raise
        except Exception as exc:
            logger.exception("%s_%s failed error=%s", action_suffix, self.audit_action_prefix, exc)
            await self._safe_rollback()
            await self._write_failure_audit(
                action=self._action(action_suffix),
                actor_user_id=actor_user_id,
                details=(
                    f"Failed to {action_suffix} {self.entity_label.lower()} records "
                    f"error={exc} at {self._now()}"
                ),
            )
            raise

    async def search_records(
        self,
        params: Any,
        *,
        include_deleted: bool = False,
        match_all: bool = True,
        actor_user_id: Optional[int] = None,
    ) -> dict:
        """Search active records through the fields declared in ``search_fields``.

        Each supplied field is matched partially and case-insensitively (LIKE).
        ``match_all=True`` (the default) requires every supplied field to match
        (AND); ``match_all=False`` accepts any of them (OR).

        At least one search field must be supplied, otherwise a ``ValueError``
        (HTTP 400) is raised instead of returning the whole table -- use
        :meth:`list_records` for an unfiltered listing. Results are paginated
        with the same ordering, soft-delete filtering and audit logging as the
        list flow, and are audited as ``search_<entity>``.
        """
        conditions = self._search_conditions(params)
        if not conditions:
            available = ", ".join(self.search_fields) or "none configured"
            raise ValueError(
                f"At least one search filter is required ({available}) to search "
                f"{self.entity_label.lower()} records"
            )
        return await self.list_records(
            params,
            include_deleted=include_deleted,
            actor_user_id=actor_user_id,
            extra_conditions=conditions,
            match_all=match_all,
            action_suffix="search",
            past_tense="Searched",
        )

    # ------------------------------------------------------------------
    # Hooks (override in subclasses when entity specific logic is needed)
    # ------------------------------------------------------------------
    async def _prepare_create_values(self, payload: Any) -> dict[str, Any]:
        """Map a create request into ORM column values.

        Default: every supplied field is used as-is. Override to validate /
        enrich values (resolve lookups, strip strings, ...).
        """
        if hasattr(payload, "model_dump"):
            values = payload.model_dump(exclude_unset=True)
        else:  # pragma: no cover - defensive, dict payloads
            values = dict(payload)
        values.pop(self.primary_key, None)
        return values

    async def _prepare_update_values(self, record: RecordT, payload: Any) -> dict[str, Any]:
        """Map an update request into ORM column values.

        Default: only fields explicitly supplied with a non-null value are
        returned, so ``None`` always means "leave unchanged".
        """
        if hasattr(payload, "model_dump"):
            values = payload.model_dump(exclude_unset=True)
        else:  # pragma: no cover - defensive, dict payloads
            values = dict(payload)
        values.pop(self.primary_key, None)
        values.pop(self.payload_id_field or self.primary_key, None)
        return {key: value for key, value in values.items() if value is not None}

    def _additional_response_values(self, record: RecordT) -> dict[str, Any]:
        """Hook: derived (non column) response fields, e.g. a lookup code."""
        return {}

    def _to_response(self, record: RecordT) -> ResponseT:
        response = self.response_schema.model_validate(record)
        extra = self._additional_response_values(record)
        if extra:
            response = response.model_copy(update=extra)
        return response

    @staticmethod
    def _is_loaded(record: Any, attribute: str) -> bool:
        """True when an ORM relationship is already loaded (no lazy IO needed)."""
        try:
            return attribute not in sa_inspect(record).unloaded
        except Exception:  # pragma: no cover - defensive
            return False

    # ------------------------------------------------------------------
    # Writes (generic)
    # ------------------------------------------------------------------
    async def create_record(self, payload: Any, *, actor_user_id: Optional[int] = None) -> ResponseT:
        """Create a record, write a success audit log and return the response."""
        logger.info("Creating %s actor_user_id=%s", self.entity_label, actor_user_id)
        try:
            values = dict(await self._prepare_create_values(payload))
            record = self.model(**values)

            created_by_column = self._column(self.created_by_field)
            if created_by_column is not None:
                setattr(record, str(self.created_by_field), actor_user_id)

            self.db.add(record)
            await self.db.flush()
            record_id = int(getattr(record, self.primary_key))

            await self._create_audit_log(
                actor_user_id=actor_user_id,
                action=self._action("create"),
                target_type=self.audit_target_type,
                target_id=record_id,
                details=(
                    f"{self.entity_label} created successfully id={record_id} "
                    f"by actor_user_id={actor_user_id} at {self._now()}"
                ),
                is_success=True,
            )
            await self.db.commit()

            fetched = await self.get_by_id(record_id, include_deleted=True)
            response = self._to_response(fetched or record)
            logger.info("%s created successfully id=%s", self.entity_label, record_id)
            return response
        except ValueError as exc:
            logger.warning("Create %s rejected error=%s", self.entity_label, exc)
            await self._safe_rollback()
            await self._write_failure_audit(
                action=self._action("create"),
                actor_user_id=actor_user_id,
                details=f"Create {self.entity_label.lower()} rejected: {exc} at {self._now()}",
            )
            raise
        except Exception as exc:
            logger.exception("create_%s failed error=%s", self.audit_action_prefix, exc)
            await self._safe_rollback()
            await self._write_failure_audit(
                action=self._action("create"),
                actor_user_id=actor_user_id,
                details=f"Create {self.entity_label.lower()} failed error={exc} at {self._now()}",
            )
            friendly = self._friendly_db_error(exc)
            if friendly is not None:
                raise ValueError(friendly) from exc
            raise

    async def update_record(self, payload: Any, *, actor_user_id: Optional[int] = None) -> ResponseT:
        """Update an existing record and write a success audit log."""
        record_id = self._payload_id(payload)
        logger.info("Updating %s id=%s actor_user_id=%s", self.entity_label, record_id, actor_user_id)
        try:
            record = await self.get_by_id(record_id, include_deleted=True)
            if record is None:
                logger.warning("Update %s failed: not found id=%s", self.entity_label, record_id)
                raise ValueError(f"{self.entity_label} not found")

            values = dict(await self._prepare_update_values(record, payload))
            for field, value in values.items():
                setattr(record, field, value)

            updated_by_column = self._column(self.updated_by_field)
            if updated_by_column is not None:
                setattr(record, str(self.updated_by_field), actor_user_id)

            await self.db.flush()
            await self.db.commit()

            await self._create_audit_log(
                actor_user_id=actor_user_id,
                action=self._action("update"),
                target_type=self.audit_target_type,
                target_id=record_id,
                details=(
                    f"{self.entity_label} updated successfully id={record_id} "
                    f"by actor_user_id={actor_user_id} at {self._now()}"
                ),
                is_success=True,
            )
            await self.db.commit()

            fetched = await self.get_by_id(record_id, include_deleted=True)
            response = self._to_response(fetched or record)
            logger.info("%s updated successfully id=%s", self.entity_label, record_id)
            return response
        except ValueError as exc:
            logger.warning("Update %s rejected id=%s error=%s", self.entity_label, record_id, exc)
            await self._safe_rollback()
            await self._write_failure_audit(
                action=self._action("update"),
                actor_user_id=actor_user_id,
                details=(
                    f"Update {self.entity_label.lower()} rejected id={record_id}: {exc} "
                    f"at {self._now()}"
                ),
                target_id=record_id,
            )
            raise
        except Exception as exc:
            logger.exception("update_%s failed id=%s error=%s", self.audit_action_prefix, record_id, exc)
            await self._safe_rollback()
            await self._write_failure_audit(
                action=self._action("update"),
                actor_user_id=actor_user_id,
                details=(
                    f"Update {self.entity_label.lower()} failed id={record_id} error={exc} "
                    f"at {self._now()}"
                ),
                target_id=record_id,
            )
            friendly = self._friendly_db_error(exc)
            if friendly is not None:
                raise ValueError(friendly) from exc
            raise

    async def delete_record(self, payload: Any, *, actor_user_id: Optional[int] = None) -> None:
        """Soft delete (or hard delete when no soft-delete column is configured)."""
        record_id = self._payload_id(payload)
        logger.info("Deleting %s id=%s actor_user_id=%s", self.entity_label, record_id, actor_user_id)
        try:
            record = await self.get_by_id(record_id, include_deleted=True)
            if record is None:
                logger.warning("Delete %s failed: not found id=%s", self.entity_label, record_id)
                raise ValueError(f"{self.entity_label} not found")

            soft_delete_column = self._column(self.soft_delete_field)
            if soft_delete_column is not None:
                current_value = getattr(record, str(self.soft_delete_field))
                if isinstance(current_value, bool):
                    if not current_value:
                        raise ValueError(f"{self.entity_label} already deleted")
                    setattr(record, str(self.soft_delete_field), False)
                else:
                    if current_value is not None:
                        raise ValueError(f"{self.entity_label} already deleted")
                    setattr(record, str(self.soft_delete_field), datetime.now(UTC))

                if self._column(self.soft_delete_by_field) is not None:
                    setattr(record, str(self.soft_delete_by_field), actor_user_id)
                if self._column(self.updated_by_field) is not None:
                    setattr(record, str(self.updated_by_field), actor_user_id)
                await self.db.flush()
            else:
                await self.db.delete(record)

            await self.db.commit()

            await self._create_audit_log(
                actor_user_id=actor_user_id,
                action=self._action("delete"),
                target_type=self.audit_target_type,
                target_id=record_id,
                details=(
                    f"{self.entity_label} deleted successfully id={record_id} "
                    f"by actor_user_id={actor_user_id} at {self._now()}"
                ),
                is_success=True,
            )
            await self.db.commit()
            logger.info("%s deleted successfully id=%s", self.entity_label, record_id)
        except ValueError as exc:
            logger.warning("Delete %s rejected id=%s error=%s", self.entity_label, record_id, exc)
            await self._safe_rollback()
            await self._write_failure_audit(
                action=self._action("delete"),
                actor_user_id=actor_user_id,
                details=(
                    f"Delete {self.entity_label.lower()} rejected id={record_id}: {exc} "
                    f"at {self._now()}"
                ),
                target_id=record_id,
            )
            raise
        except Exception as exc:
            logger.exception("delete_%s failed id=%s error=%s", self.audit_action_prefix, record_id, exc)
            await self._safe_rollback()
            await self._write_failure_audit(
                action=self._action("delete"),
                actor_user_id=actor_user_id,
                details=(
                    f"Delete {self.entity_label.lower()} failed id={record_id} error={exc} "
                    f"at {self._now()}"
                ),
                target_id=record_id,
            )
            friendly = self._friendly_db_error(exc)
            if friendly is not None:
                raise ValueError(friendly) from exc
            raise

    async def count_records(self, *, include_deleted: bool = False) -> int:
        """Generic row count (handy for dashboards / existence checks)."""
        query = self._base_query(include_deleted=include_deleted)
        return await PaginatedResult.get_total_count(self.db, query)
