# SPDX-License-Identifier: GPL-3.0-only
"""Game command building and the system checks around it."""

import os
import re
import shlex
import shutil
import subprocess

from . import config

EXEC_TOKEN = "%exec%"


def split_command(text, windows=config.WINDOWS):
    """Shell-like splitting. Raises ValueError on unbalanced quotes."""
    if not windows:
        return shlex.split(text)
    # Non-POSIX mode keeps backslashes in Windows paths.
    return [t[1:-1] if len(t) > 1 and t[0] == t[-1] and t[0] in "\"'" else t
            for t in shlex.split(text, posix=False)]


def apply_custom(custom, game_command, windows=config.WINDOWS):
    """Return the final argv. `game_command` is only called if it is needed."""
    tokens = split_command(custom, windows)
    if not tokens:
        return game_command()
    if EXEC_TOKEN not in tokens:
        return tokens
    full = game_command()
    return [part for t in tokens for part in (full if t == EXEC_TOKEN else [t])]


class MissingGame(Exception):
    pass


class MissingWine(Exception):
    pass


def game_command(cfg, exe, windows=config.WINDOWS, which=shutil.which):
    if exe is None:
        raise MissingGame
    if windows:
        return [str(exe)]
    wine = which("wine")
    if not wine:
        raise MissingWine
    command = [wine, str(exe)]
    gamemode = cfg.get("gamemode") and which("gamemoderun")
    return [gamemode, *command] if gamemode else command


def game_env(cfg, windows=config.WINDOWS):
    env = dict(os.environ)
    if not windows:
        env["WINEPREFIX"] = str(config.wine_prefix(cfg))
        if cfg.get("fsr"):
            env["WINE_FULLSCREEN_FSR"] = "1"
    return env


def _output(command):
    try:
        return subprocess.run(command, capture_output=True, text=True, errors="replace",
                              stdin=subprocess.DEVNULL, timeout=10).stdout
    except (OSError, subprocess.SubprocessError):
        return ""


def parse_wine_major(text):
    match = re.search(r"wine-(\d+)", text)
    return int(match[1]) if match else None


def system_warnings():
    """Translation keys of problems worth telling the user about."""
    found = []
    if config.WINDOWS:
        return found
    if shutil.which("wine"):
        major = parse_wine_major(_output(["wine", "--version"]))
        if major is not None and major < 8:
            found.append("warn_old_wine")
    if config.LINUX and shutil.which("glxinfo"):
        if re.search(r"llvmpipe|softpipe", _output(["glxinfo", "-B"]), re.I):
            found.append("warn_no_3d")
    return found
