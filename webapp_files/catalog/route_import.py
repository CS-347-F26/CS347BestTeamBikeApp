"""Turn an uploaded route file into Route + Waypoint rows.

Two file shapes are accepted:

1. Standard GeoJSON, as saved by geojson.io (Save -> GeoJSON): a
   FeatureCollection (or a single Feature / bare geometry) whose lines are
   LineString or MultiLineString. The route's name and color come from the
   feature's `properties.name` and `properties.color`, unless the import
   form explicitly overrides them. A color can be a name ("red") or its hex
   code ("#FF0000"); see read_color() for where else a color can come from.

2. The team's own format, used by waypoints.json: a list of
   {"type": "PredefinedRoute", "features": [...]} groups (or one group).
   Each feature has a top-level `name` (or `type`) and `color`, and
   `geometry.type` is "MainRoute" or "SubRoute". A coordinate may carry a
   third value: the waypoint's name.

Parsing (parse_route_file) is kept apart from saving (save_routes) so the
rules can be tested without the database or an upload.
"""

from dataclasses import dataclass, field
from math import isfinite

from django.db import transaction

# Error messages are shown to the rider, in their language (claim I170).
# Not imported as "_" because this file uses "_" for unused values.
from django.utils.translation import gettext, ngettext

from .models import Route, RouteWaypoint, Waypoint

# The route colors the app supports, with each one's hex code (claim I60,
# GitHub issue #48). Routes store the name ("red"); the hex code is what the
# import form shows next to it and what import/export files may carry.
# The hex codes are the CSS named colors, which is how the map draws each
# line (MapLibre's "to-color" in map.html), so they match what riders see.
# Each color also needs a `.route-color--<color>` class at the end of
# main.css: add both when you add a color.
COLOR_HEX = {
    "red": "#FF0000",
    "yellow": "#FFFF00",
    "black": "#000000",
    "purple": "#800080",
    "blue": "#0000FF",
    "green": "#008000",
    "orange": "#FFA500",
    "pink": "#FFC0CB",
    "maroon": "#800000",
    "indigo": "#4B0082",
}
SUPPORTED_COLORS = list(COLOR_HEX)
_COLOR_BY_HEX = {hex_code: name for name, hex_code in COLOR_HEX.items()}


def color_hex(color):
    """The hex code of a supported color name ("Red" -> "#FF0000"), or ""."""
    return COLOR_HEX.get((color or "").strip().lower(), "")


def color_from_hex(value):
    """The supported color name for a hex code ("#ff0000" -> "red"), or "".

    Case doesn't matter and the "#" is optional. Only the exact hex codes in
    COLOR_HEX match; any other color gives ""."""
    value = (value or "").strip().upper()
    if value and not value.startswith("#"):
        value = "#" + value
    return _COLOR_BY_HEX.get(value, "")


LINE_TYPES = {"LineString", "MultiLineString", "MainRoute", "SubRoute"}


class RouteImportError(ValueError):
    """The file can't be imported; the message is shown to the rider."""


@dataclass
class ParsedRoute:
    name: str
    color: str
    route_type: str = Route.Type.MAIN
    # (longitude, latitude, waypoint name) from start to end
    points: list = field(default_factory=list)


@dataclass
class ParseResult:
    routes: list
    skipped: int = 0  # features that aren't lines (points, polygons, ...)


