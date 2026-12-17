"""Run with the Python interpreter shipped with QGIS (QT_QPA_PLATFORM=offscreen works)."""
import json
import os
import sys

import pytest

pytest.importorskip("qgis.core")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from qgis.core import QgsProject, QgsVectorFileWriter, QgsVectorLayer  # noqa: E402
from qgis.PyQt.QtCore import QSettings, Qt  # noqa: E402
from qgis.PyQt.QtWidgets import QMessageBox  # noqa: E402
from qgis.testing import start_app  # noqa: E402
from qgis.testing.mocked import get_iface  # noqa: E402

start_app()

import layer_name_exporter  # noqa: E402
from layer_name_exporter.dialog import SETTINGS_FILE, LayerNameExporterDialog  # noqa: E402
from layer_name_exporter.export import build_mapping, id_pattern  # noqa: E402


def add_layer(name, group=None, id_name="roads_free"):
    """A memory layer named `name` whose id is built from `id_name` (QGIS turns Cyrillic in ids into '_')."""
    layer = QgsVectorLayer("LineString?field=fclass:string", id_name, "memory")
    layer.setName(name)
    project = QgsProject.instance()
    if group is None:
        project.addMapLayer(layer)
    else:
        project.addMapLayer(layer, False)
        group.addLayer(layer)
    return layer


