import operator
import os
import re
from functools import reduce
import xml.etree.ElementTree as ET

from qgis.core import QgsMapLayer
from qgis.PyQt.QtXml import QDomDocument

_KEY_IN_BRACKETS = re.compile(r"\(([^()]*)\)\s*$")
_NUMBER_SUFFIX = re.compile(r"_\d+$")


def style_key(path):
    """'Автодороги (gis_osm_roads_free_1).qml' -> 'gis_osm_roads_free'; without brackets the whole file name, as is."""
    name = os.path.splitext(os.path.basename(path))[0].strip()
    match = _KEY_IN_BRACKETS.search(name)
    if not match:
        return name
    key = match.group(1).strip()
    return _NUMBER_SUFFIX.sub("", key) or key


def find_styles(folder):
    """Paths of the .qml files in `folder`, sorted by file name."""
    if not folder or not os.path.isdir(folder):
        return []
    try:
        entries = os.listdir(folder)
    except OSError:
        return []
    names = sorted((n for n in entries if n.lower().endswith(".qml")), key=str.casefold)
    return [os.path.join(folder, n) for n in names if os.path.isfile(os.path.join(folder, n))]


def layer_texts(layer):
    """Texts a style key is looked up in: layer id, layer name, source file name and source sublayer name."""
    texts = [layer.id(), layer.name()]
    parts = layer.source().split("|")
    texts.append(os.path.splitext(os.path.basename(parts[0]))[0])
    texts += [p.split("=", 1)[1] for p in parts[1:] if p.startswith("layername=")]
    return [t for t in texts if t]


def match_style(texts, styles):
    """Style whose key is contained in one of `texts` (case-insensitive); the longest key wins."""
    texts = [t.casefold() for t in texts]
    best, best_len = None, 0
    for path in styles:
        key = style_key(path).casefold()
        if len(key) > best_len and any(key in t for t in texts):
            best, best_len = path, len(key)
    return best


def _style_root(path):
    try:
        return ET.parse(path).getroot()
    except (ET.ParseError, OSError, ValueError, LookupError):  # LookupError, ValueError: unsupported encoding
        return None


def style_geometry_type(path):
    """QgsWkbTypes geometry type stored in the style (0 point, 1 line, 2 polygon), or None if absent or unreadable."""
    root = _style_root(path)
    value = root.findtext("layerGeometryType") if root is not None else None
    try:
        return int(value) if value is not None else None
    except ValueError:
        return None


def is_raster_style(path):
    """True for a style saved from a raster layer (layerType="Raster", or a <pipe> without <renderer-v2> in old files)."""
    root = _style_root(path)
    if root is None:
        return False
    if root.get("layerType"):
        return root.get("layerType") != "Vector"
    return root.find("pipe") is not None and root.find("renderer-v2") is None


def _enum_int(value):
    return value.value if hasattr(value, "value") else int(value)


def _import_style_file(layer, path):
    """Imports the file itself; loadNamedStyle would prefer a default style stored in the data source (e.g. GeoPackage)."""
    try:
        with open(path, "rb") as f:
            content = f.read()
    except OSError as e:
        return False, str(e)
    doc = QDomDocument()
    parsed = doc.setContent(content)  # (ok, message, line, column) tuple in PyQt
    if not (parsed[0] if isinstance(parsed, tuple) else parsed):
        return False, "файл стиля повреждён"
    return layer.importNamedStyle(doc, _style_categories(doc))


def _style_categories(doc):
    """Categories saved in the file (styleCategories="Symbology|Labeling"), so parts missing from it are left alone."""
    names = doc.documentElement().attribute("styleCategories").split("|")
    flags = [getattr(QgsMapLayer.StyleCategory, name, None) for name in names if name]
    flags = [flag for flag in flags if flag is not None]
    return reduce(operator.or_, flags) if flags else QgsMapLayer.StyleCategory.AllStyleCategories


class ApplyResult:
    def __init__(self):
        self.applied, self.wrong_geometry, self.failed, self.without_fclass = [], [], [], []


def apply_styles(pairs, result=None):
    """Loads each (layer, style path); raster styles and styles of another geometry type are skipped."""
    result = result or ApplyResult()
    for layer, path in pairs:
        geometry = style_geometry_type(path)
        if is_raster_style(path) or (geometry is not None and _enum_int(layer.geometryType()) != geometry):
            result.wrong_geometry.append(layer.name())
            continue
        ok, message = _import_style_file(layer, path)
        if not ok:
            result.failed.append("{}: {}".format(layer.name(), message))
            continue
        layer.triggerRepaint()
        result.applied.append(layer.name())
        if layer.fields().indexOf("fclass") < 0:
            result.without_fclass.append(layer.name())
    return result
