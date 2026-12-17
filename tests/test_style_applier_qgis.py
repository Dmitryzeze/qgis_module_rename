"""Run with the Python interpreter shipped with QGIS (QT_QPA_PLATFORM=offscreen works)."""
import json
import os
import sys

import pytest

pytest.importorskip("qgis.core")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from qgis.core import QgsLineSymbol, QgsProject, QgsRuleBasedRenderer, QgsVectorLayer  # noqa: E402
from qgis.testing import start_app  # noqa: E402
from qgis.testing.mocked import get_iface  # noqa: E402

start_app()

import style_applier  # noqa: E402
from style_applier.dialog import StyleApplierDialog  # noqa: E402
from style_applier.layout import LAYOUT_FILE  # noqa: E402
from style_applier.styles import (  # noqa: E402
    apply_styles,
    find_styles,
    layer_texts,
    match_style,
    style_geometry_type,
    style_key,
)

ROADS_STYLE = "Автодороги (gis_osm_roads_free_1).qml"


def write_style(folder, file_name, geometry="LineString"):
    """Saves a rule-based style with one rule on fclass, like the user's styles."""
    layer = QgsVectorLayer(geometry + "?field=fclass:string", "style", "memory")
    root = QgsRuleBasedRenderer.Rule(None)
    if geometry == "LineString":
        root.appendChild(QgsRuleBasedRenderer.Rule(QgsLineSymbol(), 0, 0, "\"fclass\" = 'primary'", "регионального значения"))
        layer.setRenderer(QgsRuleBasedRenderer(root))
    path = os.path.join(str(folder), file_name)
    _, ok = layer.saveNamedStyle(path)
    assert ok
    return path


def add_layer(name, geometry="LineString", fields="?field=fclass:string"):
    layer = QgsVectorLayer(geometry + fields, name, "memory")
    QgsProject.instance().addMapLayer(layer)
    return layer


@pytest.fixture
def folder(tmp_path):
    QgsProject.instance().clear()
    write_style(tmp_path, ROADS_STYLE)
    write_style(tmp_path, "Здания (gis_osm_buildings_a_free_1).qml", "Polygon")
    write_style(tmp_path, "Точки интереса (gis_osm_pois_free_1).qml", "Point")
    write_style(tmp_path, "Площадные точки интереса (gis_osm_pois_a_free_1).qml", "Polygon")
    (tmp_path / "readme.txt").write_text("not a style")
    return tmp_path


def test_style_key():
    assert style_key(ROADS_STYLE) == "gis_osm_roads_free"
    assert style_key(r"C:\styles\Здания (gis_osm_buildings_a_free_1).qml") == "gis_osm_buildings_a_free"
    assert style_key("Реки.qml") == "Реки"
    assert style_key("Roads_2024.qml") == "Roads_2024"
    assert style_key("roads (x) (gis_osm_roads_free).QML") == "gis_osm_roads_free"


def test_find_styles_only_qml(folder):
    assert [os.path.basename(p) for p in find_styles(str(folder))] == [
        ROADS_STYLE,
        "Здания (gis_osm_buildings_a_free_1).qml",
        "Площадные точки интереса (gis_osm_pois_a_free_1).qml",
        "Точки интереса (gis_osm_pois_free_1).qml",
    ]
    assert find_styles(str(folder / "missing")) == []


def test_match_style(folder):
    styles = find_styles(str(folder))
    roads = os.path.join(str(folder), ROADS_STYLE)
    assert match_style(["gis_osm_roads_free_3d648gd"], styles) == roads
    assert match_style(["Дороги", "GIS_OSM_ROADS_FREE_1"], styles) == roads
    assert os.path.basename(match_style(["gis_osm_pois_a_free_1_abc"], styles)).startswith("Площадные")
    assert os.path.basename(match_style(["gis_osm_pois_free_1_abc"], styles)).startswith("Точки")
    assert match_style(["gis_osm_water_a_free_1"], styles) is None


def test_layer_texts_include_source_file_and_sublayer():
    layer = QgsVectorLayer("LineString", "Дороги", "memory")
    texts = layer_texts(layer)
    assert layer.id() in texts and "Дороги" in texts
    gpkg = QgsVectorLayer(r"C:\data\osm.gpkg|layername=gis_osm_roads_free_1", "Дороги", "ogr")
    assert {"osm", "gis_osm_roads_free_1"} <= set(layer_texts(gpkg))


def test_style_geometry_type(folder):
    assert style_geometry_type(os.path.join(str(folder), ROADS_STYLE)) == 1
    assert style_geometry_type(str(folder / "readme.txt")) is None