def parse_route_file(
    data,
    default_name="",
    default_color="",
    bounds=None,
    area_name="the map area",
    override_name="",
    override_color="",
):
    """Read already-decoded JSON `data` and return a ParseResult.

    `default_name` / `default_color` fill in routes whose file doesn't give a
    name or supported color. `override_name` / `override_color`, when given,
    take precedence over values in the file. When `bounds` (west, south, east,
    north) is given, every point must lie inside it; `area_name` names that box
    in the error message."""
    features = _collect_features(data)
    default_color = (default_color or "").strip().lower()
    override_name = (override_name or "").strip()
    override_color = (override_color or "").strip().lower()

    routes = []
    skipped = 0
    for index, feature in enumerate(features, start=1):
        geometry = feature.get("geometry") or {}
        geometry_type = geometry.get("type")
        if geometry_type not in LINE_TYPES:
            skipped += 1
            continue

        properties = feature.get("properties") or {}
        label = _first_text(feature.get("name"), properties.get("name"))
        where = (
            gettext("Route “%(name)s”") % {"name": label}
            if label
            else gettext("Line %(number)d") % {"number": index}
        )
        points = _read_points(geometry, where)
        if bounds is not None:
            _check_in_area(points, bounds, area_name, where)

        color = override_color or read_color(feature, properties, where)
        color = color or default_color
        if not color:
            raise RouteImportError(
                gettext(
                    "%(where)s has no color. Pick a color on the form, or add "
                    '"color": "red" (for example) to its properties.'
                )
                % {"where": where}
            )
        if color not in SUPPORTED_COLORS:
            _unsupported_color(where, color)

        name = override_name or _first_text(feature.get("name"), properties.get("name"))
        if not name and geometry_type in {"MainRoute", "SubRoute"}:
            # In waypoints.json some features keep their name in "type".
            name = _first_text(feature.get("type"))
        routes.append(
            ParsedRoute(
                name=name,
                color=color,
                route_type=(
                    Route.Type.SUBROUTE
                    if geometry_type == "SubRoute"
                    else Route.Type.MAIN
                ),
                points=points,
            )
        )

    if not routes:
        raise RouteImportError(
            gettext(
                "The file has no route lines. In geojson.io, draw a line "
                "(not a point or shape) and save it as GeoJSON."
            )
        )

    if override_name:
        # Keep distinct names when a single form name overrides several lines.
        for number, route in enumerate(routes, start=1):
            route.name = (
                f"{override_name} {number}" if len(routes) > 1 else override_name
            )
    else:
        # Give unnamed routes the form's name (numbered if there are several).
        unnamed = [route for route in routes if not route.name]
        base_name = (default_name or "").strip() or gettext("Imported route")
        for number, route in enumerate(unnamed, start=1):
            route.name = base_name if len(unnamed) == 1 else f"{base_name} {number}"
    for route in routes:
        route.name = route.name[: Route._meta.get_field("name").max_length]

    return ParseResult(routes=routes, skipped=skipped)


@transaction.atomic
def save_routes(parsed_routes, user):
    """Create user-made routes (and their ordered waypoints) for `user`.

    A subroute is attached to the main route of the same color from the same
    file (the rule migration 0006 uses). If the file has no such main route,
    the subroute is saved as a main route instead. The new routes are added
    to the rider's saved routes. Returns the new routes."""
    shared_waypoints = {}
    main_by_color = {}
    created = {}  # index in the file -> new Route
    # Save main routes first so subroutes can find their parent.
    indexed = sorted(
        enumerate(parsed_routes),
        key=lambda pair: pair[1].route_type != Route.Type.MAIN,
    )
    for index, parsed in indexed:
        parent = None
        route_type = Route.Type.MAIN
        if parsed.route_type == Route.Type.SUBROUTE:
            parent = main_by_color.get(parsed.color)
            if parent is not None:
                route_type = Route.Type.SUBROUTE
        route = Route.objects.create(
            name=parsed.name,
            color=parsed.color,
            is_official=False,
            created_by=user,
            route_type=route_type,
            parent_route=parent,
        )
        if route_type == Route.Type.MAIN:
            main_by_color.setdefault(parsed.color, route)
        _add_waypoints(route, parsed.points, shared_waypoints)
        created[index] = route

    # Return them in the order they had in the file.
    routes = [created[index] for index in range(len(parsed_routes))]
    user.saved_routes.add(*routes)
    return routes


@transaction.atomic
def replace_route(route, parsed):
    """Give an existing route the name, color and line from a new upload
    (one ParsedRoute). The route keeps its id, type, parent, feedback and
    comments; its old waypoints are removed if no other route uses them."""
    old_waypoint_ids = list(route.route_waypoints.values_list("waypoint_id", flat=True))
    route.name = parsed.name
    route.color = parsed.color
    route.save(update_fields=["name", "color"])
    route.route_waypoints.all().delete()
    _add_waypoints(route, parsed.points, {})
    _delete_unused_waypoints(old_waypoint_ids)
    return route


@transaction.atomic
def delete_route(route):
    """Delete a route and its subroutes (a parent can't be deleted while it
    has subroutes), then any of their waypoints no other route uses.
    Feedback and comments on them are deleted with them (CASCADE)."""
    routes = [*route.subroutes.all(), route]
    waypoint_ids = list(
        RouteWaypoint.objects.filter(route__in=routes).values_list(
            "waypoint_id", flat=True
        )
    )
    for doomed in routes:  # subroutes first
        doomed.delete()
    _delete_unused_waypoints(waypoint_ids)


