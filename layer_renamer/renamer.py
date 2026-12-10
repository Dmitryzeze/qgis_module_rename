import json


class RenameResult:
    def __init__(self):
        self.updated = 0
        self.unchanged = 0
        self.unmapped = 0


def load_mapping(path):
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    if not isinstance(data, dict):
        raise ValueError("JSON должен быть объектом вида {\"layer_id\": \"новое имя слоя\"}")
    return {str(k): "" if v is None else str(v) for k, v in data.items()}


def save_mapping(path, mapping):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(mapping, f, ensure_ascii=False, indent=2)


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
    """Sets the name of every layer whose id is in `mapping`; blank new names are ignored."""
    lookup = {str(k).strip(): v for k, v in mapping.items() if str(k).strip() and str(v).strip()}
    result = RenameResult()
    for layer in layers:
        new_name = lookup.get(layer.id())
        if new_name is None:
            result.unmapped += 1
        elif layer.name() == new_name:
            result.unchanged += 1
        else:
            layer.setName(new_name)
            result.updated += 1
    return result
