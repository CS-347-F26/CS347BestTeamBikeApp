import json
import logging
from math import isfinite

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.contrib.auth import login, logout
from django.db import DatabaseError, connection
from django.db.models import Avg, Prefetch, Q
from django.http import JsonResponse
from django.shortcuts import render, get_object_or_404, redirect
from django.views import generic
from django.contrib import messages
from django.db import transaction
from django.core.exceptions import ValidationError
from django.core.validators import URLValidator
from django.utils import timezone
from decimal import Decimal, ROUND_HALF_UP

# Messages shown to the rider are translated (claim I170).
from django.utils.translation import gettext, ngettext
from django.views.decorators.http import require_GET, require_http_methods, require_POST
from django.http import HttpResponse
from pathlib import Path

from .models import (
    Location,
    PushSubscription,
    Ride,
    Route,
    RouteFeedback,
    RouteWaypoint,
    User,
)
from .action_logging import log_action
from .push import get_vapid_keys
from .forms import (
    ProfileForm,
    RouteFeedbackForm,
    RouteImportForm,
    RouteSearchForm,
    SignUpForm,
)
from django.utils.text import slugify

from .route_import import delete_route, replace_route, route_to_geojson, save_routes

route_logger = logging.getLogger("catalog.routes")
health_logger = logging.getLogger("catalog.health")


def _log_route_loaded(request, route, source):
    user = getattr(request, "user", None)
    user_id = user.pk if user is not None and user.is_authenticated else "-"
    route_logger.info(
        "Route loaded",
        extra={
            "event": "route_loaded",
            "request_id": getattr(request, "request_id", "-"),
            "route_id": route.pk,
            "route_name": route.name,
            "source": source,
            "user_id": user_id,
        },
    )


def landing(request):
    """Landing page at the bare domain (/): a short intro with links into the app."""
    return render(request, "landing.html")


def index(request):
    """View function for home page of site."""

    # Generate counts of the users and routes
    num_users = User.objects.count()
    num_routes = Route.objects.filter(is_official=True).count()

    context = {
        "num_users": num_users,
        "num_routes": num_routes,
    }

    # Render the HTML template index.html with the data in the context variable
    return render(request, "index.html", context=context)


def help_page(request):
    """Show in-app guidance for exploring Bike Transit."""
    return render(
        request,
        "help.html",
        {"area_name": gettext(settings.ROUTE_AREA_NAME)},
    )


# --- Routes ---------------------------------------------------------------
# Generic class-based views: ListView/DetailView do the query for us, and
# DetailView returns a 404 automatically when no route has that pk.


class RouteListView(generic.ListView):
    """List all routes: /routes/"""

    model = Route
    template_name = "route_selection.html"

    def get_queryset(self):
        """Narrow the list with the search form's GET values:
        q         -> the text is contained (any case) in the fields below
        search_in -> which fields to search: "name", "color", or both.
                     None checked means both.
        official  -> only routes with is_official=True (works without q)
        comfort   -> route's comfort rating is at least this (1-5).
        Unrated routes (comfortability 0) drop out once a comfort is picked.
        Other riders' imported routes are never listed (visible_to)."""
        routes = Route.objects.visible_to(self.request.user)
        self.form = RouteSearchForm(self.request.GET)
        self.query = ""
        self.search_in = []
        self.official = False
        self.min_comfort = None
        if self.form.is_valid():
            self.query = self.form.cleaned_data["q"].strip()
            self.search_in = self.form.cleaned_data["search_in"]
            self.official = self.form.cleaned_data["official"]
            self.min_comfort = self.form.cleaned_data["comfort"]
        if self.query:
            # One "contains" test per chosen field, joined with OR (|).
            match = Q()
            for field in self.search_in or ["name", "color"]:
                match |= Q(**{f"{field}__icontains": self.query})
            routes = routes.filter(match)
        if self.official:
            routes = routes.filter(is_official=True)
        if self.min_comfort is not None:
            routes = routes.filter(comfortability__gte=self.min_comfort)
        return routes

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["form"] = self.form
        context["query"] = self.query
        context["search_in"] = self.search_in
        context["official"] = self.official
        context["min_comfort"] = self.min_comfort
        context["is_filtered"] = (
            bool(self.query) or self.official or self.min_comfort is not None
        )
        # Plain-words list of the active filters for the "Showing n routes:
        # ..." line, e.g. ['matching "yellow" in name', "official only",
        # "comfort 3+"].
        summary = []
        if self.query:
            if self.search_in == ["name"]:
                text = gettext("matching “%(query)s” in name")
            elif self.search_in == ["color"]:
                text = gettext("matching “%(query)s” in color")
            else:
                text = gettext("matching “%(query)s”")
            summary.append(text % {"query": self.query})
        if self.official:
            summary.append(gettext("official only"))
        if self.min_comfort is not None:
            summary.append(gettext("comfort %(level)d+") % {"level": self.min_comfort})
        context["filter_summary"] = summary
        for route in context["object_list"]:
            _log_route_loaded(self.request, route, "list")
        return context


