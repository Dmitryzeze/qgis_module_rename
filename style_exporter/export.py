import json
import operator
import os
import re
import shutil
import tempfile
import xml.etree.ElementTree as ET
from functools import reduce

from qgis.core import QgsLayerTree, QgsMapLayer, QgsProviderRegistry

_UUID_SUFFIX = re.compile(r"_[0-9a-f]{8}_[0-9a-f]{4}_[0-9a-f]{4}_[0-9a-f]{4}_[0-9a-f]{12}$", re.IGNORECASE)
_BAD_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_KEY_SEPARATORS = re.compile(r'[<>:"/\\|?*()\x00-\x1f]+')
_UNIQUE_SUFFIX = re.compile(r"_[0-9a-z]*\d[0-9a-z]*$", re.IGNORECASE)
_LETTER = re.compile(r"[^\W\d_]")
LAYOUT_FILE = "layer_tree.json"


def layer_key(layer):
    """Sublayer name (layername=), else source file name, else layer id without the uuid QGIS appends to it, or ""
    if that has no letter (a Cyrillic layer name gives an id of underscores, found in ids of unrelated layers)."""
    parts = QgsProviderRegistry.instance().decodeUri(layer.providerType(), layer.source())
    name = str(parts.get("layerName") or "").strip()
    if name:
        return name
    for path in (str(parts.get("path") or ""), layer.source().split("|")[0]):
        if path and os.path.isfile(path):
            return os.path.splitext(os.path.basename(path))[0]
    key = _UUID_SUFFIX.sub("", layer.id())
    return key if _LETTER.search(key) else ""


def _clean(text):
    return _BAD_CHARS.sub("_", text).strip().rstrip(".").strip()


def file_key(key):
    """Key as written in the file name: the longest part without brackets or characters banned in file names.
    It stays a substring of the typed key, so Style Applier still finds it in the same layer names and sources."""
    parts = [part.strip().rstrip(".").strip() for part in _KEY_SEPARATORS.split(key)]
    return max(parts, key=len, default="")


def applier_key(key):
    """The part of the key Style Applier looks up: 'gis_osm_roads_free_1' or 'gis_osm_roads_free_3d648gd' -> 'gis_osm_roads_free'."""
    key = file_key(key)
    return _UNIQUE_SUFFIX.sub("", key) or key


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


# Only how the layer looks; fields, forms, actions and relations belong to the source data (a form file path,
# aliases of this extract) and would be carried to layers of another territory.
VISUAL_CATEGORIES = ("Symbology", "Symbology3D", "Labeling", "Diagrams", "Rendering", "Legend")


def visual_categories():
    flags = [getattr(QgsMapLayer.StyleCategory, name, None) for name in VISUAL_CATEGORIES]
    return reduce(operator.or_, [flag for flag in flags if flag is not None])


def _save_style(layer, path):
    """saveNamedStyle cuts some providers' paths at '|' or '?'; saving into a fresh temporary folder and moving
    the file keeps it exactly at `path`."""
    tmp_dir = tempfile.mkdtemp()
    try:
        tmp_path = os.path.join(tmp_dir, "style.qml")
        message, ok = layer.saveNamedStyle(tmp_path, visual_categories())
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


def layout_tree(node, styles):
    """Groups and layers under `node` in layer panel order, for Style Applier to put layers back in place.
    `styles` maps a layer id to (style file name, key); other layers and groups without such layers are left out."""
    entries = []
    for child in node.children():
        if QgsLayerTree.isGroup(child):
            children = layout_tree(child, styles)
            if children:
                entries.append({"group": child.name(), "visible": child.itemVisibilityChecked(), "children": children})
        elif QgsLayerTree.isLayer(child) and child.layerId() in styles:
            file_name, key = styles[child.layerId()]
            entries.append({"name": child.name(), "key": key, "style": file_name, "visible": child.itemVisibilityChecked()})
    return entries


def save_layout(folder, tree):
    """Writes LAYOUT_FILE into `folder`; a temporary file first, so a failed write keeps an existing file."""
    path = os.path.join(folder, LAYOUT_FILE)
    fd, tmp_path = tempfile.mkstemp(suffix=".json", dir=folder)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump({"version": 1, "tree": tree}, f, ensure_ascii=False, indent=2)
        os.replace(tmp_path, path)
    except BaseException:
        os.remove(tmp_path)
        raise
    return path


def group_choices(root):
    """(label, path) of every group under `root` in panel order; a path is a tuple of (name, n) steps, n counting
    earlier siblings of the same name, so it survives other changes of the tree."""
    choices = []

    def walk(node, path, depth):
        seen = {}
        for child in node.children():
            if not QgsLayerTree.isGroup(child):
                continue
            n = seen.get(child.name(), 0)
            seen[child.name()] = n + 1
            step = path + ((child.name(), n),)
            choices.append(("    " * depth + child.name(), step))
            walk(child, step, depth + 1)

    walk(root, (), 0)
    return choices


def find_group(root, path):
    """Group at `path` from group_choices, `root` for an empty path, None if it is gone."""
    node = root
    for name, n in path or ():
        groups = [c for c in node.children() if QgsLayerTree.isGroup(c) and c.name() == name]
        if n >= len(groups):
            return None
        node = groups[n]
    return node