def test_apply_styles_skips_other_geometry(folder):
    roads = add_layer("gis_osm_roads_free_1")
    polygons = add_layer("площади", "Polygon")
    no_fclass = add_layer("линии", fields="")
    path = os.path.join(str(folder), ROADS_STYLE)
    result = apply_styles([(roads, path), (polygons, path), (no_fclass, path)])
    assert result.applied == ["gis_osm_roads_free_1", "линии"]
    assert result.wrong_geometry == ["площади"]
    assert result.without_fclass == ["линии"]
    assert roads.renderer().type() == "RuleRenderer"
    assert roads.renderer().rootRule().children()[0].filterExpression() == "\"fclass\" = 'primary'"
    assert polygons.renderer().type() != "RuleRenderer"


def test_dialog_applies_to_checked_layers_only(folder):
    roads = add_layer("gis_osm_roads_free_1")
    other_roads = add_layer("Дороги (gis_osm_roads_free_1)")
    water = add_layer("gis_osm_water_a_free_1", "Polygon")
    iface = get_iface()
    dlg = StyleApplierDialog(iface)
    dlg.set_folder(str(folder))
    assert dlg.chosen_style(roads.id()) == os.path.join(str(folder), ROADS_STYLE)
    assert dlg.chosen_style(water.id()) is None
    dlg.set_layer_checked(roads.id())
    dlg._run()
    assert roads.renderer().type() == "RuleRenderer"
    assert other_roads.renderer().type() != "RuleRenderer"
    assert QgsProject.instance().isDirty()


def test_check_matched_and_refresh_keeps_checks(folder):
    roads = add_layer("gis_osm_roads_free_1")
    water = add_layer("gis_osm_water_a_free_1", "Polygon")
    dlg = StyleApplierDialog(get_iface())
    dlg.set_folder(str(folder))
    dlg._check_matched()
    assert dlg._checked_layer_ids() == [roads.id()]
    dlg.refresh()
    assert dlg._checked_layer_ids() == [roads.id()]
    assert water.id() not in dlg._checked_layer_ids()


def test_removed_layer_skipped(folder):
    roads = add_layer("gis_osm_roads_free_1")
    gone = add_layer("gis_osm_roads_free_2")
    dlg = StyleApplierDialog(get_iface())
    dlg.set_folder(str(folder))
    dlg._check_matched()
    QgsProject.instance().removeMapLayer(gone.id())
    dlg._run()
    assert roads.renderer().type() == "RuleRenderer"


def test_folder_remembered(folder):
    StyleApplierDialog(get_iface()).set_folder(str(folder))
    assert StyleApplierDialog(get_iface()).folder_edit.text() == str(folder)


def test_plugin_loads():
    iface = get_iface()
    plugin = style_applier.classFactory(iface)
    plugin.initGui()
    plugin.run()
    assert plugin.dialog.isVisible()
    plugin.unload()
    assert plugin.dialog is None


def test_file_style_wins_over_style_stored_in_geopackage(folder, tmp_path):
    from qgis.core import QgsCoordinateTransformContext, QgsVectorFileWriter

    source = QgsVectorLayer("LineString?crs=EPSG:4326&field=fclass:string", "roads", "memory")
    options = QgsVectorFileWriter.SaveVectorOptions()
    options.layerName = "gis_osm_roads_free_1"
    gpkg = str(tmp_path / "osm.gpkg")
    QgsVectorFileWriter.writeAsVectorFormatV3(source, gpkg, QgsCoordinateTransformContext(), options)
    layer = QgsVectorLayer(gpkg + "|layername=gis_osm_roads_free_1", "Дороги", "ogr")
    assert layer.isValid()
    layer.saveStyleToDatabase("default", "", True, "")
    layer = QgsVectorLayer(gpkg + "|layername=gis_osm_roads_free_1", "Дороги", "ogr")
    assert layer.renderer().type() != "RuleRenderer"
    result = apply_styles([(layer, os.path.join(str(folder), ROADS_STYLE))])
    assert result.applied == ["Дороги"]
    assert layer.renderer().type() == "RuleRenderer"


def test_broken_style_reported(folder):
    roads = add_layer("gis_osm_roads_free_1")
    broken = folder / "Сломанный (gis_osm_roads_free_1).qml"
    broken.write_text("<qgis")
    result = apply_styles([(roads, str(broken))])
    assert result.applied == [] and len(result.failed) == 1