class RouteDetailView(generic.DetailView):
    """One route: /routes/<pk>/"""

    model = Route
    template_name = "route_detail.html"

    def get_queryset(self):
        # Another rider's private route is a 404, as if it didn't exist.
        return Route.objects.visible_to(self.request.user).select_related(
            "parent_route", "created_by"
        )

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        _log_route_loaded(self.request, self.object, "detail")
        context["route_feedback"] = self.object.feedback.exclude(
            text=""
        ).select_related("user")
        return context


@require_GET
def route_export(request, pk):
    """Download one route as a GeoJSON file: /routes/<pk>/export/

    The file opens in geojson.io and can be uploaded again on the import
    page. Anyone who can see the route page can download it."""
    route = get_object_or_404(
        Route.objects.visible_to(request.user).select_related("parent_route"), pk=pk
    )
    _log_route_loaded(request, route, "export")
    response = JsonResponse(
        route_to_geojson(route), content_type="application/geo+json"
    )
    filename = f"{slugify(route.name) or 'route'}.json"
    # "attachment" makes the browser save the file instead of showing it.
    response["Content-Disposition"] = f'attachment; filename="{filename}"'
    return response


@login_required
def route_import(request):
    """Upload a GeoJSON file to add user-made routes: /routes/import/

    GET shows the form; POST parses the file (in RouteImportForm.clean) and
    saves every line in it as a route owned by the rider."""
    if request.method == "POST":
        form = RouteImportForm(request.POST, request.FILES)
        if form.is_valid():
            result = form.cleaned_data["parsed"]
            routes = save_routes(result.routes, request.user)
            names = ", ".join(route.name for route in routes)
            log_action(
                request,
                "route_imported",
                f"imported {len(routes)} route(s): {names}",
                count=len(routes),
                route_ids=[route.pk for route in routes],
                skipped=result.skipped,
            )
            message = ngettext(
                "Imported %(count)d route: %(names)s.",
                "Imported %(count)d routes: %(names)s.",
                len(routes),
            ) % {"count": len(routes), "names": names}
            if result.skipped:
                message += " " + ngettext(
                    "Skipped %(count)d feature that isn’t a line.",
                    "Skipped %(count)d features that aren’t lines.",
                    result.skipped,
                ) % {"count": result.skipped}
            messages.success(request, message)
            if len(routes) == 1:
                return redirect(routes[0])
            return redirect("route-list")
    else:
        form = RouteImportForm()
    return render(
        request,
        "route_import.html",
        {"form": form, "area_name": gettext(settings.ROUTE_AREA_NAME)},
    )


def _own_route_or_404(request, pk):
    """The logged-in rider's own imported route. Anyone else's route, and
    every official route, is a 404."""
    return get_object_or_404(
        Route.objects.prefetch_related("subroutes"),
        pk=pk,
        created_by=request.user,
        is_official=False,
    )


