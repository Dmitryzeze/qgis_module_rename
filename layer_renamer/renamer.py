import json
import os
import re
import tempfile

from qgis.core import QgsProviderRegistry

_QGIS_ID_SUFFIX = re.compile(r"_[0-9a-f]{8}(_[0-9a-f]{4}){3}_[0-9a-f]{12}$", re.IGNORECASE)


class RenameResult:
    def __init__(self):
        self.updated = 0
        self.unchanged = 0
        self.unmapped = 0


def load_mapping(path):
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    if not isinstance(data, dict):
        raise ValueError("JSON должен быть объектом вида {\"часть layer_id\": \"новое имя слоя\"}")
    return {str(k): "" if v is None else str(v) for k, v in data.items()}


def save_mapping(path, mapping):
    """Writes to a temporary file first, so a failed write never truncates an existing file."""
    fd, tmp_path = tempfile.mkstemp(suffix=".json", dir=os.path.dirname(os.path.abspath(path)))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(mapping, f, ensure_ascii=False, indent=2)
        os.replace(tmp_path, path)
    except BaseException:
        os.remove(tmp_path)
        raise


def id_pattern(layer_id):
    """Layer id without the unique suffix QGIS appends: roads_free_<uuid> or roads_free_3d648gd -> roads_free."""
    stripped = _QGIS_ID_SUFFIX.sub("", layer_id)
    if stripped == layer_id and "_" in layer_id:
        stripped = layer_id.rsplit("_", 1)[0]
    return stripped or layer_id


def source_name(layer):
    """Sublayer name (layername=) or source file name without extension: gis_osm_roads_free_1; "" if none.
    QGIS builds layer ids from layer names and turns Cyrillic into '_', so the OSM name often survives only here."""
    parts = QgsProviderRegistry.instance().decodeUri(layer.providerType(), layer.source())
    name = str(parts.get("layerName") or "").strip()
    if name:
        return name
    suffix = str(parts.get("vsiSuffix") or "").rstrip("/")
    if os.path.splitext(suffix)[1]:
        return os.path.splitext(os.path.basename(suffix))[0]
    for path in (str(parts.get("path") or ""), layer.source().split("|")[0]):
        if path and os.path.isfile(path):
            return os.path.splitext(os.path.basename(path))[0]
    return ""


def layer_texts(layer):
    """Texts a table key is looked up in: the layer id and the source name."""
    return [text for text in (layer.id(), source_name(layer)) if text]


def layer_pattern(layer):
    """Key «Слои из групп» proposes: the whole source name (layername= or file name, e.g. gis_osm_roads_free_1),
    else the layer id without its unique suffix."""
    return source_name(layer) or id_pattern(layer.id())


def key_matches(key, layer):
    """Whether a casefolded table key is part of the layer id or source name."""
    return bool(key) and any(key in text.casefold() for text in layer_texts(layer))


def _rules(mapping):
    """(key, name) pairs, longest key first, so the most specific key wins; blank keys/names are ignored."""
    rules = [(str(k).strip().casefold(), v) for k, v in mapping.items() if str(k).strip() and str(v).strip()]
    return sorted(rules, key=lambda rule: len(rule[0]), reverse=True)


def _match(texts, rules):
    texts = [text.casefold() for text in texts]
    for key, name in rules:
        if any(key in text for text in texts):
            return name
    return None


def matching_name(layer_id, mapping, source=""):
    """New name for a layer whose id or source name contains a key of `mapping` (case-insensitive, longest key wins)."""
    return _match([layer_id, source], _rules(mapping))


def layers_in_groups(groups):
    """Layers of the given layer tree groups (nested groups included), each layer once."""
    layers, seen = [], set()
    for group in groups:
        for tree_layer in group.findLayers():
            layer = tree_layer.layer()
            if layer is not None and layer.id() not in seen:
                seen.add(layer.id())
                layers.append(layer)
    return layers


def rename_layers(layers, mapping):
    """Renames every layer whose id or source name contains a key of `mapping`."""
    rules = _rules(mapping)
    result = RenameResult()
    for layer in layers:
        new_name = _match(layer_texts(layer), rules)
        if new_name is None:
            result.unmapped += 1
        elif layer.name() == new_name:
            result.unchanged += 1
        else:
            layer.setName(new_name)
            result.updated += 1
    return result
