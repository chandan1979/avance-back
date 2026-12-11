from __future__ import annotations

from datetime import datetime, timedelta
from typing import Optional

from sqlalchemy import Select, and_, case, distinct, func, literal, not_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.configurations.logging import get_app_timezone, now_in_app_timezone
from app.dbmodels.calls import Call
from app.dbmodels.calling_batches import CallingBatch
from app.dbmodels.leads import Lead
from app.dbmodels.lookup_values import LookupValue
from app.dbmodels.users import User
from app.schemas.dashboard import (
    AllTimeLeadCoverage,
    CallAttemptsStats,
    CallPerformanceData,
    CallPerformanceGroup,
    CallPerformanceRequest,
    CallOutcomesStats,
    DashboardSummaryResponse,
    DailyMetric,
    MetricCount,
)
from app.utils.constants import CallConstants, DashboardConstants
from app.utils.logger import get_logger

logger = get_logger(__name__)

# Bucket names used by both widgets. Plain strings so the daily dictionaries,
# the running totals and the response models all line up.
ATTEMPT_BUCKETS: tuple[str, ...] = (
    "answered",
    "no_answer",
    "busy_failed",
    "other",
)
OUTCOME_BUCKETS: tuple[str, ...] = (
    "interested",
    "not_interested",
    "answered_other_or_unclassified",
    "no_answer",
    "busy_failed",
    "other",
)

# % share of the relevant total, rounded to one decimal.
def _percentage(part: int, total: int) -> float:
    """Share of ``part`` in ``total`` as a 0-100 float rounded to one decimal."""
    if total <= 0:
        return 0.0
    return round(part * 100.0 / total, 1)