@login_required
def route_edit(request, pk):
    """Replace one of your imported routes with a new file:
    /routes/<pk>/edit/  (reuses the import form and page)."""
    route = _own_route_or_404(request, pk)
    if request.method == "POST":
        form = RouteImportForm(request.POST, request.FILES, route=route)
        if form.is_valid():
            replace_route(route, form.cleaned_data["parsed"].routes[0])
            log_action(
                request,
                "route_edited",
                f'updated route "{route.name}" (id {route.pk})',
                route_id=route.pk,
                route_name=route.name,
            )
            messages.success(
                request, gettext("%(route)s was updated.") % {"route": route.name}
            )
            return redirect(route)
    else:
        form = RouteImportForm(route=route)
    return render(
        request,
        "route_import.html",
        {"form": form, "route": route, "area_name": gettext(settings.ROUTE_AREA_NAME)},
    )


@login_required
def route_delete(request, pk):
    """Ask for confirmation (GET), then delete one of your imported routes
    and its subroutes (POST): /routes/<pk>/delete/"""
    route = _own_route_or_404(request, pk)
    if request.method == "POST":
        name, route_id = route.name, route.pk
        delete_route(route)
        log_action(
            request,
            "route_deleted",
            f'deleted route "{name}" (id {route_id})',
            route_id=route_id,
            route_name=name,
        )
        messages.success(request, gettext("%(route)s was deleted.") % {"route": name})
        return redirect("route-list")
    return render(request, "route_confirm_delete.html", {"route": route})


# --- Route feedback -------------------------------------------------------
# These views take the route's pk from the URL and use get_object_or_404, so
# a missing route shows the 404 page instead of a broken form.


def feedback_route_selection(request):
    """Display routes so the user can choose one to review."""
    return render(
        request,
        "feedback_route_selection.html",
        {"route_list": Route.objects.visible_to(request.user)},
    )


@login_required
def feedback_form(request, pk):
    """Feedback form for one route. GET shows the form; POST saves it.

    After a successful save we redirect back to this same page (so a refresh
    can't submit twice) and leave a one-time note in the session, which the
    next GET turns into the "thank you" popup."""
    route = get_object_or_404(Route.objects.visible_to(request.user), pk=pk)
    _log_route_loaded(request, route, "feedback_form")
    if request.method == "POST":
        form = RouteFeedbackForm(request.POST)
        if form.is_valid():
            feedback = form.save(commit=False)
            feedback.user = request.user
            feedback.route = route
            feedback.save()
            _refresh_route_comfortability(route)
            log_action(
                request,
                "feedback_submitted",
                f'left feedback on "{route.name}" '
                f"(comfort {feedback.comfort_rating})",
                feedback_id=feedback.pk,
                route_id=route.pk,
                route_name=route.name,
                comfort_rating=feedback.comfort_rating,
            )
            request.session["feedback_submitted"] = route.pk
            return redirect("feedback-form", pk=route.pk)
    else:
        form = RouteFeedbackForm()
    show_thanks = request.session.pop("feedback_submitted", None) == route.pk
    return render(
        request,
        "feedback_form.html",
        {"route": route, "form": form, "show_thanks": show_thanks},
    )


def _refresh_route_comfortability(route):
    average = RouteFeedback.objects.filter(route_id=route.pk).aggregate(
        average=Avg("comfort_rating")
    )["average"]

    # Default to 3 if there are no feedback entries.
    if average is None:
        if route.comfortability != 3:
            route.comfortability = 3
            route.save(update_fields=["comfortability"])
        return

    rounded_average = int(
        Decimal(str(average)).quantize(
            Decimal("1"), rounding=ROUND_HALF_UP
        )
    )

    if route.comfortability != rounded_average:
        route.comfortability = rounded_average
        route.save(update_fields=["comfortability"])


def post_ride_feedback_prompt(request, pk):
    """Ask whether the user wants to give feedback after completing a route."""
    route = get_object_or_404(Route.objects.visible_to(request.user), pk=pk)
    _log_route_loaded(request, route, "post_ride_prompt")
    return render(
        request,
        "post_ride_feedback_prompt.html",
        {"route": route},
    )


