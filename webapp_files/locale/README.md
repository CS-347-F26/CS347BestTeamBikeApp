# Translations (claim I170)

BikeWay is translated with **Django's i18n framework**. English is the source
language and **Spanish (`es`)** is the first translation. Riders choose a
language with the **Language** picker at the bottom of the Menu. It posts to
Django's `set_language` view (`/i18n/setlang/`), which saves the choice in the
`django_language` cookie. Without that cookie, `LocaleMiddleware` uses the
browser's preferred language, then English.

## Files

| File | What's in it |
| --- | --- |
| `es/LC_MESSAGES/django.po` | Spanish for templates (`{% translate %}`, `{% blocktranslate %}`) and Python (`gettext`, `gettext_lazy`) |
| `es/LC_MESSAGES/djangojs.po` | Spanish for JavaScript (`gettext()` / `interpolate()`, served by Django's `JavaScriptCatalog` at `/jsi18n/`) |
| `*.mo` | The compiled files Django actually reads. **Committed on purpose**, so Docker and teammates need no extra tools. |

## Changing a translation

1. Edit the `msgstr` in the `.po` file. Keep every placeholder exactly as it
   is in `msgid`: `%(name)s`, `%(count)d`, `{max}` and any HTML tags.
2. Compile, from `webapp_files/`:

   ```
   uv run python manage.py compile_translations
   ```

3. Restart `runserver` (Django caches translations) and commit both the
   `.po` and the `.mo`.

`compile_translations` is our plain-Python version of Django's
`compilemessages`. It exists because `compilemessages` needs GNU gettext,
which most of our Windows machines don't have. If you do have gettext, either
command works.

## Adding new text

1. Mark it:
   - Templates: `{% load i18n %}`, then `{% translate "Save" %}`, or
     `{% blocktranslate trimmed with name=route.name %}Delete {{ name }}?{% endblocktranslate %}`
     when the text contains a variable. `{% url %}` doesn't work inside
     `blocktranslate`, so use `{% url 'map' as map_url %}` first.
   - Python: `gettext("...")` in views and other code that runs per request.
     Use `gettext_lazy` (imported as `_`) for text set when a module loads,
     such as form labels and model choices.
   - JavaScript: `gettext("...")`, or
     `interpolate(gettext("Comfort %(rating)s/5"), { rating }, true)`.
2. Add an entry to the right `.po` file:

   ```
   #: catalog/templates/example.html
   msgid "Save"
   msgstr "Guardar"
   ```

   With gettext installed, `uv run python manage.py makemessages -l es` and
   `makemessages -d djangojs -l es` add the entries for you.
3. Compile (see above).

`TranslationTests` in `catalog/tests.py` fails if any `msgstr` is left
empty, so untranslated text can't slip through.

## Not translated

- Data: route names, colors, location names and riders' comments.
- Push notification text (`catalog/push.py`), because it's sent by a
  background loop that doesn't know each rider's language.
