"""Print a new VAPID key pair for .env. Optional.

    uv run python manage.py generate_vapid_keys

You normally don't need this: the app makes its own key pair the first time
it's needed and keeps it in the database (see catalog/push.py). Use it only
if you'd rather set the keys yourself; keys in .env take priority. Changing
keys later means every rider has to turn notifications on again.
"""

from django.core.management.base import BaseCommand

from catalog.push import generate_vapid_keys


class Command(BaseCommand):
    help = "Generate a VAPID key pair for push notifications (optional)."

    def handle(self, *args, **options):
        public_key, private_key = generate_vapid_keys()
        self.stdout.write("Add these lines to .env:\n")
        self.stdout.write(f"VAPID_PUBLIC_KEY={public_key}")
        self.stdout.write(f"VAPID_PRIVATE_KEY={private_key}")
