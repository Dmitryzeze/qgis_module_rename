import json
import os
import re
import tempfile

_QGIS_ID_SUFFIX = re.compile(r"_[0-9a-f]{8}(_[0-9a-f]{4}){3}_[0-9a-f]{12}$", re.IGNORECASE)


def id_pattern(layer_id):
    """Same as Layer Renamer's «Слои из групп»: roads_free_<uuid> or roads_free_3d648gd -> roads_free."""
    stripped = _QGIS_ID_SUFFIX.sub("", layer_id)
    if stripped == layer_id and "_" in layer_id:
        stripped = layer_id.rsplit("_", 1)[0]
    return stripped or layer_id


def build_mapping(pairs):
    """(key, layer name) pairs -> ({key: name}, conflicts).

    Keys are compared ignoring case, as Layer Renamer does. When one key comes with different names the first
    name is kept and the key goes to `conflicts` as (key, [names]). Blank keys or names are skipped; names are kept as they are, spaces included."""
    mapping, keys, names = {}, {}, {}
    for key, name in pairs:
        key = key.strip()
        if not key or not name.strip():
            continue
        folded = key.casefold()
        if folded not in keys:
            keys[folded] = key
            mapping[key] = name
            names[folded] = [name]
        elif name not in names[folded]:
            names[folded].append(name)
    conflicts = [(keys[folded], found) for folded, found in names.items() if len(found) > 1]
    return mapping, conflicts


def save_mapping(path, mapping):
    """Writes the JSON Layer Renamer loads; a temporary file first, so a failed write keeps an existing file."""
    fd, tmp_path = tempfile.mkstemp(suffix=".json", dir=os.path.dirname(os.path.abspath(path)))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(mapping, f, ensure_ascii=False, indent=2)
        os.replace(tmp_path, path)
    except BaseException:
        os.remove(tmp_path)
        raise
