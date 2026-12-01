"""Send the push reminders that are due (see catalog/push.py).

The Docker container already runs this every 5 minutes (see the Dockerfile's
CMD), so deployments need nothing extra. Run it by hand while testing:

    uv run python manage.py send_push_reminders
"""

from django.core.management.base import BaseCommand

from catalog.push import send_explore_reminders, send_ride_feedback_reminders


class Command(BaseCommand):
    help = "Send due push reminders (ride feedback and 'go explore')."

    def handle(self, *args, **options):
        rides = send_ride_feedback_reminders()
        explore = send_explore_reminders()
        # The container's loop runs with --verbosity 0 so the logs only
        # show runs that actually sent something.
        if options["verbosity"] >= 1 or rides or explore:
            self.stdout.write(
                f"Sent {rides} ride feedback reminder(s) and "
                f"{explore} explore reminder(s)."
            )
