"""ePy Dynamo GUI: one pipeline document per tab."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from epy_export import ORGANIZATION, apply_chrome
from epy_export._ui.app_header import install_header
from epy_export._ui.workflow_guide import WorkflowGuide
from PySide6.QtCore import QSettings, Qt
from PySide6.QtGui import QAction, QKeySequence
from PySide6.QtWidgets import (
    QApplication,
    QDockWidget,
    QFileDialog,
    QMainWindow,
    QMessageBox,
    QTabWidget,
    QToolBar,
)

from epy_dynamo._core import _i18n as i18n
from epy_dynamo._core._config import default_pipeline, open_config
from epy_dynamo._core._pipeline import PipelineRunner
from epy_dynamo._ui.tab import PipelineTab
from epy_dynamo.epy_suite_connect import (
    launch_hint,
    register,
    unregister,
)

APP_NAME = "epy_dynamo"
_STEPS = (
    ("Open a pipeline", "Choose the workspace and the model."),
    ("Export", "Run Dynamo to export the DWG views."),
    ("Build", "Create the TIN and the axis."),
    ("Sample", "Generate the sections."),
    ("Review", "Verify the outputs and the log."),
)
_STAGES = ((0, "Prepare"), (1, "Build"), (3, "Deliver"))


class DynamoWindow(QMainWindow):
    """Main window with the pipeline workspace."""

    def __init__(self) -> None:
        """Build the window, toolbar, menus, guide and header."""
        super().__init__()
        self._settings = QSettings(ORGANIZATION, APP_NAME)
        saved = str(self._settings.value("language", i18n.current_language()))
        i18n.set_language(saved if saved in i18n.LANGUAGES else "es")
        self._texts: list[tuple[object, str]] = []
        self.setWindowTitle(i18n.tr("app"))
        self.resize(1480, 900)
        self.tabs = QTabWidget()
        self.tabs.setTabsClosable(True)
        self.tabs.tabCloseRequested.connect(self._close_tab)
        self.setCentralWidget(self.tabs)
        self._build_toolbar()
        self._build_guide()
        self._build_menus()
        self.header = install_header(
            self,
            title="ePy Dynamo",
            subtitle=i18n.tr("Dynamo pipeline: Revit to Civil 3D."),
            guide_dock=self.guide_dock,
            on_studio=self._open_studio,
            language=i18n.current_language(),
        )
        self.statusBar().showMessage(i18n.tr("Ready"))
        i18n.on_language_changed(self._retranslate)
        self._retranslate()
        self._open_initial()

    def _action(self, key: str, menu=None) -> QAction:
        action = QAction(i18n.tr(key), self)
        self._texts.append((action.setText, key))
        if menu is not None:
            menu.addAction(action)
        return action

    def _menu(self, key: str):
        menu = self.menuBar().addMenu(i18n.tr(key))
        self._texts.append((menu.setTitle, key))
        return menu

    def _build_toolbar(self) -> None:
        self.toolbar = QToolBar(i18n.tr("Main"))
        self.toolbar.setMovable(False)
        self.addToolBar(self.toolbar)
        self._texts.append((self.toolbar.setWindowTitle, "Main"))
        self.open_action = self._action("Open...")
        self.open_action.setShortcut(QKeySequence.Open)
        self.open_action.triggered.connect(self.open_dialog)
        self.toolbar.addAction(self.open_action)
        self.save_action = self._action("Save")
        self.save_action.setShortcut(QKeySequence.Save)
        self.save_action.triggered.connect(self._save)
        self.toolbar.addAction(self.save_action)
        self.toolbar.addSeparator()
        self.run_action = self._action("Run pipeline")
        self.run_action.triggered.connect(self._run)
        self.toolbar.addAction(self.run_action)
        self.verify_action = self._action("Verify")
        self.verify_action.triggered.connect(self._verify)
        self.toolbar.addAction(self.verify_action)
        self.autonomy_action = self._action("Autonomous")
        self.autonomy_action.triggered.connect(self._open_autonomy)
        self.toolbar.addAction(self.autonomy_action)

    def _open_autonomy(self) -> None:
        """Open the autonomous calibration panel for the current project.

        The ``.epyson`` is an internal document: it is taken from the active
        tab, never picked from a file dialog.
        """
        from epy_dynamo._ui.autonomy import AutonomyDock

        tab = self.tabs.currentWidget()
        config = getattr(tab, "config", None)
        if config is None:
            return
        dock = AutonomyDock(config.config_path, self)
        self.addDockWidget(Qt.RightDockWidgetArea, dock)
        dock.show()

    def _build_guide(self) -> None:
        self.guide = WorkflowGuide(
            _STEPS,
            _STAGES,
            self._go,
            translate=i18n.tr,
            on_language_changed=i18n.on_language_changed,
        )
        self.guide_dock = QDockWidget(i18n.tr("Step by step"), self)
        self.guide_dock.setObjectName("guide")
        self.guide_dock.setMinimumWidth(330)
        self.guide_dock.setWidget(self.guide)
        self.addDockWidget(
            Qt.DockWidgetArea.RightDockWidgetArea, self.guide_dock
        )
        self._texts.append((self.guide_dock.setWindowTitle, "Step by step"))

    def _build_menus(self) -> None:
        file_menu = self._menu("File")
        self.file_open_action = self._action("Open...", file_menu)
        self.file_open_action.triggered.connect(self.open_dialog)
        self.file_save_action = self._action("Save", file_menu)
        self.file_save_action.triggered.connect(self._save)
        self.file_save_as_action = self._action("Save as...", file_menu)
        self.file_save_as_action.triggered.connect(self.save_as)
        file_menu.addSeparator()
        self.quit_action = self._action("Quit", file_menu)
        self.quit_action.triggered.connect(self.close)
        view = self._menu("View")
        self.language_menu = view.addMenu(i18n.tr("Language"))
        self._texts.append((self.language_menu.setTitle, "Language"))
        self._language_actions: dict[str, QAction] = {}
        for code, name in i18n.LANGUAGES.items():
            action = QAction(name, self)
            action.setCheckable(True)
            action.setChecked(code == i18n.current_language())
            action.setData(code)
            action.triggered.connect(self._set_language)
            self.language_menu.addAction(action)
            self._language_actions[code] = action
        self.guide_action = self._action("Step by step", view)
        self.guide_action.setCheckable(True)
        self.guide_action.setChecked(True)
        self.guide_action.toggled.connect(self.guide_dock.setVisible)
        self.guide_dock.visibilityChanged.connect(self.guide_action.setChecked)
        run_menu = self._menu("Run")
        self.run_all_action = self._action("Run pipeline", run_menu)
        self.run_all_action.triggered.connect(lambda: self._run_stage("all"))
        self.run_views_action = self._action("Export views", run_menu)
        self.run_views_action.triggered.connect(
            lambda: self._run_stage("revit")
        )
        self.run_tin_action = self._action("Build TIN", run_menu)
        self.run_tin_action.triggered.connect(lambda: self._run_stage("tin"))
        self.run_sections_action = self._action("Sections", run_menu)
        self.run_sections_action.triggered.connect(
            lambda: self._run_stage("sections")
        )
        self.verify_menu_action = self._action("Verify", run_menu)
        self.verify_menu_action.triggered.connect(self._verify)
        help_menu = self._menu("Help")
        self.about_action = self._action("About ePy Dynamo", help_menu)
        self.about_action.triggered.connect(self._about)

    def _about(self) -> None:  # pragma: no cover
        QMessageBox.about(self, i18n.tr("About ePy Dynamo"), "ePy Dynamo")

    def _retranslate(self) -> None:
        self.setWindowTitle(i18n.tr("app"))
        for setter, key in self._texts:
            setter(i18n.tr(key))  # type: ignore[operator]
        self.header.set_language(i18n.current_language())
        self.header.set_texts(
            "ePy Dynamo",
            i18n.tr("Dynamo pipeline: Revit to Civil 3D."),
        )
        for code, action in self._language_actions.items():
            action.setChecked(code == i18n.current_language())

    def _set_language(self) -> None:
        action = self.sender()
        code = (
            str(action.data())
            if action is not None
            else i18n.current_language()
        )
        i18n.set_language(code)
        self._settings.setValue("language", code)

    def _open_studio(self) -> None:
        try:
            from epy_export._core._studio_connect import open_app

            open_app("epy_studio")
        except Exception:  # pragma: no cover - best effort door
            self.statusBar().showMessage("ePy Studio no está disponible.")

    def _initial_config(self):
        last = str(self._settings.value("last_config", ""))
        if last and Path(last).is_file():
            try:
                return open_config(last)
            except Exception:
                pass
        config = default_pipeline()
        if config.config_path.is_file():
            try:
                return open_config(config.config_path)
            except Exception:
                pass
        return config

    def _open_initial(self) -> None:
        self._add_tab(self._initial_config())

    def _add_tab(self, config) -> PipelineTab:
        tab = PipelineTab(config)
        tab.status_changed.connect(self.statusBar().showMessage)
        tab.run_finished.connect(self._on_finished)
        index = self.tabs.addTab(tab, config.project.name or i18n.tr("app"))
        self.tabs.setCurrentIndex(index)
        self._remember(config.config_path)
        return tab

    def _remember(self, path: Path | None) -> None:
        if path is not None:
            self._settings.setValue("last_config", str(path))

    def current_tab(self) -> PipelineTab | None:
        """Return the active pipeline tab."""
        widget = self.tabs.currentWidget()
        return widget if isinstance(widget, PipelineTab) else None

    def open_dialog(self) -> None:
        """Ask for a pipeline document and open it."""
        path, _ = QFileDialog.getOpenFileName(
            self,
            i18n.tr("Open pipeline"),
            str(Path.home()),
            i18n.tr("Pipeline (*.epyson);;All files (*)"),
        )
        if path:
            self.open_path(path)

    def open_path(self, path: str | Path) -> None:
        """Open a pipeline document, reusing an empty tab."""
        try:
            config = open_config(path)
        except Exception as exc:
            QMessageBox.critical(
                self,
                i18n.tr("Open pipeline"),
                i18n.tr("Could not open: {error}", error=exc),
            )
            return
        tab = self.current_tab()
        if tab is None:
            tab = self._add_tab(config)
        else:
            tab.load(config)
        self.tabs.setTabText(self.tabs.currentIndex(), config.project.name)
        self.statusBar().showMessage(str(path))
        self._remember(Path(path))

    def save_as(self) -> None:
        """Ask for a new document path and save it."""
        tab = self.current_tab()
        if tab is None:
            return
        path, _ = QFileDialog.getSaveFileName(
            self,
            i18n.tr("Save as..."),
            str(tab.config.config_path),
            i18n.tr("Pipeline (*.epyson);;All files (*)"),
        )
        if not path:
            return
        tab.config.path = Path(path)
        tab.save()
        self.tabs.setTabText(self.tabs.currentIndex(), tab.config.project.name)
        self._remember(Path(path))

    def _save(self) -> None:
        tab = self.current_tab()
        if tab is not None:
            tab.save()
            self._remember(tab.config.config_path)

    def _run(self) -> None:
        tab = self.current_tab()
        if tab is None:
            return
        tab.run_stage("all")

    def _run_stage(self, stage: str) -> None:
        tab = self.current_tab()
        if tab is not None:
            tab.run_stage(stage)

    def _verify(self) -> None:
        tab = self.current_tab()
        if tab is not None:
            tab.verify()

    def _go(self, index: int) -> None:  # pragma: no cover
        tab = self.current_tab()
        if tab is None:
            return
        if index == 0:
            self.open_dialog()
        elif index == 1:
            tab.run_stage("revit")
        elif index == 2:
            tab.run_stage("tin")
        elif index == 3:
            tab.run_stage("sections")
        elif index == 4:
            tab.verify()

    def _on_finished(self, ok: bool) -> None:
        self.statusBar().showMessage(
            i18n.tr("Pipeline finished.")
            if ok
            else i18n.tr("Pipeline finished with errors.")
        )

    def _close_tab(self, index: int) -> None:
        widget = self.tabs.widget(index)
        if widget is not None:
            widget.deleteLater()
        self.tabs.removeTab(index)


def _configure_language() -> None:
    settings = QSettings(ORGANIZATION, APP_NAME)
    code = str(settings.value("language", i18n.current_language()))
    if code in i18n.LANGUAGES:
        i18n.set_language(code)


def main(argv: list[str] | None = None) -> int:
    """Run the ePy Dynamo application or one of its CLI verbs."""
    parser = argparse.ArgumentParser(prog="epy_dynamo")
    parser.add_argument("files", nargs="*", help="Documentos a abrir.")
    parser.add_argument("--version", action="store_true")
    parser.add_argument("--register", action="store_true")
    parser.add_argument("--unregister", action="store_true")
    parser.add_argument("--run", metavar="CONFIG")
    parser.add_argument("--verify", metavar="CONFIG")
    parser.add_argument("--appearance", metavar="CONFIG")
    parser.add_argument("--no-render", action="store_true")
    parser.add_argument("--topografia", dest="topografia", action="store_true",
                        default=None)
    parser.add_argument("--sin-topografia", dest="topografia",
                        action="store_false")
    parser.add_argument("--stage", default="all")
    args = parser.parse_args(argv)
    if args.version:
        from epy_dynamo import __version__

        print(f"epy_dynamo {__version__}")
        return 0
    if args.unregister:
        for line in unregister():
            print(line)
        return 0
    if args.register:
        for line in register(argv):
            print(line)
        print(launch_hint())
        return 0
    if args.appearance:
        from epy_dynamo._autonomy.appearance_job import apply_appearance

        report = apply_appearance(args.appearance, render=not args.no_render,
                                  topografia=args.topografia)
        print("appearance: " + ("OK" if report.get("ok") else "ERROR"))
        for key in ("error", "geometry_before", "geometry_after",
                    "geometry_absolute_changed", "index_shape", "dxf_shape",
                    "datum_shifts", "written", "comparison_pdf",
                    "sheets_pdf", "kepy", "warnings"):
            if key in report:
                print(f"  {key}: {report[key]}")
        return 0 if report.get("ok") else 1
    if args.run:
        config = open_config(args.run)
        runner = PipelineRunner(config)
        try:
            code = runner.run(args.stage, print)
        except Exception as exc:
            print(f"ERROR: {exc}")
            return 1
        result = runner.verify()
        print(result.summary)
        return 0 if code == 0 and result.ok else 1
    if args.verify:
        config = open_config(args.verify)
        result = PipelineRunner(config).verify()
        for check in result.details:
            mark = "OK" if check.ok else "FALTA"
            print(f"[{mark}] {check.label}: {check.detail}")
        print(result.summary)
        return 0 if result.ok else 1
    instance = QApplication.instance()
    if isinstance(instance, QApplication):
        app = instance
    else:
        app = QApplication(sys.argv)
    apply_chrome(app)
    _configure_language()
    window = DynamoWindow()
    for path in args.files:
        window.open_path(path)
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
