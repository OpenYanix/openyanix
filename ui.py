# SPDX-License-Identifier: GPL-3.0-only
"""Small widgets and helpers shared by the windows."""

import threading

from PyQt6.QtCore import QObject, Qt, QUrl, pyqtSignal
from PyQt6.QtGui import QDesktopServices
from PyQt6.QtWidgets import QFileDialog, QMessageBox, QProgressDialog

from .i18n import tr


class Task(QObject):
    """Run fn(task) on a daemon thread; signals are delivered on the UI thread."""

    progress = pyqtSignal(str, int, str)  # message key, percent (-1: unknown), detail
    done = pyqtSignal(object)
    failed = pyqtSignal(object)

    def __init__(self, fn, parent=None):
        super().__init__(parent)
        self.fn = fn
        self.cancel = threading.Event()

    def start(self):
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self):
        try:
            result = self.fn(self)
        except Exception as error:
            self.failed.emit(error)
        else:
            self.done.emit(result)


class Progress(QProgressDialog):
    """Modal progress that only closes when the work ends, even after Cancel."""

    def __init__(self, parent, label, task=None):
        super().__init__(label, tr("cancel") if task else None, 0, 0, parent)
        self.task = task
        self.finished_work = False
        self.setWindowTitle("OpenYanix")
        self.setWindowModality(Qt.WindowModality.WindowModal)
        self.setAutoClose(False)
        self.setAutoReset(False)
        self.setMinimumDuration(0)
        self.setMinimumWidth(420)
        if task:
            self.canceled.disconnect()
            self.canceled.connect(self.reject)
        else:
            self.setCancelButton(None)
        self.show()

    def reject(self):
        if self.task:
            self.task.cancel.set()
            self.setLabelText(tr("cancelling"))

    def closeEvent(self, event):
        if self.finished_work:
            event.accept()
        else:
            event.ignore()
            self.reject()

    def finish(self):
        self.finished_work = True
        self.close()
        self.deleteLater()


def message(parent, text, icon=QMessageBox.Icon.Warning):
    box = QMessageBox(icon, "OpenYanix", text, parent=parent)
    box.setTextFormat(Qt.TextFormat.PlainText)
    box.addButton(tr("ok"), QMessageBox.ButtonRole.AcceptRole)
    box.exec()


def info(parent, text):
    message(parent, text, QMessageBox.Icon.Information)


def ask(parent, text):
    box = QMessageBox(QMessageBox.Icon.Question, "OpenYanix", text, parent=parent)
    yes = box.addButton(tr("yes"), QMessageBox.ButtonRole.YesRole)
    box.setDefaultButton(box.addButton(tr("no"), QMessageBox.ButtonRole.NoRole))
    box.exec()
    return box.clickedButton() is yes


def pick(parent, title, start, directory=False, name_filter=""):
    """Qt's own file dialog, so it keeps the theme. Returns "" if cancelled."""
    dialog = QFileDialog(parent, title, start)
    dialog.setOption(QFileDialog.Option.DontUseNativeDialog)
    if directory:
        dialog.setFileMode(QFileDialog.FileMode.Directory)
        dialog.setFilter(dialog.filter() | dialog.filter().Hidden)
    else:
        dialog.setFileMode(QFileDialog.FileMode.ExistingFile)
        dialog.setNameFilter(name_filter)
    return dialog.selectedFiles()[0] if dialog.exec() else ""


def open_url(url):
    QDesktopServices.openUrl(QUrl(url))


def open_folder(path):
    QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))
