"""Log every login, logout and failed login, and how it happened (claim I180).

Django sends a signal for each of these whichever page did it, so one set of
handlers covers the login page, the admin login and the automatic login after
signing up. Each handler writes a line to the "catalog.auth" logger and leaves
a short note on the request (request.log_action), which RequestLoggingMiddleware
adds to that request's log message.

Log messages stay in English (no gettext) so logs read the same in every
language. Passwords are never logged: Django hides them in the credentials it
passes to user_login_failed, and we only read the username from them anyway.
"""

import logging

from django.contrib.auth.signals import (
    user_logged_in,
    user_logged_out,
    user_login_failed,
)
from django.dispatch import receiver
from django.urls import NoReverseMatch, reverse

logger = logging.getLogger("catalog.auth")

# URL name -> how we describe the login method in logs.
LOGIN_METHODS = {
    "login": "login_form",
    "admin:login": "admin",
    "signup": "signup",
}
METHOD_LABELS = {
    "login_form": "login form",
    "admin": "admin login",
    "signup": "sign up",
}


def login_method(request):
    """Which page the login came from: login_form, admin, signup or other."""
    if request is None:
        return "other"
    for url_name, method in LOGIN_METHODS.items():
        try:
            if request.path == reverse(url_name):
                return method
        except NoReverseMatch:
            continue
    return "other"


def _note(request, action):
    if request is not None:
        request.log_action = action


@receiver(user_logged_in)
def log_login(sender, request, user, **kwargs):
    method = login_method(request)
    label = METHOD_LABELS.get(method, method)
    action = f'user "{user.get_username()}" logged in via {label}'
    _note(request, action)
    logger.info(
        action,
        extra={
            "event": "user_logged_in",
            "auth_method": method,
            "user_id": user.pk,
            "username": user.get_username(),
        },
    )


@receiver(user_logged_out)
def log_logout(sender, request, user, **kwargs):
    username = user.get_username() if user is not None else "-"
    action = f'user "{username}" logged out'
    _note(request, action)
    logger.info(
        action,
        extra={
            "event": "user_logged_out",
            "auth_method": "logout",
            "user_id": user.pk if user is not None else "-",
            "username": username,
        },
    )


@receiver(user_login_failed)
def log_login_failed(sender, credentials, request=None, **kwargs):
    method = login_method(request)
    label = METHOD_LABELS.get(method, method)
    username = credentials.get("username", "-")
    action = f'failed login for "{username}" via {label}'
    _note(request, action)
    logger.warning(
        action,
        extra={
            "event": "user_login_failed",
            "auth_method": method,
            "username": username,
        },
    )
