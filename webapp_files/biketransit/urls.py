"""
URL configuration for the biketransit project (the Bike Transit app).

This is the project's root URLconf (ROOT_URLCONF in settings.py). It only
wires up the top-level sections of the site; the app's own pages are listed
in catalog/urls.py.

    /admin/         Django admin site
    /accounts/      Login, logout and password pages (Django's built-in auth)
    /i18n/setlang/  Language picker (Django's set_language view)
    /jsi18n/        Translated strings for JavaScript (claim I170)
    /               Landing page and root-level Bike Transit URLs
    /home/          Bike Transit app home (catalog.views.index)

For more information on URL patterns see:
    https://docs.djangoproject.com/en/6.1/topics/http/urls/
"""

from django.contrib import admin
from django.urls import path

# Use include() to pull in other URLconfs (the catalog app, Django's auth)
from django.urls import include

# Use static() to add URL mapping to serve static files during development (only)
from django.conf import settings
from django.conf.urls.static import static

from django.contrib.auth import views as auth_views
from django.views.i18n import JavaScriptCatalog

from catalog.forms import StyledAuthenticationForm
from catalog import views as catalog_views

urlpatterns = [
    path("admin/", admin.site.urls),
]

# Internationalization (claim I170). i18n/setlang/ is Django's set_language
# view: the Menu's language picker POSTs here and it saves the choice in the
# django_language cookie. jsi18n/ serves the Spanish (etc.) strings for our
# JavaScript as gettext()/interpolate() functions.
urlpatterns += [
    path("i18n/", include("django.conf.urls.i18n")),
    path("jsi18n/", JavaScriptCatalog.as_view(), name="javascript-catalog"),
]

# Login, logout and password change/reset pages from Django's auth app.
# These use the URL names "login", "logout", etc., and their templates live
# in templates/registration/.
urlpatterns += [
    path(
        "accounts/login/",
        auth_views.LoginView.as_view(authentication_form=StyledAuthenticationForm),
        name="login",
    ),
    path("accounts/", include("django.contrib.auth.urls")),
]

# Bike Transit pages live at the domain root. The app home uses /home/ so /
# can continue to serve the landing page.
urlpatterns += [
    path("", include("catalog.urls")),
]

# Landing page for visitors who open the bare domain. catalog/urls.py does
# not define an empty path, so this remains the root page.
urlpatterns += [
    path("", catalog_views.landing, name="landing"),
]

urlpatterns += static(settings.STATIC_URL, document_root=settings.STATIC_ROOT)
