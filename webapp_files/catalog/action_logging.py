"""Log what riders do: import, edit or delete routes, leave feedback, change
their account, turn notifications on or off (claim I180).

Views call log_action() right after the change is saved. It writes one line
to the "catalog.actions" logger with a named event (route_deleted, ...), who
did it and the details passed in, and adds the same message to that
request's log line (see add_log_note in request_logging.py).

Messages stay in English (no gettext) so logs read the same in every
language. Only ids, names and counts are logged: never passwords, feedback
text or push endpoints.
"""

import logging

from .request_logging import add_log_note

logger = logging.getLogger("catalog.actions")


def log_action(request, event, message, **fields):
    """Log one rider action, done by request.user.

    Pass user_id= and username= yourself when the request no longer has
    the user (an account that was just logged out and deleted)."""
    user = getattr(request, "user", None)
    signed_in = user is not None and user.is_authenticated
    add_log_note(request, message)
    logger.info(
        message,
        extra={
            "event": event,
            "request_id": getattr(request, "request_id", "-"),
            "user_id": user.pk if signed_in else "-",
            "username": user.get_username() if signed_in else "-",
            **fields,
        },
    )
