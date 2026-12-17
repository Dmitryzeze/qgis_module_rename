"""Run with the Python interpreter shipped with QGIS (QT_QPA_PLATFORM=offscreen works)."""
import json
import os
import sys

import pytest

pytest.importorskip("qgis.core")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from qgis.core import QgsLineSymbol, QgsProject, QgsRuleBasedRenderer, QgsVectorLayer  # noqa: E402
from qgis.PyQt.QtCore import QSettings  # noqa: E402
from qgis.PyQt.QtWidgets import QMessageBox  # noqa: E402
from qgis.testing import start_app  # noqa: E402
from qgis.testing.mocked import get_iface  # noqa: E402

start_app()

import style_exporter  # noqa: E402
from style_exporter.dialog import APPLIER_FOLDER, SETTINGS_FOLDER, StyleExporterDialog  # noqa: E402
from style_exporter.export import LAYOUT_FILE, applier_key, export_styles, layer_key, style_file_name  # noqa: E402


def add_layer(name, geometry="LineString"):
    layer = QgsVectorLayer(geometry + "?field=fclass:string", name, "memory")
    root = QgsRuleBasedRenderer.Rule(None)
    root.appendChild(QgsRuleBasedRenderer.Rule(QgsLineSymbol(), 0, 0, "\"fclass\" = 'primary'", "регионального значения"))
    if geometry == "LineString":
        layer.setRenderer(QgsRuleBasedRenderer(root))
    QgsProject.instance().addMapLayer(layer)
    return layer


def qml_files(folder):
    return [f for f in os.listdir(folder) if f.endswith(".qml")]


class FakeLayer:
    def __init__(self, source, layer_id="x", provider="ogr"):
        self._source, self._id, self._provider = source, layer_id, provider
    def providerType(self):
        return self._provider

    def source(self):
        return self._source

    def id(self):
        return self._id


@pytest.fixture(autouse=True)
def clean_project(monkeypatch):
    def no_modal_warning(parent, title, text):
        raise AssertionError("warning shown: " + text)

    monkeypatch.setattr(QMessageBox, "warning", no_modal_warning)
    QgsProject.instance().clear()
    QSettings().remove(SETTINGS_FOLDER)
    QSettings().remove(APPLIER_FOLDER)


def test_style_file_name():
    assert style_file_name("Автодороги", "gis_osm_roads_free_1") == "Автодороги (gis_osm_roads_free_1).qml"
    assert style_file_name('Дороги: A/B', "k(1)") == "Дороги_ A_B (k).qml"
    assert style_file_name("Реки", " ") == "Реки.qml"
    assert style_file_name("", "roads") == "(roads).qml"


def test_layer_key(tmp_path):
    assert layer_key(FakeLayer("C:/nowhere/osm.gpkg|layername=gis_osm_pois_a_free_1")) == "gis_osm_pois_a_free_1"
    shp = tmp_path / "gis_osm_water_a_free_1.shp"
    shp.write_text("")
    assert layer_key(FakeLayer(str(shp) + "|layerid=0")) == "gis_osm_water_a_free_1"
    assert layer_key(add_layer("gis_osm_roads_free_1")) == "gis_osm_roads_free_1"
    assert layer_key(FakeLayer("memory?", "gis_osm_roads_free_3d648gd", "memory")) == "gis_osm_roads_free_3d648gd"


def test_exported_style_loads_back(tmp_path):
    roads = add_layer("gis_osm_roads_free_1")
    roads.setName("Автодороги")
    result = export_styles([(roads, style_file_name(roads.name(), layer_key(roads)))], str(tmp_path))
    path = tmp_path / "Автодороги (gis_osm_roads_free_1).qml"
    assert result.saved == [str(path)] and result.failed == []
    target = QgsVectorLayer("LineString?field=fclass:string", "t", "memory")
    assert target.loadNamedStyle(str(path))[1]
    assert target.renderer().type() == "RuleRenderer"
    assert target.renderer().rootRule().children()[0].filterExpression() == "\"fclass\" = 'primary'"


def test_export_into_missing_folder_reports_failure(tmp_path):
    blocker = tmp_path / "file"
    blocker.write_text("")
    result = export_styles([(add_layer("a"), "a.qml")], str(blocker / "sub"))
    assert result.saved == [] and len(result.failed) == 1


