# SPDX-License-Identifier: GPL-3.0-only
"""The main window: blog view, action buttons, tray icon and game process."""

import shutil
import subprocess

from PyQt6.QtCore import Qt, QTimer, QUrl
from PyQt6.QtGui import QAction
from PyQt6.QtWidgets import (QApplication, QHBoxLayout, QLabel, QMainWindow, QMenu,
                             QPushButton, QSystemTrayIcon, QVBoxLayout, QWidget)

from . import USER_AGENT, VERSION, config, download, i18n, launch, sandbox, ui, winsandbox
from .i18n import tr
from .rpc import Presence
from .settings import SettingsDialog

try:
    from PyQt6.QtWebEngineCore import (QWebEngineLoadingInfo, QWebEnginePage,
                                       QWebEngineProfile)
    from PyQt6.QtWebEngineWidgets import QWebEngineView
except ImportError:
    QWebEngineView = None

SUPPORT_URL = "https://github.com/OpenYanix/openyanix/issues"
DISCORD_URL = "https://discord.gg/UeNSdVyBH7"
CREDITS = """OpenYanix by Hludwig Grunwil
Based on the idea of Yanix Launcher by NikoYandere/DT
(basically me but ehh who cares?)
Yanix Launcher's Credits:
Volunteers: Ayovizzion, Ashxlek
Supporters: Akashiraii, SlayAllDay2, Sara-chan
OpenYanix is an Reverse Engineering Project by OpenYanix Organization"""


def normalize_url(text):
    url = QUrl.fromUserInput(text.strip())
    return url if url.scheme() in ("http", "https") else QUrl(config.DEFAULT_BLOG)


def make_web_view(parent):
    if QWebEngineView is None:
        return None

    class Page(QWebEnginePage):
        def createWindow(self, _type):
            # Links that want a new window go to the system browser.
            popup = QWebEnginePage(self.profile(), self)
            popup.urlChanged.connect(lambda url: (ui.open_url(url), popup.deleteLater()))
            return popup

    QWebEngineProfile.defaultProfile().setHttpUserAgent(USER_AGENT)
    view = QWebEngineView(parent)
    view.setPage(Page(QWebEngineProfile.defaultProfile(), view))
    return view


