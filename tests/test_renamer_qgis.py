"""Integration test; run with the Python interpreter shipped with QGIS."""
import os
import sys

import pytest

qgis_core = pytest.importorskip("qgis.core")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from qgis.core import QgsFeature, QgsVectorLayer  # noqa: E402
from qgis.testing import start_app  # noqa: E402

from fclass_renamer.renamer import rename_features  # noqa: E402

start_app()


def make_layer(fields="field=fclass:string"):
    layer = QgsVectorLayer("Point?" + fields, "test", "memory")
    values = ["gis_transport_free", "gis_roads_free", None, "gis_transport_free"]
    feats = []
    for v in values:
        f = QgsFeature(layer.fields())
        f["fclass"] = v
        feats.append(f)
    layer.dataProvider().addFeatures(feats)
    return layer


def names(layer, field="name"):
    return [f[field] for f in layer.getFeatures()]


def test_creates_field_and_renames():
    layer = make_layer()
    result = rename_features(layer, "fclass", "name", {"gis_transport_free": "Автодорога"})
    assert not layer.isEditable()
    assert result.updated == 2 and result.unmapped == 2
    assert result.unmapped_values == {"gis_roads_free"}
    got = names(layer)
    assert got[0] == got[3] == "Автодорога"
    assert got[1] in (None, "") or str(got[1]) == "NULL"


def test_existing_field_selected_only_and_unchanged():
    layer = make_layer("field=fclass:string&field=name:string")
    ids = [f.id() for f in layer.getFeatures()]
    layer.selectByIds([ids[0], ids[1]])
    result = rename_features(
        layer, "fclass", "name", {"gis_transport_free": "Автодорога", "gis_roads_free": "Дорога"}, selected_only=True
    )
    assert result.updated == 2
    assert names(layer)[:2] == ["Автодорога", "Дорога"]
    assert str(names(layer)[3]) in ("NULL", "None")
    again = rename_features(layer, "fclass", "name", {"gis_transport_free": "Автодорога"}, selected_only=True)
    assert again.updated == 0 and again.unchanged == 1


def test_keeps_edit_session_open_and_undoable():
    layer = make_layer("field=fclass:string&field=name:string")
    layer.startEditing()
    rename_features(layer, "fclass", "name", {"GIS_TRANSPORT_FREE": "Автодорога"}, case_sensitive=False)
    assert layer.isEditable()
    assert names(layer)[0] == "Автодорога"
    layer.undoStack().undo()
    assert str(names(layer)[0]) in ("NULL", "None")
    layer.rollBack()


def test_missing_source_field():
    layer = make_layer()
    with pytest.raises(ValueError):
        rename_features(layer, "nope", "name", {"a": "b"})


def test_read_only_target_field_raises():
    from qgis.core import QgsField
    from qgis.PyQt.QtCore import QMetaType

    layer = make_layer()
    layer.addExpressionField("'x'", QgsField("name", QMetaType.Type.QString))
    with pytest.raises(RuntimeError):
        rename_features(layer, "fclass", "name", {"gis_transport_free": "Автодорога"})
    assert not layer.isEditable()


def test_virtual_source_field_with_new_target():
    from qgis.core import QgsField
    from qgis.PyQt.QtCore import QMetaType

    layer = make_layer()
    layer.addExpressionField('"fclass"', QgsField("cls", QMetaType.Type.QString))
    result = rename_features(layer, "cls", "name", {"gis_transport_free": "Автодорога"})
    assert result.updated == 2
    assert names(layer)[0] == "Автодорога"


def test_target_matched_by_name_not_alias():
    layer = make_layer("field=fclass:string&field=nm:string")
    layer.setFieldAlias(1, "name")
    rename_features(layer, "fclass", "name", {"gis_transport_free": "Автодорога"})
    assert layer.fields().names() == ["fclass", "nm", "name"]
    assert str(names(layer, "nm")[0]) in ("NULL", "None")
    assert names(layer)[0] == "Автодорога"


def test_numeric_target_field_raises():
    layer = make_layer("field=fclass:string&field=name:integer")
    with pytest.raises(RuntimeError):
        rename_features(layer, "fclass", "name", {"gis_transport_free": "Автодорога"})


