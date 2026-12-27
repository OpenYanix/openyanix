# SPDX-License-Identifier: GPL-3.0-only
"""Bubblewrap command building. build() only inspects the file system through `fs`."""

import glob
import os
import re
import shutil
import subprocess
from pathlib import PurePosixPath

# Wait for wineserver before the sandbox dies, or the registry would not be saved.
_WAIT_WINE = ('"$@"; status=$?; command -v wineserver >/dev/null && wineserver -w; '
              'exit $status')


class UnsafeBind(ValueError):
    """A writable folder would expose the user's home."""


class HostFS:
    exists = staticmethod(os.path.exists)
    islink = staticmethod(os.path.islink)
    readlink = staticmethod(os.readlink)
    realpath = staticmethod(os.path.realpath)
    glob = staticmethod(glob.glob)


def build(command, writable, env, fs=HostFS, bwrap="bwrap"):
    """Return the argv running `command` in a user namespace.

    `writable` are the only host folders the program may modify.
    """
    home = PurePosixPath(env.get("HOME") or "/nonexistent")
    real_home = PurePosixPath(fs.realpath(str(home)))
    for folder in writable:
        real = PurePosixPath(fs.realpath(str(folder)))
        if real == real_home or real in real_home.parents:
            raise UnsafeBind(str(folder))

    args = [bwrap, "--unshare-user", "--unshare-pid", "--unshare-ipc", "--unshare-uts",
            "--die-with-parent", "--new-session"]

    def bind(path, kind="--ro-bind"):
        if fs.exists(path):
            args.extend([kind, path, path])

    bind("/usr")
    for path in ("/bin", "/sbin", "/lib", "/lib32", "/lib64", "/libx32"):
        if fs.islink(path):
            args.extend(["--symlink", fs.readlink(path), path])
        else:
            bind(path)
    for path in ("/etc", "/opt", "/sys", "/var/cache/fontconfig"):
        bind(path)
    resolv = fs.realpath("/etc/resolv.conf")
    if not resolv.startswith("/etc/"):
        bind(resolv)

    args.extend(["--proc", "/proc", "--dev", "/dev"])
    for device in ["/dev/dri", "/dev/snd", *sorted(fs.glob("/dev/nvidia*"))]:
        bind(device, "--dev-bind")
    args.extend(["--tmpfs", "/tmp", "--tmpfs", str(home)])

    runtime = env.get("XDG_RUNTIME_DIR", "")
    if runtime:
        args.extend(["--perms", "0700", "--tmpfs", runtime])
        wayland = env.get("WAYLAND_DISPLAY", "")
        if wayland:
            bind(os.path.join(runtime, wayland))
        bind(f"{runtime}/pipewire-0")
        bind(f"{runtime}/pulse")
    pulse = env.get("PULSE_SERVER", "")
    if pulse.startswith("unix:"):
        bind(pulse[5:])
    bind(str(home / ".config/pulse/cookie"))

    display = re.match(r"(?:unix)?:(\d+)", env.get("DISPLAY", ""))
    if display:
        bind(f"/tmp/.X11-unix/X{display[1]}")
        xauthority = env.get("XAUTHORITY") or str(home / ".Xauthority")
        if fs.exists(xauthority):
            bind(xauthority)
            args.extend(["--setenv", "XAUTHORITY", xauthority])

    for folder in writable:
        args.extend(["--bind", str(folder), str(folder)])
    args.extend(["--setenv", "HOME", str(home),
                 "--unsetenv", "DBUS_SESSION_BUS_ADDRESS", "--unsetenv", "SSH_AUTH_SOCK",
                 "--chdir", str(writable[0] if writable else home),
                 "--", "/bin/sh", "-c", _WAIT_WINE, "sh", *command])
    return args


def probe():
    """Return (bwrap path, None) if the sandbox works, else (None, reason key)."""
    bwrap = shutil.which("bwrap")
    if not bwrap:
        return None, "sandbox_no_bwrap"
    try:
        result = subprocess.run(build(["true"], [], dict(os.environ), bwrap=bwrap),
                                stdin=subprocess.DEVNULL, capture_output=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return None, "sandbox_broken"
    return (bwrap, None) if result.returncode == 0 else (None, "sandbox_broken")
