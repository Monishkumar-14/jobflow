"""CLI entrypoint for running the JobFlow custom scheduler service."""

from app.core.config import get_settings
from app.core.logging import configure_logging
from app.scheduler.engine import SchedulerEngine


def main() -> None:
    settings = get_settings()
    configure_logging(level=settings.log_level, log_format=settings.log_format)
    engine = SchedulerEngine(settings=settings)
    engine.run_forever()


if __name__ == "__main__":
    main()
