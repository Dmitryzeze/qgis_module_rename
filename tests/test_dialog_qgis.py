"""GUI smoke test; run with the Python interpreter shipped with QGIS (QT_QPA_PLATFORM=offscreen works)."""
import os
import sys

import pytest

pytest.importorskip("qgis.core")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from qgis.core import QgsFeature, QgsField, QgsProject, QgsVectorLayer  # noqa: E402
from qgis.PyQt.QtCore import QMetaType  # noqa: E402
from qgis.testing import start_app  # noqa: E402
from qgis.testing.mocked import get_iface  # noqa: E402

start_app()

import fclass_renamer  # noqa: E402
from fclass_renamer.dialog import FclassRenamerDialog  # noqa: E402


def make_layer():
    layer = QgsVectorLayer("LineString?field=fclass:string", "roads", "memory")
    feats = []
    for v in ["gis_transport_free", "gis_railways_free"]:
        f = QgsFeature(layer.fields())
        f["fclass"] = v
        feats.append(f)
    layer.dataProvider().addFeatures(feats)
    QgsProject.instance().addMapLayer(layer)
    return layer


def test_plugin_loads_and_unloads():
    iface = get_iface()
    plugin = fclass_renamer.classFactory(iface)
    plugin.initGui()
    plugin.run()
    assert plugin.dialog.isVisible()
    plugin.unload()


def test_dialog_renames_layer():
    layer = make_layer()
    dlg = FclassRenamerDialog(get_iface())
    dlg.set_layer(layer)
    dlg._set_mapping({"gis_transport_free": "Автодорога"})
    assert dlg.source_field_combo.currentField() == "fclass"
    assert dlg.target_field_combo.currentText() == "name"

    dlg._add_values_from_layer()
    assert dlg._mapping() == {"gis_transport_free": "Автодорога", "gis_railways_free": ""}
    dlg.table.item(1, 1).setText("Железная дорога")

    dlg._run()
    assert [f["name"] for f in layer.getFeatures()] == ["Автодорога", "Железная дорога"]
    QgsProject.instance().removeMapLayer(layer)


def test_source_field_falls_back_to_fclass():
    from fclass_renamer.dialog import SETTINGS_PREFIX

    layer = QgsVectorLayer("Point?field=osm:string&field=fclass:string", "pts", "memory")
    other = QgsVectorLayer("Point?field=osm:string", "other", "memory")
    QgsProject.instance().addMapLayers([layer, other])
    dlg = FclassRenamerDialog(get_iface())
    dlg.settings.setValue(SETTINGS_PREFIX + "source_field", "missing")
    try:
        dlg.set_layer(layer)
        assert dlg.source_field_combo.currentField() == "fclass"
        dlg.set_layer(other)
        assert dlg.source_field_combo.currentField() == ""
    finally:
        dlg.settings.remove(SETTINGS_PREFIX + "source_field")
        QgsProject.instance().removeMapLayers([layer.id(), other.id()])


def test_source_field_ignores_aliases():
    layer = QgsVectorLayer("Point?field=osm:string&field=other:string", "pts", "memory")
    layer.setFieldAlias(1, "fclass")
    QgsProject.instance().addMapLayer(layer)
    dlg = FclassRenamerDialog(get_iface())
    try:
        dlg.set_layer(layer)
        assert dlg.source_field_combo.currentField() == ""
    finally:
        QgsProject.instance().removeMapLayer(layer.id())


def test_target_field_with_trailing_space_is_kept():
    layer = make_layer()
    layer.dataProvider().addAttributes([QgsField("name ", QMetaType.Type.QString), QgsField("name", QMetaType.Type.QString)])
    layer.updateFields()
    dlg = FclassRenamerDialog(get_iface())
    try:
        dlg.set_layer(layer)
        dlg._set_mapping({"gis_transport_free": "Автодорога"})
        dlg.target_field_combo.setEditText("name ")
        dlg._run()
        feature = next(layer.getFeatures())
        assert feature["name "] == "Автодорога"
        assert not feature["name"]
    finally:
        QgsProject.instance().removeMapLayer(layer.id())


def test_stored_target_field_keeps_trailing_space():
    layer = make_layer()
    layer.dataProvider().addAttributes([QgsField("name ", QMetaType.Type.QString)])
    layer.updateFields()
    dlg = FclassRenamerDialog(get_iface())
    try:
        dlg.set_layer(layer)
        dlg.target_field_combo.setEditText("name ")
        dlg._store_settings()
        assert dlg.settings.value("fclass_renamer/target_field") == "name "
    finally:
        QgsProject.instance().removeMapLayer(layer.id())


def test_closing_keeps_mapping_edits():
    dlg = FclassRenamerDialog(get_iface())
    dlg._set_mapping({"gis_transport_free": "Автодорога", "gis_roads_free": "Дорога"})
    dlg.reject()
    reopened = FclassRenamerDialog(get_iface())
    assert reopened._mapping()["gis_roads_free"] == "Дорога"
    reopened._set_mapping({"gis_transport_free": "Автодорога"})
    reopened.reject()


def test_target_field_case_variant_with_trailing_space_is_kept():
    layer = make_layer()
    layer.dataProvider().addAttributes([QgsField("name ", QMetaType.Type.QString), QgsField("name", QMetaType.Type.QString)])
    layer.updateFields()
    dlg = FclassRenamerDialog(get_iface())
    try:
        dlg.set_layer(layer)
        dlg._set_mapping({"gis_transport_free": "Автодорога"})
        dlg.target_field_combo.setEditText("NAME ")
        dlg._run()
        feature = next(layer.getFeatures())
        assert feature["name "] == "Автодорога"
        assert not feature["name"]
    finally:
        QgsProject.instance().removeMapLayer(layer.id())


def test_unload_keeps_mapping_edits():
    plugin = fclass_renamer.classFactory(get_iface())
    plugin.initGui()
    plugin.run()
    plugin.dialog._set_mapping({"gis_transport_free": "Автодорога", "gis_roads_free": "Дорога"})
    plugin.unload()
    reopened = FclassRenamerDialog(get_iface())
    assert reopened._mapping()["gis_roads_free"] == "Дорога"
    reopened._set_mapping({"gis_transport_free": "Автодорога"})
    reopened.reject()


def test_source_field_exact_name_wins_over_alias():
    layer = QgsVectorLayer("Point?field=osm:string&field=fclass:string", "pts", "memory")
    layer.setFieldAlias(0, "fclass")
    QgsProject.instance().addMapLayer(layer)
    dlg = FclassRenamerDialog(get_iface())
    try:
        dlg.set_layer(layer)
        assert dlg.source_field_combo.currentField() == "fclass"
    finally:
        QgsProject.instance().removeMapLayer(layer.id())
