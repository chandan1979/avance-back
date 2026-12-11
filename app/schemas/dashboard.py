from __future__ import annotations

from datetime import datetime
from typing import Literal, Optional

from pydantic import BaseModel, Field, model_validator


class DashboardSummaryRequest(BaseModel):
    """Optional date window for the dashboard widgets.

    Both fields are optional: omitting them selects the default rolling
    seven-day window ending today (application timezone), which is the range
    the dashboard date picker opens with. The all-time lead-coverage card
    ignores the window and always covers the complete lead database.
    """

    start_date: Optional[datetime] = Field(
        default=None,
        description="First moment of the window (inclusive), ISO 8601 format "
        "YYYY-MM-DDTHH:MM:SS in 24-hour notation, e.g. 2026-09-30T00:00:00",
    )
    end_date: Optional[datetime] = Field(
        default=None,
        description="Last moment of the window (inclusive), ISO 8601 format "
        "YYYY-MM-DDTHH:MM:SS in 24-hour notation, e.g. 2026-10-06T23:59:59",
    )

    @model_validator(mode="after")
    def _validate_range(self) -> "DashboardSummaryRequest":
        if self.start_date is not None and self.end_date is not None:
            if self.start_date > self.end_date:
                raise ValueError("start date must be on or before end date")
        return self


class MetricCount(BaseModel):
    """A dashboard tile: the raw count plus its share of the relevant total."""

    count: int = 0
    percentage: float = Field(
        default=0.0,
        description="Share of the relevant total in percent, rounded to one decimal",
    )


class AllTimeLeadCoverage(BaseModel):
    """The 'All-time lead coverage' card.

    ``call_attempted_percentage`` is the value shown inside the donut; the two
    metric tiles below it carry the same numbers as counts.
    """

    total_leads: int = 0
    call_attempted_percentage: float = 0.0
    call_attempted: MetricCount = Field(default_factory=MetricCount)
    not_yet_called: MetricCount = Field(default_factory=MetricCount)


class DailyMetric(BaseModel):
    """Daily metric returned newest date first."""

    date: str = Field(
        description="Date in YYYY-MM-DD format; daily series are ordered descending",
    )
    count: int = 0


class CallAttemptsStats(BaseModel):
    """The 'Call attempts' card: the headline total plus one tile per bucket."""

    total_call_attempts_count: int = 0
    answered: MetricCount = Field(default_factory=MetricCount)
    no_answer: MetricCount = Field(default_factory=MetricCount)
    busy_failed: MetricCount = Field(default_factory=MetricCount)
    other: MetricCount = Field(
        default_factory=MetricCount,
        description="Calls whose status is not answered, no-answer, busy, failed, or canceled",
    )
    # Day-wise data for charts
    daily_attempts: list[DailyMetric] = Field(
        default_factory=list,
        description="Day-wise call attempts for x-axis (date) and y-axis (count)"
    )
    daily_answered: list[DailyMetric] = Field(
        default_factory=list,
        description="Day-wise answered calls for x-axis (date) and y-axis (count)"
    )
    daily_no_answer: list[DailyMetric] = Field(
        default_factory=list,
        description="Day-wise no answer calls for x-axis (date) and y-axis (count)"
    )
    daily_busy_failed: list[DailyMetric] = Field(
        default_factory=list,
        description="Day-wise busy/failed calls for x-axis (date) and y-axis (count)"
    )
    daily_other: list[DailyMetric] = Field(
        default_factory=list,
        description="Day-wise calls with other statuses",
    )


