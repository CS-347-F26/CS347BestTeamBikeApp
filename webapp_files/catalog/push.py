"""Push notifications (claim S80).

How it fits together:

1. On the profile page a rider taps "Turn on notifications". push.js asks
   the browser for permission, subscribes with our VAPID public key, and
   POSTs the subscription to `profile/push-subscriptions/`, which stores a
   PushSubscription.
2. Two things can earn a rider a notification:
   - Tapping "End route" on the map records a Ride (`routes/<pk>/rides/`).
     RIDE_FEEDBACK_REMINDER_MINUTES later they get "How was the <route>?",
     unless they already left feedback on that route.
   - Not opening the app for INACTIVITY_REMINDER_DAYS: "Get out and
     explore <ROUTE_AREA_NAME>!", at most once per that many days.
3. The `send_push_reminders` management command sends whatever is due.
   The Docker container runs it every 5 minutes next to gunicorn (see the
   Dockerfile's CMD), so a deployment needs no cron job.
4. The VAPID key pair (it identifies this server to the push services) is
   made automatically the first time it's needed and kept in the database
   (VapidKeyPair). Keys in .env override it. No manual setup is needed.
5. The service worker (static/catalog/js/service-worker.js) shows the
   notification even if the app is closed, and opens the page when tapped.
"""

import base64
import json
import logging
from datetime import timedelta

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec

from django.conf import settings
from django.urls import reverse
from django.utils import timezone

from .models import PushSubscription, Ride, User, VapidKeyPair

logger = logging.getLogger("catalog.push")

# Rides older than this when the command finally sees them (say cron was
# down for a day) are skipped instead of sending a stale "how was it?".
STALE_RIDE_AGE = timedelta(hours=12)

# Push services drop a message that can't be delivered within this many
# seconds (e.g. the phone is off), so a reminder doesn't show up days late.
PUSH_TTL_SECONDS = 6 * 60 * 60


def _b64url(data):
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def generate_vapid_keys():
    """Make a new (public_key, private_key) pair as base64url text.

    Web Push uses the P-256 elliptic curve. The private key is the raw
    32-byte number and the public key is the uncompressed curve point: the
    format browsers and pywebpush accept."""
    private_key = ec.generate_private_key(ec.SECP256R1())
    private_raw = private_key.private_numbers().private_value.to_bytes(32, "big")
    public_raw = private_key.public_key().public_bytes(
        serialization.Encoding.X962,
        serialization.PublicFormat.UncompressedPoint,
    )
    return _b64url(public_raw), _b64url(private_raw)


def get_vapid_keys():
    """This deployment's (public_key, private_key).

    Keys set in .env win. Otherwise the pair stored in the database is used,
    and made on the spot the first time. Keep that row: if it's deleted, a
    new pair is made and every rider has to turn notifications on again."""
    if settings.VAPID_PUBLIC_KEY and settings.VAPID_PRIVATE_KEY:
        return settings.VAPID_PUBLIC_KEY, settings.VAPID_PRIVATE_KEY
    pair = VapidKeyPair.objects.filter(pk=1).first()
    if pair is None:
        public_key, private_key = generate_vapid_keys()
        # get_or_create: if two processes race here, both end up with the
        # same row.
        pair, _ = VapidKeyPair.objects.get_or_create(
            pk=1, defaults={"public_key": public_key, "private_key": private_key}
        )
    return pair.public_key, pair.private_key


