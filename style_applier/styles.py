import operator
import os
import re
from functools import reduce
import xml.etree.ElementTree as ET

from qgis.core import QgsMapLayer, QgsProviderRegistry
from qgis.PyQt.QtXml import QDomDocument

_KEY_IN_BRACKETS = re.compile(r"\(([^()]*)\)\s*$")
_UNIQUE_SUFFIX = re.compile(r"_[0-9a-z]*\d[0-9a-z]*$", re.IGNORECASE)


def _split_name(path):
    """'Автодороги (gis_osm_roads_free_1).qml' -> ('Автодороги', 'gis_osm_roads_free_1'); without brackets (name, None)."""
    name = os.path.splitext(os.path.basename(path))[0].strip()
    match = _KEY_IN_BRACKETS.search(name)
    if not match:
        return name, None
    return name[: match.start()].strip(), match.group(1).strip()


def full_key(path):
    """Text in brackets as written: 'gis_osm_roads_free_1'; without brackets the whole file name."""
    name, key = _split_name(path)
    return name if key is None else key


def style_layer_name(path):
    """Layer name part of the file name: 'Автодороги (gis_osm_roads_free_1).qml' -> 'Автодороги'."""
    return _split_name(path)[0]


def style_key(path):
    """Key without the unique ending of the source: 'gis_osm_roads_free_1' or 'gis_osm_roads_free_3d648gd' ->
    'gis_osm_roads_free', so it also matches the same data downloaded with another ending.
    Without brackets the whole file name, as is."""
    name, key = _split_name(path)
    if key is None:
        return name
    return _UNIQUE_SUFFIX.sub("", key) or key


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
    decoded = QgsProviderRegistry.instance().decodeUri(layer.providerType(), layer.source())
    texts.append(str(decoded.get("layerName") or ""))
    texts.append(os.path.splitext(os.path.basename(str(decoded.get("path") or "")))[0])
    return list(dict.fromkeys(t for t in texts if t))


def match_style(texts, styles, name="", geometry=None):
    """Style whose key is contained in one of `texts` (case-insensitive); the longest key wins. Styles saved for
    another geometry type than `geometry` (0 point, 1 line, 2 polygon) are left out. Among styles with the same
    key, the one whose bracket text is found whole (same source ending) and then the one saved under the layer
    name `name` win, so «Леса (gis_osm_landuse_a_free_1)» and «Парки (gis_osm_landuse_a_free_1)» go to their own layers."""
    texts = [t.casefold() for t in texts]
    best, best_score = None, None
    for path in styles:
        key = style_key(path).casefold()
        if not key or not any(key in t for t in texts):
            continue
        if is_raster_style(path):
            continue
        style_geometry = style_geometry_type(path)
        if geometry is not None and style_geometry is not None and style_geometry != geometry:
            continue
        whole = re.compile(r"(?<![0-9a-z]){}(?![0-9a-z])".format(re.escape(full_key(path).casefold())))
        score = (len(key), any(whole.search(t) for t in texts), style_layer_name(path).casefold() == name.casefold())
        if best_score is None or score > best_score:
            best, best_score = path, score
    return best


def match_layer_style(layer, styles):
    """match_style for a map layer: its texts, name and geometry type."""
    return match_style(layer_texts(layer), styles, layer.name(), _enum_int(layer.geometryType()))


_ROOTS = {}


def _style_root(path):
    """Parsed style file; cached while the file's size and time stay the same, as matching reads every style per layer."""
    try:
        stat = os.stat(path)
        stamp = (stat.st_mtime_ns, stat.st_size)
        if path in _ROOTS and _ROOTS[path][0] == stamp:
            return _ROOTS[path][1]
        root = ET.parse(path).getroot()
    except (ET.ParseError, OSError, ValueError, LookupError):  # LookupError, ValueError: unsupported encoding
        return None
    _ROOTS[path] = (stamp, root)
    return root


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
    categories = _style_categories(doc)
    if not categories:
        return False, "в файле нет оформления слоя"
    return layer.importNamedStyle(doc, categories)


# Only how the layer looks: fields, forms, actions, relations and the like belong to the source data and project
# (a form file path, aliases of another extract) and are left as they are in the target layer.
VISUAL_CATEGORIES = ("Symbology", "Symbology3D", "Labeling", "Diagrams", "Rendering", "Legend")


def _style_categories(doc):
    """Visual categories saved in the file (styleCategories="Symbology|Labeling|Fields" -> Symbology|Labeling),
    so parts missing from it are left alone; 0 if the file has none of them."""
    names = [n for n in doc.documentElement().attribute("styleCategories").split("|") if n] or ["AllStyleCategories"]
    saved = 0
    for name in names:
        flag = getattr(QgsMapLayer.StyleCategory, name, None)
        saved |= _enum_int(flag) if flag is not None else 0
    flags = [getattr(QgsMapLayer.StyleCategory, name, None) for name in VISUAL_CATEGORIES]
    flags = [flag for flag in flags if flag is not None and saved & _enum_int(flag)]
    return reduce(operator.or_, flags) if flags else 0


class ApplyResult:
    def __init__(self):
        self.applied, self.wrong_geometry, self.failed, self.without_fclass = [], [], [], []
        self.applied_pairs = []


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
        result.applied_pairs.append((layer, path))
        if layer.fields().indexOf("fclass") < 0:
            result.without_fclass.append(layer.name())
    return result
