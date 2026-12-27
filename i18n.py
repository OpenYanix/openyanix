# SPDX-License-Identifier: GPL-3.0-only
"""Translations: user files in <data dir>/languages, bundled files as fallback."""

import json
import shutil

from . import config

_strings = {}


def _read(path):
    """Return the string entries of a language file, or {} if missing or broken."""
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        return {k: v for k, v in data.items() if isinstance(v, str)}
    except FileNotFoundError:
        return {}
    except (OSError, ValueError, AttributeError) as error:
        config.warn(f"ignoring broken language file {path}: {error}")
        return {}


def user_dir():
    return config.data_dir() / "languages"


def install_bundled():
    """Copy missing bundled files to the data dir, never overwriting."""
    try:
        user_dir().mkdir(parents=True, exist_ok=True)
        for source in config.BUNDLED_LANGUAGES.glob("*.json"):
            if not (user_dir() / source.name).exists():
                shutil.copyfile(source, user_dir() / source.name)
    except OSError as error:
        config.warn(f"could not install language files: {error}")


def available():
    """Map of language code to native name."""
    names = {}
    for folder in (config.BUNDLED_LANGUAGES, user_dir()):
        for path in sorted(folder.glob("*.json")):
            strings = _read(path)
            if strings:
                names[path.stem] = strings.get("_name") or names.get(path.stem) or path.stem
    return names


def load(code):
    _strings.clear()
    for path in (config.BUNDLED_LANGUAGES / "en.json",
                 config.BUNDLED_LANGUAGES / f"{code}.json",
                 user_dir() / f"{code}.json"):
        _strings.update(_read(path))


def tr(key, **values):
    text = _strings.get(key, key)
    if values:
        try:
            return text.format(**values)
        except (KeyError, IndexError, ValueError, AttributeError):
            # A user file with bad placeholders: show the raw text.
            return text
    return text