class DashboardService:
    """Builds the dashboard summary payload for a selected date window."""

    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def get_dashboard_summary(
        self,
        start_date: Optional[datetime] = None,
        end_date: Optional[datetime] = None,
    ) -> DashboardSummaryResponse:
        """Return coverage, call-attempt and call-outcome stats in one call."""
        if start_date is not None and end_date is not None:
            if start_date > end_date:
                raise ValueError("start date must be on or before end date")
        start_date, end_date = self._resolve_window(start_date, end_date)
        tz = get_app_timezone()

        coverage = await self._lead_coverage()
        attempts, outcomes = await self._call_breakdowns(start_date, end_date, tz)

        logger.info(
            "Dashboard summary built window=%s..%s total_leads=%d attempted_leads=%d "
            "total_call_attempts=%d interested=%d",
            start_date,
            end_date,
            coverage.total_leads,
            coverage.call_attempted.count,
            attempts.total_call_attempts_count,
            outcomes.interested.count,
        )
        return DashboardSummaryResponse(
            start_date=start_date,
            end_date=end_date,
            timezone=str(tz),
            all_time_lead_coverage=coverage,
            call_attempts=attempts,
            call_outcomes=outcomes,
        )

    async def get_call_performance(
        self, payload: CallPerformanceRequest
    ) -> CallPerformanceData:
        """Return paginated call counts grouped by batch or agent."""
        if payload.start_date > payload.end_date:
            raise ValueError("start date must be on or before end date")

        start_date, end_date = self._resolve_window(
            payload.start_date,
            payload.end_date,
        )
        timezone = get_app_timezone()
        start_dt = start_date.replace(tzinfo=timezone)
        end_dt = end_date.replace(tzinfo=timezone)
        StatusLV = aliased(LookupValue)
        OutcomeLV = aliased(LookupValue)
        call_ts = func.coalesce(Call.started_at, Call.created_at)
        status_code = func.upper(func.trim(StatusLV.code))
        outcome_code = func.upper(func.trim(OutcomeLV.code))

        if payload.group_by == "batch":
            group_id = Call.calling_batch_id
            group_name = func.coalesce(CallingBatch.batch_name, literal("Unassigned"))
        else:
            group_id = Call.agent_user_id
            group_name = func.coalesce(User.user_name, literal("Unassigned"))

        answered_condition = status_code.in_(DashboardConstants.ANSWERED_STATUS_CODES)
        interested_condition = and_(
            answered_condition,
            outcome_code == CallConstants.CALL_OUTCOME_INTERESTED,
        )
        not_interested_condition = and_(
            answered_condition,
            outcome_code == CallConstants.CALL_OUTCOME_NOT_INTERESTED,
        )
        answered_other_condition = and_(
            answered_condition,
            or_(
                outcome_code.is_(None),
                not_(
                    outcome_code.in_(
                        (
                            CallConstants.CALL_OUTCOME_INTERESTED,
                            CallConstants.CALL_OUTCOME_NOT_INTERESTED,
                        )
                    )
                ),
            ),
        )
        no_answer_condition = status_code == CallConstants.CALL_STATUS_NO_ANSWER
        busy_failed_condition = status_code.in_(
            DashboardConstants.BUSY_FAILED_STATUS_CODES
        )
        known_statuses = (
            *DashboardConstants.ANSWERED_STATUS_CODES,
            CallConstants.CALL_STATUS_NO_ANSWER,
            *DashboardConstants.BUSY_FAILED_STATUS_CODES,
        )
        other_condition = not_(status_code.in_(known_statuses))

        def count_if(condition):
            return func.coalesce(
                func.sum(case((condition, 1), else_=0)),
                0,
            )

        filters = [call_ts >= start_dt, call_ts <= end_dt]
        if payload.batch_id is not None:
            filters.append(Call.calling_batch_id == payload.batch_id)
        if payload.agent_user_id is not None:
            filters.append(Call.agent_user_id == payload.agent_user_id)

        grouped_stmt = (
            select(
                group_id.label("group_id"),
                group_name.label("group_name"),
                func.max(call_ts).label("latest_call_at"),
                func.count().label("total_call_attempts_count"),
                count_if(answered_condition).label("answered"),
                count_if(interested_condition).label("interested"),
                count_if(not_interested_condition).label("not_interested"),
                count_if(answered_other_condition).label(
                    "answered_other_or_unclassified"
                ),
                count_if(no_answer_condition).label("no_answer"),
                count_if(busy_failed_condition).label("busy_failed"),
                count_if(other_condition).label("other"),
            )
            .select_from(Call)
            .join(StatusLV, StatusLV.lookup_id == Call.call_status_id)
            .outerjoin(OutcomeLV, OutcomeLV.lookup_id == Call.call_outcome_id)
            .outerjoin(CallingBatch, CallingBatch.batch_id == Call.calling_batch_id)
            .outerjoin(User, User.user_id == Call.agent_user_id)
            .where(*filters)
            .group_by(group_id, group_name)
        )
        total_groups = await self.db.scalar(
            select(func.count()).select_from(
                grouped_stmt.order_by(None).subquery()
            )
        )
        rows = (
            await self.db.execute(
                grouped_stmt
                .order_by(func.max(call_ts).desc(), group_name, group_id)
                .offset((payload.page - 1) * payload.page_size)
                .limit(payload.page_size)
            )
        ).all()
        total_groups = int(total_groups or 0)

        return CallPerformanceData(
            start_date=start_date,
            end_date=end_date,
            timezone=str(timezone),
            group_by=payload.group_by,
            page=payload.page,
            page_size=payload.page_size,
            total_groups=total_groups,
            total_pages=(
                (total_groups + payload.page_size - 1) // payload.page_size
            ),
            items=[
                CallPerformanceGroup(
                    group_id=row.group_id,
                    group_name=row.group_name,
                    latest_call_at=(
                        row.latest_call_at.astimezone(timezone)
                        if row.latest_call_at.tzinfo
                        else row.latest_call_at.replace(tzinfo=timezone)
                    ),
                    total_call_attempts_count=int(row.total_call_attempts_count),
                    answered=int(row.answered),
                    interested=int(row.interested),
                    not_interested=int(row.not_interested),
                    answered_other_or_unclassified=int(
                        row.answered_other_or_unclassified
                    ),
                    no_answer=int(row.no_answer),
                    busy_failed=int(row.busy_failed),
                    other=int(row.other),
                )
                for row in rows
            ],
        )

    # ------------------------------------------------------------------
    # Window handling
    # ------------------------------------------------------------------
    def _resolve_window(
        self,
        start_date: Optional[datetime],
        end_date: Optional[datetime],
    ) -> tuple[datetime, datetime]:
        """Apply the dashboard defaults if the caller passes nothing.

        An explicit window is always respected; otherwise the default is a
        seven-day range ending at the current local date. Both bounds are
        returned as timezone-aware datetimes so the grouped query can
        compare them directly against the call timestamps.
        """
        tz = get_app_timezone()
        now = now_in_app_timezone()
        if start_date is None:
            start_date = now.replace(hour=0, minute=0, second=0, microsecond=0)
            start_date = start_date - timedelta(days=6)
        if end_date is None:
            end_date = now.replace(hour=23, minute=59, second=59, microsecond=0)
        start = (
            start_date.astimezone(tz)
            if start_date.tzinfo
            else start_date.replace(tzinfo=tz)
        )
        end = (
            end_date.astimezone(tz)
            if end_date.tzinfo
            else end_date.replace(tzinfo=tz)
        )
        # Return naive wall-clock datetimes in the app timezone. The grouped
        # query re-attaches the timezone when it builds the bounds, because the
        # same naive values would otherwise compare incorrectly against the
        # timezone-aware call timestamps.
        return start.replace(tzinfo=None), end.replace(tzinfo=None)

    # ------------------------------------------------------------------
    # Lead coverage
    # ------------------------------------------------------------------
    async def _lead_coverage(self) -> AllTimeLeadCoverage:
        """Aggregate every lead in the database, ignoring soft-deleted rows."""
        total = await self.db.scalar(
            select(func.count(Lead.lead_id)).where(
                Lead.deleted_at.is_(None)
            )
        )
        attempted = await self.db.scalar(
            select(func.count(distinct(Lead.lead_id))).select_from(
                Call.__table__
            ).outerjoin(
                Lead,
                Call.lead_id == Lead.lead_id,
            ).where(
                Lead.deleted_at.is_(None),
            )
        )
        coverage = AllTimeLeadCoverage(
            total_leads=total or 0,
            call_attempted_percentage=_percentage(attempted or 0, total or 1),
            call_attempted=MetricCount(
                count=attempted or 0,
                percentage=_percentage(attempted or 0, total or 1),
            ),
            not_yet_called=MetricCount(
                count=(total or 0) - (attempted or 0),
                percentage=_percentage(
                    (total or 0) - (attempted or 0), total or 1
                ),
            ),
        )
        return coverage

    # ------------------------------------------------------------------
    # Call breakdowns
    # ------------------------------------------------------------------
    async def _call_breakdowns(
        self,
        start_date: datetime,
        end_date: datetime,
        tz: str,
    ) -> tuple[CallAttemptsStats, CallOutcomesStats]:
        """Build the attempt and outcome tiles from the grouped query."""
        # Get overall totals
        overall_stmt = self._breakdown_statement(
            start_date=start_date,
            end_date=end_date,
        )
        overall_result = await self.db.execute(overall_stmt)
        overall_rows = overall_result.all()

        attempt_totals: dict[str, int] = {b: 0 for b in ATTEMPT_BUCKETS}
        outcome_totals: dict[str, int] = {b: 0 for b in OUTCOME_BUCKETS}

        for status_code, outcome_code, count in overall_rows:
            attempt_bucket = self._attempt_bucket(status_code)
            if attempt_bucket in attempt_totals:
                attempt_totals[attempt_bucket] += count
            outcome_bucket = self._outcome_bucket(status_code, outcome_code)
            if outcome_bucket in outcome_totals:
                outcome_totals[outcome_bucket] += count

        attempts_total = sum(attempt_totals.values())
        outcomes_total = sum(outcome_totals.values())

        # Get daily breakdowns
        daily_attempts = await self._daily_breakdown(
            start_date, end_date, tz, is_attempt=True
        )
        daily_outcomes = await self._daily_breakdown(
            start_date, end_date, tz, is_attempt=False
        )

        attempts = CallAttemptsStats(
            total_call_attempts_count=attempts_total,
            answered=MetricCount(
                count=attempt_totals["answered"],
                percentage=_percentage(attempt_totals["answered"], attempts_total),
            ),
            no_answer=MetricCount(
                count=attempt_totals["no_answer"],
                percentage=_percentage(attempt_totals["no_answer"], attempts_total),
            ),
            busy_failed=MetricCount(
                count=attempt_totals["busy_failed"],
                percentage=_percentage(attempt_totals["busy_failed"], attempts_total),
            ),
            other=MetricCount(
                count=attempt_totals["other"],
                percentage=_percentage(attempt_totals["other"], attempts_total),
            ),
            daily_attempts=daily_attempts["total"],
            daily_answered=daily_attempts["answered"],
            daily_no_answer=daily_attempts["no_answer"],
            daily_busy_failed=daily_attempts["busy_failed"],
            daily_other=daily_attempts["other"],
        )
        outcomes = CallOutcomesStats(
            interested=MetricCount(
                count=outcome_totals["interested"],
                percentage=_percentage(outcome_totals["interested"], outcomes_total),
            ),
            not_interested=MetricCount(
                count=outcome_totals["not_interested"],
                percentage=_percentage(outcome_totals["not_interested"], outcomes_total),
            ),
            no_answer=MetricCount(
                count=outcome_totals["no_answer"],
                percentage=_percentage(outcome_totals["no_answer"], outcomes_total),
            ),
            busy_failed=MetricCount(
                count=outcome_totals["busy_failed"],
                percentage=_percentage(outcome_totals["busy_failed"], outcomes_total),
            ),
            answered_other_or_unclassified=MetricCount(
                count=outcome_totals["answered_other_or_unclassified"],
                percentage=_percentage(
                    outcome_totals["answered_other_or_unclassified"], outcomes_total
                ),
            ),
            other=MetricCount(
                count=outcome_totals["other"],
                percentage=_percentage(outcome_totals["other"], outcomes_total),
            ),
            daily_interested=daily_outcomes["interested"],
            daily_not_interested=daily_outcomes["not_interested"],
            daily_no_answer=daily_outcomes["no_answer"],
            daily_busy_failed=daily_outcomes["busy_failed"],
            daily_answered_other_or_unclassified=daily_outcomes[
                "answered_other_or_unclassified"
            ],
            daily_other=daily_outcomes["other"],
        )
        return attempts, outcomes

    # ------------------------------------------------------------------
    # Breakdown statements
    # ------------------------------------------------------------------
    def _breakdown_statement(
        self, *, start_date: datetime, end_date: datetime
    ) -> Select:
        """Group every call in the window by status code and outcome code.

        ``coalesce(started_at, created_at)`` keeps the window correct for rows
        that never received a ``started_at`` (a call that failed before it was
        dialled). The bounds are inclusive and evaluated in the application
        timezone, so a call counts toward the day the user's calendar says it
        happened on.

        The grouped query returns one row per (status, outcome) pair; both
        dashboard totals and report rows use the same status/outcome rules.
        """
        StatusLV = aliased(LookupValue)
        OutcomeLV = aliased(LookupValue)

        call_ts = func.coalesce(Call.started_at, Call.created_at)
        tz = get_app_timezone()
        start_dt = start_date if start_date.tzinfo else start_date.replace(tzinfo=tz)
        end_dt = end_date if end_date.tzinfo else end_date.replace(tzinfo=tz)

        return (
            select(
                StatusLV.code.label("status_code"),
                OutcomeLV.code.label("outcome_code"),
                func.count().label("attempts"),
            )
            .select_from(Call)
            .join(StatusLV, StatusLV.lookup_id == Call.call_status_id)
            .outerjoin(OutcomeLV, OutcomeLV.lookup_id == Call.call_outcome_id)
            .where(call_ts >= start_dt, call_ts <= end_dt)
            .group_by(StatusLV.code, OutcomeLV.code)
            .order_by(StatusLV.code, OutcomeLV.code)
        )

    async def _daily_breakdown(
        self,
        start_date: datetime,
        end_date: datetime,
        tz: str,
        is_attempt: bool,
    ) -> dict[str, list[DailyMetric]]:
        """Get day-wise breakdown for call attempts or call outcomes."""
        StatusLV = aliased(LookupValue)
        OutcomeLV = aliased(LookupValue)

        call_ts = func.coalesce(Call.started_at, Call.created_at)
        start_dt = start_date if start_date.tzinfo else start_date.replace(tzinfo=tz)
        end_dt = end_date if end_date.tzinfo else end_date.replace(tzinfo=tz)
        dialect_name = self.db.get_bind().dialect.name
        local_call_ts = (
            func.timezone(str(tz), call_ts)
            if dialect_name == "postgresql"
            else call_ts
        )
        call_date_expr = func.date(local_call_ts)

        # Get all dates in the range
        date_range = []
        current = start_dt.replace(hour=0, minute=0, second=0, microsecond=0)
        end_day = end_dt.replace(hour=0, minute=0, second=0, microsecond=0)
        while current <= end_day:
            date_range.append(current.strftime("%Y-%m-%d"))
            current = current + timedelta(days=1)

        # Initialize daily data structures
        daily_data: dict[str, dict[str, int]] = {}
        for date_str in date_range:
            if is_attempt:
                daily_data[date_str] = {b: 0 for b in ATTEMPT_BUCKETS}
                daily_data[date_str]["total"] = 0
            else:
                daily_data[date_str] = {b: 0 for b in OUTCOME_BUCKETS}

        # Query daily breakdown
        if is_attempt:
            stmt = (
                select(
                    call_date_expr.label("call_date"),
                    StatusLV.code.label("status_code"),
                    func.count().label("count"),
                )
                .select_from(Call)
                .join(StatusLV, StatusLV.lookup_id == Call.call_status_id)
                .where(call_ts >= start_dt, call_ts <= end_dt)
                .group_by(call_date_expr, StatusLV.code)
                .order_by(call_date_expr, StatusLV.code)
            )
        else:
            stmt = (
                select(
                    call_date_expr.label("call_date"),
                    StatusLV.code.label("status_code"),
                    OutcomeLV.code.label("outcome_code"),
                    func.count().label("count"),
                )
                .select_from(Call)
                .join(StatusLV, StatusLV.lookup_id == Call.call_status_id)
                .outerjoin(OutcomeLV, OutcomeLV.lookup_id == Call.call_outcome_id)
                .where(call_ts >= start_dt, call_ts <= end_dt)
                .group_by(call_date_expr, StatusLV.code, OutcomeLV.code)
                .order_by(call_date_expr, StatusLV.code, OutcomeLV.code)
            )

        result = await self.db.execute(stmt)
        rows = result.all()

        for row in rows:
            if is_attempt:
                call_date, status_code, count = row
                bucket = self._attempt_bucket(status_code)
                date_str = str(call_date)[:10]
                if date_str in daily_data and bucket in daily_data[date_str]:
                    daily_data[date_str][bucket] += count
                    daily_data[date_str]["total"] += count
            else:
                call_date, status_code, outcome_code, count = row
                bucket = self._outcome_bucket(status_code, outcome_code)
                date_str = str(call_date)[:10]
                if date_str in daily_data and bucket in daily_data[date_str]:
                    daily_data[date_str][bucket] += count

        # Convert to DailyMetric lists
        result_dict: dict[str, list[DailyMetric]] = {}
        if is_attempt:
            for bucket in ATTEMPT_BUCKETS:
                result_dict[bucket] = [
                    DailyMetric(date=date_str, count=daily_data[date_str][bucket])
                    for date_str in reversed(date_range)
                ]
            result_dict["total"] = [
                DailyMetric(date=date_str, count=daily_data[date_str]["total"])
                for date_str in reversed(date_range)
            ]
        else:
            for bucket in OUTCOME_BUCKETS:
                result_dict[bucket] = [
                    DailyMetric(date=date_str, count=daily_data[date_str][bucket])
                    for date_str in reversed(date_range)
                ]

        return result_dict

    # ------------------------------------------------------------------
    # Bucket rules
    # ------------------------------------------------------------------
    @staticmethod
    def _attempt_bucket(status_code: Optional[str]) -> str:
        """Map a CALL_STATUS onto the call-attempts tiles."""
        code = (status_code or "").strip().upper()
        if code in DashboardConstants.BUSY_FAILED_STATUS_CODES:
            return "busy_failed"
        if code == CallConstants.CALL_STATUS_NO_ANSWER:
            return "no_answer"
        if code in DashboardConstants.ANSWERED_STATUS_CODES:
            return "answered"
        return "other"

    @classmethod
    def _outcome_bucket(
        cls, status_code: Optional[str], outcome_code: Optional[str]
    ) -> str:
        """Map a call onto the call-outcomes series.

        Physical delivery (busy / failed / no answer) wins over the business
        outcome so a call is never counted twice; only calls that were
        actually connected split into interested / not interested, which is
        what lets the dashboard say ``Answered = Interested + Not interested``.
        """
        bucket = cls._attempt_bucket(status_code)
        if bucket != "answered":
            return bucket
        code = (outcome_code or "").strip().upper()
        if code == CallConstants.CALL_OUTCOME_INTERESTED:
            return "interested"
        if code == CallConstants.CALL_OUTCOME_NOT_INTERESTED:
            return "not_interested"
        return "answered_other_or_unclassified"