"""Send the push reminders that are due (see catalog/push.py).

Run it by hand while testing:

    uv run python manage.py send_push_reminders

On the deployment VM, run it every 5 minutes from cron, e.g. (`crontab -e`):

    */5 * * * * cd /path/to/compose/folder && docker compose exec -T web python manage.py send_push_reminders

(`web` is whatever the app's service is called in the compose file.)
"""

from django.core.management.base import BaseCommand

from catalog.push import (
    push_enabled,
    send_explore_reminders,
    send_ride_feedback_reminders,
)


class Command(BaseCommand):
    help = "Send due push reminders (ride feedback and 'go explore')."

    def handle(self, *args, **options):
        if not push_enabled():
            self.stdout.write(
                "Push is off: set VAPID_PUBLIC_KEY and VAPID_PRIVATE_KEY in .env."
            )
            return
        rides = send_ride_feedback_reminders()
        explore = send_explore_reminders()
        self.stdout.write(
            f"Sent {rides} ride feedback reminder(s) and {explore} explore reminder(s)."
        )
