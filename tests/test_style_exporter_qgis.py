"""Run with the Python interpreter shipped with QGIS (QT_QPA_PLATFORM=offscreen works)."""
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
from style_exporter.export import export_styles, layer_key, style_file_name  # noqa: E402


def add_layer(name, geometry="LineString"):
    layer = QgsVectorLayer(geometry + "?field=fclass:string", name, "memory")
    root = QgsRuleBasedRenderer.Rule(None)
    root.appendChild(QgsRuleBasedRenderer.Rule(QgsLineSymbol(), 0, 0, "\"fclass\" = 'primary'", "регионального значения"))
    if geometry == "LineString":
        layer.setRenderer(QgsRuleBasedRenderer(root))
    QgsProject.instance().addMapLayer(layer)
    return layer


class FakeLayer:
    def __init__(self, source, layer_id="x"):
        self._source, self._id = source, layer_id

    def source(self):
        return self._source

    def id(self):
        return self._id


@pytest.fixture(autouse=True)
def clean_project():
    QgsProject.instance().clear()
    QSettings().remove(SETTINGS_FOLDER)
    QSettings().remove(APPLIER_FOLDER)


def test_style_file_name():
    assert style_file_name("Автодороги", "gis_osm_roads_free_1") == "Автодороги (gis_osm_roads_free_1).qml"
    assert style_file_name('Дороги: A/B', "k(1)") == "Дороги_ A_B (k_1_).qml"
    assert style_file_name("Реки", " ") == "Реки.qml"
    assert style_file_name("", "roads") == "(roads).qml"


def test_layer_key(tmp_path):
    assert layer_key(FakeLayer("C:/nowhere/osm.gpkg|layername=gis_osm_pois_a_free_1")) == "gis_osm_pois_a_free_1"
    shp = tmp_path / "gis_osm_water_a_free_1.shp"
    shp.write_text("")
    assert layer_key(FakeLayer(str(shp) + "|layerid=0")) == "gis_osm_water_a_free_1"
    assert layer_key(add_layer("gis_osm_roads_free_1")) == "gis_osm_roads_free_1"
    assert layer_key(FakeLayer("memory?", "gis_osm_roads_free_3d648gd")) == "gis_osm_roads_free_3d648gd"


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
    assert os.listdir(str(tmp_path / "styles")) == ["gis_osm_roads_free_1 (gis_osm_roads_free_1).qml"]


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
    assert os.listdir(str(tmp_path)) == ["roads (roads).qml"]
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
