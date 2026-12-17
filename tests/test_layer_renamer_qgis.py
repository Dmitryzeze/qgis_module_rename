"""Run with the Python interpreter shipped with QGIS (QT_QPA_PLATFORM=offscreen works)."""
import os
import sys

import pytest

pytest.importorskip("qgis.core")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from qgis.core import QgsProject, QgsVectorLayer  # noqa: E402
from qgis.PyQt.QtCore import Qt  # noqa: E402
from qgis.testing import start_app  # noqa: E402
from qgis.testing.mocked import get_iface  # noqa: E402

start_app()

import layer_renamer  # noqa: E402
from layer_renamer.dialog import LayerRenamerDialog  # noqa: E402
from layer_renamer.renamer import (  # noqa: E402
    id_pattern,
    layers_in_groups,
    load_mapping,
    matching_name,
    rename_layers,
    save_mapping,
)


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
    assert dlg._mapping() == {"rivers": "rivers"}
    assert dlg.table.item(0, 1).text() == "1: rivers"
    dlg._add_layers_from_groups()
    assert dlg.table.rowCount() == 1

    dlg.table.item(0, 2).setText("Реки")
    dlg._add_row(layers["buildings"].id(), "Здания")
    dlg._run()
    assert layers["rivers"].name() == "Реки"
    assert layers["buildings"].name() == "buildings"
    assert dlg.table.item(0, 1).text() == "1: Реки"


def test_dialog_state_saved_in_project(project):
    project, layers = project
    dlg = LayerRenamerDialog(get_iface())
    dlg.set_group_checked(["Транспорт"])
    dlg._add_row(layers["roads"].id(), "Автодороги")
    dlg.reject()

    reopened = LayerRenamerDialog(get_iface())
    assert reopened._mapping() == {layers["roads"].id(): "Автодороги"}
    assert reopened._checked_paths() == [[["Транспорт", 0]]]

    project.clear()
    reopened.refresh()
    assert reopened._mapping() == {}
    assert reopened._checked_paths() == []


def test_unknown_layer_id_marked_in_table(project):
    dlg = LayerRenamerDialog(get_iface())
    dlg._add_row("missing_id", "Имя")
    assert dlg.table.item(0, 1).text() == "— нет слоёв —"


def test_plugin_loads_and_unloads(project):
    plugin = layer_renamer.classFactory(get_iface())
    plugin.initGui()
    plugin.run()
    assert plugin.dialog.isVisible()
    plugin.unload()


def test_id_pattern_strips_unique_suffix():
    assert id_pattern("gis_osm_roads_free_3d648gd") == "gis_osm_roads_free"
    assert id_pattern("roads_free_3f2a1c9e_8d4b_4c1e_9a7f_2b6d5e8c0a11") == "roads_free"
    assert id_pattern("roads") == "roads"


def test_matching_name_by_part_of_layer_id():
    mapping = {"gis_osm_roads_free": "Автодороги", "roads": "Дороги", "rail": "  "}
    assert matching_name("gis_osm_roads_free_3d648gd", mapping) == "Автодороги"
    assert matching_name("GIS_OSM_ROADS_FREE_1", mapping) == "Автодороги"
    assert matching_name("osm_roads_2", mapping) == "Дороги"
    assert matching_name("gis_osm_railways_free_1", mapping) is None


def test_rename_by_part_of_layer_id_in_selected_groups():
    project = QgsProject.instance()
    project.clear()
    root = project.layerTreeRoot()
    inside, outside = root.addGroup("Выбранная"), root.addGroup("Другая")
    layers = []
    for group in (inside, inside, outside):
        layer = QgsVectorLayer("LineString", "gis_osm_roads_free", "memory")
        project.addMapLayer(layer, False)
        group.addLayer(layer)
        layers.append(layer)
    assert layers[0].id().startswith("gis_osm_roads_free_")
    result = rename_layers(layers_in_groups([inside]), {"gis_osm_roads_free": "Автодороги"})
    assert result.updated == 2
    assert [layer.name() for layer in layers] == ["Автодороги", "Автодороги", "gis_osm_roads_free"]
    project.clear()