# --- helpers ----------------------------------------------------------------


def _collect_features(data):
    """Flatten any accepted file shape into a list of feature dicts."""
    if isinstance(data, list):
        # The team's format: a list of PredefinedRoute groups.
        features = []
        for group in data:
            if not isinstance(group, dict):
                raise RouteImportError(
                    gettext("The file's list should contain objects.")
                )
            features.extend(_collect_features(group))
        return features
    if not isinstance(data, dict):
        raise RouteImportError(gettext("The file isn't a GeoJSON object."))

    kind = data.get("type")
    if "features" in data:  # FeatureCollection or PredefinedRoute group
        features = data["features"]
        if not isinstance(features, list):
            raise RouteImportError(gettext("“features” should be a list."))
        return [feature for feature in features if isinstance(feature, dict)]
    if kind == "Feature" or "geometry" in data:
        return [data]
    if kind in LINE_TYPES:  # a bare geometry
        return [{"geometry": data}]
    raise RouteImportError(
        gettext(
            "The file isn't GeoJSON. Export it from geojson.io with Save → GeoJSON."
        )
    )


def _read_points(geometry, where):
    """Return [(lon, lat, name)] for a line geometry, checking every point."""
    coordinates = geometry.get("coordinates")
    if not isinstance(coordinates, list):
        raise RouteImportError(
            gettext("%(where)s has no coordinates.") % {"where": where}
        )
    if geometry.get("type") == "MultiLineString":
        # Join the parts end to end, in the order they appear.
        coordinates = [
            point for part in coordinates if isinstance(part, list) for point in part
        ]

    points = []
    for number, point in enumerate(coordinates, start=1):
        if not isinstance(point, list) or len(point) < 2:
            raise RouteImportError(
                gettext("%(where)s, point %(number)d isn't [longitude, latitude].")
                % {"where": where, "number": number}
            )
        longitude, latitude = point[0], point[1]
        if not all(
            isinstance(value, (int, float)) and not isinstance(value, bool)
            for value in (longitude, latitude)
        ):
            raise RouteImportError(
                gettext("%(where)s, point %(number)d has a non-number value.")
                % {"where": where, "number": number}
            )
        if not (
            isfinite(longitude)
            and isfinite(latitude)
            and -180 <= longitude <= 180
            and -90 <= latitude <= 90
        ):
            raise RouteImportError(
                gettext(
                    "%(where)s, point %(number)d is off the map (%(longitude)s, %(latitude)s). "
                    "GeoJSON lists longitude first, then latitude."
                )
                % {
                    "where": where,
                    "number": number,
                    "longitude": longitude,
                    "latitude": latitude,
                }
            )
        # Team format: an optional third value is the waypoint's name.
        # (In standard GeoJSON a third number is elevation, so only text counts.)
        name = point[2].strip() if len(point) > 2 and isinstance(point[2], str) else ""
        points.append((float(longitude), float(latitude), name))

    if len(points) < 2:
        raise RouteImportError(
            gettext("%(where)s needs at least 2 points.") % {"where": where}
        )
    return points


def _check_in_area(points, bounds, area_name, where):
    """Reject the route if any point is outside the (west, south, east,
    north) box, naming the first point that is out."""
    west, south, east, north = bounds
    outside = [
        (number, longitude, latitude)
        for number, (longitude, latitude, _) in enumerate(points, start=1)
        if not (west <= longitude <= east and south <= latitude <= north)
    ]
    if outside:
        number, longitude, latitude = outside[0]
        count = len(outside)
        raise RouteImportError(
            ngettext(
                "%(where)s goes outside %(area)s: %(count)d of its %(total)d "
                "points is out, starting with point %(number)d (%(longitude)s, "
                "%(latitude)s). Only routes in %(area)s can be imported.",
                "%(where)s goes outside %(area)s: %(count)d of its %(total)d "
                "points are out, starting with point %(number)d (%(longitude)s, "
                "%(latitude)s). Only routes in %(area)s can be imported.",
                count,
            )
            % {
                "where": where,
                "area": area_name,
                "count": count,
                "total": len(points),
                "number": number,
                "longitude": longitude,
                "latitude": latitude,
            }
        )


