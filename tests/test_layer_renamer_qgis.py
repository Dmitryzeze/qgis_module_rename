"""Run with the Python interpreter shipped with QGIS (QT_QPA_PLATFORM=offscreen works)."""
import os
import sys

import pytest

pytest.importorskip("qgis.core")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from qgis.core import QgsProject, QgsVectorLayer  # noqa: E402
from qgis.testing import start_app  # noqa: E402
from qgis.testing.mocked import get_iface  # noqa: E402

start_app()

import layer_renamer  # noqa: E402
from layer_renamer.dialog import LayerRenamerDialog  # noqa: E402
from layer_renamer.renamer import layers_in_groups, load_mapping, rename_layers, save_mapping  # noqa: E402


@pytest.fixture
def project():
    """roads and rivers in group "Транспорт" (rivers in subgroup "Вода"), buildings at root."""
    project = QgsProject.instance()
    project.clear()
    layers = {}
    for name in ("roads", "rivers", "buildings"):
        layers[name] = QgsVectorLayer("Point", name, "memory")
        project.addMapLayer(layers[name], False)
    root = project.layerTreeRoot()
    transport = root.addGroup("Транспорт")
    transport.addLayer(layers["roads"])
    transport.addGroup("Вода").addLayer(layers["rivers"])
    root.addLayer(layers["buildings"])
    yield project, layers
    project.clear()


def test_rename_layers_only_in_selected_group(project):
    project, layers = project
    group = project.layerTreeRoot().findGroup("Транспорт")
    mapping = {
        layers["roads"].id(): "Автодороги",
        layers["rivers"].id(): "Реки",
        layers["buildings"].id(): "Здания",
    }
    result = rename_layers(layers_in_groups([group]), mapping)
    assert (result.updated, result.unchanged, result.unmapped) == (2, 0, 0)
    assert layers["roads"].name() == "Автодороги"
    assert layers["rivers"].name() == "Реки"
    assert layers["buildings"].name() == "buildings"
    assert project.layerTreeRoot().findLayer(layers["roads"].id()).name() == "Автодороги"


def test_rename_layers_counts_and_blank_names(project):
    project, layers = project
    mapping = {" " + layers["roads"].id() + " ": "roads", layers["rivers"].id(): "  "}
    result = rename_layers(layers_in_groups([project.layerTreeRoot()]), mapping)
    assert (result.updated, result.unchanged, result.unmapped) == (0, 1, 2)
    assert layers["rivers"].name() == "rivers"


def test_layers_in_overlapping_groups_listed_once(project):
    project, layers = project
    root = project.layerTreeRoot()
    found = layers_in_groups([root.findGroup("Транспорт"), root.findGroup("Вода"), root])
    assert [layer.name() for layer in found] == ["roads", "rivers", "buildings"]


def test_mapping_json_roundtrip(tmp_path):
    path = str(tmp_path / "layers.json")
    save_mapping(path, {"roads_1": "Автодороги"})
    assert load_mapping(path) == {"roads_1": "Автодороги"}


def test_dialog_fills_table_and_renames(project):
    project, layers = project
    dlg = LayerRenamerDialog(get_iface())
    titles = [item.text(0) for item, _, _ in dlg._group_items]
    assert titles == ["Все слои проекта", "Транспорт", "Вода"]

    dlg.set_group_checked(["Транспорт", "Вода"])
    dlg._add_layers_from_groups()
    assert dlg._mapping() == {layers["rivers"].id(): "rivers"}
    assert dlg.table.item(0, 1).text() == "rivers"

    dlg.table.item(0, 2).setText("Реки")
    dlg._add_row(layers["buildings"].id(), "Здания")
    dlg._run()
    assert layers["rivers"].name() == "Реки"
    assert layers["buildings"].name() == "buildings"
    assert dlg.table.item(0, 1).text() == "Реки"


def test_dialog_state_saved_in_project(project):
    project, layers = project
    dlg = LayerRenamerDialog(get_iface())
    dlg.set_group_checked(["Транспорт"])
    dlg._add_row(layers["roads"].id(), "Автодороги")
    dlg.reject()

    reopened = LayerRenamerDialog(get_iface())
    assert reopened._mapping() == {layers["roads"].id(): "Автодороги"}
    assert reopened._checked_paths() == [["Транспорт"]]

    project.clear()
    reopened.refresh()
    assert reopened._mapping() == {}
    assert reopened._checked_paths() == []


def test_unknown_layer_id_marked_in_table(project):
    dlg = LayerRenamerDialog(get_iface())
    dlg._add_row("missing_id", "Имя")
    assert dlg.table.item(0, 1).text() == "— слоя нет в проекте —"


def test_plugin_loads_and_unloads(project):
    plugin = layer_renamer.classFactory(get_iface())
    plugin.initGui()
    plugin.run()
    assert plugin.dialog.isVisible()
    plugin.unload()
