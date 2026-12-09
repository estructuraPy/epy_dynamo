"""Panel del sistema autonomo: iniciar, pausar, detener y registro."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QThread, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QDockWidget,
    QHBoxLayout,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from epy_dynamo._autonomy.system import STAGES, DynamoSystem


class _Worker(QThread):
    """Run the autonomous system off the UI thread, streaming progress."""

    updated = Signal(dict)
    progress = Signal(dict)

    def __init__(self, system: DynamoSystem) -> None:
        super().__init__()
        self._system = system

    def run(self) -> None:
        self._system.on_update = self.progress.emit
        try:
            final = self._system.run()
        except Exception as exc:  # noqa: BLE001 - la UI debe ver el error
            self.progress.emit({"message": "Error del sistema: %s" % exc})
            final = self._system.status
        self.updated.emit(final)


class AutonomyDock(QDockWidget):
    """Panel to start, pause and stop the autonomous calibration."""

    def __init__(self, config_path: Path, parent=None) -> None:
        super().__init__("Calibracion autonoma (DeepSeek)", parent)
        self.setObjectName("autonomy")
        self._config_path = Path(config_path)
        self._system: DynamoSystem | None = None
        self._worker: _Worker | None = None
        body = QWidget()
        layout = QVBoxLayout(body)
        row = QHBoxLayout()
        self.start_button = QPushButton("Iniciar")
        self.pause_button = QPushButton("Pausar")
        self.stop_button = QPushButton("Detener")
        self.pause_button.setEnabled(False)
        self.stop_button.setEnabled(False)
        row.addWidget(self.start_button)
        row.addWidget(self.pause_button)
        row.addWidget(self.stop_button)
        layout.addLayout(row)
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        layout.addWidget(self.log)
        self.setWidget(body)
        stage_row = QHBoxLayout()
        self.stage_combo = QComboBox()
        self.stage_combo.addItems(list(STAGES))
        self.deliver_button = QPushButton("Entregar etapa")
        self.integrate_button = QPushButton("Integrar cambios")
        self.diff_button = QPushButton("Ver diferencias")
        self.pack_button = QPushButton("Empaquetar .zepy")
        stage_row.addWidget(self.stage_combo)
        stage_row.addWidget(self.deliver_button)
        stage_row.addWidget(self.integrate_button)
        stage_row.addWidget(self.diff_button)
        stage_row.addWidget(self.pack_button)
        layout.addLayout(stage_row)
        self.deliver_button.clicked.connect(self._deliver)
        self.integrate_button.clicked.connect(self._integrate)
        self.diff_button.clicked.connect(self._open_diff)
        self.pack_button.clicked.connect(self._pack)
        self.start_button.clicked.connect(self._start)
        self.pause_button.clicked.connect(self._pause)
        self.stop_button.clicked.connect(self._stop)

    def _start(self) -> None:
        if self._worker is not None and self._worker.isRunning():
            return
        self.log.appendPlainText("Iniciando sistema autonomo (RVT + ZIP + PDF)...")
        self._system = DynamoSystem(self._config_path)
        self._worker = _Worker(self._system)
        self._worker.updated.connect(self._done)
        self._worker.progress.connect(self._on_progress)
        self.start_button.setEnabled(False)
        self.pause_button.setEnabled(True)
        self.stop_button.setEnabled(True)
        self._worker.start()

    def _pause(self) -> None:
        if self._system is None:
            return
        if self._system.pause_event.is_set():
            self._system.resume()
            self.pause_button.setText("Pausar")
            self.log.appendPlainText("Reanudado")
        else:
            self._system.pause()
            self.pause_button.setText("Reanudar")
            self.log.appendPlainText("Pausado")

    def _stop(self) -> None:
        if self._system is not None:
            self._system.stop()
            self.log.appendPlainText("Detener solicitado")

    def _ensure_system(self) -> DynamoSystem:
        if self._system is None:
            self._system = DynamoSystem(self._config_path)
        return self._system

    def _deliver(self) -> None:
        stage = self.stage_combo.currentText()
        status = self._ensure_system().deliver(stage)
        self.log.appendPlainText("Etapa %s -> %s" % (stage, status.get("deliver")))

    def _integrate(self) -> None:
        from PySide6.QtWidgets import QFileDialog
        stage = self.stage_combo.currentText()
        path, _ = QFileDialog.getOpenFileName(
            self, "Archivo editado (opcional)", "", "*.dwg *.dxf *.json")
        status = self._ensure_system().integrate(stage, path or None)
        self.log.appendPlainText("Integrado %s: %s" % (stage, status.get("integrated")))

    def _open_diff(self) -> None:
        from epy_dynamo._ui.diffview import DiffDialog

        DiffDialog(self._config_path, self).exec()

    def _pack(self) -> None:
        try:
            target = self._ensure_system().pack_zepy()
            self.log.appendPlainText("zepy: " + str(target))
        except Exception as exc:  # noqa: BLE001 - se informa en el panel
            self.log.appendPlainText("zepy error: " + type(exc).__name__)

    def _on_progress(self, payload: dict) -> None:
        message = str(payload.get("message", ""))
        score = payload.get("score")
        if score is not None:
            message += " · detalle %.1f%% (%s/%s)" % (
                float(score) * 100,
                payload.get("details_passed", "?"),
                payload.get("details_total", "?"),
            )
        if message:
            self.log.appendPlainText(message)

    def _done(self, status: dict) -> None:
        self.pause_button.setText("Pausar")
        self.start_button.setEnabled(True)
        self.pause_button.setEnabled(False)
        self.stop_button.setEnabled(False)
        self.log.appendPlainText("Estado final: " + str(status))
