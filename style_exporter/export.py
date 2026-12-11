import os
import re
import shutil
import tempfile
import xml.etree.ElementTree as ET

from qgis.core import QgsProviderRegistry

_UUID_SUFFIX = re.compile(r"_[0-9a-f]{8}_[0-9a-f]{4}_[0-9a-f]{4}_[0-9a-f]{4}_[0-9a-f]{12}$", re.IGNORECASE)
_BAD_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_KEY_SEPARATORS = re.compile(r'[<>:"/\\|?*()\x00-\x1f]+')
_NUMBER_SUFFIX = re.compile(r"_\d+$")


def layer_key(layer):
    """Sublayer name (layername=), else source file name, else layer id without the uuid QGIS appends to it."""
    parts = QgsProviderRegistry.instance().decodeUri(layer.providerType(), layer.source())
    name = str(parts.get("layerName") or "").strip()
    if name:
        return name
    for path in (str(parts.get("path") or ""), layer.source().split("|")[0]):
        if path and os.path.isfile(path):
            return os.path.splitext(os.path.basename(path))[0]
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
        message, ok = _save_style(layer, path)
        if ok:
            result.saved.append(path)
        else:
            result.failed.append("{}: {}".format(layer.name(), message))
    return result
def _replace_file(src, path):
    """Copies `src` next to `path` first, so a failed copy (e.g. to another drive) keeps an existing file whole."""
    fd, tmp_path = tempfile.mkstemp(suffix=".qml", dir=os.path.dirname(os.path.abspath(path)))
    os.close(fd)
    try:
        shutil.copyfile(src, tmp_path)
        os.replace(tmp_path, path)
    except BaseException:
        os.remove(tmp_path)
        raise


def _save_style(layer, path):
    """saveNamedStyle cuts some providers' paths at '|' or '?'; saving into a fresh temporary folder and moving
    the file keeps it exactly at `path`."""
    tmp_dir = tempfile.mkdtemp()
    try:
        tmp_path = os.path.join(tmp_dir, "style.qml")
        message, ok = layer.saveNamedStyle(tmp_path)
        if not ok:
            return message, False
        if not os.path.isfile(tmp_path):
            return "QGIS не создал файл стиля", False
        try:
            ET.parse(tmp_path)
        except ET.ParseError as e:
            return "QGIS записал неполный файл стиля: {}".format(e), False
        _replace_file(tmp_path, path)
        return message, True
    except OSError as e:
        return str(e), False
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)
