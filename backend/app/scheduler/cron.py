"""Cron expression validation, timezone-aware UTC calculation, and misfire policies."""

import uuid
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from croniter import CroniterBadCronError, CroniterBadDateError, croniter

from app.models.enums import MisfirePolicy


class InvalidCronError(ValueError):
    """Raised when a cron expression is syntactically invalid or uncomputable."""


class InvalidTimezoneError(ValueError):
    """Raised when an IANA timezone name cannot be resolved."""


def validate_timezone(timezone_name: str) -> ZoneInfo:
    """Resolve and validate an IANA timezone identifier."""
    cleaned = timezone_name.strip()
    if not cleaned:
        raise InvalidTimezoneError("Timezone must not be blank.")
    try:
        return ZoneInfo(cleaned)
    except ZoneInfoNotFoundError as exc:
        raise InvalidTimezoneError(f"Unknown IANA timezone '{cleaned}'.") from exc


def ensure_utc(value: datetime, *, default_tz: str = "UTC") -> datetime:
    """Convert a datetime to timezone-aware UTC (interpreting naive inputs in default_tz)."""
    if value.tzinfo is None:
        tz = validate_timezone(default_tz)
        return value.replace(tzinfo=tz).astimezone(UTC)
    return value.astimezone(UTC)


def validate_cron_expression(expression: str, timezone_name: str = "UTC") -> str:
    """Validate a standard 5-field cron expression and confirm a next run can be computed."""
    normalized = " ".join(expression.strip().split())
    if not normalized:
        raise InvalidCronError("Cron expression must not be blank.")

    fields = normalized.split(" ")
    if len(fields) != 5:
        raise InvalidCronError(
            "Cron expression must contain exactly 5 fields: minute hour day month day-of-week."
        )

    tz = validate_timezone(timezone_name)
    if not croniter.is_valid(normalized):
        raise InvalidCronError(f"Invalid cron expression '{normalized}'.")

    # Verify an actual occurrence exists (catches impossible dates like '0 0 31 2 *').
    try:
        base_local = datetime.now(tz)
        next_val = croniter(normalized, base_local).get_next(datetime)
        if next_val is None:
            raise InvalidCronError(f"Cron expression '{normalized}' produces no future runs.")
    except (CroniterBadCronError, CroniterBadDateError, ValueError) as exc:
        raise InvalidCronError(f"Invalid cron expression '{normalized}': {exc}") from exc

    return normalized


def compute_next_cron_run(
    cron_expression: str,
    timezone_name: str,
    after_utc: datetime,
) -> datetime:
    """Compute the next cron occurrence strictly after after_utc, returned in UTC."""
    tz = validate_timezone(timezone_name)
    base_local = ensure_utc(after_utc).astimezone(tz)
    try:
        iterator = croniter(cron_expression, base_local)
        next_local = iterator.get_next(datetime)
    except (CroniterBadCronError, CroniterBadDateError, ValueError) as exc:
        raise InvalidCronError(f"Invalid cron expression '{cron_expression}': {exc}") from exc

    if next_local.tzinfo is None:
        next_local = next_local.replace(tzinfo=tz)
    return next_local.astimezone(UTC)


def resolve_due_cron_occurrences(
    *,
    cron_expression: str,
    timezone_name: str,
    due_at_utc: datetime,
    now_utc: datetime,
    misfire_policy: MisfirePolicy,
    misfire_grace_seconds: int,
    max_catchup_runs: int,
) -> tuple[list[datetime], datetime]:
    """Determine which occurrence timestamps should fire and the next future next_run_at.

    Returns (occurrences_to_fire_utc, next_future_run_at_utc).
    """
    due_utc = ensure_utc(due_at_utc)
    now = ensure_utc(now_utc)
    grace_cutoff = now - timedelta(seconds=misfire_grace_seconds)

    # Always compute the next occurrence strictly after `now` for ongoing scheduling.
    next_future = compute_next_cron_run(cron_expression, timezone_name, now)

    # Collect all occurrences in [due_utc, now] up to a safe cap for inspection.
    tz = validate_timezone(timezone_name)
    missed: list[datetime] = []
    current = due_utc
    scan_limit = max(max_catchup_runs + 1, 200)

    while current <= now and len(missed) < scan_limit:
        missed.append(current)
        current = compute_next_cron_run(cron_expression, timezone_name, current)

    # If the schedule only has the current due occurrence and it's within grace, fire normally.
    if len(missed) == 1 and missed[0] >= grace_cutoff:
        return [missed[0]], next_future

    # Otherwise at least one occurrence is late/missed — apply configured misfire policy.
    if misfire_policy == MisfirePolicy.SKIP:
        # Still fire the latest tick if it falls inside the grace window.
        on_time = [occ for occ in missed if occ >= grace_cutoff]
        if on_time:
            return [on_time[-1]], next_future
        return [], next_future

    if misfire_policy == MisfirePolicy.RUN_ONCE:
        return [missed[-1]], next_future

    # CATCH_UP: fire occurrences chronologically, capped to avoid unbounded bursts.
    if len(missed) > max_catchup_runs:
        # Also detect if additional occurrences exist beyond scan_limit: take most recent cap.
        tz_iterator = croniter(cron_expression, ensure_utc(now).astimezone(tz))
        recent: list[datetime] = []
        for _ in range(max_catchup_runs):
            prev_dt = tz_iterator.get_prev(datetime)
            if prev_dt.tzinfo is None:
                prev_dt = prev_dt.replace(tzinfo=tz)
            prev_utc = prev_dt.astimezone(UTC)
            if prev_utc < due_utc:
                break
            recent.append(prev_utc)
        recent.reverse()
        return (recent or missed[-max_catchup_runs:]), next_future

    return missed, next_future


def build_occurrence_id(schedule_id: uuid.UUID, scheduled_for_utc: datetime) -> str:
    """Create a deterministic unique identifier for a scheduled occurrence."""
    iso_utc = ensure_utc(scheduled_for_utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    return f"sched:{schedule_id}:{iso_utc}"


def build_immediate_occurrence_id(job_id: uuid.UUID) -> str:
    """Create a unique occurrence identifier for a manual immediate trigger."""
    return f"imm:{job_id}:{uuid.uuid4()}"