def test_generated_rules_keep_longer_ids(project):
    project, layers = project
    roads_free = QgsVectorLayer("Point", "roads_free", "memory")
    project.addMapLayer(roads_free, False)
    project.layerTreeRoot().findGroup("Транспорт").addLayer(roads_free)
    dlg = LayerRenamerDialog(get_iface())
    dlg.set_group_checked(["Транспорт"])
    dlg._add_layers_from_groups()
    assert dlg._mapping() == {"roads": "roads", "rivers": "rivers", "roads_free": "roads_free"}
    dlg._run()
    assert roads_free.name() == "roads_free"
    assert layers["roads"].name() == "roads"


def test_dialog_follows_project_switch(project, tmp_path):
    project, layers = project
    dlg = LayerRenamerDialog(get_iface())
    dlg.set_group_checked(["Транспорт"])
    dlg._add_row(layers["roads"].id(), "Автодороги")
    dlg.table.item(0, 2).setText("Дороги")
    path = str(tmp_path / "project.qgz")
    assert project.write(path)

    project.clear()
    assert dlg._mapping() == {}
    assert [item.text(0) for item, _, _ in dlg._group_items] == ["Все слои проекта"]

    assert project.read(path)
    assert list(dlg._mapping().values()) == ["Дороги"]
    assert dlg._checked_paths() == [[["Транспорт", 0]]]
    dlg.disconnect_project()


def test_run_marks_project_dirty(project):
    project, layers = project
    dlg = LayerRenamerDialog(get_iface())
    dlg.set_group_checked([])
    dlg._add_row("roads", "Автодороги")
    project.setDirty(False)
    dlg._run()
    assert layers["roads"].name() == "Автодороги"
    assert project.isDirty()


def test_same_named_groups_kept_apart(project):
    project, layers = project
    root = project.layerTreeRoot()
    root.addGroup("Транспорт").addLayer(layers["buildings"])
    dlg = LayerRenamerDialog(get_iface())
    dlg._group_items[3][0].setCheckState(0, Qt.CheckState.Checked)  # second "Транспорт"
    assert dlg._checked_paths() == [[["Транспорт", 1]]]
    dlg.refresh()
    assert dlg._checked_paths() == [[["Транспорт", 1]]]
    assert layers_in_groups(dlg._checked_groups()) == [layers["buildings"]]


def test_deleted_group_skipped(project):
    project, layers = project
    dlg = LayerRenamerDialog(get_iface())
    dlg.set_group_checked(["Транспорт", "Вода"])
    dlg.set_group_checked([])
    transport = project.layerTreeRoot().findGroup("Транспорт")
    transport.removeChildNode(transport.findGroup("Вода"))
    dlg._add_row("rivers", "Реки")
    dlg._add_row("buildings", "Здания")
    dlg._run()
    assert layers["buildings"].name() == "Здания"


def test_blank_duplicate_row_keeps_name(project):
    dlg = LayerRenamerDialog(get_iface())
    dlg._add_row("roads", "Автодороги")
    dlg._add_row("roads", " ")
    assert dlg._mapping() == {"roads": "Автодороги"}


def test_deleted_group_not_replaced_by_same_named_sibling(project):
    project, layers = project
    root = project.layerTreeRoot()
    root.addGroup("Транспорт").addLayer(layers["buildings"])
    dlg = LayerRenamerDialog(get_iface())
    dlg.set_group_checked(["Транспорт"])
    root.removeChildNode(root.findGroup("Транспорт"))
    assert dlg._checked_groups() == []


def test_failed_save_keeps_existing_file(tmp_path):
    path = str(tmp_path / "layers.json")
    save_mapping(path, {"roads": "Автодороги"})
    with pytest.raises(TypeError):
        save_mapping(path, {"roads": object()})
    assert load_mapping(path) == {"roads": "Автодороги"}
    assert os.listdir(str(tmp_path)) == ["layers.json"]