def feedback_confirmation(request, pk):
    """Display confirmation after feedback on a route is submitted."""
    route = get_object_or_404(Route.objects.visible_to(request.user), pk=pk)
    _log_route_loaded(request, route, "feedback_confirmation")
    return render(
        request,
        "feedback_form_complete_confirmation.html",
        {"route": route},
    )


# --- Locations ------------------------------------------------------------


class LocationListView(generic.ListView):
    """List all locations (stations / transfer points): /locations/"""

    model = Location
    template_name = "location_list.html"


class LocationDetailView(generic.DetailView):
    """One location: /locations/<pk>/"""

    model = Location
    template_name = "location_detail.html"


# --- Map, trips, profile (placeholders) -----------------------------------


def map_view(request):
    """Display locations and route geometry stored in the database."""
    locations = []
    for location in Location.objects.all():
        if (
            isfinite(location.latitude)
            and isfinite(location.longitude)
            and -90 <= location.latitude <= 90
            and -180 <= location.longitude <= 180
        ):
            locations.append(
                {
                    "id": location.pk,
                    "name": location.name,
                    "latitude": location.latitude,
                    "longitude": location.longitude,
                }
            )

    named_waypoints = []
    named_waypoint_ids = set()
    routes = []
    route_waypoints = RouteWaypoint.objects.select_related("waypoint").order_by("order")
    visible = Route.objects.visible_to(request.user)
    for route in visible.select_related("parent_route").prefetch_related(
        Prefetch("route_waypoints", queryset=route_waypoints)
    ):
        _log_route_loaded(request, route, "map")
        coordinates = []
        waypoint_ids = []
        waypoint_names = []
        for route_waypoint in route.route_waypoints.all():
            waypoint = route_waypoint.waypoint
            waypoint_ids.append(waypoint.pk)
            waypoint_names.append(waypoint.name.strip())
            longitude = waypoint.longitude
            latitude = waypoint.latitude
            if (
                not isfinite(longitude)
                or not isfinite(latitude)
                or not -180 <= longitude <= 180
                or not -90 <= latitude <= 90
            ):
                raise ValueError(
                    f"Invalid coordinate in route {route.name!r}, "
                    f"waypoint {waypoint.pk}"
                )

            coordinates.append([longitude, latitude])
            if waypoint.name.strip() and waypoint.pk not in named_waypoint_ids:
                named_waypoints.append(
                    {
                        "id": waypoint.pk,
                        "name": waypoint.name.strip(),
                        "longitude": longitude,
                        "latitude": latitude,
                    }
                )
                named_waypoint_ids.add(waypoint.pk)

        if len(coordinates) >= 2:
            routes.append(
                {
                    "id": route.pk,
                    "name": route.name,
                    "color": route.color,
                    "comfortability": route.comfortability,
                    "route_type": route.route_type,
                    "is_official": route.is_official,
                    "parent_route": (
                        route.parent_route.name if route.parent_route_id else None
                    ),
                    "coordinates": coordinates,
                    "waypoint_ids": waypoint_ids,
                    "waypoint_names": waypoint_names,
                }
            )

    return render(
        request,
        "map.html",
        {
            "map_data": {
                "locations": locations,
                "routes": routes,
                "named_waypoints": named_waypoints,
            },
            "location_sharing_enabled": (
                request.user.is_authenticated
                and getattr(request.user, "location_sharing_enabled", False)
            ),
            "is_logged_in": request.user.is_authenticated,
        },
    )


@require_GET
def healthz(request):
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
            cursor.fetchone()
    except DatabaseError:
        health_logger.exception(
            "Database health check failed",
            extra={
                "event": "health_check_failed",
                "request_id": getattr(request, "request_id", "-"),
            },
        )
        return JsonResponse({"status": "unavailable"}, status=503)
    return JsonResponse({"status": "ok"})


@login_required
def profile(request):
    """The logged-in rider's profile. Anonymous visitors are sent to login."""
    feedback = request.user.route_feedback.select_related("route")
    return render(
        request,
        "profile.html",
        {
            "recent_feedback": feedback[
                :3
            ],  # newest first (RouteFeedback.Meta.ordering)
            "feedback_count": feedback.count(),
            # push.js subscribes the browser with this key.
            "vapid_public_key": get_vapid_keys()[0],
        },
    )


