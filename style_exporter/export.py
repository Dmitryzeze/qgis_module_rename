import os
import re

_UUID_SUFFIX = re.compile(r"_[0-9a-f]{8}_[0-9a-f]{4}_[0-9a-f]{4}_[0-9a-f]{4}_[0-9a-f]{12}$", re.IGNORECASE)
_BAD_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_KEY_SEPARATORS = re.compile(r'[<>:"/\\|?*()\x00-\x1f]+')
_NUMBER_SUFFIX = re.compile(r"_\d+$")


def layer_key(layer):
    """Sublayer name (layername=), else source file name, else layer id without the uuid QGIS appends to it."""
    parts = layer.source().split("|")
    for part in parts[1:]:
        if part.startswith("layername="):
            name = part.split("=", 1)[1].strip()
            if name:
                return name
    if os.path.isfile(parts[0]):
        return os.path.splitext(os.path.basename(parts[0]))[0]
    return _UUID_SUFFIX.sub("", layer.id())


def _clean(text):
    return _BAD_CHARS.sub("_", text).strip().rstrip(".").strip()


def file_key(key):
    """Key as written in the file name: the longest part without brackets or characters banned in file names.
    It stays a substring of the typed key, so Style Applier still finds it in the same layer names and sources."""
    parts = [part.strip().rstrip(".").strip() for part in _KEY_SEPARATORS.split(key)]
    return max(parts, key=len, default="")


def applier_key(key):
    """The part of the key Style Applier looks up: 'gis_osm_roads_free_1' -> 'gis_osm_roads_free'."""
    key = file_key(key)
    return _NUMBER_SUFFIX.sub("", key) or key


def style_file_name(layer_name, key):
    """'Автодороги', 'gis_osm_roads_free_1' -> 'Автодороги (gis_osm_roads_free_1).qml', the form Style Applier reads."""
    name = _clean(layer_name)
    key = file_key(key)
    if not key:
        return (name or "style") + ".qml"
    return "{} ({}).qml".format(name, key) if name else "({}).qml".format(key)


class ExportResult:
    def __init__(self):
        self.saved, self.failed = [], []


def export_styles(pairs, folder, result=None):
    """Saves the style of each (layer, file name) into `folder`."""
    result = result or ExportResult()
    for layer, file_name in pairs:
        path = os.path.join(folder, file_name)
        message, ok = layer.saveNamedStyle(path)
        if ok:
            result.saved.append(path)
        else:
            result.failed.append("{}: {}".format(layer.name(), message))
    return result
