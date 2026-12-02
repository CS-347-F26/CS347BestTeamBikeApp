from django.conf import settings
from django.contrib.auth.models import AbstractUser
from django.core.exceptions import ValidationError
from django.core.validators import (
    MaxLengthValidator,
    MaxValueValidator,
    MinValueValidator,
)
from django.db import models
from django.db.models import Q
from django.urls import reverse

# Models follow the team whiteboard (bookkeeping/images/DataModel.jpeg).
# Every model gets Django's automatic integer `id` primary key, which covers
# the "id, unique" fields on the board.


class User(AbstractUser):
    """A rider account. Extends Django's built-in user so username/password
    (hashed), login and the admin all work out of the box."""

    # Fields (username and password are inherited from AbstractUser)
    comfortability = models.PositiveSmallIntegerField(
        default=0, help_text="How comfortable this rider is on busier roads"
    )
    prev_routes = models.ManyToManyField(
        "Route", blank=True, related_name="previous_riders"
    )
    saved_routes = models.ManyToManyField("Route", blank=True, related_name="saved_by")
    marked_locations = models.ManyToManyField(
        "Location", blank=True, related_name="marked_by"
    )

    location_sharing_enabled = models.BooleanField(default=False)
    location_permission_asked = models.BooleanField(default=False)

    # Push reminders (claim S80, see catalog/push.py). last_active is updated
    # by LastActiveMiddleware when a logged-in rider opens any page; Django's
    # last_login doesn't work for this because riders stay logged in.
    last_active = models.DateTimeField(null=True, blank=True)
    last_explore_reminder_at = models.DateTimeField(null=True, blank=True)

    def __str__(self):
        """String for representing the User object (in Admin site etc.)."""
        return self.username


class Location(models.Model):
    """A point on the map, such as a stop or transfer point.
    Comments on a location are available as `location.comments`."""

    # Fields
    name = models.CharField(max_length=100)
    latitude = models.FloatField()
    longitude = models.FloatField()

    # Metadata
    class Meta:
        ordering = ["name"]

    # Methods
    def __str__(self):
        """String for representing the Location object (in Admin site etc.)."""
        return self.name


class RouteQuerySet(models.QuerySet):
    def visible_to(self, user):
        """Routes `user` may see: every official route, plus their own
        user-made (imported) routes. Other riders' imports stay private.
        Logged-out visitors see official routes only."""
        if user is not None and user.is_authenticated:
            return self.filter(Q(is_official=True) | Q(created_by=user))
        return self.filter(is_official=True)


class Route(models.Model):
    """A color-coded bike line, like a transit line (e.g. 'Red Line').
    Ordered geometry is stored in `route.route_waypoints`; comments are
    available as `route.comments`."""

    class Type(models.TextChoices):
        MAIN = "main", "Main route"
        SUBROUTE = "subroute", "Subroute"

    # Fields
    name = models.CharField(max_length=100)
    color = models.CharField(max_length=30)
    is_official = models.BooleanField(default=True)
    # The rider who imported a user-made route; blank for official routes.
    # User-made routes are private to this rider (see RouteQuerySet), so
    # they are deleted along with the rider's account.
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="created_routes",
        blank=True,
        null=True,
    )
    route_type = models.CharField(
        max_length=10, choices=Type.choices, default=Type.MAIN
    )
    parent_route = models.ForeignKey(
        "self",
        on_delete=models.PROTECT,
        related_name="subroutes",
        blank=True,
        null=True,
    )
    # Optional legacy endpoint references; route geometry comes from waypoints.
    start_location = models.ForeignKey(
        Location,
        on_delete=models.PROTECT,
        related_name="routes_starting_here",
        blank=True,
        null=True,
    )
    end_location = models.ForeignKey(
        Location,
        on_delete=models.PROTECT,
        related_name="routes_ending_here",
        blank=True,
        null=True,
    )
    marked_locations = models.ManyToManyField(
        Location, blank=True, related_name="routes"
    )
    up_votes = models.PositiveIntegerField(default=0)
    down_votes = models.PositiveIntegerField(default=0)
    comfortability = models.PositiveSmallIntegerField(default=0)

    # Route.objects.visible_to(user) -> the routes this user may see
    objects = RouteQuerySet.as_manager()

    # Metadata
    class Meta:
        ordering = ["name"]
        constraints = [
            models.CheckConstraint(
                condition=(
                    Q(route_type="main", parent_route__isnull=True)
                    | Q(route_type="subroute", parent_route__isnull=False)
                ),
                name="route_parent_matches_type",
            )
        ]

    # Methods
    def get_absolute_url(self):
        """Returns the URL to access a particular route."""
        return reverse("route-detail", args=[str(self.id)])

    def clean(self):
        super().clean()
        if self.parent_route_id and self.parent_route.route_type != self.Type.MAIN:
            raise ValidationError(
                {"parent_route": "A subroute's parent must be a main route."}
            )

    def __str__(self):
        """String for representing the Route object (in Admin site etc.)."""
        return self.name


class Waypoint(models.Model):
    """A marker along one or more routes.

    A waypoint's position (order) is stored on RouteWaypoint rather than here,
    because a waypoint shared by two routes can sit at a different index on
    each one. Use `waypoint.routes` / `route.waypoints` to list them, and
    `route.route_waypoints` to get them in order."""

    # Fields (id is Django's automatic integer primary key)
    name = models.CharField(max_length=150, blank=True, default="")
    routes = models.ManyToManyField(
        Route, through="RouteWaypoint", related_name="waypoints", blank=True
    )
    notes = models.TextField(blank=True)
    latitude = models.FloatField()
    longitude = models.FloatField()
    likes = models.PositiveIntegerField(default=0)
    dislikes = models.PositiveIntegerField(default=0)

    # Methods
    def __str__(self):
        """String for representing the Waypoint object (in Admin site etc.)."""
        return self.name or f"Waypoint {self.id} ({self.latitude}, {self.longitude})"


