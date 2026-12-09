"""Visor de diff kepy: compara dos versiones de una etapa del proyecto."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
)

from epy_dynamo._autonomy.system import STAGES, DynamoSystem


class DiffDialog(QDialog):
    """Show the unified diff between two versions of one stage."""

    def __init__(self, config_path: Path, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Diferencias kepy")
        self.resize(900, 600)
        self._system = DynamoSystem(config_path)
        layout = QVBoxLayout(self)
        row = QHBoxLayout()
        self.stage = QComboBox()
        self.stage.addItems(list(STAGES))
        self.before = QComboBox()
        self.after = QComboBox()
        refresh = QPushButton("Actualizar")
        show = QPushButton("Ver diferencia")
        row.addWidget(QLabel("Etapa"))
        row.addWidget(self.stage)
        row.addWidget(QLabel("Versión A"))
        row.addWidget(self.before)
        row.addWidget(QLabel("Versión B"))
        row.addWidget(self.after)
        row.addWidget(refresh)
        row.addWidget(show)
        layout.addLayout(row)
        self.text = QPlainTextEdit()
        self.text.setReadOnly(True)
        layout.addWidget(self.text)
        refresh.clicked.connect(self._load_versions)
        show.clicked.connect(self._show_diff)
        self.stage.currentTextChanged.connect(lambda _text: self._load_versions())
        self._load_versions()

    def _load_versions(self) -> None:
        stage = self.stage.currentText()
        try:
            versions = self._system.history(stage)
        except Exception:  # noqa: BLE001 - sin versiones aun
            versions = []
        self.before.clear()
        self.after.clear()
        for item in versions:
            label = "v%d" % item["version"]
            self.before.addItem(label, item["version"])
            self.after.addItem(label, item["version"])
        if len(versions) >= 2:
            self.after.setCurrentIndex(len(versions) - 1)

    def _show_diff(self) -> None:
        stage = self.stage.currentText()
        before = self.before.currentData()
        after = self.after.currentData()
        if before is None or after is None:
            return
        try:
            text = self._system.diff(stage, before, after)
        except Exception as exc:  # noqa: BLE001 - se informa en el panel
            text = "diff no disponible: %s" % type(exc).__name__
        self.text.setPlainText(text)
