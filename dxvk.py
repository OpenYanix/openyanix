# SPDX-License-Identifier: GPL-3.0-only
"""Install the latest DXVK into a Wine prefix (what `winetricks dxvk` does)."""

import hashlib
import os
import shutil
import subprocess
import tarfile
import tempfile
import time
from pathlib import Path

import requests

from . import USER_AGENT

API = "https://api.github.com/repos/doitsujin/dxvk/releases/latest"
DLLS = ("dxgi", "d3d8", "d3d9", "d3d10core", "d3d11")
MARKER = ".openyanix-dxvk"
TIMEOUT = (5, 15)
DOWNLOAD_DEADLINE = 300


class DxvkError(Exception):
    pass


def installed_version(prefix):
    try:
        return (Path(prefix) / MARKER).read_text(encoding="utf-8").strip()
    except OSError:
        return None


def latest_release(session):
    """Return (version, asset url, sha256 or None)."""
    response = session.get(API, timeout=TIMEOUT)
    response.raise_for_status()
    release = response.json()
    version = release["tag_name"].removeprefix("v")
    for asset in release["assets"]:
        if asset["name"] == f"dxvk-{version}.tar.gz":
            digest = asset.get("digest") or ""
            sha = digest.removeprefix("sha256:") if digest.startswith("sha256:") else None
            return version, asset["browser_download_url"], sha
    raise DxvkError(f"release {version} has no dxvk-{version}.tar.gz")


def _download(session, url, target, sha256, report):
    digest = hashlib.sha256()
    deadline = time.monotonic() + DOWNLOAD_DEADLINE
    with session.get(url, stream=True, timeout=TIMEOUT) as response:
        response.raise_for_status()
        total = int(response.headers.get("content-length") or 0)
        done = 0
        with open(target, "wb") as out:
            for chunk in response.iter_content(65536):
                out.write(chunk)
                digest.update(chunk)
                done += len(chunk)
                report("dxvk_downloading", min(100, done * 100 // total) if total else 0)
                if time.monotonic() > deadline:
                    raise DxvkError("download took too long")
    if sha256 and digest.hexdigest().lower() != sha256.lower():
        raise DxvkError("checksum mismatch, refusing to install")


def _wine(prefix, args, timeout):
    env = dict(os.environ, WINEPREFIX=str(prefix), WINEDEBUG="-all")
    env["WINEDLLOVERRIDES"] = "mscoree,mshtml="  # no Mono/Gecko popups
    # No pipes: wineserver would inherit them and keep us waiting.
    subprocess.run(args, env=env, check=True, timeout=timeout, stdin=subprocess.DEVNULL,
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def install(prefix, report=lambda key, percent: None, session=None):
    """Install the latest DXVK unless present. Returns the version."""
    prefix = Path(prefix)
    if session is None:
        session = requests.Session()
        session.headers["User-Agent"] = USER_AGENT
    report("dxvk_checking", -1)
    version, url, sha256 = latest_release(session)
    if installed_version(prefix) == version:
        return version

    with tempfile.TemporaryDirectory(prefix="openyanix-dxvk-") as temp:
        archive = Path(temp) / "dxvk.tar.gz"
        _download(session, url, archive, sha256, report)
        with tarfile.open(archive) as tar:
            tar.extractall(temp, filter="data")
        source = Path(temp) / f"dxvk-{version}"
        missing = [f"{arch}/{dll}.dll" for arch in ("x32", "x64") for dll in DLLS
                   if not (source / arch / f"{dll}.dll").is_file()]
        if missing:
            raise DxvkError(f"archive lacks {', '.join(missing)}")

        if not (prefix / "system.reg").is_file():
            report("dxvk_prefix", -1)
            prefix.mkdir(parents=True, exist_ok=True)
            _wine(prefix, ["wineboot", "-u"], 300)
            _wine(prefix, ["wineserver", "-w"], 120)

        report("dxvk_installing", -1)
        windows = prefix / "drive_c" / "windows"
        if not (windows / "system32").is_dir():
            raise DxvkError(f"{prefix} is not a usable Wine prefix")
        if (windows / "syswow64").is_dir():
            targets = {"x64": windows / "system32", "x32": windows / "syswow64"}
        else:
            targets = {"x32": windows / "system32"}
        (prefix / MARKER).unlink(missing_ok=True)
        for arch, folder in targets.items():
            for dll in DLLS:
                target = folder / f"{dll}.dll"
                target.unlink(missing_ok=True)  # never write through a symlink
                shutil.copyfile(source / arch / target.name, target)
        for dll in DLLS:
            _wine(prefix, ["wine", "reg", "add", r"HKCU\Software\Wine\DllOverrides",
                           "/v", dll, "/d", "native", "/f"], 120)
        _wine(prefix, ["wineserver", "-w"], 120)

    (prefix / MARKER).write_text(version + "\n", encoding="utf-8")
    return version
