"""The pipeline workspace tab: configuration, run, log and axis preview."""

from __future__ import annotations

import sys
from pathlib import Path

from PySide6.QtCore import (
    QPointF,
    QProcess,
    QProcessEnvironment,
    Qt,
    Signal,
)
from PySide6.QtGui import QColor, QFont, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from epy_dynamo._core import _i18n as i18n
from epy_dynamo._core._config import (
    AxisConfig,
    CivilConfig,
    DynamoConfig,
    PipelineConfig,
    ProjectConfig,
    RevitConfig,
    RevitView,
    StagesConfig,
    default_pipeline,
    open_config,
)
from epy_dynamo._core._medial_axis import (
    AxisResult,
    demo_polygon,
    derive_axis,
)
from epy_dynamo._core._pipeline import (
    TIN_REPORT,
    PipelineError,
    PipelineRunner,
)

STAGES = ("all", "revit", "tin", "sections")
STAGE_LABELS = {
    "all": ("Todo", "Ejecutar todo el pipeline"),
    "revit": ("Vistas", "Exportar las vistas a DWG"),
    "tin": ("TIN", "Construir la TIN y el eje"),
    "sections": ("Secciones", "Generar las secciones"),
}


def _line(text: str = "") -> QLineEdit:
    widget = QLineEdit()
    widget.setText(text)
    return widget


def _spin(
    value: float, minimum: float, maximum: float, decimals: int
) -> QDoubleSpinBox:
    widget = QDoubleSpinBox()
    widget.setDecimals(decimals)
    widget.setRange(minimum, maximum)
    widget.setValue(value)
    widget.setSingleStep(0.5)
    return widget