def test_auto_fill_leaves_name_blank_for_differently_named_layers(project):
    project, layers = project
    group = project.layerTreeRoot().findGroup("Транспорт")
    other = QgsVectorLayer("Point", "roads", "memory")
    project.addMapLayer(other, False)
    group.addLayer(other)
    other.setName("Дороги")
    dlg = LayerRenamerDialog(get_iface())
    dlg.set_group_checked(["Транспорт"])
    dlg._add_layers_from_groups()
    assert dlg._mapping() == {"roads": "", "rivers": "rivers"}
    dlg._run()
    assert (layers["roads"].name(), other.name()) == ("roads", "Дороги")


def test_all_rows_kept_in_project(project):
    dlg = LayerRenamerDialog(get_iface())
    dlg._add_row("roads", "Автодороги")
    dlg._add_row("roads", "Дороги")
    dlg._add_row("", "Реки")
    dlg._add_row("", "")
    dlg.reject()
    reopened = LayerRenamerDialog(get_iface())
    assert reopened._rows() == [["roads", "Автодороги"], ["roads", "Дороги"], ["", "Реки"]]


def test_untouched_dialog_keeps_project_clean(project):
    project, layers = project
    project.setDirty(False)
    dlg = LayerRenamerDialog(get_iface())
    dlg.reject()
    assert not project.isDirty()


def test_auto_fill_does_not_take_over_existing_rules(project):
    project, layers = project
    group = project.layerTreeRoot().addGroup("Новая")
    covered, uncovered = QgsVectorLayer("Point", "roads_free", "memory"), QgsVectorLayer("Point", "roads_fre", "memory")
    for layer in (covered, uncovered):
        project.addMapLayer(layer, False)
        group.addLayer(layer)
    dlg = LayerRenamerDialog(get_iface())
    dlg.set_group_checked(["Новая"])
    dlg._add_row("free", "Дороги")
    dlg._add_layers_from_groups()
    assert dlg._mapping() == {"free": "Дороги"}
    dlg._run()
    assert (covered.name(), uncovered.name()) == ("Дороги", "roads_fre")


def test_embedded_layers_not_renamed(project, tmp_path):
    project, layers = project
    source = QgsProject()
    source_layer = QgsVectorLayer("Point", "roads_embedded", "memory")
    source.addMapLayer(source_layer, False)
    source.layerTreeRoot().addGroup("Источник").addLayer(source_layer)
    path = str(tmp_path / "source.qgs")
    assert source.write(path)
    group = project.createEmbeddedGroup("Источник", path, [])
    assert group is not None
    project.layerTreeRoot().addChildNode(group)
    embedded = project.mapLayer(source_layer.id())
    assert project.layerIsEmbedded(embedded.id())
    dlg = LayerRenamerDialog(get_iface())
    dlg.set_group_checked([])
    dlg._add_row("roads", "Автодороги")
    dlg._run()
    assert layers["roads"].name() == "Автодороги"
    assert embedded.name() == "roads_embedded"


def test_deleted_checked_group_selection_not_moved_to_sibling(project):
    project, layers = project
    root = project.layerTreeRoot()
    first, second = root.addGroup("Дубль"), root.addGroup("Дубль")
    dlg = LayerRenamerDialog(get_iface())
    dlg.set_group_checked(["Дубль"])
    dlg.reject()
    root.removeChildNode(first)
    reopened = LayerRenamerDialog(get_iface())
    assert reopened._checked_groups() == []
    reopened.reject()
    assert LayerRenamerDialog(get_iface())._checked_groups() == []


def osm_layer(folder, file_stem, name):
    """A point CSV layer whose source is <file_stem>.csv; a Cyrillic name gives a layer id of underscores."""
    path = folder / (file_stem + ".csv")
    path.write_text("id,x,y\n1,0,0\n", encoding="utf-8")
    return QgsVectorLayer(path.as_uri() + "?delimiter=,&xField=x&yField=y", name, "delimitedtext")


