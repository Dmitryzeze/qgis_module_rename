import importlib.util
import os

_path = os.path.join(os.path.dirname(__file__), "..", "fclass_renamer", "mapping.py")
_spec = importlib.util.spec_from_file_location("mapping", _path)
mapping = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(mapping)


def test_default_mapping_contains_example():
    assert mapping.default_mapping()["gis_transport_free"] == "Автодорога"


def test_resolve_name_case_sensitive():
    lookup = mapping.build_lookup({"gis_transport_free": "Автодорога"})
    assert mapping.resolve_name("gis_transport_free", lookup) == "Автодорога"
    assert mapping.resolve_name(" gis_transport_free ", lookup) == "Автодорога"
    assert mapping.resolve_name("GIS_TRANSPORT_FREE", lookup) is None
    assert mapping.resolve_name(None, lookup) is None


def test_resolve_name_case_insensitive():
    lookup = mapping.build_lookup({"Gis_Transport_Free": "Автодорога", " ": "x"}, case_sensitive=False)
    assert list(lookup) == ["gis_transport_free"]
    assert mapping.resolve_name("GIS_TRANSPORT_FREE", lookup, case_sensitive=False) == "Автодорога"


def test_blank_names_are_ignored():
    lookup = mapping.build_lookup({"GIS_TRANSPORT_FREE": "Автодорога", "gis_transport_free": " "}, case_sensitive=False)
    assert mapping.resolve_name("gis_transport_free", lookup, case_sensitive=False) == "Автодорога"
    assert mapping.build_lookup({"gis_roads_free": ""}) == {}


def test_save_and_load_roundtrip(tmp_path):
    path = tmp_path / "m.json"
    data = {"gis_transport_free": "Автодорога", "gis_railways_free": "Железная дорога"}
    mapping.save_mapping(str(path), data)
    assert "Автодорога" in path.read_text(encoding="utf-8")
    assert mapping.load_mapping(str(path)) == data


def test_null_name_in_json_is_blank(tmp_path):
    path = tmp_path / "mapping.json"
    path.write_text('{"gis_transport_free": null}', encoding="utf-8")
    loaded = mapping.load_mapping(str(path))
    assert loaded == {"gis_transport_free": ""}
    assert mapping.build_lookup(loaded) == {}


def test_conflicting_names_after_normalisation_raise():
    import pytest

    data = {"Gis_Transport_Free": "Автодорога", "gis_transport_free": "Дорога"}
    with pytest.raises(ValueError):
        mapping.build_lookup(data, case_sensitive=False)
    assert len(mapping.build_lookup(data)) == 2
    assert mapping.build_lookup({"A": "x", "a": "x"}, case_sensitive=False) == {"a": "x"}