def test_dialog_exports_checked_layers_only(tmp_path):
    roads, water = add_layer("gis_osm_roads_free_1"), add_layer("gis_osm_water_a_free_1", "Polygon")
    QgsProject.instance().addMapLayer(QgsVectorLayer("None?field=a:string", "table", "memory"))
    dlg = StyleExporterDialog(get_iface())
    assert sorted(dlg._checked_layer_ids()) == sorted([roads.id(), water.id()])
    dlg.set_folder(str(tmp_path / "styles"))
    dlg.set_layer_checked(water.id(), False)
    dlg._run()
    assert qml_files(str(tmp_path / "styles")) == ["gis_osm_roads_free_1 (gis_osm_roads_free_1).qml"]


def test_refresh_keeps_checks_and_edited_keys():
    roads, water = add_layer("gis_osm_roads_free_1"), add_layer("gis_osm_water_a_free_1", "Polygon")
    dlg = StyleExporterDialog(get_iface())
    dlg.set_layer_checked(water.id(), False)
    dlg.set_key(roads.id(), "roads")
    dlg.refresh()
    assert dlg._checked_layer_ids() == [roads.id()]
    assert dlg.key(roads.id()) == "roads" and dlg.key(water.id()) == "gis_osm_water_a_free_1"


@pytest.mark.parametrize("answer, expected", [(QMessageBox.StandardButton.No, "old"), (QMessageBox.StandardButton.Yes, None)])
def test_existing_file_overwritten_only_after_confirmation(tmp_path, monkeypatch, answer, expected):
    add_layer("roads")
    existing = tmp_path / "roads (roads).qml"
    existing.write_text("old", encoding="utf-8")
    asked = []
    monkeypatch.setattr(QMessageBox, "question", lambda *args: asked.append(args) or answer)
    dlg = StyleExporterDialog(get_iface())
    dlg.set_folder(str(tmp_path))
    dlg._run()
    assert len(asked) == 1
    content = existing.read_text(encoding="utf-8")
    assert content == expected if expected else "<qgis" in content


def test_same_file_name_exported_once(tmp_path):
    first, second = add_layer("roads"), add_layer("roads")
    dlg = StyleExporterDialog(get_iface())
    dlg.set_folder(str(tmp_path))
    dlg._run()
    assert qml_files(str(tmp_path)) == ["roads (roads).qml"]
    assert first.id() != second.id()


def test_folder_defaults_to_style_applier_folder(tmp_path):
    QSettings().setValue(APPLIER_FOLDER, str(tmp_path))
    assert StyleExporterDialog(get_iface()).folder_edit.text() == str(tmp_path)
    StyleExporterDialog(get_iface()).set_folder(str(tmp_path / "other"))
    assert StyleExporterDialog(get_iface()).folder_edit.text() == str(tmp_path / "other")


def test_plugin_loads():
    plugin = style_exporter.classFactory(get_iface())
    plugin.initGui()
    plugin.run()
    assert plugin.dialog.isVisible()
    plugin.unload()
    assert plugin.dialog is None


def test_backslash_in_layer_name_stays_in_folder(tmp_path):
    layer = add_layer(r"..\..\escaped")
    name = style_file_name(layer.name(), "roads")
    result = export_styles([(layer, name)], str(tmp_path))
    assert not result.failed
    assert os.path.dirname(result.saved[0]) == str(tmp_path)
    assert "\\" not in name


def test_key_with_brackets_keeps_a_matching_part():
    assert style_file_name("Дороги", "roads_free(old)") == "Дороги (roads_free).qml"
    assert style_file_name("Дороги", "osm:gis_osm_roads_free_1") == "Дороги (gis_osm_roads_free_1).qml"
    assert applier_key("gis_osm_roads_free_1") == "gis_osm_roads_free"


def test_warns_when_style_applier_keys_coincide(tmp_path):
    first, second = add_layer("Дороги 1"), add_layer("Дороги 2")
    iface = get_iface()
    dialog = StyleExporterDialog(iface)
    dialog.set_folder(str(tmp_path))
    dialog.set_key(first.id(), "roads_1")
    dialog.set_key(second.id(), "roads_2")
    dialog._run()
    text = iface.messageBar().pushMessage.call_args[0][1]
    assert "Одинаковый ключ" in text and "Дороги 1" in text and "Дороги 2" in text


