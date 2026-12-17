"""Build the LOGGING setting from environment settings (claim I180).

settings.py calls build_logging() with values from the environment:

    LOG_HANDLERS  where logs go: console, file, or console,file
                  (default console)
    LOG_FILE      the file to write when "file" is on (default logs/app.log,
                  relative to webapp_files/)
    LOG_FORMAT    json (default, for production log tools) or text (one plain
                  line per log, easier to read while developing)
    LOG_LEVEL     DEBUG, INFO (default), WARNING, ...

Production turns the file on in its .env (see .env.example); locally nothing
changes unless you ask for it.

The file uses WatchedFileHandler, not a rotating handler: in the container
two processes write to the same file (gunicorn and the push reminder loop),
and a handler that renames the file itself would leave the other process
writing to the old one. WatchedFileHandler reopens the file whenever it has
been moved or deleted, so the file can be emptied or rotated from outside
safely.

Django's own loggers (django.request, django.security, ...) already pass their
warnings and errors up to the root logger, so they go to the same places.
"""

from pathlib import Path

from django.core.exceptions import ImproperlyConfigured

HANDLERS = ("console", "file")
FORMATTERS = {
    "json": "catalog.log_formatters.JSONFormatter",
    "text": "catalog.log_formatters.TextFormatter",
}


def build_logging(
    handlers=("console",),
    log_file="logs/app.log",
    fmt="json",
    level="INFO",
    base_dir=None,
):
    """Return a dict for Django's LOGGING setting."""
    handlers = [name.strip().lower() for name in handlers if name.strip()]
    unknown = [name for name in handlers if name not in HANDLERS]
    if unknown or not handlers:
        raise ImproperlyConfigured(
            f"LOG_HANDLERS must list one or more of {', '.join(HANDLERS)}; "
            f"got {', '.join(unknown) or 'nothing'}."
        )
    fmt = fmt.strip().lower()
    if fmt not in FORMATTERS:
        raise ImproperlyConfigured(
            f"LOG_FORMAT must be one of {', '.join(FORMATTERS)}; got {fmt!r}."
        )

    handler_config = {}
    if "console" in handlers:
        handler_config["console"] = {
            "class": "logging.StreamHandler",
            "formatter": fmt,
        }
    if "file" in handlers:
        path = Path(log_file)
        if not path.is_absolute() and base_dir is not None:
            path = Path(base_dir) / path
        path.parent.mkdir(parents=True, exist_ok=True)
        handler_config["file"] = {
            "class": "logging.handlers.WatchedFileHandler",
            "filename": str(path),
            "encoding": "utf-8",
            "formatter": fmt,
        }

    return {
        "version": 1,
        "disable_existing_loggers": False,
        "formatters": {fmt: {"()": FORMATTERS[fmt]}},
        "handlers": handler_config,
        "root": {
            "handlers": list(handler_config),
            "level": level.strip().upper(),
        },
    }
