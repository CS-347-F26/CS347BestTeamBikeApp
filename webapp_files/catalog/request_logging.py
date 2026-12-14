import logging
import time
import uuid

logger = logging.getLogger("catalog.request")


class RequestLoggingMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        request_id = uuid.uuid4().hex
        request.request_id = request_id
        start_time = time.perf_counter()

        response = self.get_response(request)

        duration_ms = (time.perf_counter() - start_time) * 1000
        status_code = response.status_code
        log_level = (
            logging.ERROR
            if status_code >= 500
            else (logging.WARNING if status_code >= 400 else logging.INFO)
        )
        user = getattr(request, "user", None)
        user_id = user.pk if user is not None and user.is_authenticated else "-"
        match = getattr(request, "resolver_match", None)
        view = match.view_name if match is not None else "-"
        # Set by handlers such as catalog/auth_logging.py to say what this
        # request did, e.g. 'user "kenzie" logged in via login form'.
        action = getattr(request, "log_action", None)

        message = (
            f"{request.method} {request.path} -> {status_code} "
            f"in {duration_ms:.0f}ms ({view}, user {user_id})"
        )
        if action:
            message += f" - {action}"

        logger.log(
            log_level,
            message,
            extra={
                "event": "http_request",
                "method": request.method,
                "path": request.path,
                "view": view,
                "status": status_code,
                "duration_ms": round(duration_ms, 2),
                "request_id": request_id,
                "user_id": user_id,
                "action": action or "-",
            },
        )
        response["X-Request-ID"] = request_id
        return response
