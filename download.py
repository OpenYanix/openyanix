# SPDX-License-Identifier: GPL-3.0-only
"""Download and unpack the game without ever damaging an existing install."""

import shutil
import tempfile
import zipfile
from pathlib import Path

import requests

from . import USER_AGENT

GAME_URL = "https://yanderesimulator.com/dl/latest.zip"
MB = 1024 * 1024


class Cancelled(Exception):
    pass


def download_game(destination, report, cancelled, url=GAME_URL):
    """report(stage, done_bytes, total_bytes); cancelled() -> bool."""
    destination = Path(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    for stale in destination.parent.glob(".download-*"):
        shutil.rmtree(stale, ignore_errors=True)

    def check():
        if cancelled():
            raise Cancelled

    with tempfile.TemporaryDirectory(prefix=".download-", dir=destination.parent) as temp:
        temp = Path(temp)
        archive = temp / "game.zip"
        with requests.get(url, stream=True, timeout=(10, 30),
                          headers={"User-Agent": USER_AGENT}) as response:
            response.raise_for_status()
            total = int(response.headers.get("content-length") or 0)
            done = 0
            with open(archive, "wb") as out:
                for chunk in response.iter_content(256 * 1024):
                    check()
                    out.write(chunk)
                    done += len(chunk)
                    report("downloading", done, total)

        unpacked = temp / "unpacked"
        unpacked.mkdir()
        with zipfile.ZipFile(archive) as zf:  # extract() strips ".." and leading "/"
            total = sum(info.file_size for info in zf.infolist())
            done = 0
            for info in zf.infolist():
                check()
                zf.extract(info, unpacked)
                done += info.file_size
                report("extracting", done, total)
        archive.unlink()

        entries = list(unpacked.iterdir())
        if not entries:
            raise zipfile.BadZipFile("the archive is empty")
        root = entries[0] if len(entries) == 1 and entries[0].is_dir() else unpacked
        check()

        old = temp / "old"
        if destination.exists():
            destination.rename(old)
        try:
            root.rename(destination)
        except OSError:
            if old.exists():
                old.rename(destination)
            raise