def _add_waypoints(route, points, shared):
    """Create the route's waypoints and RouteWaypoints.

    `shared` maps (longitude, latitude) -> Waypoint for this one upload, so a
    subroute shares its junction point with its main route. Waypoints that
    already exist (e.g. on official routes) are never reused or renamed:
    an imported route is private, and editing a shared waypoint would leak
    the rider's names onto routes everyone sees."""
    for order, (longitude, latitude, name) in enumerate(points):
        waypoint = shared.get((longitude, latitude))
        if waypoint is None:
            waypoint = Waypoint.objects.create(
                name=name, longitude=longitude, latitude=latitude
            )
            shared[(longitude, latitude)] = waypoint
        elif name and not waypoint.name:
            waypoint.name = name
            waypoint.save(update_fields=["name"])
        RouteWaypoint.objects.create(route=route, waypoint=waypoint, order=order)


def _delete_unused_waypoints(waypoint_ids):
    """Delete the given waypoints that are no longer on any route."""
    Waypoint.objects.filter(pk__in=waypoint_ids, route_waypoints__isnull=True).delete()


def resolve_color(value):
    """A supported color name for a name ("Red") or hex code ("#ff0000"),
    or "" when it isn't one of the app's colors."""
    value = (value or "").strip()
    if value.lower() in COLOR_HEX:
        return value.lower()
    return color_from_hex(value)


def read_color(feature, properties, where):
    """The supported color a file gives one line, or "" if it gives none.

    Looked for in this order (claim I60, issue #48):
    1. "color" (top level or in properties): a name or a hex code.
    2. "color_hex" (written by our export): a hex code.
    3. "stroke": geojson.io's own line color, a hex code.
    A "color" or "color_hex" the app doesn't support is an error. "stroke"
    is only used when it matches one of our colors, because geojson.io
    gives every line a gray stroke (#555555) by default."""
    for value in (
        _first_text(feature.get("color"), properties.get("color")),
        _first_text(feature.get("color_hex"), properties.get("color_hex")),
    ):
        if value:
            return resolve_color(value) or _unsupported_color(where, value)
    return resolve_color(_first_text(properties.get("stroke")))


def _unsupported_color(where, color):
    raise RouteImportError(
        gettext(
            "%(where)s uses the color “%(color)s”, which the app doesn't "
            "support. Use one of: %(colors)s."
        )
        % {
            "where": where,
            "color": color,
            # e.g. "red (#FF0000), yellow (#FFFF00), ..."
            "colors": ", ".join(
                f"{name} ({hex_code})" for name, hex_code in COLOR_HEX.items()
            ),
        }
    )


def _first_text(*values):
    """The first value that is a non-blank string, stripped; else ""."""
    for value in values:
        if isinstance(value, str) and value.strip():
            return value.strip()
    return ""


# --- export -----------------------------------------------------------------


def route_to_geojson(route):
    """One route as a standard GeoJSON FeatureCollection (opens in
    geojson.io, and parse_route_file can import it again).

    The first feature is the route's line, with its name and color in
    `properties`: "color" is the name ("red"), "color_hex" its hex code
    ("#FF0000", claim I60 / issue #48), and "stroke" the same hex code,
    which is the property geojson.io uses to draw the line in that color.
    Each named waypoint is added as a Point feature so its
    name shows up in geojson.io; importing skips points, so they don't
    change the route."""
    route_waypoints = route.route_waypoints.select_related("waypoint")
    waypoints = [route_waypoint.waypoint for route_waypoint in route_waypoints]
    features = [
        {
            "type": "Feature",
            "properties": {
                "name": route.name,
                "color": route.color.lower(),
                "color_hex": color_hex(route.color),
                "stroke": color_hex(route.color),
                "route_type": route.route_type,
                "parent_route": (
                    route.parent_route.name if route.parent_route_id else None
                ),
                "is_official": route.is_official,
            },
            "geometry": {
                "type": "LineString",
                "coordinates": [[w.longitude, w.latitude] for w in waypoints],
            },
        }
    ]
    features += [
        {
            "type": "Feature",
            "properties": {"name": w.name},
            "geometry": {"type": "Point", "coordinates": [w.longitude, w.latitude]},
        }
        for w in waypoints
        if w.name.strip()
    ]
    return {"type": "FeatureCollection", "features": features}