def test_null_class_is_never_mapped():
    layer = make_layer()
    result = rename_features(layer, "fclass", "name", {"NULL": "x", "None": "y"})
    assert result.updated == 0
    assert result.unmapped_values == {"gis_transport_free", "gis_roads_free"}


def test_boolean_target_field_raises():
    layer = make_layer("field=fclass:string&field=name:boolean")
    with pytest.raises(RuntimeError):
        rename_features(layer, "fclass", "name", {"gis_transport_free": "Автодорога"})


def test_single_undo_removes_created_field():
    layer = make_layer()
    layer.startEditing()
    rename_features(layer, "fclass", "name", {"gis_transport_free": "Автодорога"})
    assert "name" in layer.fields().names()
    layer.undoStack().undo()
    assert layer.fields().names() == ["fclass"]
    layer.rollBack()


@pytest.mark.parametrize("field_name", ["very_long_name", "name:en"])
def test_unsupported_shapefile_field_name_rejected(tmp_path, field_name):
    from qgis.core import QgsCoordinateTransformContext, QgsVectorFileWriter

    options = QgsVectorFileWriter.SaveVectorOptions()
    options.driverName = "ESRI Shapefile"
    path = str(tmp_path / "roads.shp")
    QgsVectorFileWriter.writeAsVectorFormatV3(make_layer(), path, QgsCoordinateTransformContext(), options)
    layer = QgsVectorLayer(path, "roads", "ogr")
    assert layer.isValid()
    with pytest.raises(RuntimeError):
        rename_features(layer, "fclass", field_name, {"gis_transport_free": "Автодорога"})
    assert QgsVectorLayer(path, "roads", "ogr").fields().names() == ["fclass"]


def test_target_name_matches_existing_field_case_insensitively():
    layer = make_layer("field=fclass:string&field=NAME:string")
    result = rename_features(layer, "fclass", "name", {"gis_transport_free": "Автодорога"})
    assert result.updated == 2
    assert layer.fields().names() == ["fclass", "NAME"]
    assert "Автодорога" in [f["NAME"] for f in layer.getFeatures()]


def test_shapefile_field_name_limit_uses_file_encoding(tmp_path):
    from qgis.core import QgsCoordinateTransformContext, QgsVectorFileWriter

    options = QgsVectorFileWriter.SaveVectorOptions()
    options.driverName = "ESRI Shapefile"
    options.fileEncoding = "windows-1251"
    path = str(tmp_path / "roads.shp")
    QgsVectorFileWriter.writeAsVectorFormatV3(make_layer(), path, QgsCoordinateTransformContext(), options)
    layer = QgsVectorLayer(path, "roads", "ogr")
    assert layer.dataProvider().encoding().lower().replace("-", "") in ("windows1251", "cp1251")
    result = rename_features(layer, "fclass", "Название", {"gis_transport_free": "Автодорога"})
    assert result.updated == 2
    assert QgsVectorLayer(path, "roads", "ogr").fields().names() == ["fclass", "Название"]


def test_failed_start_in_buffered_group_keeps_other_edits():
    from qgis.core import Qgis, QgsProject

    project = QgsProject.instance()
    project.setTransactionMode(Qgis.TransactionMode.BufferedGroups)
    try:
        other = make_layer()
        project.addMapLayer(other)
        assert other.startEditing()
        other.addFeature(QgsFeature(other.fields()))
        layer = make_layer()
        project.addMapLayer(layer)
        with pytest.raises(RuntimeError):
            rename_features(layer, "fclass", "name", {"gis_transport_free": "Автодорога"})
        assert other.isEditable()
        assert len(other.editBuffer().addedFeatures()) == 1
    finally:
        project.rollBack(True)
        project.clear()
        project.setTransactionMode(Qgis.TransactionMode.Disabled)


def test_new_field_uses_provider_string_type_name():
    from fclass_renamer.renamer import _string_field

    assert _string_field(make_layer(), "name", 254).typeName() == "string"


def test_provider_read_only_target_field_raises():
    from qgis.core import QgsField
    from qgis.PyQt.QtCore import QMetaType

    layer = make_layer()
    field = QgsField("name", QMetaType.Type.QString)
    field.setReadOnly(True)
    layer.dataProvider().addAttributes([field])
    layer.updateFields()
    assert layer.fields().field("name").isReadOnly()
    with pytest.raises(RuntimeError):
        rename_features(layer, "fclass", "name", {"gis_transport_free": "Автодорога"})
    assert not layer.isEditable()