class MainWindow(QMainWindow):
    def __init__(self, cfg, language, icon, bwrap=None, sandbox_problem=None):
        super().__init__()
        self.cfg = cfg
        self.language = language
        self.bwrap = bwrap
        self.sandbox_problem = sandbox_problem
        self.process = None
        self.starting = False
        self.status = ""
        self.blog_url = None
        self.presence = Presence()
        self.setWindowTitle("OpenYanix")
        self.setWindowIcon(icon)
        self.resize(1100, 650)

        central = QWidget()
        central.setObjectName("central")
        layout = QVBoxLayout(central)
        self.web = make_web_view(central)
        if self.web:
            self.web.page().loadingChanged.connect(self._loading_changed)
            layout.addWidget(self.web, 1)
        else:
            self.web_label = QLabel(alignment=Qt.AlignmentFlag.AlignCenter)
            self.web_label.setObjectName("webFallback")
            self.web_label.setWordWrap(True)
            layout.addWidget(self.web_label, 1)

        bar = QHBoxLayout()
        self.buttons = {}
        actions = [("play", self.play), ("settings", self.open_settings),
                   ("download_game", self.download_game), ("winetricks", self.winetricks),
                   ("support", lambda: ui.open_url(SUPPORT_URL)),
                   ("discord", lambda: ui.open_url(DISCORD_URL)), ("credits", self.credits)]
        for key, slot in actions:
            if key == "winetricks" and config.WINDOWS:
                continue
            button = QPushButton()
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.clicked.connect(lambda _=False, slot=slot: slot())
            bar.addWidget(button, 2 if key == "play" else 1)
            self.buttons[key] = button
        self.buttons["play"].setObjectName("play")
        layout.addLayout(bar)
        self.version = QLabel(alignment=Qt.AlignmentFlag.AlignCenter)
        self.version.setObjectName("version")
        layout.addWidget(self.version)
        self.setCentralWidget(central)

        self.tray = QSystemTrayIcon(icon, self)
        menu = QMenu(self)
        self.show_action = QAction(self)
        self.show_action.triggered.connect(self.restore)
        self.exit_action = QAction(self)
        self.exit_action.triggered.connect(QApplication.quit)
        menu.addAction(self.show_action)
        menu.addAction(self.exit_action)
        self.tray.setContextMenu(menu)
        self.tray.activated.connect(
            lambda reason: reason == QSystemTrayIcon.ActivationReason.Trigger and self.restore())
        self.tray.show()

        self.timer = QTimer(self, interval=500)
        self.timer.timeout.connect(self._poll_game)
        self.apply_settings()

    # -- appearance ----------------------------------------------------------
    def apply_settings(self):
        self.language = self.cfg["language"] or self.language
        i18n.load(self.language)
        for key, button in self.buttons.items():
            button.setText(tr(key))
        self._update_version()
        self.show_action.setText(tr("show"))
        self.exit_action.setText(tr("exit"))
        url = normalize_url(self.cfg["blog_url"])
        if self.web:
            if url != self.blog_url:
                self.web.setUrl(url)
        else:
            self.web_label.setText(tr("no_webengine", url=url.toString()))
        self.blog_url = url
        self._update_presence()

    def _update_version(self):
        text = tr("welcome", version=VERSION)
        self.version.setText(f"{text} — {self.status}" if self.status else text)

    def set_status(self, key, percent=-1, _detail=""):
        self.status = tr(key) + (f" {percent}%" if percent >= 0 else "")
        self._update_version()

    def set_starting(self, starting):
        """Hold back anything that uses the Wine prefix while startup runs."""
        self.starting = starting
        self.status = tr("loading") if starting else ""
        self._update_version()
        for key in ("play", "winetricks"):
            if key in self.buttons:
                self.buttons[key].setEnabled(not starting)

    def _loading_changed(self, info):
        # "Failed" only: a load replaced by a newer one is reported as "stopped".
        if info.status() != QWebEngineLoadingInfo.LoadStatus.LoadFailedStatus:
            return
        self.blog_url = None  # retry on the next Apply
        self.web.setHtml(
            "<body style='background:#ffe3e3;color:#4a0f1e;font-family:Jost,sans-serif;"
            "display:flex;align-items:center;justify-content:center;height:90vh'>"
            f"<h2>{tr('page_failed')}</h2></body>")

    def _update_presence(self):
        state = tr("rpc_playing" if self.game_running() else "rpc_launcher")
        self.presence.set(state if self.cfg["rpc"] else None)

    def restore(self):
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def closeEvent(self, event):
        event.accept()
        QApplication.quit()

    # -- actions -------------------------------------------------------------
    def open_settings(self):
        SettingsDialog(self).exec()

    def credits(self):
        ui.info(self, CREDITS)

    def winetricks(self):
        tool = shutil.which("winetricks")
        if not tool:
            ui.message(self, tr("error_no_winetricks"))
            return
        try:
            subprocess.Popen([tool], env=launch.game_env(self.cfg))
        except OSError as error:
            ui.message(self, tr("error_launch", error=error))

    def game_running(self):
        return self.process is not None

    def build_launch(self):
        """Return (argv, env, cwd) for the game, sandbox included."""
        cfg = self.cfg
        exe = config.game_exe(cfg)
        command = launch.apply_custom(cfg["custom_command"],
                                      lambda: launch.game_command(cfg, exe))
        env = launch.game_env(cfg)
        cwd = exe.parent if exe else config.game_dir()
        cwd.mkdir(parents=True, exist_ok=True)
        if config.LINUX and self.bwrap and cfg["sandbox"]:
            prefix = config.wine_prefix(cfg)
            prefix.mkdir(parents=True, exist_ok=True)
            command = sandbox.build(command, [cwd, prefix], env, bwrap=self.bwrap)
        return command, env, cwd

    def play(self):
        if self.starting or self.game_running():
            return
        try:
            command, env, cwd = self.build_launch()
            if config.WINDOWS and self.bwrap and self.cfg["appcontainer"]:
                self.process = winsandbox.spawn(command, cwd)
            else:
                self.process = subprocess.Popen(command, env=env, cwd=cwd)
        except launch.MissingGame:
            ui.message(self, tr("error_no_game"))
        except launch.MissingWine:
            ui.message(self, tr("error_no_wine"))
        except (sandbox.UnsafeBind, winsandbox.UnsafeFolder) as error:
            ui.message(self, tr("error_unsafe_folder", folder=error))
        except (OSError, ValueError) as error:
            ui.message(self, tr("error_launch", error=error))
        else:
            self._set_busy(True)
            self.timer.start()
            self._update_presence()
            if self.tray.isSystemTrayAvailable():
                self.hide()
            else:
                self.showMinimized()

    def _set_busy(self, busy):
        for key in ("play", "download_game", "winetricks"):
            if key in self.buttons:
                self.buttons[key].setEnabled(not busy)

    def _poll_game(self):
        status = self.process.poll()
        if status is None:
            return
        self.timer.stop()
        self.process = None
        self._set_busy(False)
        self._update_presence()
        self.restore()
        if status:
            config.warn(f"the game exited with status {status}")

    def download_game(self):
        if not ui.ask(self, tr("download_confirm")):
            return
        target = config.game_dir()
        if target.is_dir() and any(target.iterdir()) and not ui.ask(self, tr("download_replace")):
            return

        def work(task):
            last = [None]

            def report(stage, done, total):
                percent = min(100, done * 100 // total) if total else -1
                detail = f"{done // download.MB} / {total // download.MB} MB" if total \
                    else f"{done // download.MB} MB"
                if (stage, percent, detail) != last[0]:  # do not flood the UI
                    last[0] = (stage, percent, detail)
                    task.progress.emit(stage, percent, detail)

            download.download_game(target, report, task.cancel.is_set)

        task = ui.Task(work, self)
        progress = ui.Progress(self, tr("downloading"), task)
        self.progress = progress

        def update(stage, percent, detail):
            if task.cancel.is_set():
                return
            progress.setLabelText(f"{tr(stage)}\n{detail}")
            progress.setMaximum(100 if percent >= 0 else 0)
            if percent >= 0:
                progress.setValue(percent)

        def done(_):
            progress.finish()
            ui.info(self, tr("download_done"))

        def failed(error):
            progress.finish()
            if not isinstance(error, download.Cancelled):
                config.warn(f"game download failed: {error}")
                ui.message(self, tr("download_failed", error=error))

        task.progress.connect(update)
        task.done.connect(done)
        task.failed.connect(failed)
        task.start()
