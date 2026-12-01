"""Print a new VAPID key pair to paste into .env.

    uv run python manage.py generate_vapid_keys

Each deployment should have its own pair. Changing keys later means every
rider has to turn notifications on again, so keep them once they're set.
"""

import base64

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from django.core.management.base import BaseCommand


def _b64url(data):
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


class Command(BaseCommand):
    help = "Generate a VAPID key pair for push notifications."

    def handle(self, *args, **options):
        # Web Push uses the P-256 elliptic curve. The private key is the raw
        # 32-byte number and the public key is the uncompressed curve point,
        # both base64url-encoded: the format browsers and pywebpush accept.
        private_key = ec.generate_private_key(ec.SECP256R1())
        private_raw = private_key.private_numbers().private_value.to_bytes(32, "big")
        public_raw = private_key.public_key().public_bytes(
            serialization.Encoding.X962,
            serialization.PublicFormat.UncompressedPoint,
        )
        self.stdout.write("Add these lines to .env:\n")
        self.stdout.write(f"VAPID_PUBLIC_KEY={_b64url(public_raw)}")
        self.stdout.write(f"VAPID_PRIVATE_KEY={_b64url(private_raw)}")