def test_unreadable_folder_gives_no_styles(folder, monkeypatch):
    def deny(path):
        raise PermissionError(path)

    monkeypatch.setattr(os, "listdir", deny)
    assert find_styles(str(folder)) == []
    dlg = StyleApplierDialog(get_iface())
    dlg.set_folder(str(folder))
    assert dlg._styles == []


def test_truncated_style_not_partially_applied(folder):
    roads = add_layer("gis_osm_roads_free_1")
    full = open(os.path.join(str(folder), ROADS_STYLE), encoding="utf-8").read()
    truncated = folder / "Обрезанный (gis_osm_roads_free_1).qml"
    truncated.write_text(full[: full.index("</renderer-v2>")], encoding="utf-8")
    result = apply_styles([(roads, str(truncated))])
    assert result.applied == [] and len(result.failed) == 1
    assert roads.renderer().type() != "RuleRenderer"


def test_symbology_only_style_keeps_other_settings(folder):
    from qgis.core import QgsMapLayer, QgsPalLayerSettings, QgsVectorLayerSimpleLabeling

    styled = add_layer("style source")
    apply_styles([(styled, os.path.join(str(folder), ROADS_STYLE))])
    path = str(folder / "Только символы (gis_osm_roads_free_1).qml")
    assert styled.saveNamedStyle(path, QgsMapLayer.StyleCategory.Symbology)[1]
    roads = add_layer("gis_osm_roads_free_1")
    settings = QgsPalLayerSettings()
    settings.fieldName = "fclass"
    roads.setLabeling(QgsVectorLayerSimpleLabeling(settings))
    roads.setLabelsEnabled(True)
    assert apply_styles([(roads, path)]).applied == ["gis_osm_roads_free_1"]
    assert roads.renderer().type() == "RuleRenderer"
    assert roads.labelsEnabled() and roads.labeling() is not None


@pytest.mark.parametrize("content", [
    '<qgis layerType="Raster" styleCategories="AllStyleCategories"><pipe/></qgis>',
    '<qgis styleCategories="AllStyleCategories"><pipe/></qgis>',
])
def test_raster_style_skipped(folder, content):
    roads = add_layer("gis_osm_roads_free_1")
    raster = folder / "Рельеф (gis_osm_roads_free_1).qml"
    raster.write_text(content, encoding="utf-8")
    result = apply_styles([(roads, str(raster))])
    assert result.wrong_geometry == ["gis_osm_roads_free_1"] and result.applied == []


@pytest.mark.parametrize("encoding", ["x-unknown", "EUC-JP"])
def test_style_with_unsupported_encoding_does_not_stop_batch(folder, encoding):
    odd = folder / "Странный (odd).qml"
    odd.write_text('<?xml version="1.0" encoding="{}"?><qgis/>'.format(encoding), encoding="ascii")
    first, roads = add_layer("odd"), add_layer("gis_osm_roads_free_1")
    result = apply_styles([(first, str(odd)), (roads, os.path.join(str(folder), ROADS_STYLE))])
    assert "gis_osm_roads_free_1" in result.applied


def test_refresh_keeps_manual_style_choices(folder):
    roads, water = add_layer("gis_osm_roads_free_1"), add_layer("gis_osm_water_a_free_1", "Polygon")
    dlg = StyleApplierDialog(get_iface())
    dlg.set_folder(str(folder))
    other = next(p for p in dlg._styles if p != dlg.chosen_style(water.id()))
    for _, layer_id, combo in dlg._layer_items:
        combo.setCurrentIndex(0 if layer_id == roads.id() else combo.findData(other))
    dlg.refresh()
    assert dlg.chosen_style(roads.id()) is None
    assert dlg.chosen_style(water.id()) == other


def test_same_source_styles_go_to_layers_of_their_name_and_geometry(tmp_path):
    forest = write_style(tmp_path, "Леса (gis_osm_landuse_a_free_1).qml", "Polygon")
    parks = write_style(tmp_path, "Парки (gis_osm_landuse_a_free_1).qml", "Polygon")
    roads = write_style(tmp_path, "Автодороги (gis_osm_roads_free_3d648gd).qml")
    styles = find_styles(str(tmp_path))
    assert style_key(roads) == "gis_osm_roads_free"
    assert match_style(["gis_osm_landuse_a_free_1"], styles, "Парки", 2) == parks
    assert match_style(["gis_osm_landuse_a_free_1"], styles, "Леса", 2) == forest
    assert match_style(["gis_osm_landuse_a_free_1"], styles, "Леса", 0) is None
    assert match_style(["gis_osm_roads_free_9ab12cd"], styles, "Дороги", 1) == roads
    assert match_style(["gis_osm_roads_free_9ab12cd"], styles, "Дороги", 2) is None


