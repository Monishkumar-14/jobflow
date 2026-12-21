"""Application-wide constants and security allowlists."""

from typing import Final

# Security: disallow payload keys that could imply arbitrary command execution.
FORBIDDEN_PAYLOAD_KEYS: Final[frozenset[str]] = frozenset(
    {
        "command",
        "cmd",
        "shell",
        "script",
        "exec",
        "eval",
        "subprocess",
        "os_command",
        "bash",
        "powershell",
    }
)

# Payload safety bounds
MAX_PAYLOAD_BYTES: Final[int] = 65_536  # 64 KiB
MAX_PAYLOAD_DEPTH: Final[int] = 6

# Job constraints
MIN_PRIORITY: Final[int] = 1
MAX_PRIORITY: Final[int] = 10
DEFAULT_PRIORITY: Final[int] = 5
DEFAULT_MAX_RETRIES: Final[int] = 3
MAX_ALLOWED_RETRIES: Final[int] = 20
DEFAULT_RETRY_DELAY_SECONDS: Final[int] = 60
MAX_RETRY_DELAY_SECONDS: Final[int] = 86_400  # 24 hours
DEFAULT_TIMEOUT_SECONDS: Final[int] = 300
MAX_TIMEOUT_SECONDS: Final[int] = 86_400  # 24 hours

# Pagination defaults
DEFAULT_PAGE_LIMIT: Final[int] = 20
MAX_PAGE_LIMIT: Final[int] = 100

# HTTP headers
REQUEST_ID_HEADER: Final[str] = "X-Request-ID"