def read(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


@pytest.fixture(autouse=True)
def clean_project(monkeypatch):
    def no_modal_warning(parent, title, text):
        raise AssertionError("warning shown: " + text)

    monkeypatch.setattr(QMessageBox, "warning", no_modal_warning)
    QgsProject.instance().clear()
    QSettings().remove(SETTINGS_FILE)


def test_id_pattern():
    assert id_pattern("gis_osm_roads_free_3d648gd") == "gis_osm_roads_free"
    assert id_pattern("gis_osm_roads_free_1_0f6e3c1a_8b2d_4c55_9a7e_1234567890ab") == "gis_osm_roads_free_1"
    assert id_pattern("roads") == "roads"


def test_build_mapping_keeps_first_name_on_conflict():
    mapping, conflicts = build_mapping(
        [("roads", "Автодороги"), ("ROADS", "Дороги"), ("roads", "Автодороги"), ("rail", " "), (" ", "Пусто"), ("water ", "Вода")]
    )
    assert mapping == {"roads": "Автодороги", "water": "Вода"}
    assert conflicts == [("roads", ["Автодороги", "Дороги"])]


def test_exports_checked_layers_of_groups(tmp_path):
    root = QgsProject.instance().layerTreeRoot()
    transport = root.addGroup("Транспорт")
    roads = add_layer("Автодороги", transport)
    rail = add_layer("Железные дороги", transport)
    water = add_layer("Вода", root.addGroup("Гидрография"))
    iface = get_iface()
    dialog = LayerNameExporterDialog(iface)
    dialog.set_layer_checked(water.id(), False)
    dialog.set_key(rail.id(), "gis_osm_railways")
    path = str(tmp_path / "names")
    dialog.set_file(path)
    dialog._run()
    assert read(path + ".json") == {id_pattern(roads.id()): "Автодороги", "gis_osm_railways": "Железные дороги"}
    assert QSettings().value(SETTINGS_FILE) == path + ".json"


def test_refresh_keeps_checks_and_edited_keys_and_checks_new_layers(tmp_path):
    first = add_layer("Первый")
    edited = add_layer("Второй")
    dialog = LayerNameExporterDialog(get_iface())
    dialog.set_layer_checked(first.id(), False)
    dialog.set_key(edited.id(), "my_key")
    added = add_layer("Новый")
    added_id = added.id()
    assert dialog.key(edited.id()) == "my_key"
    path = str(tmp_path / "names.json")
    dialog.set_file(path)
    dialog._run()
    assert read(path) == {"my_key": "Второй", id_pattern(added_id): "Новый"}
    QgsProject.instance().removeMapLayer(added_id)
    assert dialog.key(added_id) is None
    dialog.disconnect_project()


@pytest.mark.parametrize("answer, expected", [(QMessageBox.StandardButton.Yes, "new"), (QMessageBox.StandardButton.No, "old")])
def test_existing_file_overwritten_only_after_confirmation(tmp_path, monkeypatch, answer, expected):
    layer = add_layer("new")
    path = tmp_path / "names.json"
    path.write_text(json.dumps({id_pattern(layer.id()): "old"}), encoding="utf-8")
    monkeypatch.setattr(QMessageBox, "question", lambda *args: answer)
    dialog = LayerNameExporterDialog(get_iface())
    dialog.set_file(str(path))
    dialog._run()
    assert read(str(path)) == {id_pattern(layer.id()): expected}


def test_layer_renamer_reads_the_file(tmp_path):
    """The file has the shape Layer Renamer's load_mapping accepts: an object of strings."""
    add_layer("Автодороги")
    path = str(tmp_path / "names.json")
    dialog = LayerNameExporterDialog(get_iface())
    dialog.set_file(path)
    dialog._run()
    data = read(path)
    assert isinstance(data, dict) and all(isinstance(k, str) and isinstance(v, str) for k, v in data.items())


def test_plugin_loads():
    plugin = layer_name_exporter.classFactory(get_iface())
    plugin.initGui()
    plugin.run()
    assert plugin.dialog is not None
    plugin.unload()
    assert plugin.dialog is None


def test_layer_in_two_groups_exported_from_either(tmp_path):
    root = QgsProject.instance().layerTreeRoot()
    first, second = root.addGroup("Первая"), root.addGroup("Вторая")
    layer = add_layer("Автодороги", first)
    second.addLayer(layer)
    dialog = LayerNameExporterDialog(get_iface())
    items = [item for item, lid, _ in dialog._layer_items if lid == layer.id()]
    assert len(items) == 2
    items[0].setCheckState(0, Qt.CheckState.Unchecked)
    path = str(tmp_path / "names.json")
    dialog.set_file(path)
    dialog._run()
    assert read(path) == {id_pattern(layer.id()): "Автодороги"}


def test_refresh_keeps_rows_of_shared_layer_apart(tmp_path):
    root = QgsProject.instance().layerTreeRoot()
    first, second = root.addGroup("Первая"), root.addGroup("Вторая")
    layer = add_layer("Автодороги", first)
    second.addLayer(layer)
    dialog = LayerNameExporterDialog(get_iface())
    rows = [(item, edit) for item, lid, edit in dialog._layer_items if lid == layer.id()]
    rows[0][0].setCheckState(0, Qt.CheckState.Unchecked)
    rows[0][1].setText("excluded")
    add_layer("Другой", root)
    rows = [(item, edit) for item, lid, edit in dialog._layer_items if lid == layer.id()]
    assert [item.checkState(0) for item, _ in rows] == [Qt.CheckState.Unchecked, Qt.CheckState.Checked]
    assert [edit.text() for _, edit in rows] == ["excluded", id_pattern(layer.id())]
    path = str(tmp_path / "names.json")
    dialog.set_file(path)
    dialog._run()
    assert "excluded" not in read(path)


def test_layer_name_spaces_kept():
    mapping, _ = build_mapping([(" roads ", " Автодороги ")])
    assert mapping == {"roads": " Автодороги "}


def test_cleared_key_stays_cleared_on_refresh():
    layer = add_layer("Автодороги")
    dialog = LayerNameExporterDialog(get_iface())
    dialog.set_key(layer.id(), "")
    add_layer("Другой")
    assert dialog.key(layer.id()) == ""


def test_cyrillic_layer_exported_with_source_file_key(tmp_path):
    csv = tmp_path / "gis_osm_roads_free_1.csv"
    csv.write_text("id,x,y\n1,0,0\n", encoding="utf-8")
    layer = QgsVectorLayer(csv.as_uri() + "?delimiter=,&xField=x&yField=y", "Автодороги", "delimitedtext")
    assert layer.isValid()
    QgsProject.instance().addMapLayer(layer)
    assert "gis_osm" not in layer.id()
    dialog = LayerNameExporterDialog(get_iface())
    assert dialog.key(layer.id()) == "gis_osm_roads_free_1"
    path = str(tmp_path / "names.json")
    dialog.set_file(path)
    dialog._run()
    assert read(path) == {"gis_osm_roads_free_1": "Автодороги"}


def test_gpkg_layername_exported_whole(tmp_path):
    gpkg = str(tmp_path / "map.gpkg")
    source = QgsVectorLayer("LineString?crs=EPSG:4326", "x", "memory")
    options = QgsVectorFileWriter.SaveVectorOptions()
    options.driverName, options.layerName = "GPKG", "gis_osm_roads_free_3d648gd"
    QgsVectorFileWriter.writeAsVectorFormatV3(source, gpkg, QgsProject.instance().transformContext(), options)
    layer = QgsVectorLayer(gpkg + "|layername=gis_osm_roads_free_3d648gd", "Автодороги", "ogr")
    assert layer.isValid()
    QgsProject.instance().addMapLayer(layer)
    dialog = LayerNameExporterDialog(get_iface())
    assert dialog.key(layer.id()) == "gis_osm_roads_free_3d648gd"


def test_cyrillic_scratch_layer_gets_no_underscore_key():
    layer = add_layer("Автодороги", id_name="Автодороги")
    assert layer.id().startswith("__________")
    dialog = LayerNameExporterDialog(get_iface())
    assert dialog.key(layer.id()) == ""


def test_refresh_keeps_rows_of_shared_layer_in_same_named_groups():
    root = QgsProject.instance().layerTreeRoot()
    first, second = root.addGroup("Копия"), root.addGroup("Копия")
    layer = add_layer("Автодороги", first)
    second.addLayer(layer)
    dialog = LayerNameExporterDialog(get_iface())
    rows = [(item, edit) for item, lid, edit in dialog._layer_items if lid == layer.id()]
    rows[1][0].setCheckState(0, Qt.CheckState.Unchecked)
    rows[1][1].setText("excluded")
    add_layer("Другой", root)
    rows = [(item, edit) for item, lid, edit in dialog._layer_items if lid == layer.id()]
    assert [item.checkState(0) for item, _ in rows] == [Qt.CheckState.Checked, Qt.CheckState.Unchecked]
    assert [edit.text() for _, edit in rows] == [id_pattern(layer.id()), "excluded"]


def test_untouched_key_follows_new_source(tmp_path, monkeypatch):
    def csv_uri(stem):
        path = tmp_path / (stem + ".csv")
        path.write_text("id,x,y\n1,0,0\n", encoding="utf-8")
        return path.as_uri() + "?delimiter=,&xField=x&yField=y"

    layer = QgsVectorLayer(csv_uri("gis_osm_roads_free_1"), "Реки", "delimitedtext")
    QgsProject.instance().addMapLayer(layer)
    dialog = LayerNameExporterDialog(get_iface())
    layer.setDataSource(csv_uri("gis_osm_waterways_free_1"), "Реки", "delimitedtext")
    path = str(tmp_path / "names.json")
    dialog.set_file(path)
    shown = []
    monkeypatch.setattr(QMessageBox, "information", lambda parent, title, text: shown.append(text))
    dialog._run()
    assert shown and not os.path.exists(path)
    assert dialog.key(layer.id()) == "gis_osm_waterways_free_1"
    dialog._run()
    assert read(path) == {"gis_osm_waterways_free_1": "Реки"}
    assert len(shown) == 1


@pytest.mark.skipif(sys.platform == "win32", reason="symbolic links need extra rights on Windows")
def test_overwrite_through_symlink_updates_target(tmp_path):
    from layer_name_exporter.export import save_mapping

    target = tmp_path / "real.json"
    target.write_text("{}", encoding="utf-8")
    link = tmp_path / "link.json"
    link.symlink_to(target)
    save_mapping(str(link), {"roads": "Дороги"})
    assert link.is_symlink()
    assert read(str(target)) == {"roads": "Дороги"}


def test_numeric_source_name_kept(tmp_path):
    csv = tmp_path / "2024.csv"
    csv.write_text("id,x,y\n1,0,0\n", encoding="utf-8")
    layer = QgsVectorLayer(csv.as_uri() + "?delimiter=,&xField=x&yField=y", "Дороги", "delimitedtext")
    QgsProject.instance().addMapLayer(layer)
    dialog = LayerNameExporterDialog(get_iface())
    assert dialog.key(layer.id()) == "2024"