def write_layout(folder, tree):
    with open(os.path.join(str(folder), LAYOUT_FILE), "w", encoding="utf-8") as f:
        json.dump({"version": 1, "tree": tree}, f, ensure_ascii=False)


LAYOUT = [
    {"group": "Транспорт", "visible": False, "children": [{"name": "Автодороги", "style": ROADS_STYLE, "visible": True}]},
    {"group": "Застройка", "visible": True, "children": [
        {"group": "Здания", "visible": True, "children": [
            {"name": "Здания", "style": "Здания (gis_osm_buildings_a_free_1).qml", "visible": False},
        ]},
        {"group": "Пустая", "visible": True, "children": [{"name": "Реки", "style": "Реки (x).qml"}]},
    ]},
]


@pytest.mark.parametrize("arrange", [True, False])
def test_layout_puts_layers_into_groups(folder, arrange):
    write_layout(folder, LAYOUT)
    other = add_layer("прочее", "Point", "?field=x:string")
    buildings = add_layer("gis_osm_buildings_a_free_1", "Polygon")
    roads = add_layer("gis_osm_roads_free_1")
    dlg = StyleApplierDialog(get_iface())
    dlg.set_folder(str(folder))
    assert dlg.layout_check.isEnabled()
    dlg.layout_check.setChecked(arrange)
    dlg._check_matched()
    dlg._run()
    root = QgsProject.instance().layerTreeRoot()
    if not arrange:
        assert [c.layerId() for c in root.children()] == [roads.id(), buildings.id(), other.id()]
        return
    transport, built, rest = root.children()
    assert (transport.name(), transport.itemVisibilityChecked()) == ("Транспорт", False)
    assert [c.layerId() for c in transport.children()] == [roads.id()]
    assert built.name() == "Застройка" and [c.name() for c in built.children()] == ["Здания"]
    houses = built.children()[0].children()
    assert [c.layerId() for c in houses] == [buildings.id()] and not houses[0].itemVisibilityChecked()
    assert rest.layerId() == other.id()
    assert dlg.chosen_style(roads.id()) == os.path.join(str(folder), ROADS_STYLE)


def test_without_layout_file_nothing_moves(folder):
    add_layer("gis_osm_roads_free_1")
    dlg = StyleApplierDialog(get_iface())
    dlg.set_folder(str(folder))
    assert not dlg.layout_check.isEnabled()
    dlg._check_matched()
    dlg._run()
    assert [c.name() for c in QgsProject.instance().layerTreeRoot().children()] == ["Автодороги"]


@pytest.mark.parametrize("rename", [True, False])
def test_layers_named_as_in_source_map(folder, rename):
    write_layout(folder, [{"name": "Дороги: главные", "style": ROADS_STYLE}])
    roads = add_layer("gis_osm_roads_free_1")
    buildings = add_layer("gis_osm_buildings_a_free_1", "Polygon")
    other = add_layer("прочее", "Point", "?field=x:string")
    dlg = StyleApplierDialog(get_iface())
    dlg.set_folder(str(folder))
    dlg.rename_check.setChecked(rename)
    dlg._check_matched()
    dlg._run()
    if rename:
        assert (roads.name(), buildings.name()) == ("Дороги: главные", "Здания")
    else:
        assert (roads.name(), buildings.name()) == ("gis_osm_roads_free_1", "gis_osm_buildings_a_free_1")
    assert other.name() == "прочее"
    assert dlg.chosen_style(roads.id()) == os.path.join(str(folder), ROADS_STYLE)


def test_whole_source_key_not_taken_from_a_longer_one(tmp_path):
    one = write_style(tmp_path, "Дороги (roads_1).qml")
    ten = write_style(tmp_path, "Дороги (roads_10).qml")
    styles = find_styles(str(tmp_path))
    assert match_style(["roads_10"], styles, "Другие", 1) == ten
    assert match_style(["roads_1"], styles, "Другие", 1) == one
    assert match_style(["roads_10_5924b3ce_4709_49e0_965b_90c2f08803de"], styles, "Другие", 1) == ten


def test_raster_style_not_matched_over_vector_one(folder):
    raster = folder / "Автодороги (gis_osm_roads_free_1_extra).qml"
    raster.write_text('<qgis layerType="Raster" version="3.34"><pipe/></qgis>', encoding="utf-8")
    styles = find_styles(str(folder))
    assert match_style(["gis_osm_roads_free_1_extra"], styles, "Автодороги", 1) == os.path.join(str(folder), ROADS_STYLE)