def test_layer_added_while_open_is_listed_and_checked(tmp_path):
    first = add_layer("Первый")
    dialog = StyleExporterDialog(get_iface())
    dialog.set_layer_checked(first.id(), False)
    second = add_layer("Второй")
    second_id = second.id()
    dialog.set_folder(str(tmp_path))
    dialog._run()
    assert qml_files(str(tmp_path)) == [style_file_name("Второй", layer_key(second))]
    QgsProject.instance().removeMapLayer(second_id)
    assert dialog.key(second_id) is None
    dialog.disconnect_project()


def csv_layer(path, name):
    path.write_text("id,x,y\n1,0,0\n", encoding="utf-8")
    return QgsVectorLayer(path.as_uri() + "?delimiter=,&xField=x&yField=y", name, "delimitedtext")


def test_csv_layer_key_is_file_name(tmp_path):
    layer = csv_layer(tmp_path / "gis_osm_places_free_1.csv", "Населённые пункты")
    assert layer.isValid()
    assert layer_key(layer) == "gis_osm_places_free_1"
    out = tmp_path / "styles"
    out.mkdir()
    result = export_styles([(layer, style_file_name(layer.name(), layer_key(layer)))], str(out))
    assert not result.failed
    assert qml_files(str(out)) == ["Населённые пункты (gis_osm_places_free_1).qml"]


def test_default_key_follows_source_change(tmp_path):
    layer = csv_layer(tmp_path / "old_roads.csv", "Дороги")
    new_source = csv_layer(tmp_path / "new_roads.csv", "x").source()
    QgsProject.instance().addMapLayer(layer)
    dialog = StyleExporterDialog(get_iface())
    assert dialog.key(layer.id()) == "old_roads"
    layer.setDataSource(new_source, "Дороги", "delimitedtext")
    dialog.refresh()
    assert dialog.key(layer.id()) == "new_roads"
    dialog.disconnect_project()


def test_failed_overwrite_keeps_existing_style(tmp_path, monkeypatch):
    import style_exporter.export as export

    layer = add_layer("Дороги")
    target = tmp_path / "Дороги (k).qml"
    target.write_text("old", encoding="utf-8")

    def broken_copy(src, dst):
        open(dst, "w").close()
        raise OSError("disk full")

    monkeypatch.setattr(export.shutil, "copyfile", broken_copy)
    result = export_styles([(layer, target.name)], str(tmp_path))
    assert result.failed and not result.saved
    assert target.read_text(encoding="utf-8") == "old"
    assert qml_files(str(tmp_path)) == [target.name]


def test_incomplete_style_does_not_replace_existing(tmp_path):
    class TruncatingLayer:
        def name(self):
            return "Дороги"

        def saveNamedStyle(self, path, categories=None):
            with open(path, "w", encoding="utf-8") as f:
                f.write("<qgis><renderer-v2")
            return "", True

    target = tmp_path / "Дороги (k).qml"
    target.write_text("old", encoding="utf-8")
    result = export_styles([(TruncatingLayer(), target.name)], str(tmp_path))
    assert result.failed and not result.saved
    assert target.read_text(encoding="utf-8") == "old"


def test_layout_saved_with_groups_order_and_visibility(tmp_path):
    project = QgsProject.instance()
    root = project.layerTreeRoot()

    def grouped(group, name, geometry):
        layer = QgsVectorLayer(geometry + "?field=fclass:string", name, "memory")
        project.addMapLayer(layer, False)
        group.addLayer(layer)
        return layer

    transport = root.addGroup("Транспорт")
    transport.setItemVisibilityChecked(False)
    roads = grouped(transport, "Автодороги", "LineString")
    built = root.addGroup("Застройка")
    houses = built.addGroup("Здания")
    buildings = grouped(houses, "Здания", "Polygon")
    root.findLayer(buildings.id()).setItemVisibilityChecked(False)
    skipped = grouped(built.addGroup("Пропущенная"), "Пропущенный", "Point")
    dialog = StyleExporterDialog(get_iface())
    dialog.set_layer_checked(skipped.id(), False)
    dialog.set_folder(str(tmp_path))
    dialog._run()
    with open(os.path.join(str(tmp_path), LAYOUT_FILE), encoding="utf-8") as f:
        tree = json.load(f)["tree"]
    roads_file = style_file_name("Автодороги", layer_key(roads))
    buildings_file = style_file_name("Здания", layer_key(buildings))
    assert tree == [
        {"group": "Транспорт", "visible": False, "children": [
            {"name": "Автодороги", "key": layer_key(roads), "style": roads_file, "visible": True},
        ]},
        {"group": "Застройка", "visible": True, "children": [
            {"group": "Здания", "visible": True, "children": [
                {"name": "Здания", "key": layer_key(buildings), "style": buildings_file, "visible": False},
            ]},
        ]},
    ]
    assert sorted(qml_files(str(tmp_path))) == sorted([roads_file, buildings_file])