def send_to_user(user, title, body, url, tag):
    """Send one notification to every device the rider subscribed.

    Returns how many devices accepted it. Subscriptions the push service
    says are gone (404/410: the rider turned notifications off in the
    browser or uninstalled the app) are deleted."""
    # Imported here so the rest of the app (and its tests) don't need the
    # library loaded until something is actually sent.
    from pywebpush import WebPushException, webpush

    payload = json.dumps({"title": title, "body": body, "url": url, "tag": tag})
    private_key = get_vapid_keys()[1]
    sent = 0
    for subscription in user.push_subscriptions.all():
        try:
            webpush(
                subscription_info=subscription.as_subscription_info(),
                data=payload,
                vapid_private_key=private_key,
                # A fresh dict each time: webpush() writes into it.
                vapid_claims={"sub": settings.VAPID_SUBJECT},
                ttl=PUSH_TTL_SECONDS,
                timeout=10,
            )
            sent += 1
        except WebPushException as error:
            status = getattr(error.response, "status_code", None)
            if status in (404, 410):
                subscription.delete()
            else:
                logger.warning(
                    "Push failed",
                    extra={
                        "event": "push_failed",
                        "user_id": user.pk,
                        "status": status,
                    },
                )
    return sent


def send_ride_feedback_reminders(now=None):
    """Send "how was the ride?" for rides that ended long enough ago.

    Each ride is handled once. If a rider ended several rides since the last
    run, only the newest gets a notification (they'd all replace each other
    on the phone anyway, see `tag`). Returns the number of riders notified."""
    now = now or timezone.now()
    delay = timedelta(minutes=settings.RIDE_FEEDBACK_REMINDER_MINUTES)
    due = (
        Ride.objects.filter(reminder_handled_at__isnull=True, ended_at__lte=now - delay)
        .select_related("user", "route")
        .order_by("-ended_at")
    )

    notified_users = set()
    count = 0
    for ride in due:
        already_reminded = ride.user_id in notified_users
        too_old = ride.ended_at < now - STALE_RIDE_AGE
        gave_feedback = ride.route.feedback.filter(
            user=ride.user, created_at__gte=ride.ended_at
        ).exists()

        if not (already_reminded or too_old or gave_feedback):
            sent = send_to_user(
                ride.user,
                title=f"How was the {ride.route.name}?",
                body="Tap to tell us how the ride felt. It takes a few seconds.",
                url=reverse("post-ride-feedback-prompt", args=[ride.route_id]),
                tag="ride-feedback",
            )
            if sent:
                count += 1
            notified_users.add(ride.user_id)

        ride.reminder_handled_at = now
        ride.save(update_fields=["reminder_handled_at"])
    return count


def send_explore_reminders(now=None):
    """Nudge riders who haven't opened the app in INACTIVITY_REMINDER_DAYS.

    Only riders with notifications on are considered, and each gets at most
    one reminder per INACTIVITY_REMINDER_DAYS. Returns riders notified."""
    now = now or timezone.now()
    cutoff = now - timedelta(days=settings.INACTIVITY_REMINDER_DAYS)
    riders = (
        User.objects.filter(push_subscriptions__isnull=False, last_active__lte=cutoff)
        .exclude(last_explore_reminder_at__gt=cutoff)
        .distinct()
    )

    count = 0
    for rider in riders:
        sent = send_to_user(
            rider,
            title="Time for a ride?",
            body=f"Get out on your bike and explore {settings.ROUTE_AREA_NAME}!",
            url=reverse("map"),
            tag="explore",
        )
        if sent:
            count += 1
        # Recorded even if no device took it, so we don't retry every run.
        # .update() skips the audit-log signals (see signals.py).
        User.objects.filter(pk=rider.pk).update(last_explore_reminder_at=now)
    return count


class LastActiveMiddleware:
    """Remember when each logged-in rider last opened a page, for the
    inactivity reminder. Writes at most once an hour per rider."""

    UPDATE_EVERY = timedelta(hours=1)

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        user = getattr(request, "user", None)
        if user is not None and user.is_authenticated:
            now = timezone.now()
            if user.last_active is None or now - user.last_active > self.UPDATE_EVERY:
                # .update() writes one column and skips the audit-log signals.
                User.objects.filter(pk=user.pk).update(last_active=now)
                user.last_active = now
        return self.get_response(request)