def test_cyrillic_layer_names_matched_by_source_file(tmp_path):
    project = QgsProject.instance()
    project.clear()
    group = project.layerTreeRoot().addGroup("Карта")
    roads = osm_layer(tmp_path, "gis_osm_roads_free_1", "Дороги")
    rivers = osm_layer(tmp_path, "gis_osm_waterways_free_1", "Реки")
    for layer in (roads, rivers):
        assert layer.isValid()
        project.addMapLayer(layer, False)
        group.addLayer(layer)
    assert "gis_osm" not in roads.id()
    dlg = LayerRenamerDialog(get_iface())
    dlg.set_group_checked(["Карта"])
    dlg._add_layers_from_groups()
    assert dlg._mapping() == {"gis_osm_roads_free_1": "Дороги", "gis_osm_waterways_free_1": "Реки"}
    dlg._set_mapping({"gis_osm_roads_free_1": "Автодороги"})
    assert dlg.table.item(0, 1).text() == "1: Дороги"
    dlg._run()
    assert (roads.name(), rivers.name()) == ("Автодороги", "Реки")
    project.clear()


def test_auto_fill_keeps_shorter_rule_when_longer_rule_names_the_other_layer(project):
    project, layers = project
    group = project.layerTreeRoot().addGroup("Новая")
    covered, uncovered = QgsVectorLayer("Point", "roads_free_x", "memory"), QgsVectorLayer("Point", "roads_free", "memory")
    for layer in (covered, uncovered):
        project.addMapLayer(layer, False)
        group.addLayer(layer)
    dlg = LayerRenamerDialog(get_iface())
    dlg.set_group_checked(["Новая"])
    dlg._add_row("roads_free_x", "Дороги X")
    dlg._add_layers_from_groups()
    assert dlg._mapping() == {"roads_free_x": "Дороги X", "roads_free": "roads_free"}
    dlg._run()
    assert (covered.name(), uncovered.name()) == ("Дороги X", "roads_free")


def test_source_name_of_zipped_shapefile(tmp_path):
    import zipfile

    from qgis.core import QgsVectorFileWriter

    from layer_renamer.renamer import source_name

    memory = QgsVectorLayer("LineString?crs=EPSG:4326", "x", "memory")
    shp = str(tmp_path / "gis_osm_roads_free_1.shp")
    options = QgsVectorFileWriter.SaveVectorOptions()
    options.driverName = "ESRI Shapefile"
    QgsVectorFileWriter.writeAsVectorFormatV3(memory, shp, QgsProject.instance().transformContext(), options)
    archive = tmp_path / "osm.zip"
    with zipfile.ZipFile(archive, "w") as z:
        for part in tmp_path.glob("gis_osm_roads_free_1.*"):
            z.write(part, part.name)
    layer = QgsVectorLayer("/vsizip/{}/gis_osm_roads_free_1.shp".format(archive.as_posix()), "Дороги", "ogr")
    assert layer.isValid()
    assert source_name(layer) == "gis_osm_roads_free_1"


def test_auto_fill_ignores_blank_rows_when_protecting_rules(project):
    project, layers = project
    group = project.layerTreeRoot().addGroup("Новая")
    covered, uncovered = QgsVectorLayer("Point", "roads_free_x", "memory"), QgsVectorLayer("Point", "roads_free", "memory")
    for layer in (covered, uncovered):
        project.addMapLayer(layer, False)
        group.addLayer(layer)
    dlg = LayerRenamerDialog(get_iface())
    dlg.set_group_checked(["Новая"])
    dlg._add_row("roads_free_x", "")
    dlg._add_row("free_x", "Дороги")
    dlg._add_layers_from_groups()
    assert dlg._mapping() == {"roads_free_x": "", "free_x": "Дороги"}
    dlg._run()
    assert (covered.name(), uncovered.name()) == ("Дороги", "roads_free")