def test_cyrillic_scratch_layer_gets_no_underscore_key(tmp_path):
    layer = add_layer("Дороги")
    assert layer.id().startswith("______")
    assert layer_key(layer) == ""
    assert layer_key(add_layer("roads")) == "roads"
    dialog = StyleExporterDialog(get_iface())
    dialog.set_folder(str(tmp_path))
    dialog._run()
    assert "Дороги.qml" in qml_files(str(tmp_path))


def test_source_change_while_open_exports_new_key(tmp_path):
    layer = csv_layer(tmp_path / "old_roads.csv", "Дороги")
    new_source = csv_layer(tmp_path / "new_roads.csv", "x").source()
    QgsProject.instance().addMapLayer(layer)
    dialog = StyleExporterDialog(get_iface())
    dialog.disconnect_project()
    layer.setDataSource(new_source, "Дороги", "delimitedtext")
    out = tmp_path / "styles"
    out.mkdir()
    dialog.set_folder(str(out))
    dialog._run()
    assert qml_files(str(out)) == ["Дороги (new_roads).qml"]


def test_layout_saved_from_chosen_group(tmp_path):
    project = QgsProject.instance()
    root = project.layerTreeRoot()
    base = QgsVectorLayer("Point?field=fclass:string", "Подложка", "memory")
    project.addMapLayer(base)
    transport = root.addGroup("Регион А").addGroup("Карта").addGroup("Транспорт")
    roads = QgsVectorLayer("LineString?field=fclass:string", "Автодороги", "memory")
    project.addMapLayer(roads, False)
    transport.addLayer(roads)
    dialog = StyleExporterDialog(get_iface())
    dialog.set_start_group([["Регион А", 0], ["Карта", 0]])
    assert dialog.start_combo.currentText().strip() == "Карта"
    dialog.set_folder(str(tmp_path))
    dialog._run()
    with open(os.path.join(str(tmp_path), LAYOUT_FILE), encoding="utf-8") as f:
        tree = json.load(f)["tree"]
    roads_file = style_file_name("Автодороги", layer_key(roads))
    assert tree == [
        {"group": "Транспорт", "visible": True, "children": [
            {"name": "Автодороги", "key": layer_key(roads), "style": roads_file, "visible": True},
        ]},
    ]
    assert roads_file in qml_files(str(tmp_path)) and len(qml_files(str(tmp_path))) == 2


def test_exported_style_has_only_how_the_layer_looks(tmp_path):
    layer = QgsVectorLayer("LineString?field=fclass:string", "Автодороги", "memory")
    layer.setFieldAlias(0, "Класс")
    form = layer.editFormConfig()
    form.setUiForm("O:/Украина/форма.ui")
    layer.setEditFormConfig(form)
    QgsProject.instance().addMapLayer(layer)
    result = export_styles([(layer, "Автодороги (roads).qml")], str(tmp_path))
    assert len(result.saved) == 1
    text = open(result.saved[0], encoding="utf-8").read()
    assert "<renderer-v2" in text and 'layerGeometryType' in text
    assert "Украина" not in text and "<aliases" not in text and "<fieldConfiguration" not in text


def test_moved_start_group_is_not_replaced_by_whole_project(tmp_path):
    project = QgsProject.instance()
    root = project.layerTreeRoot()
    region = root.addGroup("Регион А")
    other = root.addGroup("Регион Б")
    roads = QgsVectorLayer("LineString?field=fclass:string", "Автодороги", "memory")
    project.addMapLayer(roads, False)
    region.addGroup("Карта").addLayer(roads)
    iface = get_iface()
    dialog = StyleExporterDialog(iface)
    dialog.set_start_group([["Регион А", 0], ["Карта", 0]])
    card = region.children()[0]
    other.addChildNode(card.clone())
    region.removeChildNode(card)
    assert dialog.start_combo.currentIndex() == -1
    dialog.set_folder(str(tmp_path))
    dialog._run()
    assert not os.path.exists(os.path.join(str(tmp_path), LAYOUT_FILE))
    assert LAYOUT_FILE in iface.messageBar().pushMessage.call_args[0][1]
