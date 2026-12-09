import json
import os

DEFAULT_MAPPING_PATH = os.path.join(os.path.dirname(__file__), "default_mapping.json")


def load_mapping(path):
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    if not isinstance(data, dict):
        raise ValueError("JSON должен быть объектом вида {\"значение fclass\": \"новое имя\"}")
    return {str(k): "" if v is None else str(v) for k, v in data.items()}


def save_mapping(path, mapping):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(mapping, f, ensure_ascii=False, indent=2)


def default_mapping():
    return load_mapping(DEFAULT_MAPPING_PATH)


def build_lookup(mapping, case_sensitive=True):
    """Prepares the mapping for lookups: keys are stripped and optionally lower-cased.

    Entries with an empty key or an empty new name are ignored. Raises ValueError when
    two keys become equal after normalisation but have different new names.
    """
    lookup = {}
    for key, value in mapping.items():
        key = str(key).strip()
        if not key or not str(value).strip():
            continue
        lookup_key = key if case_sensitive else key.lower()
        if lookup.get(lookup_key, value) != value:
            raise ValueError("Для значения «{}» заданы разные имена: «{}» и «{}»".format(key, lookup[lookup_key], value))
        lookup[lookup_key] = value
    return lookup


def resolve_name(value, lookup, case_sensitive=True):
    """Returns the new name for a fclass value or None if the value is not mapped."""
    if value is None:
        return None
    key = str(value).strip()
    if not case_sensitive:
        key = key.lower()
    return lookup.get(key)