def test_rename_while_open_does_not_freeze_automatic_match(tmp_path):
    forest = write_style(tmp_path, "Леса (gis_osm_landuse_a_free_1).qml", "Polygon")
    parks = write_style(tmp_path, "Парки (gis_osm_landuse_a_free_1).qml", "Polygon")
    csv = tmp_path / "gis_osm_landuse_a_free_1.csv"
    csv.write_text('id;wkt\n1;"POLYGON((0 0,1 0,1 1,0 0))"\n', encoding="utf-8")
    layer = QgsVectorLayer(csv.as_uri() + "?delimiter=;&wktField=wkt", "Леса", "delimitedtext")
    assert layer.isValid()
    QgsProject.instance().addMapLayer(layer)
    dlg = StyleApplierDialog(get_iface())
    dlg.rename_check.setChecked(False)
    dlg.set_folder(str(tmp_path))
    assert dlg.chosen_style(layer.id()) == forest
    layer.setName("Парки")
    dlg.refresh()
    dlg.refresh()
    assert dlg.chosen_style(layer.id()) == parks


def test_layout_restored_in_every_group_of_chosen_level(folder):
    write_layout(folder, LAYOUT)
    project = QgsProject.instance()
    root = project.layerTreeRoot()

    def district(country, name):
        group = country.addGroup(name)
        layers = []
        for source, geometry in (("gis_osm_roads_free_1", "LineString"), ("gis_osm_buildings_a_free_1", "Polygon")):
            layer = QgsVectorLayer(geometry + "?field=fclass:string", source, "memory")
            project.addMapLayer(layer, False)
            group.addLayer(layer)
            layers.append(layer)
        return layers

    relief = add_layer("Рельеф", "Point", "?field=x:string")
    loose = add_layer("gis_osm_roads_free_1")
    first, second = root.addGroup("Страна А"), root.addGroup("Страна Б")
    districts = [district(first, "Центральный"), district(first, "Центральный"), district(second, "Центральный")]
    dlg = StyleApplierDialog(get_iface())
    dlg.set_folder(str(folder))
    dlg.set_target_level(2)
    assert dlg.target_combo.currentData() == 2
    dlg._check_matched()
    dlg._run()
    assert [c.name() for c in root.children()][-2:] == ["Страна А", "Страна Б"]
    assert root.findLayer(relief.id()).parent() == root and root.findLayer(loose.id()).parent() == root
    groups = first.children() + second.children()
    assert [g.name() for g in groups] == ["Центральный"] * 3
    for group, (roads, buildings) in zip(groups, districts):
        transport, built = group.children()
        assert (transport.name(), built.name()) == ("Транспорт", "Застройка")
        assert [c.layerId() for c in transport.children()] == [roads.id()]
        assert [c.layerId() for c in built.children()[0].children()] == [buildings.id()]


def test_full_style_does_not_carry_fields_and_form_of_source_data(tmp_path):
    source = add_layer("Исходный")
    source.setFieldAlias(0, "Класс исходной карты")
    form = source.editFormConfig()
    form.setUiForm("O:/Украина/форма.ui")
    source.setEditFormConfig(form)
    source.renderer().symbol().setWidth(1.7)
    path = str(tmp_path / "Автодороги (gis_osm_roads_free_1).qml")
    assert source.saveNamedStyle(path)[1]
    target = add_layer("gis_osm_roads_free_1")
    target.setFieldAlias(0, "Класс")
    result = apply_styles([(target, path)])
    assert result.applied == [target.name()]
    assert target.renderer().symbol().width() == 1.7
    assert target.attributeAlias(0) == "Класс"
    assert target.editFormConfig().uiForm() == ""


def test_metadata_has_required_fields():
    import configparser

    meta = configparser.ConfigParser()
    meta.read(os.path.join(os.path.dirname(style_applier.__file__), "metadata.txt"), encoding="utf-8")
    for field in ("name", "description", "version", "qgisMinimumVersion", "author", "email", "about"):
        assert meta["general"].get(field), field


def test_chosen_level_comes_back_after_project_switch(folder):
    root = QgsProject.instance().layerTreeRoot()
    root.addGroup("Страна А").addGroup("Центральный")
    dlg = StyleApplierDialog(get_iface())
    dlg.set_folder(str(folder))
    dlg.set_target_level(2)
    QgsProject.instance().clear()
    assert dlg.target_combo.currentData() == 0
    root = QgsProject.instance().layerTreeRoot()
    root.addGroup("Страна Б").addGroup("Северный")
    dlg.refresh()
    assert dlg.target_combo.currentData() == 2