class RouteWaypoint(models.Model):
    """Places a waypoint in a route. `order` is its 0-based index if the
    route were a list of waypoints from beginning to end."""

    # Fields
    route = models.ForeignKey(
        Route, on_delete=models.CASCADE, related_name="route_waypoints"
    )
    waypoint = models.ForeignKey(
        Waypoint, on_delete=models.CASCADE, related_name="route_waypoints"
    )
    order = models.PositiveIntegerField()

    # Metadata
    class Meta:
        ordering = ["route", "order"]
        constraints = [
            # No two waypoints share an index on the same route...
            models.UniqueConstraint(
                fields=["route", "order"], name="unique_waypoint_order_per_route"
            ),
        ]

    # Methods
    def __str__(self):
        """String for representing the RouteWaypoint object (in Admin site etc.)."""
        return f"{self.route} #{self.order}: {self.waypoint}"


class Comment(models.Model):
    """Feedback left by a user on a route or a location."""

    # Fields
    text = models.TextField()
    # Django stores this as `user_id` in the database (the board's user_id).
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True
    )
    route = models.ForeignKey(
        Route, on_delete=models.CASCADE, null=True, blank=True, related_name="comments"
    )
    location = models.ForeignKey(
        Location,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="comments",
    )
    up_votes = models.PositiveIntegerField(default=0)
    down_votes = models.PositiveIntegerField(default=0)

    # Metadata
    class Meta:
        ordering = ["-id"]

    # Methods
    def __str__(self):
        """String for representing the Comment object (in Admin site etc.)."""
        return self.text[:50]


# Longest comment a rider can leave on a route (checked by the form and model).
FEEDBACK_TEXT_MAX_LENGTH = 1000


class RouteFeedback(models.Model):
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="route_feedback",
    )
    route = models.ForeignKey(
        Route,
        on_delete=models.CASCADE,
        related_name="feedback",
    )
    # Validators here back up RouteFeedbackForm: they run in full_clean()
    # (ModelForms, the admin) so a bad rating can't sneak in another way.
    comfort_rating = models.PositiveSmallIntegerField(
        validators=[
            MinValueValidator(1, "Comfort rating must be at least 1."),
            MaxValueValidator(5, "Comfort rating can be at most 5."),
        ]
    )
    text = models.TextField(
        blank=True, validators=[MaxLengthValidator(FEEDBACK_TEXT_MAX_LENGTH)]
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.route} feedback by {self.user}"


class Ride(models.Model):
    """A ride a rider finished by tapping "End route" on the map.

    Ten minutes later (RIDE_FEEDBACK_REMINDER_MINUTES) the send_push_reminders
    command sends a "how was it?" push. reminder_handled_at is set once that
    reminder was sent or skipped, so each ride gets at most one."""

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="rides"
    )
    route = models.ForeignKey(Route, on_delete=models.CASCADE, related_name="rides")
    ended_at = models.DateTimeField(auto_now_add=True)
    reminder_handled_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-ended_at"]

    def __str__(self):
        return f"{self.user} rode {self.route}"


class PushSubscription(models.Model):
    """One browser/device a rider turned notifications on for.

    The browser hands us the endpoint (a URL at Google, Mozilla or Apple's
    push service) and two keys used to encrypt the message. A rider can have
    several, e.g. a phone and a laptop."""

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="push_subscriptions",
    )
    endpoint = models.URLField(max_length=1000, unique=True)
    p256dh = models.CharField(max_length=200)
    auth = models.CharField(max_length=100)
    created_at = models.DateTimeField(auto_now_add=True)

    def as_subscription_info(self):
        """The dict shape pywebpush expects."""
        return {
            "endpoint": self.endpoint,
            "keys": {"p256dh": self.p256dh, "auth": self.auth},
        }

    def __str__(self):
        return f"Push subscription for {self.user}"


class VapidKeyPair(models.Model):
    """This deployment's push key pair, made automatically the first time
    it's needed (see catalog/push.py get_vapid_keys). There is only ever one
    row (pk=1). Keys in settings (VAPID_PUBLIC_KEY / VAPID_PRIVATE_KEY in
    .env) take priority over this row when both are set."""

    public_key = models.CharField(max_length=100)
    private_key = models.CharField(max_length=100)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"VAPID key pair from {self.created_at:%Y-%m-%d}"


class AuditEvent(models.Model):
    class Action(models.TextChoices):
        CREATE = "create", "Create"
        UPDATE = "update", "Update"
        DELETE = "delete", "Delete"

    action = models.CharField(max_length=10, choices=Action.choices)
    timestamp = models.DateTimeField(auto_now_add=True)
    actor_user_id = models.CharField(max_length=64, blank=True)
    actor_username = models.CharField(max_length=150, blank=True)
    object_type = models.CharField(max_length=100)
    object_id = models.CharField(max_length=64)
    object_label = models.CharField(max_length=255)
    changes = models.JSONField(default=dict)

    class Meta:
        ordering = ["-timestamp", "-id"]
        verbose_name_plural = "Audit events"

    def __str__(self):
        return f"{self.get_action_display()} {self.object_type} {self.object_id}"
