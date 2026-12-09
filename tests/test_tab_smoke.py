"""Headless smoke tests for the Qt workspace."""

from __future__ import annotations

import pytest

pytest.importorskip("PySide6")

from PySide6.QtWidgets import QApplication  # noqa: E402

from epy_dynamo._ui.tab import PipelineTab  # noqa: E402


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


def test_tab_loads_the_document(app, workspace):
    tab = PipelineTab(workspace)
    assert tab.views_table.rowCount() == 2
    assert tab.surface_road.text() == "Carretera_Revit"
    assert tab.checks.count() == 11
    assert tab.preview_info.text()
    tab.close()


def test_tab_edits_and_applies(app, workspace):
    tab = PipelineTab(workspace)
    tab.project_name.setText("otro")
    tab._add_view()
    assert tab.views_table.rowCount() == 3
    tab._remove_view()
    assert tab.views_table.rowCount() == 2
    config = tab.apply()
    assert config.project.name == "otro"
    assert config.axis.material == "Adoquín A1"
    tab.close()


def test_tab_previews_the_demo_axis(app, workspace):
    tab = PipelineTab(workspace)
    tab._preview()
    text = tab.preview_info.text()
    assert "medial_axis" in text
    assert "longitud" in text
    tab.close()


def test_window_opens_one_tab(app):
    from epy_dynamo.app import DynamoWindow

    window = DynamoWindow()
    assert window.tabs.count() == 1
    assert window.header is not None
    window.close()
