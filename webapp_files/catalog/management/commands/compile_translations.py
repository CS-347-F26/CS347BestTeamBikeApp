"""Compile the translation files (claim I170) without GNU gettext.

    uv run python manage.py compile_translations

Turns every locale/<lang>/LC_MESSAGES/*.po file into the .mo file Django
actually reads. This does the same job as Django's own
`manage.py compilemessages`, but that command needs GNU gettext's `msgfmt`
program installed, which most of our Windows machines don't have. This one
is plain Python, so it works anywhere the app runs.

If you do have gettext installed, `compilemessages` is fine too: both write
the same standard .mo format.

Like msgfmt, it leaves out entries that are untranslated (empty msgstr) or
marked "#, fuzzy", so those fall back to English.
"""

import ast
import struct
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError


def read_po(path):
    """Return {key: translation} for one .po file, in .mo terms: a key is
    msgid (with "context\\x04" in front when there is a msgctxt, and
    "\\x00msgid_plural" after it for plurals); plural translations are joined
    with "\\x00"."""
    messages = {}
    entry = {}  # the entry being read: {"msgid": ..., "msgstr": ..., ...}
    fuzzy = False
    section = None  # which field a following "..." continuation line extends

    def finish():
        nonlocal fuzzy
        if "msgid" in entry and not (fuzzy and entry["msgid"]):
            plural_forms = sorted(
                (int(k[len("msgstr[") : -1]), v)
                for k, v in entry.items()
                if k.startswith("msgstr[")
            )
            if "msgid_plural" in entry:
                key = entry["msgid"] + "\x00" + entry["msgid_plural"]
                value = "\x00".join(v for _, v in plural_forms)
                translated = bool(plural_forms) and all(v for _, v in plural_forms)
            else:
                key = entry["msgid"]
                value = entry.get("msgstr", "")
                translated = bool(value)
            if "msgctxt" in entry:
                key = entry["msgctxt"] + "\x04" + key
            if translated:
                messages[key] = value
        entry.clear()
        fuzzy = False

    for number, raw in enumerate(
        path.read_text(encoding="utf-8").splitlines(), start=1
    ):
        line = raw.strip()
        if not line:  # a blank line ends an entry
            finish()
            section = None
            continue
        if line.startswith("#"):
            if line.startswith("#,") and "fuzzy" in line:
                fuzzy = True
            continue
        if line.startswith('"'):
            if section is None:
                raise CommandError(f"{path}:{number}: text with no field before it")
            entry[section] += unquote(line, path, number)
            continue
        keyword, _, rest = line.partition(" ")
        if not (
            keyword in ("msgctxt", "msgid", "msgid_plural", "msgstr")
            or (keyword.startswith("msgstr[") and keyword.endswith("]"))
        ):
            raise CommandError(f"{path}:{number}: unknown line {raw!r}")
        if keyword in entry or (keyword == "msgctxt" and "msgid" in entry):
            raise CommandError(f"{path}:{number}: put a blank line between entries")
        entry[keyword] = unquote(rest, path, number)
        section = keyword
    finish()
    return messages


def unquote(text, path, number):
    """'"Say \\"hi\\"\\n"' -> 'Say "hi"\\n'. PO strings use C escapes,
    which Python's string syntax reads the same way."""
    text = text.strip()
    if not (len(text) >= 2 and text[0] == text[-1] == '"'):
        raise CommandError(f"{path}:{number}: expected a quoted string, got {text!r}")
    try:
        return ast.literal_eval(text)
    except (ValueError, SyntaxError) as error:
        raise CommandError(f"{path}:{number}: bad string {text!r} ({error})")


def write_mo(messages, path):
    """Write the GNU .mo format: a header, two tables of (length, offset)
    pairs for the original and translated strings (sorted by original),
    then the strings themselves, each followed by a NUL byte."""
    keys = sorted(messages)
    originals = [key.encode("utf-8") for key in keys]
    translations = [messages[key].encode("utf-8") for key in keys]
    count = len(keys)
    header_size = 7 * 4
    table_size = count * 8
    data_start = header_size + 2 * table_size

    original_table, translation_table, data = [], [], b""
    for blob, table in [(b, original_table) for b in originals] + [
        (b, translation_table) for b in translations
    ]:
        table.append((len(blob), data_start + len(data)))
        data += blob + b"\x00"

    output = struct.pack(
        "<7I",
        0x950412DE,  # magic number (little-endian)
        0,  # file format revision
        count,
        header_size,  # where the original-strings table starts
        header_size + table_size,  # where the translations table starts
        0,  # no hash table
        data_start,
    )
    for length, offset in original_table + translation_table:
        output += struct.pack("<2I", length, offset)
    path.write_bytes(output + data)


class Command(BaseCommand):
    help = "Compile locale/*/LC_MESSAGES/*.po into .mo files (no GNU gettext needed)."

    def handle(self, *args, **options):
        po_files = sorted(
            po
            for locale_dir in settings.LOCALE_PATHS
            for po in Path(locale_dir).glob("*/LC_MESSAGES/*.po")
        )
        if not po_files:
            raise CommandError("No .po files found in LOCALE_PATHS.")
        for po in po_files:
            messages = read_po(po)
            if "" not in messages:
                raise CommandError(f'{po}: missing the header entry (msgid "").')
            mo = po.with_suffix(".mo")
            write_mo(messages, mo)
            self.stdout.write(f"{mo} ({len(messages) - 1} messages)")
