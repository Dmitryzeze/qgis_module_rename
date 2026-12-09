"""GUI smoke test; run with the Python interpreter shipped with QGIS (QT_QPA_PLATFORM=offscreen works)."""
import os
import sys

import pytest

pytest.importorskip("qgis.core")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from qgis.core import QgsFeature, QgsProject, QgsVectorLayer  # noqa: E402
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
