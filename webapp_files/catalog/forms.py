import json
import re

from django import forms
from django.conf import settings
from django.contrib.auth.forms import AuthenticationForm, UserCreationForm
from django.utils.text import format_lazy
from django.utils.translation import gettext

# gettext_lazy (as _) for text set when the module loads (labels, help text):
# it is translated later, per request, into the rider's language (claim I170).
from django.utils.translation import gettext_lazy as _

from .models import FEEDBACK_TEXT_MAX_LENGTH, RouteFeedback, User
from .route_import import (
    COLOR_HEX,
    RouteImportError,
    color_hex,
    parse_route_file,
)


class SignUpForm(UserCreationForm):
    class Meta(UserCreationForm.Meta):
        model = User
        fields = ("username",)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            field.widget.attrs["class"] = "form-control"


class ProfileForm(forms.ModelForm):
    class Meta:
        model = User
        fields = ["username", "comfortability", "location_sharing_enabled"]
        widgets = {
            "username": forms.TextInput(attrs={"class": "form-control"}),
            "comfortability": forms.NumberInput(
                attrs={"class": "form-control", "min": 0, "max": 5}
            ),
        }
        labels = {
            "location_sharing_enabled": _("Show my location on the map"),
        }


class StyledAuthenticationForm(AuthenticationForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            field.widget.attrs["class"] = "form-control"

    def get_invalid_login_error(self):
        """On a wrong username/password, mark both fields invalid and link
        them to the error message (id="login-error" in login.html) so screen
        readers announce why."""
        for field in self.fields.values():
            field.widget.attrs["aria-invalid"] = "true"
            field.widget.attrs["aria-describedby"] = "login-error"
        return super().get_invalid_login_error()


class RouteSearchForm(forms.Form):
    """Search and filter on the routes page, e.g.
    GET /routes/?q=yellow&search_in=name&official=on&comfort=3

    Every field is optional. A bad value (e.g. ?comfort=9 or ?search_in=zzz)
    makes the form invalid, and the view then just shows every route instead
    of crashing."""

    q = forms.CharField(label=_("Search routes"), required=False, max_length=100)
    # Which route fields the search text is matched against. None checked
    # means both (see RouteListView.get_queryset).
    search_in = forms.MultipleChoiceField(
        label=_("Search in"),
        choices=[("name", _("Name")), ("color", _("Color"))],
        required=False,
        widget=forms.CheckboxSelectMultiple,
    )
    official = forms.BooleanField(label=_("Official routes only"), required=False)
    comfort = forms.TypedChoiceField(
        label=_("Minimum comfort"),
        choices=[(n, str(n)) for n in range(1, 6)],
        coerce=int,
        required=False,
        empty_value=None,
        widget=forms.RadioSelect,
    )


# Patterns RouteFeedbackForm.clean_text() rejects in comments.
#
# HTML/script: an HTML tag ("<script", "</div", "<!--"), a javascript: or
# data:text/... URI, or an inline event handler like onerror=. A lone "<" as
# in "<3 cars" is fine. Django's template autoescaping already stops these
# from running (XSS), so this is defence in depth that also tells the rider
# why their comment was refused. See the OWASP Django Security Cheat Sheet.
#
# We don't look for SQL ("DROP TABLE", "' OR 1=1"): the ORM always sends
# values as query parameters, so that text is harmless, and blocking words
# like "drop" or "select" would reject real comments ("drop-off lane").
HTML_OR_SCRIPT_RE = re.compile(
    r"<[a-z!/?]"
    r"|\bjavascript\s*:"
    r"|\bvbscript\s*:"
    r"|\bdata\s*:\s*[a-z]+/[a-z]"
    r"|\bon(?:load|error|click|dblclick|mouse\w*|key\w*|focus|blur|submit|change|input)\s*=",
    re.IGNORECASE,
)
# Links: http(s)://, www., or a bare domain such as spam.com.
LINK_RE = re.compile(
    r"https?://|\bwww\.|\b[a-z0-9-]+\.(?:com|net|org|edu|gov|io|co|us|info|biz|ly|me|app|dev|xyz|ru|cn)\b",
    re.IGNORECASE,
)


class RouteFeedbackForm(forms.ModelForm):
    """A rider's feedback on one route: a 1-5 comfort rating (5 = most
    comfortable) and optional comments. The view fills in user and route.

    All checks run on the server (the template sets novalidate), since a
    browser can send anything. The model's validators run as well."""

    comfort_rating = forms.TypedChoiceField(
        label=_("Comfort rating"),
        choices=[(n, str(n)) for n in range(1, 6)],
        coerce=int,
        widget=forms.RadioSelect,
        error_messages={
            "required": _("Pick a comfort rating from 1 to 5."),
            # A tampered value such as 6 or "abc".
            "invalid_choice": _("Pick a comfort rating from 1 to 5."),
        },
    )
    text = forms.CharField(
        label=_("Comments"),
        required=False,
        max_length=FEEDBACK_TEXT_MAX_LENGTH,
        help_text=format_lazy(
            _("Up to {max} characters. No links or HTML."), max=FEEDBACK_TEXT_MAX_LENGTH
        ),
        widget=forms.Textarea(
            attrs={
                "rows": 5,
                "placeholder": _(
                    "What felt safe or unsafe? Busy roads, bike lanes, hills…"
                ),
                "aria-describedby": "text-help",
            }
        ),
        error_messages={
            # Django fills in limit_value (the maximum) and show_value.
            "max_length": _(
                "Keep comments to %(limit_value)d characters or "
                "fewer (yours has %(show_value)d)."
            ),
        },
    )

    class Meta:
        model = RouteFeedback
        fields = ["comfort_rating", "text"]

    def clean_text(self):
        """Refuse comments with HTML/script or links (see the patterns above)."""
        text = self.cleaned_data["text"]  # already stripped and length-checked
        if HTML_OR_SCRIPT_RE.search(text):
            raise forms.ValidationError(
                gettext("Comments can't include HTML or code."), code="contains_html"
            )
        if LINK_RE.search(text):
            raise forms.ValidationError(
                gettext("Please don't include links in your comments."),
                code="contains_link",
            )
        return text

    def full_clean(self):
        """After validating, mark the comments box invalid and link it to its
        error (id="text-error" in feedback_form.html) for screen readers."""
        super().full_clean()
        if "text" in self.errors:
            attrs = self.fields["text"].widget.attrs
            attrs["aria-invalid"] = "true"
            attrs["aria-describedby"] = "text-error text-help"


def color_choices(blank_label):
    """Dropdown choices for a route color: the blank choice, then each
    supported color with its hex code, e.g. "Red — #FF0000" (claim I60,
    issue #48)."""
    return [("", blank_label)] + [
        (color, f"{color.title()} — {hex_code}")
        for color, hex_code in COLOR_HEX.items()
    ]


class ColorSelect(forms.Select):
    """A <select> whose color options carry data-hex="#FF0000", so
    color-swatch.js can show the chosen color next to the dropdown."""

    def create_option(self, name, value, *args, **kwargs):
        option = super().create_option(name, value, *args, **kwargs)
        hex_code = color_hex(str(value))
        if hex_code:
            option["attrs"]["data-hex"] = hex_code
        return option


class RouteImportForm(forms.Form):
    """Upload a route drawn in geojson.io (or in the team's waypoints.json
    format). clean() parses the file; the view saves what it finds in
    cleaned_data["parsed"] (a route_import.ParseResult)."""

    MAX_BYTES = 1_000_000  # 1 MB is far more than a hand-drawn route needs

    file = forms.FileField(
        label=_("Route file"),
        help_text=_("A .geojson or .json file, e.g. from geojson.io (Save → GeoJSON)."),
        widget=forms.ClearableFileInput(
            attrs={
                "accept": ".geojson,.json,application/geo+json,application/json",
                "class": "form-control",
            }
        ),
    )
    name = forms.CharField(
        label=_("Route name"),
        required=False,
        max_length=100,
        help_text=_("Overrides the name in the file when provided."),
        widget=forms.TextInput(attrs={"class": "form-control"}),
    )
    color = forms.ChoiceField(
        label=_("Color"),
        required=False,
        choices=color_choices(_("Use the file's color")),
        help_text=_(
            "Overrides the file's color when provided. In the file, a color "
            "can be a name (red) or its hex code (#FF0000)."
        ),
        widget=ColorSelect(
            attrs={"class": "form-select", "data-color-swatch": "color-swatch"}
        ),
    )

    def clean_file(self):
        """Check the size and turn the upload into JSON data."""
        upload = self.cleaned_data["file"]
        if upload.size > self.MAX_BYTES:
            raise forms.ValidationError(
                gettext("That file is too big (the limit is 1 MB).")
            )
        try:
            # utf-8-sig also accepts files saved with a byte-order mark.
            return json.loads(upload.read().decode("utf-8-sig"))
        except (UnicodeDecodeError, ValueError):
            raise forms.ValidationError(
                gettext(
                    "That file isn't valid JSON. Export it from geojson.io with "
                    "Save → GeoJSON."
                )
            )

    def __init__(self, *args, route=None, **kwargs):
        """Pass `route` to update that route instead of adding new ones:
        the file must then hold exactly one line, and the route's current
        name and color are kept when neither the file nor the form gives
        one."""
        super().__init__(*args, **kwargs)
        self.route = route
        if route is not None:
            self.fields["name"].help_text = gettext(
                "Leave blank to keep the file's or current name."
            )
            self.fields["color"].choices = color_choices(
                gettext("Use the file's or current color")
            )

    def clean(self):
        """Parse once all fields are available to apply overrides and defaults."""
        cleaned = super().clean()
        if "file" in cleaned:  # only when clean_file succeeded
            default_name = cleaned.get("name", "")
            default_color = cleaned.get("color", "")
            if self.route is not None:
                default_name = default_name or self.route.name
                default_color = default_color or self.route.color.lower()
            try:
                result = parse_route_file(
                    cleaned["file"],
                    default_name=default_name,
                    default_color=default_color,
                    override_name=cleaned.get("name", ""),
                    override_color=cleaned.get("color", ""),
                    # Only routes inside this city's area (see settings.py).
                    bounds=settings.ROUTE_AREA_BOUNDS,
                    area_name=gettext(settings.ROUTE_AREA_NAME),
                )
            except RouteImportError as error:
                self.add_error("file", str(error))
                return cleaned
            if self.route is not None and len(result.routes) != 1:
                self.add_error(
                    "file",
                    gettext(
                        "To update a route, upload a file with one line "
                        "(this one has %(count)d)."
                    )
                    % {"count": len(result.routes)},
                )
                return cleaned
            cleaned["parsed"] = result
        return cleaned