@login_required
@transaction.atomic
def profile_edit(request):
    """Let the logged-in rider edit their own profile."""
    if request.method == "POST":
        form = ProfileForm(request.POST, instance=request.user)
        if form.is_valid():
            previously_enabled = request.user.location_sharing_enabled
            user = form.save(commit=False)

            if user.location_sharing_enabled and not previously_enabled:
                # the user intentionally turned location sharing back on
                user.location_permission_asked = False
            elif not user.location_sharing_enabled:
                # the user turned off location sharing
                user.location_permission_asked = False

            user.save()
            log_action(
                request,
                "profile_edited",
                "updated profile ("
                + (", ".join(form.changed_data) or "no changes")
                + ")",
                # Field names only, never the new values.
                changed_fields=form.changed_data,
            )

            messages.success(request, gettext("Your profile was updated."))
            return redirect("profile")
    else:
        form = ProfileForm(instance=request.user)
    return render(request, "profile_edit.html", {"form": form})


@login_required
@transaction.atomic
def profile_delete(request):
    """Ask for confirmation (GET), then delete the rider's own account (POST)."""
    if request.method == "POST":
        user = request.user
        user_id, username = user.pk, user.get_username()
        logout(request)
        user.delete()
        log_action(
            request,
            "account_deleted",
            f'deleted account "{username}"',
            user_id=user_id,
            username=username,
        )
        messages.success(request, gettext("Your account was deleted."))
        return redirect("landing")
    return render(request, "profile_confirm_delete.html")


# --- The rider's own feedback (list / edit / delete) ----------------------
# Feedback is created on the route's feedback form (feedback_form above).
# These views let a rider manage what they wrote from their profile.
# Each lookup filters on user=request.user, so opening someone else's
# feedback gives a 404 (we don't even reveal that it exists).


@login_required
def profile_feedback_list(request):
    """All feedback the logged-in rider has left, newest first."""
    feedback_list = request.user.route_feedback.select_related("route")
    return render(
        request, "profile_feedback_list.html", {"feedback_list": feedback_list}
    )


@login_required
def profile_feedback_edit(request, pk):
    """Edit one of your own feedback entries. Reuses the feedback form page."""
    feedback = get_object_or_404(
        RouteFeedback.objects.select_related("route"), pk=pk, user=request.user
    )
    if request.method == "POST":
        form = RouteFeedbackForm(request.POST, instance=feedback)
        if form.is_valid():
            feedback = form.save()
            _refresh_route_comfortability(feedback.route)
            log_action(
                request,
                "feedback_edited",
                f'updated feedback on "{feedback.route.name}" '
                f"(comfort {feedback.comfort_rating})",
                feedback_id=feedback.pk,
                route_id=feedback.route_id,
                route_name=feedback.route.name,
                comfort_rating=feedback.comfort_rating,
            )
            messages.success(
                request,
                gettext("Your feedback on %(route)s was updated.")
                % {"route": feedback.route},
            )
            return redirect("profile-feedback-list")
    else:
        form = RouteFeedbackForm(instance=feedback)
    return render(
        request,
        "feedback_form.html",
        {"route": feedback.route, "form": form, "feedback": feedback},
    )


@login_required
def profile_feedback_delete(request, pk):
    """Ask for confirmation (GET), then delete one of your own feedback
    entries (POST)."""
    feedback = get_object_or_404(
        RouteFeedback.objects.select_related("route"), pk=pk, user=request.user
    )
    if request.method == "POST":
        route, feedback_id = feedback.route, feedback.pk
        feedback.delete()
        _refresh_route_comfortability(route)
        log_action(
            request,
            "feedback_deleted",
            f'deleted feedback on "{route.name}"',
            feedback_id=feedback_id,
            route_id=route.pk,
            route_name=route.name,
        )
        messages.success(
            request,
            gettext("Your feedback on %(route)s was deleted.") % {"route": route},
        )
        return redirect("profile-feedback-list")
    return render(
        request, "profile_feedback_confirm_delete.html", {"feedback": feedback}
    )