class CallOutcomesStats(BaseModel):
    """The 'Call outcomes' card: one tile per outcome bucket."""

    interested: MetricCount = Field(default_factory=MetricCount)
    not_interested: MetricCount = Field(default_factory=MetricCount)
    no_answer: MetricCount = Field(default_factory=MetricCount)
    busy_failed: MetricCount = Field(default_factory=MetricCount)
    answered_other_or_unclassified: MetricCount = Field(
        default_factory=MetricCount,
        description=(
            "Answered calls whose outcome is not INTERESTED or NOT_INTERESTED, "
            "including missing outcomes"
        ),
    )
    other: MetricCount = Field(
        default_factory=MetricCount,
        description="Calls outside the answered, no-answer, and busy/failed status buckets",
    )
    # Day-wise data for charts
    daily_interested: list[DailyMetric] = Field(
        default_factory=list,
        description="Day-wise interested outcomes for x-axis (date) and y-axis (count)"
    )
    daily_not_interested: list[DailyMetric] = Field(
        default_factory=list,
        description="Day-wise not interested outcomes for x-axis (date) and y-axis (count)"
    )
    daily_no_answer: list[DailyMetric] = Field(
        default_factory=list,
        description="Day-wise no answer outcomes for x-axis (date) and y-axis (count)"
    )
    daily_busy_failed: list[DailyMetric] = Field(
        default_factory=list,
        description="Day-wise busy/failed outcomes for x-axis (date) and y-axis (count)"
    )
    daily_answered_other_or_unclassified: list[DailyMetric] = Field(
        default_factory=list,
        description="Day-wise answered calls outside Interested and Not interested",
    )
    daily_other: list[DailyMetric] = Field(
        default_factory=list,
        description="Day-wise calls outside the answered, no-answer, and busy/failed buckets",
    )


class DashboardSummaryResponse(BaseModel):
    """Everything the dashboard needs, built by a single API call."""

    start_date: datetime
    end_date: datetime
    timezone: str = Field(description="IANA timezone the window bounds use")
    all_time_lead_coverage: AllTimeLeadCoverage
    call_attempts: CallAttemptsStats
    call_outcomes: CallOutcomesStats


class DashboardSummaryAPIResponse(BaseModel):
    status_code: int
    success: bool
    message: str
    datetime: str
    data: DashboardSummaryResponse


class CallPerformanceRequest(BaseModel):
    """Date-bounded, optionally filtered call-performance report request."""

    start_date: datetime = Field(
        description="Inclusive start timestamp in the application timezone",
        examples=["2026-09-30T00:00:00"],
    )
    end_date: datetime = Field(
        description="Inclusive end timestamp in the application timezone",
        examples=["2026-10-06T23:59:59"],
    )
    group_by: Literal["batch", "agent"] = Field(
        description="Return one row per calling batch or assigned agent",
    )
    batch_id: Optional[int] = Field(
        default=None,
        gt=0,
        description="Optional exact calling-batch filter",
    )
    agent_user_id: Optional[int] = Field(
        default=None,
        gt=0,
        description="Optional exact agent filter",
    )
    page: int = Field(default=1, ge=1)
    page_size: int = Field(default=20, ge=1, le=100)

    @model_validator(mode="after")
    def _validate_range(self) -> "CallPerformanceRequest":
        if self.start_date > self.end_date:
            raise ValueError("start date must be on or before end date")
        return self


class CallPerformanceGroup(BaseModel):
    """Call counts for one batch or agent, ordered by latest call time."""

    group_id: Optional[int] = Field(
        description="Batch ID or agent user ID; null represents Unassigned",
    )
    group_name: str
    latest_call_at: datetime = Field(
        description="Most recent call timestamp in the group, in the application timezone",
    )
    total_call_attempts_count: int
    answered: int
    interested: int
    not_interested: int
    answered_other_or_unclassified: int
    no_answer: int
    busy_failed: int
    other: int


class CallPerformanceData(BaseModel):
    """Paginated call-performance result and its counting window."""

    start_date: datetime
    end_date: datetime
    timezone: str
    group_by: Literal["batch", "agent"]
    page: int
    page_size: int
    total_groups: int
    total_pages: int
    items: list[CallPerformanceGroup]


class CallPerformanceAPIResponse(BaseModel):
    status_code: int
    success: bool
    message: str
    datetime: str
    data: CallPerformanceData
