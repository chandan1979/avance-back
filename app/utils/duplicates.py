"""Generic soft-delete-aware duplicate / existence checks.

Every feature that must reject a value that is already stored somewhere - a user
email, a customer phone number, a calling batch source file - builds the same
query: match one or more columns against a value, ignore soft-deleted rows,
optionally exclude the row being edited, and stop at the first hit.

That shared shape lives in :func:`duplicate_exists` so each feature only has to
describe *what* is compared. The three current users:

* ``User.email`` - case-insensitive, trimmed, excludes ``user_id``.
* ``CustomerDetail.primary_phone`` / ``secondary_phone`` - either column counts,
  already normalized so an exact match is enough, excludes ``customer_id``.
* ``CallingBatch.source_file`` - the caller passes an already-composed expression
  that strips the date folder, because the stored value is a dated path.

Nothing here writes to the database; it is a read-only check.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Optional, Sequence, Union

from sqlalchemy import ColumnElement, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import InstrumentedAttribute

# A single column, ORM attribute or composed expression, or a sequence of them
# which is combined with ``or_()``. ``InstrumentedAttribute`` (e.g.
# ``User.email``) is accepted alongside ``ColumnElement`` because that is what
# ``mapped_column`` produces at the class level.
ColumnOrColumns = Union[ColumnElement[Any], InstrumentedAttribute[Any], Sequence[Any]]


def normalize_match_value(
    value: Optional[str],
    *,
    case_insensitive: bool = True,
    trim: bool = True,
) -> Optional[str]:
    """Normalize a value the same way the matching column will be normalized.

    Returns ``None`` for a blank value, which callers treat as "no match
    possible" rather than "matches the empty string".
    """
    if value is None:
        return None
    cleaned = str(value).strip() if trim else str(value)
    if case_insensitive:
        cleaned = cleaned.lower()
    return cleaned or None


def build_match_condition(
    columns: ColumnOrColumns,
    value: str,
    *,
    case_insensitive: bool = True,
    trim: bool = True,
) -> Optional[ColumnElement[bool]]:
    """Build the ``WHERE`` fragment matching ``value`` against one or more columns.

    A sequence of columns is combined with ``or_()``, so a value present in any
    of them counts as a match. ``case_insensitive`` and ``trim`` must match the
    way the value is being normalized, otherwise an equal value will not
    compare equal.

    Returns ``None`` when there is nothing to match against, so the caller can
    skip the query entirely.
    """
    # A list/tuple means "match any of these"; anything else is one expression.
    if isinstance(columns, (list, tuple, set, frozenset)):
        column_list = list(columns)
    else:
        column_list = [columns]

    if not column_list:
        return None

    target = normalize_match_value(
        value, case_insensitive=case_insensitive, trim=trim
    )
    if target is None:
        return None

    def fold(column: Any) -> ColumnElement[Any]:
        expression = column
        if trim:
            expression = func.trim(expression)
        if case_insensitive:
            expression = func.lower(expression)
        return expression

    condition = fold(column_list[0]) == target
    if len(column_list) > 1:
        condition = or_(*(fold(column) == target for column in column_list))
    return condition


async def duplicate_exists(
    db: AsyncSession,
    columns: ColumnOrColumns,
    value: Optional[str],
    *,
    deleted_at_column: Optional[
        Union[ColumnElement[Optional[datetime]], InstrumentedAttribute[Optional[datetime]]]
    ] = None,
    exclude_column: Optional[Union[ColumnElement[Any], InstrumentedAttribute[Any]]] = None,
    exclude_value: Optional[Any] = None,
    case_insensitive: bool = True,
    trim: bool = True,
    extra_conditions: Sequence[ColumnElement[bool]] = (),
) -> bool:
    """Return ``True`` when ``value`` is already stored in any of ``columns``.

    Args:
        columns: One column, or several combined with ``or_()``. May be a
            composed expression when the stored value is not a plain column, for
            example a path with its date folder stripped.
        value: The value to look for. A blank value never matches.
        deleted_at_column: Pass the model's ``deleted_at`` column so
            soft-deleted rows are ignored and their values become reusable.
        exclude_column: Column identifying the row being edited.
        exclude_value: Id of the row being edited, so re-submitting the same
            value does not report a duplicate. The exclusion is skipped when
            either side is ``None``/falsey.
        case_insensitive: Fold both sides with ``lower()``.
        trim: Fold both sides with ``trim()``.
        extra_conditions: Additional filters, e.g. a status or a tenant.

    Only a single row is fetched, so a match is cheap regardless of table size.
    """
    condition = build_match_condition(
        columns,
        value or "",
        case_insensitive=case_insensitive,
        trim=trim,
    )
    if condition is None:
        return False

    conditions: list[ColumnElement[bool]] = [condition, *extra_conditions]
    if deleted_at_column is not None:
        conditions.append(deleted_at_column.is_(None))
    if exclude_column is not None and exclude_value is not None:
        conditions.append(exclude_column != exclude_value)

    result = await db.execute(select(1).where(*conditions).limit(1))
    return result.scalar_one_or_none() is not None