# --- Sign up form -------------------------------------------------------


@transaction.atomic
def signup(request):
    """Create a new rider account, then log them in."""
    if request.method == "POST":
        form = SignUpForm(request.POST)
        if form.is_valid():
            user = form.save()
            log_action(
                request,
                "user_signed_up",
                f'user "{user.get_username()}" signed up',
                user_id=user.pk,
                username=user.get_username(),
            )
            login(request, user)
            return redirect("profile")
    else:
        form = SignUpForm()
    return render(request, "registration/signup.html", {"form": form})


@require_GET
def service_worker(request):
    worker_path = (
        Path(__file__).resolve().parent
        / "static"
        / "catalog"
        / "js"
        / "service-worker.js"
    )

    return HttpResponse(
        worker_path.read_text(),
        content_type="application/javascript",
        headers={"Service-Worker-Allowed": "/"},
    )


# --- Push notifications (claim S80, see catalog/push.py) -------------------
# Both endpoints are called from JavaScript, so a logged-out visitor gets a
# 401 JSON response instead of being redirected to the login page.

_push_endpoint_validator = URLValidator(schemes=["https"])


@require_POST
def route_ride_create(request, pk):
    """Record that the rider finished this route (the map's "End route"
    button). send_push_reminders asks for feedback a few minutes later."""
    if not request.user.is_authenticated:
        return JsonResponse({"error": gettext("Log in to record rides.")}, status=401)
    route = get_object_or_404(Route.objects.visible_to(request.user), pk=pk)
    ride = Ride.objects.create(user=request.user, route=route)
    # Fills in the "Previous rides" card on the profile.
    request.user.prev_routes.add(route)
    log_action(
        request,
        "ride_recorded",
        f'finished a ride on "{route.name}"',
        ride_id=ride.pk,
        route_id=route.pk,
        route_name=route.name,
    )
    return JsonResponse({"id": ride.pk}, status=201)


@require_http_methods(["POST", "DELETE"])
def push_subscriptions(request):
    """POST: save this browser's push subscription for the rider.
    DELETE: forget it (the rider turned notifications off).

    The body is the JSON from the browser's PushSubscription.toJSON():
    {"endpoint": "https://...", "keys": {"p256dh": "...", "auth": "..."}}."""
    if not request.user.is_authenticated:
        return JsonResponse(
            {"error": gettext("Log in to turn on notifications.")}, status=401
        )
    try:
        data = json.loads(request.body)
        endpoint = data["endpoint"]
        _push_endpoint_validator(endpoint)
        if len(endpoint) > 1000:
            raise ValidationError("Endpoint too long.")
    except (ValueError, KeyError, TypeError, ValidationError):
        return JsonResponse(
            {"error": gettext("Not a valid push subscription.")}, status=400
        )

    if request.method == "DELETE":
        deleted, _ = PushSubscription.objects.filter(
            user=request.user, endpoint=endpoint
        ).delete()
        # The endpoint itself is never logged: it works like a password
        # for sending to that browser.
        log_action(
            request,
            "push_unsubscribed",
            "turned off notifications on a device",
            removed=deleted,
        )
        return HttpResponse(status=204)

    try:
        p256dh = data["keys"]["p256dh"]
        auth = data["keys"]["auth"]
        if not (isinstance(p256dh, str) and isinstance(auth, str)):
            raise TypeError
        if not (0 < len(p256dh) <= 200 and 0 < len(auth) <= 100):
            raise ValueError
    except (KeyError, TypeError, ValueError):
        return JsonResponse(
            {"error": gettext("Not a valid push subscription.")}, status=400
        )

    # One browser has one endpoint; if another account used this browser
    # before, it now belongs to whoever is logged in.
    PushSubscription.objects.update_or_create(
        endpoint=endpoint,
        defaults={"user": request.user, "p256dh": p256dh, "auth": auth},
    )
    User.objects.filter(pk=request.user.pk).update(last_active=timezone.now())
    log_action(request, "push_subscribed", "turned on notifications on a device")
    return JsonResponse({"ok": True}, status=201)
