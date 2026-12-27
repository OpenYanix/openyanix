# SPDX-License-Identifier: GPL-3.0-only
"""Paths and persistent settings."""

import json
import os
import sys
from pathlib import Path

def platform_flags(real=sys.platform, debug=os.environ.get("DEBUG_OPTION", "")):
    """(windows, macos, linux). DEBUG_OPTION=WINDOWS or MAC_OS simulates that system."""
    name = {"WINDOWS": "win32", "MAC_OS": "darwin"}.get(debug.strip().upper(), real)
    return name == "win32", name == "darwin", name.startswith("linux")


WINDOWS, MACOS, LINUX = platform_flags()

PACKAGE_DIR = Path(__file__).resolve().parent
ASSETS = PACKAGE_DIR / "assets"
BUNDLED_LANGUAGES = PACKAGE_DIR / "languages"
DEFAULT_BLOG = "https://yanix-launcher.blogspot.com"

DEFAULTS = {
    "language": "en",
    "blog_url": DEFAULT_BLOG,
    "rpc": True,
    "custom_command": "",
    "game_exe": "",
    "wine_prefix": "",
    "gamemode": False,
    "fsr": False,
    "sandbox": True,
    "appcontainer": False,  # Windows, experimental
}


def warn(message):
    print(f"W: {message}", file=sys.stderr, flush=True)


def data_dir():
    if WINDOWS:
        base = os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local"
        return Path(base) / "yanixlauncher"
    return Path.home() / ".local" / "share" / "yanixlauncher"


def game_dir():
    return data_dir() / "game"


def wine_prefix(cfg):
    custom = cfg.get("wine_prefix")
    return Path(custom).expanduser().absolute() if custom else data_dir() / "wineprefix"


def game_exe(cfg):
    """The configured executable if it exists, else the downloaded one, else None."""
    for candidate in (cfg.get("game_exe"), game_dir() / "YandereSimulator.exe"):
        if candidate and Path(candidate).expanduser().is_file():
            return Path(candidate).expanduser().absolute()
    return None


def load():
    cfg = dict(DEFAULTS)
    try:
        stored = json.loads((data_dir() / "config.json").read_text(encoding="utf-8"))
        cfg.update({k: v for k, v in stored.items() if k in cfg and type(v) is type(cfg[k])})
    except FileNotFoundError:
        pass
    except (OSError, ValueError, AttributeError) as error:
        warn(f"could not read config.json, using defaults: {error}")
    return cfg


def save(cfg):
    path = data_dir() / "config.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(cfg, indent=2, ensure_ascii=False), encoding="utf-8")
    temp.replace(path)
