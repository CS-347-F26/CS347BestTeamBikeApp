import json
import logging
from datetime import datetime, timezone

# Attributes every LogRecord has. Anything else on a record came from the
# extra={...} argument of a logging call, and is printed as its own field.
_STANDARD_ATTRS = set(
    vars(logging.LogRecord("", logging.INFO, "", 0, "", None, None))
) | {"message", "asctime", "taskName"}


def extra_fields(record):
    """The extra={...} fields of a log record, in the order they were given."""
    return {
        key: value
        for key, value in vars(record).items()
        if key not in _STANDARD_ATTRS and not key.startswith("_")
    }


class JSONFormatter(logging.Formatter):
    """One JSON object per line: timestamp, level, logger, message, then
    every extra field the logging call passed (event, user_id, route_id, ...)."""

    def format(self, record):
        data = {
            "timestamp": datetime.fromtimestamp(
                record.created, tz=timezone.utc
            ).isoformat(),
            "level": record.levelname,
            "severity": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        for key, value in extra_fields(record).items():
            data.setdefault(key, value)
        if record.exc_info:
            data["exception"] = self.formatException(record.exc_info)
        return json.dumps(data, ensure_ascii=False, default=str)


class TextFormatter(logging.Formatter):
    """One plain line per log, easier to read in a terminal while developing
    (LOG_FORMAT=text):

        19:28:34 INFO    catalog.auth: user "rider" logged in via login form

    The message already says what happened; the extra fields are only in the
    JSON format. Errors still get their traceback underneath."""

    def __init__(self):
        super().__init__(
            fmt="%(asctime)s %(levelname)-7s %(name)s: %(message)s",
            datefmt="%H:%M:%S",
        )
