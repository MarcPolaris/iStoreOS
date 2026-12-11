#!/usr/bin/env python3
"""Check that the integration's translation files stay in sync.

``strings.json`` is the English source of truth (it is what Home Assistant
validates against and what translation platforms consume), so:

* ``translations/en.json`` must be identical to it, key for key and value
  for value;
* every other locale must have exactly the same keys, with matching
  ``{placeholder}`` names, and no empty strings;
* every entity name must be a ``{"name": ...}`` object (HA 2026.12 format).

Exit code is 1 when a real error is found, 0 otherwise. Warnings never
fail the run: a locale lagging behind is expected, a broken shape is not.
"""

from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

COMPONENT = Path(__file__).resolve().parent.parent / "custom_components" / "istoreos_router"
BASE = COMPONENT / "strings.json"
EN = COMPONENT / "translations" / "en.json"
TRANSLATIONS = COMPONENT / "translations"

PLACEHOLDER = re.compile(r"{(\w+)}")


def load(path: Path) -> dict:
    with path.open(encoding="utf-8") as handle:
        return json.load(handle)


def flatten(node: object, prefix: str = "") -> dict[str, str]:
    """Flatten nested translation dicts into {dotted.path: value}."""
    out: dict[str, str] = {}
    if isinstance(node, dict):
        for key, value in node.items():
            child = f"{prefix}.{key}" if prefix else key
            if isinstance(value, (dict, list)):
                out.update(flatten(value, child))
            else:
                out[child] = value
    elif isinstance(node, list):
        for index, value in enumerate(node):
            out.update(flatten(value, f"{prefix}[{index}]"))
    return out


def placeholders(text: str) -> set[str]:
    return set(PLACEHOLDER.findall(str(text)))


def check_entity_shape(node: dict, path: str, errors: list[str]) -> None:
    """Entity names must be {"name": ...} objects, not bare strings."""
    entity = node.get("entity")
    if not isinstance(entity, dict):
        return
    for platform, keys in entity.items():
        if not isinstance(keys, dict):
            continue
        for key, value in keys.items():
            where = f"entity.{platform}.{key}"
            if not isinstance(value, dict):
                errors.append(
                    f"{path}: {where} is a bare {type(value).__name__}; "
                    'HA 2026.12 requires {{"name": ...}}'
                )
            elif "name" not in value:
                errors.append(f"{path}: {where} has no 'name' field")


def main() -> int:
    if not BASE.is_file():
        print(f"missing {BASE}", file=sys.stderr)
        return 1

    base_raw = load(BASE)
    base = flatten(base_raw)
    errors: list[str] = []
    notes: list[str] = []

    print("Translation parity")
    print(f"  source: {BASE.relative_to(COMPONENT.parent.parent)} ({len(base)} strings)")

    check_entity_shape(base_raw, "strings.json", errors)

    locales = sorted(
        p for p in TRANSLATIONS.glob("*.json") if p.name != "en.json"
    )

    for path in [EN, *locales]:
        if not path.is_file():
            errors.append(f"{path.name}: file is missing")
            continue

        raw = load(path)
        flat = flatten(raw)
        name = path.name
        print(f"\n[{name}] {len(flat)} strings")
        check_entity_shape(raw, name, errors)

        missing = sorted(set(base) - set(flat))
        extra = sorted(set(flat) - set(base))
        if missing:
            errors.append(f"{name}: {len(missing)} missing key(s): {', '.join(missing[:8])}"
                          + (" ..." if len(missing) > 8 else ""))
        if extra:
            errors.append(f"{name}: {len(extra)} unexpected key(s): {', '.join(extra[:8])}"
                          + (" ..." if len(extra) > 8 else ""))

        # strings.json is the English source, so en.json must match it exactly
        if path is EN:
            mismatched = sorted(
                key for key in set(base) & set(flat) if base[key] != flat[key]
            )
            for key in mismatched:
                errors.append(
                    f"{name}: {key} differs from strings.json "
                    f"({base[key]!r} vs {flat[key]!r})"
                )
        else:
            untranslated = sorted(
                key
                for key in set(base) & set(flat)
                if isinstance(flat[key], str)
                and flat[key]
                and flat[key] == base[key]
                and isinstance(base[key], str)
                and len(base[key]) > 3
            )
            if untranslated:
                notes.append(
                    f"{name}: {len(untranslated)} value(s) identical to the English "
                    "source (expected for proper nouns such as SSID / IPv6 / MU-MIMO): "
                    + ", ".join(untranslated[:5])
                    + (" ..." if len(untranslated) > 5 else "")
                )

        for key in set(base) & set(flat):
            want = placeholders(base[key])
            got = placeholders(flat[key])
            if want != got:
                errors.append(
                    f"{name}: {key} placeholders {sorted(got)} != {sorted(want)}"
                )
            if isinstance(flat[key], str) and not flat[key].strip():
                errors.append(f"{name}: {key} is empty")

    for note in notes:
        print(f"  note: {note}")

    if errors:
        print(f"\n{len(errors)} error(s):")
        for error in errors:
            print(f"  - {error}")
            if "GITHUB_ACTIONS" in os.environ:
                print(f"::error::{error}")
        return 1

    print("\nAll translation files are in sync.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