def test_long_postgres_field_name_rejected():
    from unittest import mock

    from fclass_renamer.renamer import _check_new_field_name

    layer = mock.Mock()
    layer.dataProvider.return_value.storageType.return_value = "PostgreSQL database with PostGIS extension"
    layer.dataProvider.return_value.name.return_value = "postgres"
    _check_new_field_name(layer, "n" * 63)
    with pytest.raises(RuntimeError):
        _check_new_field_name(layer, "имя" * 11)


def test_names_longer_than_target_field_raise():
    layer = make_layer("field=fclass:string&field=name:string(5)")
    assert layer.fields().field("name").length() == 5
    with pytest.raises(RuntimeError):
        rename_features(layer, "fclass", "name", {"gis_transport_free": "Автодорога"})
    assert not layer.isEditable()
    assert not any(f["name"] for f in layer.getFeatures())


def test_names_longer_than_new_field_raise():
    layer = make_layer()
    with pytest.raises(RuntimeError):
        rename_features(layer, "fclass", "name", {"gis_transport_free": "Автодорога"}, field_length=5)
    assert layer.fields().names() == ["fclass"]


@pytest.mark.parametrize("field_name", ["n" * 32, "name en", "Название", "1name"])
def test_unsupported_mapinfo_field_name_rejected(tmp_path, field_name):
    from qgis.core import QgsCoordinateTransformContext, QgsVectorFileWriter

    options = QgsVectorFileWriter.SaveVectorOptions()
    options.driverName = "MapInfo File"
    path = str(tmp_path / "roads.tab")
    QgsVectorFileWriter.writeAsVectorFormatV3(make_layer(), path, QgsCoordinateTransformContext(), options)
    layer = QgsVectorLayer(path, "roads", "ogr")
    assert layer.dataProvider().storageType() == "MapInfo File"
    with pytest.raises(RuntimeError):
        rename_features(layer, "fclass", field_name, {"gis_transport_free": "Автодорога"})
    assert QgsVectorLayer(path, "roads", "ogr").fields().names() == ["fclass"]
    assert rename_features(layer, "fclass", "n" * 31, {"gis_transport_free": "Автодорога"}).updated == 2


@pytest.mark.parametrize("field_name", ["name en", "1name", "select", "n" * 65])
def test_unsupported_filegdb_field_name_rejected(tmp_path, field_name):
    from qgis.core import QgsCoordinateTransformContext, QgsVectorFileWriter

    options = QgsVectorFileWriter.SaveVectorOptions()
    options.driverName = "OpenFileGDB"
    options.layerName = "roads"
    path = str(tmp_path / "roads.gdb")
    QgsVectorFileWriter.writeAsVectorFormatV3(make_layer(), path, QgsCoordinateTransformContext(), options)
    uri = path + "|layername=roads"
    layer = QgsVectorLayer(uri, "roads", "ogr")
    assert layer.dataProvider().storageType() == "OpenFileGDB"
    fields = layer.fields().names()
    with pytest.raises(RuntimeError):
        rename_features(layer, "fclass", field_name, {"gis_transport_free": "Автодорога"})
    assert QgsVectorLayer(uri, "roads", "ogr").fields().names() == fields
    assert rename_features(layer, "fclass", "Название", {"gis_transport_free": "Автодорога"}).updated == 2
    assert "Название" in QgsVectorLayer(uri, "roads", "ogr").fields().names()


def test_shapefile_field_name_outside_file_encoding_rejected(tmp_path):
    from qgis.core import QgsCoordinateTransformContext, QgsVectorFileWriter

    options = QgsVectorFileWriter.SaveVectorOptions()
    options.driverName = "ESRI Shapefile"
    options.fileEncoding = "ISO-8859-1"
    path = str(tmp_path / "roads.shp")
    QgsVectorFileWriter.writeAsVectorFormatV3(make_layer(), path, QgsCoordinateTransformContext(), options)
    layer = QgsVectorLayer(path, "roads", "ogr")
    with pytest.raises(RuntimeError):
        rename_features(layer, "fclass", "Название", {"gis_transport_free": "Автодорога"})
    assert QgsVectorLayer(path, "roads", "ogr").fields().names() == ["fclass"]