class AxisPreview(QWidget):
    """Draw the footprint and the derived axis without a CAD engine."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._polygon: list[tuple[float, float]] = []
        self._axis: tuple[tuple[float, float], ...] = ()
        self.setMinimumHeight(180)
        self.setObjectName("AxisPreview")

    def set_scene(
        self,
        polygon: list[tuple[float, float]],
        axis: tuple[tuple[float, float], ...],
    ) -> None:
        """Replace what the widget draws and repaint."""
        self._polygon = list(polygon)
        self._axis = tuple(axis)
        self.update()

    def paintEvent(self, event: object) -> None:  # noqa: N802
        """Paint the footprint and its axis."""
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.fillRect(self.rect(), QColor("#101418"))
        if not self._polygon and len(self._axis) < 2:
            painter.setPen(QColor("#8b9aa6"))
            painter.drawText(
                self.rect(),
                Qt.AlignmentFlag.AlignCenter,
                "Sin huella todavÃ­a",
            )
            return
        bounds = self._polygon if self._polygon else list(self._axis)
        xs = [point[0] for point in bounds]
        ys = [point[1] for point in bounds]
        min_x, max_x = min(xs), max(xs)
        min_y, max_y = min(ys), max(ys)
        width = max(max_x - min_x, 1e-6)
        height = max(max_y - min_y, 1e-6)
        margin = 18.0
        scale = min(
            (self.width() - 2 * margin) / width,
            (self.height() - 2 * margin) / height,
        )

        def to_screen(point: tuple[float, float]) -> QPointF:
            x = margin + (point[0] - min_x) * scale
            y = self.height() - margin - (point[1] - min_y) * scale
            return QPointF(x, y)

        if self._polygon:
            polygon = QPolygonF(
                [to_screen(point) for point in self._polygon]
            )
            painter.setBrush(QColor(60, 120, 160, 46))
            painter.setPen(QPen(QColor("#3f7b9c"), 1.4))
            painter.drawPolygon(polygon)
        if len(self._axis) >= 2:
            painter.setPen(QPen(QColor("#f0a52b"), 2.6))
            for first, second in zip(self._axis, self._axis[1:], strict=False):
                painter.drawLine(to_screen(first), to_screen(second))
            painter.setBrush(QColor("#f0a52b"))
            painter.setPen(Qt.PenStyle.NoPen)
            for point in (self._axis[0], self._axis[-1]):
                painter.drawEllipse(to_screen(point), 4.0, 4.0)


class PipelineTab(QWidget):
    """One open pipeline document."""

    status_changed = Signal(str)
    run_finished = Signal(bool)

    def __init__(
        self,
        config: PipelineConfig | None = None,
        parent: QWidget | None = None,
    ) -> None:
        """Build the tab and load a configuration."""
        super().__init__(parent)
        self.config = config or default_pipeline()
        self._process: QProcess | None = None
        self._build()
        self.load(self.config)

    def _build(self) -> None:
        outer = QHBoxLayout(self)
        outer.setContentsMargins(10, 10, 10, 10)
        outer.setSpacing(10)
        outer.addWidget(self._build_form(), 3)
        outer.addWidget(self._build_right(), 4)

    def _build_form(self) -> QWidget:
        container = QWidget()
        layout = QVBoxLayout(container)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        buttons = QHBoxLayout()
        self.save_button = QPushButton(i18n.tr("Save"))
        self.save_button.clicked.connect(self.save)
        buttons.addWidget(self.save_button)
        self.stage_combo = QComboBox()
        for stage in STAGES:
            self.stage_combo.addItem(STAGE_LABELS[stage][0], stage)
        buttons.addWidget(self.stage_combo)
        self.run_button = QPushButton(i18n.tr("Run"))
        self.run_button.clicked.connect(self._run_clicked)
        buttons.addWidget(self.run_button)
        self.stop_button = QPushButton(i18n.tr("Stop"))
        self.stop_button.setEnabled(False)
        self.stop_button.clicked.connect(self.stop)
        buttons.addWidget(self.stop_button)
        layout.addLayout(buttons)

        form = QFormLayout()
        form.setLabelAlignment(Qt.AlignmentFlag.AlignRight)
        form.setFieldGrowthPolicy(
            QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow
        )
        self.project_name = _line()
        self.project_root = _line()
        self.project_source = _line()
        self.project_model = _line()
        self.reference_zip = _line()
        self.reference_pdf = _line()
        form.addRow(i18n.tr("Project"), self.project_name)
        form.addRow(
            i18n.tr("Workspace"), self._with_browse(self.project_root, "dir")
        )
        form.addRow(
            i18n.tr("Source folder"),
            self._with_browse(self.project_source, "dir"),
        )
        form.addRow(
            i18n.tr("Revit model"),
            self._with_browse(self.project_model, "file"),
        )
        form.addRow(
            i18n.tr("Reference ZIP"),
            self._with_browse(self.reference_zip, "file"),
        )
        form.addRow(
            i18n.tr("Reference PDF"),
            self._with_browse(self.reference_pdf, "file"),
        )
        layout.addWidget(self._group(i18n.tr("Project"), form, "project"))

        revit = QFormLayout()
        self.revit_exe = _line()
        self.export_setup = _line()
        self.shared_coords = QCheckBox(i18n.tr("Shared coordinates"))
        revit.addRow(
            i18n.tr("Revit executable"),
            self._with_browse(self.revit_exe, "file"),
        )
        revit.addRow(i18n.tr("Export setup"), self.export_setup)
        revit.addRow("", self.shared_coords)
        self.views_table = QTableWidget(0, 3)
        self.views_table.setHorizontalHeaderLabels(
            [
                i18n.tr("View name"),
                i18n.tr("Create if missing"),
                i18n.tr("Categories"),
            ]
        )
        header = self.views_table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self.views_table.setSelectionBehavior(
            QAbstractItemView.SelectionBehavior.SelectRows
        )
        self.views_table.setMinimumHeight(110)
        revit.addRow(i18n.tr("Views"), self.views_table)
        view_buttons = QHBoxLayout()
        add_view = QPushButton("+")
        add_view.setFixedWidth(34)
        add_view.clicked.connect(self._add_view)
        remove_view = QPushButton("-")
        remove_view.setFixedWidth(34)
        remove_view.clicked.connect(self._remove_view)
        view_buttons.addWidget(add_view)
        view_buttons.addWidget(remove_view)
        view_buttons.addStretch(1)
        revit.addRow("", self._row_widget(view_buttons))
        layout.addWidget(self._group(i18n.tr("Revit 2026"), revit, "revit"))

        civil = QFormLayout()
        self.civil_exe = _line()
        self.civil_template = _line()
        self.civil_source = _line()
        self.surface_road = _line()
        self.surface_topo = _line()
        self.normal_z = _spin(0.02, -1.0, 1.0, 3)
        self.road_layer = _line()
        self.topo_layer = _line()
        self.layer_axis = _line()
        self.axis_handle = _line()
        self.sample_interval = _spin(10.0, 0.1, 500.0, 2)
        self.swath_left = _spin(8.0, 0.1, 500.0, 2)
        self.swath_right = _spin(8.0, 0.1, 500.0, 2)
        civil.addRow(
            i18n.tr("Civil executable"),
            self._with_browse(self.civil_exe, "file"),
        )
        civil.addRow(
            i18n.tr("Metric template"),
            self._with_browse(self.civil_template, "file"),
        )
        civil.addRow(
            i18n.tr("Source DWG"),
            self._with_browse(self.civil_source, "file"),
        )
        civil.addRow(i18n.tr("Road surface"), self.surface_road)
        civil.addRow(i18n.tr("Topography surface"), self.surface_topo)
        civil.addRow(i18n.tr("Minimum normal Z"), self.normal_z)
        civil.addRow(i18n.tr("Road layer"), self.road_layer)
        civil.addRow(i18n.tr("Topo layer"), self.topo_layer)
        civil.addRow(i18n.tr("Axis layer"), self.layer_axis)
        civil.addRow(i18n.tr("Axis handle"), self.axis_handle)
        civil.addRow(i18n.tr("Station interval"), self.sample_interval)
        civil.addRow(i18n.tr("Left swath"), self.swath_left)
        civil.addRow(i18n.tr("Right swath"), self.swath_right)
        layout.addWidget(self._group(i18n.tr("Civil 3D 2027"), civil, "civil"))
        dynamo = QFormLayout()
        self.dynamo_exe = _line()
        self.dynamo_graphs = _line()
        self.dynamo_headless = QCheckBox(i18n.tr("Headless (sin interfaz)"))
        self.dynamo_player = QCheckBox(i18n.tr("Dynamo Player (Revit)"))
        dynamo.addRow(
            i18n.tr("Dynamo executable"),
            self._with_browse(self.dynamo_exe, "file"),
        )
        dynamo.addRow(
            i18n.tr("Graphs folder"),
            self._with_browse(self.dynamo_graphs, "dir"),
        )
        dynamo.addRow("", self.dynamo_headless)
        dynamo.addRow("", self.dynamo_player)
        layout.addWidget(
            self._group(i18n.tr("Dynamo (Autodesk)"), dynamo, "dynamo")
        )

        axis = QFormLayout()
        self.axis_material = _line()
        self.axis_method = QComboBox()
        for method in (
            "medial_axis",
            "slices",
            "pca",
            "manual",
            "explicit",
        ):
            self.axis_method.addItem(method, method)
        self.axis_smooth = QSpinBox()
        self.axis_smooth.setRange(1, 25)
        self.axis_simplify = _spin(0.05, 0.0, 50.0, 3)
        self.axis_aspect = _spin(1.4, 1.0, 20.0, 2)
        axis.addRow(i18n.tr("Paver material"), self.axis_material)
        axis.addRow(i18n.tr("Method"), self.axis_method)
        axis.addRow(i18n.tr("Smooth"), self.axis_smooth)
        axis.addRow(i18n.tr("Simplify"), self.axis_simplify)
        axis.addRow(i18n.tr("Minimum aspect"), self.axis_aspect)
        layout.addWidget(self._group(i18n.tr("Axis"), axis, "axis"))

        stages = QHBoxLayout()
        self.stage_revit = QCheckBox(i18n.tr("Export views"))
        self.stage_tin = QCheckBox(i18n.tr("Build TIN"))
        self.stage_sections = QCheckBox(i18n.tr("Sections"))
        stages.addWidget(self.stage_revit)
        stages.addWidget(self.stage_tin)
        stages.addWidget(self.stage_sections)
        stages.addStretch(1)
        layout.addWidget(self._group(i18n.tr("Stages"), stages, "stages"))
        layout.addStretch(1)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(container)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        return scroll

    def _build_right(self) -> QWidget:
        splitter = QSplitter(Qt.Orientation.Vertical)
        status_box = QGroupBox(i18n.tr("Status"))
        status_layout = QVBoxLayout(status_box)
        self.checks = QListWidget()
        self.checks.setMaximumHeight(170)
        status_layout.addWidget(self.checks)
        self.validation = QLabel("")
        self.validation.setWordWrap(True)
        status_layout.addWidget(self.validation)
        splitter.addWidget(status_box)

        log_box = QGroupBox(i18n.tr("Log"))
        log_layout = QVBoxLayout(log_box)
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setFont(QFont("Consolas", 9))
        log_layout.addWidget(self.log)
        splitter.addWidget(log_box)

        preview_box = QGroupBox(i18n.tr("Axis preview"))
        preview_layout = QVBoxLayout(preview_box)
        self.preview = AxisPreview()
        preview_layout.addWidget(self.preview)
        preview_buttons = QHBoxLayout()
        self.preview_button = QPushButton(i18n.tr("Preview axis"))
        self.preview_button.clicked.connect(self._preview)
        preview_buttons.addWidget(self.preview_button)
        preview_buttons.addStretch(1)
        preview_layout.addLayout(preview_buttons)
        self.preview_info = QLabel("")
        self.preview_info.setWordWrap(True)
        preview_layout.addWidget(self.preview_info)
        splitter.addWidget(preview_box)
        splitter.setStretchFactor(0, 1)
        splitter.setStretchFactor(1, 2)
        splitter.setStretchFactor(2, 2)
        return splitter

    def _group(
        self,
        title: str,
        layout: QFormLayout | QHBoxLayout,
        key: str,
    ) -> QGroupBox:
        box = QGroupBox(title)
        box.setObjectName(f"group_{key}")
        box.setLayout(layout)
        return box

    def _row_widget(self, layout: QHBoxLayout) -> QWidget:
        widget = QWidget()
        widget.setLayout(layout)
        return widget

    def _with_browse(self, field: QLineEdit, kind: str) -> QWidget:
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(4)
        row.addWidget(field, 1)
        button = QPushButton("...")
        button.setFixedWidth(30)
        button.clicked.connect(lambda: self._browse(field, kind))
        row.addWidget(button)
        return self._row_widget(row)

    def _browse(self, field: QLineEdit, kind: str) -> None:
        start = field.text() or str(Path.home())
        if kind == "dir":
            path = QFileDialog.getExistingDirectory(self, "...", start)
        else:
            path, _ = QFileDialog.getOpenFileName(
                self, "...", start, "Todos los archivos (*)"
            )
        if path:
            field.setText(path)

    def _add_view(self) -> None:
        self.views_table.insertRow(self.views_table.rowCount())
        row = self.views_table.rowCount() - 1
        self.views_table.setItem(row, 0, QTableWidgetItem("3D_Nueva"))
        check = QTableWidgetItem()
        check.setFlags(
            Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEnabled
        )
        check.setCheckState(Qt.CheckState.Checked)
        self.views_table.setItem(row, 1, check)
        self.views_table.setItem(row, 2, QTableWidgetItem("OST_Topography"))
        self.views_table.setCurrentCell(row, 0)

    def _remove_view(self) -> None:
        current = self.views_table.currentRow()
        if current < 0 and self.views_table.rowCount():
            current = self.views_table.rowCount() - 1
        if current >= 0:
            self.views_table.removeRow(current)

    def _view_rows(self) -> list[RevitView]:
        rows: list[RevitView] = []
        for row in range(self.views_table.rowCount()):
            name_item = self.views_table.item(row, 0)
            check_item = self.views_table.item(row, 1)
            categories_item = self.views_table.item(row, 2)
            name = name_item.text().strip() if name_item else ""
            if not name:
                continue
            categories = (
                [
                    part.strip()
                    for part in categories_item.text().split(",")
                    if part.strip()
                ]
                if categories_item
                else []
            )
            rows.append(
                RevitView(
                    name=name,
                    create=(
                        check_item.checkState() == Qt.CheckState.Checked
                        if check_item
                        else True
                    ),
                    categories=categories,
                )
            )
        return rows

    def load(self, config: PipelineConfig) -> None:
        """Fill every control from one configuration."""
        self.config = config
        self.project_name.setText(config.project.name)
        self.project_root.setText(config.project.root)
        self.project_source.setText(config.project.source)
        self.project_model.setText(config.project.model)
        self.reference_zip.setText(config.project.reference_zip)
        self.reference_pdf.setText(config.project.reference_pdf)
        self.revit_exe.setText(config.revit.exe)
        self.export_setup.setText(config.revit.export_setup)
        self.shared_coords.setChecked(config.revit.shared_coords)
        self.views_table.setRowCount(0)
        for view in config.revit.views:
            row = self.views_table.rowCount()
            self.views_table.insertRow(row)
            self.views_table.setItem(row, 0, QTableWidgetItem(view.name))
            check = QTableWidgetItem()
            check.setFlags(
                Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEnabled
            )
            check.setCheckState(
                Qt.CheckState.Checked
                if view.create
                else Qt.CheckState.Unchecked
            )
            self.views_table.setItem(row, 1, check)
            self.views_table.setItem(
                row, 2, QTableWidgetItem(", ".join(view.categories))
            )
        self.civil_exe.setText(config.civil3d.exe)
        self.civil_template.setText(config.civil3d.template)
        self.civil_source.setText(config.civil3d.source_dwg)
        self.road_layer.setText(config.civil3d.road_layer)
        self.topo_layer.setText(config.civil3d.topo_layer)
        self.axis_handle.setText(config.civil3d.axis_handle)
        self.surface_road.setText(config.civil3d.surface_road)
        self.surface_topo.setText(config.civil3d.surface_topo)
        self.normal_z.setValue(config.civil3d.normal_z_min)
        self.layer_axis.setText(config.civil3d.layer_axis)
        self.sample_interval.setValue(config.civil3d.sample_interval)
        self.swath_left.setValue(config.civil3d.swath_left)
        self.swath_right.setValue(config.civil3d.swath_right)
        self.dynamo_exe.setText(config.dynamo.exe)
        self.dynamo_graphs.setText(config.dynamo.graphs)
        self.dynamo_headless.setChecked(config.dynamo.headless)
        self.dynamo_player.setChecked(config.dynamo.player)
        self.axis_material.setText(config.axis.material)
        index = self.axis_method.findData(config.axis.method)
        self.axis_method.setCurrentIndex(max(index, 0))
        self.axis_smooth.setValue(config.axis.smooth)
        self.axis_simplify.setValue(config.axis.simplify)
        self.axis_aspect.setValue(config.axis.min_aspect)
        self.stage_revit.setChecked(config.stages.revit)
        self.stage_tin.setChecked(config.stages.tin)
        self.stage_sections.setChecked(config.stages.sections)
        self._refresh_checks()
        self._preview()

    def apply(self) -> PipelineConfig:
        """Write the controls back into the configuration."""
        config = self.config
        config.project = ProjectConfig(
            name=self.project_name.text().strip(),
            root=self.project_root.text().strip(),
            source=self.project_source.text().strip(),
            model=self.project_model.text().strip(),
            reference_zip=self.reference_zip.text().strip(),
            reference_pdf=self.reference_pdf.text().strip(),
        )
        config.revit = RevitConfig(
            exe=self.revit_exe.text().strip(),
            export_setup=self.export_setup.text().strip(),
            shared_coords=self.shared_coords.isChecked(),
            views=self._view_rows(),
        )
        config.civil3d = CivilConfig(
            exe=self.civil_exe.text().strip(),
            template=self.civil_template.text().strip(),
            source_dwg=self.civil_source.text().strip(),
            surface_road=self.surface_road.text().strip(),
            surface_topo=self.surface_topo.text().strip(),
            normal_z_min=self.normal_z.value(),
            road_layer=self.road_layer.text().strip(),
            topo_layer=self.topo_layer.text().strip(),
            layer_axis=self.layer_axis.text().strip(),
            axis_handle=self.axis_handle.text().strip(),
            sample_interval=self.sample_interval.value(),
            swath_left=self.swath_left.value(),
            swath_right=self.swath_right.value(),
        )
        config.dynamo = DynamoConfig(
            exe=self.dynamo_exe.text().strip(),
            graphs=self.dynamo_graphs.text().strip(),
            headless=self.dynamo_headless.isChecked(),
            player=self.dynamo_player.isChecked(),
        )
        config.axis = AxisConfig(
            material=self.axis_material.text().strip(),
            method=str(self.axis_method.currentData()),
            smooth=self.axis_smooth.value(),
            simplify=self.axis_simplify.value(),
            min_aspect=self.axis_aspect.value(),
            manual_points=list(config.axis.manual_points),
        )
        config.stages = StagesConfig(
            revit=self.stage_revit.isChecked(),
            tin=self.stage_tin.isChecked(),
            sections=self.stage_sections.isChecked(),
        )
        return config

    def save(self) -> None:
        """Validate and write the document."""
        config = self.apply()
        report = config.validate()
        self._show_validation(report)
        if not report.ok:
            QMessageBox.warning(
                self,
                i18n.tr("Save"),
                "\n".join(report.errors),
            )
            return
        try:
            path = config.save()
        except OSError as exc:
            QMessageBox.critical(
                self,
                i18n.tr("Save"),
                i18n.tr("Could not save: {error}", error=exc),
            )
            return
        self._append(f"Guardado: {path}")
        self._refresh_checks()
        self.status_changed.emit(i18n.tr("Saved."))

    def open_path(self, path: str | Path) -> None:
        """Open a document into this tab."""
        try:
            config = open_config(path)
        except Exception as exc:
            QMessageBox.critical(
                self,
                i18n.tr("Open pipeline"),
                i18n.tr("Could not open: {error}", error=exc),
            )
            return
        self.load(config)
        self._append(f"Abierto: {path}")

    def _refresh_checks(self) -> None:
        config = self.apply()
        runner = PipelineRunner(config)
        checks = runner.checks()
        self.checks.clear()
        for check in checks:
            mark = "OK" if check.ok else "X"
            detail = f" - {check.detail}"
            item = QListWidgetItem(f"{mark} {check.label}{detail}")
            item.setForeground(
                QColor("#54b06a") if check.ok else QColor("#d4685f")
            )
            self.checks.addItem(item)

    def _show_validation(self, report: object) -> None:
        errors = getattr(report, "errors", [])
        warnings = getattr(report, "warnings", [])
        lines: list[str] = []
        if errors:
            lines.append("Errores: " + "; ".join(errors))
        if warnings:
            lines.append("Avisos: " + "; ".join(warnings))
        if not lines:
            lines.append("ConfiguraciÃ³n vÃ¡lida.")
        self.validation.setText("\n".join(lines))

    def _run_clicked(self) -> None:
        stage = str(self.stage_combo.currentData())
        self.run_stage(stage)

    def run_stage(self, stage: str = "all") -> None:
        """Save the document and launch the orchestrator."""
        if (
            self._process is not None
            and self._process.state() != QProcess.ProcessState.NotRunning
        ):
            return
        config = self.apply()
        report = config.validate()
        self._show_validation(report)
        if not report.ok:
            QMessageBox.warning(
                self, i18n.tr("Run pipeline"), "\n".join(report.errors)
            )
            self.status_changed.emit(i18n.tr("Pipeline finished with errors."))
            return
        try:
            config.save()
        except OSError as exc:
            QMessageBox.critical(self, i18n.tr("Run pipeline"), str(exc))
            return
        runner = PipelineRunner(config)
        missing = [
            check
            for check in runner.missing()
            if check.key
            not in {
                "revit_runner",
                "civil_runner",
                "graph_revit",
                "graph_civil",
            }
        ]
        if missing:
            QMessageBox.warning(
                self,
                i18n.tr("Run pipeline"),
                "Faltan requisitos:\n"
                + "\n".join(
                    f"- {check.label}: {check.detail}" for check in missing
                ),
            )
            return
        try:
            command = runner.command(stage)
        except PipelineError as exc:
            QMessageBox.critical(self, i18n.tr("Run pipeline"), str(exc))
            return
        self._append("")
        self._append("$ " + " ".join(command))
        process = QProcess(self)
        environment = QProcessEnvironment.systemEnvironment()
        environment.insert("PYTHONIOENCODING", "utf-8")
        environment.insert("EPY_PYTHON", sys.executable)
        environment.insert("EPY_DYNAMO", "1")
        process.setProcessEnvironment(environment)
        process.setWorkingDirectory(str(config.workspace_root))
        process.setProcessChannelMode(
            QProcess.ProcessChannelMode.MergedChannels
        )
        process.readyReadStandardOutput.connect(lambda: self._read(process))
        process.finished.connect(lambda code, _status: self._finished(code))
        process.errorOccurred.connect(lambda error: self._append(str(error)))
        process.start(command[0], command[1:])
        if not process.waitForStarted(4000):
            self._append("No se pudo iniciar PowerShell.")
            return
        self._process = process
        self.run_button.setEnabled(False)
        self.stop_button.setEnabled(True)
        self.status_changed.emit(i18n.tr("Run..."))

    def _read(self, process: QProcess) -> None:
        data = bytes(process.readAllStandardOutput()).decode(
            "utf-8", errors="replace"
        )
        for line in data.splitlines():
            self._append(line)

    def _finished(self, code: int) -> None:
        self._process = None
        self.run_button.setEnabled(True)
        self.stop_button.setEnabled(False)
        self._refresh_checks()
        result = PipelineRunner(self.apply()).verify()
        self._append("")
        self._append(f"CÃ³digo de salida: {code}")
        for check in result.details:
            mark = "OK" if check.ok else "X"
            self._append(f"  {mark} {check.label}: {check.detail}")
        self._append(result.summary)
        self.status_changed.emit(
            i18n.tr("Pipeline finished.")
            if result.ok
            else i18n.tr("Pipeline finished with errors.")
        )
        self.run_finished.emit(result.ok and code == 0)

    def stop(self) -> None:
        """Kill the running orchestrator."""
        if self._process is not None:
            self._process.kill()
            self._append("Detenido por el usuario.")

    def verify(self) -> None:
        """Verify the last run and show the result."""
        result = PipelineRunner(self.apply()).verify()
        self._append("")
        for check in result.details:
            mark = "OK" if check.ok else "X"
            self._append(f"  {mark} {check.label}: {check.detail}")
        self._append(result.summary)
        self.status_changed.emit(result.summary)

    def _append(self, line: str) -> None:
        self.log.appendPlainText(line)

    def _preview(self) -> None:
        """Draw the reported footprint, or the bundled demo, with its axis."""
        polygon: list[tuple[float, float]] | None = None
        try:
            report = PipelineRunner(self.apply()).read_report(TIN_REPORT)
        except PipelineError:
            report = {}
        footprint = (
            report.get("footprint") if isinstance(report, dict) else None
        )
        if isinstance(footprint, list) and len(footprint) >= 3:
            try:
                polygon = [
                    (float(point[0]), float(point[1])) for point in footprint
                ]
            except (TypeError, ValueError, IndexError):
                polygon = None
        axis_data = report.get("axis") if isinstance(report, dict) else None
        if isinstance(axis_data, dict) and axis_data.get("points"):
            try:
                axis_points = tuple(
                    (float(point[0]), float(point[1]))
                    for point in axis_data["points"]
                )
            except (TypeError, ValueError, IndexError):
                axis_points = ()
            if len(axis_points) >= 2:
                self.preview.set_scene(polygon or [], axis_points)
                lines = [
                    f"{axis_data.get('method', 'eje')} - longitud "
                    f"{float(axis_data.get('length', 0.0)):.2f} m"
                ]
                warnings = axis_data.get("warnings") or []
                if isinstance(warnings, list):
                    lines.extend(str(item) for item in warnings)
                self.preview_info.setText("\n".join(lines))
                return
        if polygon is None:
            polygon = demo_polygon()
        config = self.apply()
        try:
            result: AxisResult = derive_axis(
                polygon,
                method=config.axis.method,
                smooth=config.axis.smooth,
                simplify=config.axis.simplify,
                min_aspect=config.axis.min_aspect,
            )
        except ValueError as exc:
            self.preview_info.setText(f"No se pudo derivar el eje: {exc}")
            return
        self.preview.set_scene(polygon, result.points)
        lines = [
            f"{result.method} - longitud {result.length:.2f} m - "
            f"aspecto {result.aspect:.2f}"
        ]
        lines.extend(result.warnings)
        self.preview_info.setText("\n".join(lines))

