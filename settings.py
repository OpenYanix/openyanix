# SPDX-License-Identifier: GPL-3.0-only
"""The settings dialog."""

import shutil

from PyQt6.QtWidgets import (QCheckBox, QComboBox, QDialog, QFormLayout, QHBoxLayout,
                             QLabel, QLineEdit, QPushButton, QTabWidget, QVBoxLayout, QWidget)

from . import config, dxvk, i18n, launch, ui
from .i18n import tr


class SettingsDialog(QDialog):
    def __init__(self, window):
        super().__init__(window)
        self.window = window
        self.cfg = window.cfg
        self.texts = []  # (setter, key) for retranslation
        self.resize(720, 540)

        self.tabs = QTabWidget()
        general = QWidget()
        form = QFormLayout(general)
        self.language = QComboBox()
        for code, name in i18n.available().items():
            self.language.addItem(name, code)
        self.language.setCurrentIndex(max(0, self.language.findData(window.language)))
        form.addRow(self._label("language"), self.language)
        self.tabs.addTab(general, "")

        advanced = QWidget()
        form = QFormLayout(advanced)
        self.blog = QLineEdit(self.cfg["blog_url"])
        form.addRow(self._label("blog_url"), self.blog)
        self.rpc = self._check("rpc")
        form.addRow(self.rpc)
        self.command = QLineEdit(self.cfg["custom_command"])
        self.command.setPlaceholderText("mangohud %exec%")
        form.addRow(self._label("custom_command"), self.command)
        hint = self._label("custom_command_hint")
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        form.addRow("", hint)
        self.exe = QLineEdit(self.cfg["game_exe"])
        form.addRow(self._label("game_exe"), self._with_browse(self.exe, self._pick_exe))
        form.addRow("", self._button("open_game_folder", self._open_game_folder))

        if not config.WINDOWS:
            self.prefix = QLineEdit(self.cfg["wine_prefix"])
            self.prefix.setPlaceholderText(str(config.data_dir() / "wineprefix"))
            form.addRow(self._label("wine_prefix"),
                        self._with_browse(self.prefix, self._pick_prefix))
        if config.LINUX:
            self.dxvk_button = self._button("install_dxvk", self._install_dxvk)
            self.dxvk_button.setEnabled(not (window.starting or window.game_running()))
            form.addRow("", self.dxvk_button)
            self.gamemode = self._check("gamemode")
            self.fsr = self._check("fsr")
            self.sandbox = self._check("sandbox")
            for box in (self.gamemode, self.fsr, self.sandbox):
                form.addRow(box)
            if window.sandbox_problem:
                self.sandbox.setChecked(False)
                self.sandbox.setEnabled(False)
                reason = self._label(window.sandbox_problem)
            else:
                reason = self._label("sandbox_gamemode_note")
            reason.setObjectName("hint")
            reason.setWordWrap(True)
            form.addRow(reason)
        elif config.WINDOWS:
            self.appcontainer = self._check("appcontainer")
            form.addRow(self.appcontainer)
            if window.sandbox_problem:
                self.appcontainer.setChecked(False)
                self.appcontainer.setEnabled(False)
            reason = self._label(window.sandbox_problem or "appcontainer_note")
            reason.setObjectName("hint")
            reason.setWordWrap(True)
            form.addRow(reason)
        elif config.MACOS:
            self.dxvk_button = self._button("install_dxvk", lambda: (
                config.warn("DXVK is skipped on macOS."), ui.info(self, tr("dxvk_macos"))))
            form.addRow("", self.dxvk_button)
        self.tabs.addTab(advanced, "")

        buttons = QHBoxLayout()
        buttons.addStretch()
        buttons.addWidget(self._button("apply", self.apply))
        buttons.addWidget(self._button("close", self.reject))
        layout = QVBoxLayout(self)
        layout.addWidget(self.tabs)
        layout.addLayout(buttons)
        self.retranslate()

    # -- widgets -------------------------------------------------------------
    def _translated(self, widget, key):
        self.texts.append((widget.setText, key))
        return widget

    def _label(self, key):
        return self._translated(QLabel(), key)

    def _button(self, key, slot):
        button = self._translated(QPushButton(), key)
        button.setAutoDefault(False)
        button.clicked.connect(lambda: slot())
        return button

    def _check(self, key):
        box = self._translated(QCheckBox(), key)
        box.setChecked(self.cfg[key])
        return box

    def _with_browse(self, edit, slot):
        row = QWidget()
        layout = QHBoxLayout(row)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(edit)
        layout.addWidget(self._button("browse", slot))
        return row

    def retranslate(self):
        self.setWindowTitle(tr("settings"))
        self.tabs.setTabText(0, tr("general"))
        self.tabs.setTabText(1, tr("advanced"))
        for setter, key in self.texts:
            setter(tr(key))

    # -- actions -------------------------------------------------------------
    def _pick_exe(self):
        path = ui.pick(self, tr("game_exe"), self.exe.text() or str(config.data_dir()),
                       name_filter="*.exe")
        if path:
            self.exe.setText(path)

    def _pick_prefix(self):
        path = ui.pick(self, tr("wine_prefix"),
                       self.prefix.text() or str(config.data_dir()), directory=True)
        if path:
            self.prefix.setText(path)

    def _open_game_folder(self):
        exe = config.game_exe({"game_exe": self.exe.text()})
        folder = exe.parent if exe else config.game_dir()
        folder.mkdir(parents=True, exist_ok=True)
        ui.open_folder(folder)

    def _install_dxvk(self):
        if not shutil.which("wine"):
            ui.message(self, tr("error_no_wine"))
            return
        prefix = config.wine_prefix({"wine_prefix": self.prefix.text().strip()})

        def work(task):
            return dxvk.install(prefix, lambda key, pct: task.progress.emit(key, pct, ""))

        task = ui.Task(work, self)
        progress = ui.Progress(self, tr("dxvk_checking"))

        def update(key, percent, _detail):
            progress.setLabelText(tr(key))
            progress.setMaximum(100 if percent >= 0 else 0)
            if percent >= 0:
                progress.setValue(percent)

        def done(version):
            progress.finish()
            ui.info(self, tr("dxvk_done", version=version))

        def failed(error):
            progress.finish()
            config.warn(f"DXVK installation failed: {error}")
            ui.message(self, tr("dxvk_failed", error=error))

        task.progress.connect(update)
        task.done.connect(done)
        task.failed.connect(failed)
        task.start()

    def apply(self):
        try:
            launch.split_command(self.command.text())
        except ValueError as error:
            ui.message(self, tr("error_command", error=error))
            return
        cfg = self.cfg
        cfg["language"] = self.language.currentData()
        cfg["blog_url"] = self.blog.text().strip() or config.DEFAULT_BLOG
        cfg["rpc"] = self.rpc.isChecked()
        cfg["custom_command"] = self.command.text().strip()
        cfg["game_exe"] = self.exe.text().strip()
        if not config.WINDOWS:
            cfg["wine_prefix"] = self.prefix.text().strip()
        if config.LINUX:
            cfg["gamemode"] = self.gamemode.isChecked()
            cfg["fsr"] = self.fsr.isChecked()
            if not self.window.sandbox_problem:  # keep the preference otherwise
                cfg["sandbox"] = self.sandbox.isChecked()
        if config.WINDOWS and not self.window.sandbox_problem:
            cfg["appcontainer"] = self.appcontainer.isChecked()
        try:
            config.save(cfg)
        except OSError as error:
            ui.message(self, tr("error_save", error=error))
        self.window.apply_settings()
        self.retranslate()
