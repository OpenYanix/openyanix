# SPDX-License-Identifier: GPL-3.0-only
"""Startup: fonts, theme, main window, background checks."""

import shutil
import sys

from PyQt6.QtCore import QLibraryInfo, QTranslator
from PyQt6.QtGui import QColor, QFont, QFontDatabase, QIcon, QPalette
from PyQt6.QtWidgets import QApplication

from . import config, dxvk, i18n, launch, sandbox, ui, winsandbox
from .i18n import tr
# Importing the window loads QtWebEngine, which must happen before QApplication exists.
from .window import MainWindow

def startup(cfg, task):
    """Slow checks, run off the UI thread. No step may stop the launcher."""
    result = {"bwrap": None, "sandbox_problem": None, "warnings": []}

    def step(name, function):
        try:
            function()
        except Exception as error:
            config.warn(f"{name}: {error}")

    def check_sandbox():
        task.progress.emit("status_sandbox", -1, "")
        result["bwrap"], result["sandbox_problem"] = sandbox.probe()
        if result["sandbox_problem"]:
            config.warn("user namespace sandbox unavailable, the game will run without it "
                        "(bwrap missing or not allowed).")

    def check_system():
        task.progress.emit("status_system", -1, "")
        result["warnings"] = launch.system_warnings()

    def install_dxvk():
        if shutil.which("wine"):
            dxvk.install(config.wine_prefix(cfg),
                         lambda key, percent: task.progress.emit(key, percent, ""))

    if config.LINUX:
        step("sandbox check failed", check_sandbox)
        if result["bwrap"] is None:
            result["sandbox_problem"] = result["sandbox_problem"] or "sandbox_broken"
    elif config.WINDOWS:
        result["bwrap"], result["sandbox_problem"] = winsandbox.probe()
    step("system check failed", check_system)
    if config.LINUX:
        step("DXVK was not installed", install_dxvk)
    elif config.MACOS:
        config.warn("DXVK is skipped on macOS.")
    return result


def setup_application(argv):
    app = QApplication(argv)
    app.setApplicationName("OpenYanix")
    app.setDesktopFileName("openyanix")
    app.setQuitOnLastWindowClosed(False)
    app.setStyle("Fusion")
    for path in sorted((config.ASSETS / "fonts").glob("*.ttf")):
        if QFontDatabase.addApplicationFont(str(path)) < 0:
            config.warn(f"could not load font {path.name}")
    app.setFont(QFont("Jost", 11))
    palette = app.palette()  # Fusion draws check marks and dialogs from these
    for role, color in (("Window", "#ffdede"), ("Base", "#ffffff"), ("Text", "#3d0b18"),
                        ("WindowText", "#3d0b18"), ("ButtonText", "#3d0b18"),
                        ("Button", "#fff0f0"), ("Highlight", "#c2405c"),
                        ("HighlightedText", "#ffffff"), ("Accent", "#c2405c")):
        if hasattr(QPalette.ColorRole, role):
            palette.setColor(getattr(QPalette.ColorRole, role), QColor(color))
    app.setPalette(palette)
    try:
        style = (config.PACKAGE_DIR / "style.qss").read_text(encoding="utf-8")
        app.setStyleSheet(style.replace("@assets@", config.ASSETS.as_posix()))
    except OSError as error:
        config.warn(f"could not load the theme: {error}")
    app.setWindowIcon(QIcon(str(config.ASSETS / "icon.png")))
    return app


def main():
    if (config.WINDOWS, config.MACOS, config.LINUX) != config.platform_flags(debug=""):
        config.warn("DEBUG_OPTION is set, simulating another operating system.")
    if config.MACOS:
        print("W: You are running OpenYanix on a macOS system.", file=sys.stderr, flush=True)
    app = setup_application(sys.argv)
    try:
        config.data_dir().mkdir(parents=True, exist_ok=True)
    except OSError as error:
        config.warn(f"cannot create the data folder: {error}")
    i18n.install_bundled()
    cfg = config.load()
    language = cfg["language"] or "en"
    i18n.load(language)
    translator = QTranslator(app)  # Qt's own dialog strings, when installed
    if translator.load(f"qtbase_{language}",
                       QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath)):
        app.installTranslator(translator)

    window = MainWindow(cfg, language, app.windowIcon())
    window.set_starting(True)
    window.show()

    def finished(result):
        window.bwrap = result.get("bwrap")
        window.sandbox_problem = result.get("sandbox_problem")
        window.set_starting(False)
        if result.get("warnings"):
            ui.message(window, "\n\n".join(tr(k) for k in result["warnings"]))

    def failed(error):
        config.warn(f"startup checks failed: {error}")
        finished({"sandbox_problem": "sandbox_broken"})

    task = ui.Task(lambda t: startup(cfg, t), app)
    task.progress.connect(window.set_status)
    task.done.connect(finished)
    task.failed.connect(failed)
    task.start()
    return app.exec()
