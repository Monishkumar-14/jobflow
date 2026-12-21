"""Priority-aware queue routing mapping numeric priorities to Celery queue names."""

from app.models.enums import priority_int_to_level

PRIORITY_QUEUES: tuple[str, ...] = ("critical", "high", "medium", "low")


def queue_for_priority(priority: int) -> str:
    """Route a numeric priority (1-10) to its corresponding priority queue."""
    return priority_int_to_level(priority).value
