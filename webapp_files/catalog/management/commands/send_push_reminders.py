"""Send the push reminders that are due (see catalog/push.py).

The Docker container already runs this every 5 minutes (see the Dockerfile's
CMD), so deployments need nothing extra. Run it by hand while testing:

    uv run python manage.py send_push_reminders
"""

import logging

from django.core.management.base import BaseCommand

from catalog.push import send_explore_reminders, send_ride_feedback_reminders

logger = logging.getLogger("catalog.push")


class Command(BaseCommand):
    help = "Send due push reminders (ride feedback and 'go explore')."

    def handle(self, *args, **options):
        rides = send_ride_feedback_reminders()
        explore = send_explore_reminders()
        # INFO when something was sent; DEBUG otherwise, so the run every
        # 5 minutes doesn't fill the logs (LOG_LEVEL=DEBUG shows them all).
        logger.log(
            logging.INFO if rides or explore else logging.DEBUG,
            f"Sent {rides} ride feedback reminder(s) and "
            f"{explore} explore reminder(s)",
            extra={
                "event": "push_reminders_sent",
                "ride_reminders": rides,
                "explore_reminders": explore,
            },
        )
        # The container's loop runs with --verbosity 0 so the logs only
        # show runs that actually sent something.
        if options["verbosity"] >= 1 or rides or explore:
            self.stdout.write(
                f"Sent {rides} ride feedback reminder(s) and "
                f"{explore} explore reminder(s)."
            )
