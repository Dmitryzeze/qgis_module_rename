import json
import os

from qgis.core import QgsLayerTree

LAYOUT_FILE = "layer_tree.json"


def read_layout(folder):
    """Group tree saved by Style Exporter next to the styles: a list of {"group", "visible", "children"} and
    {"name", "key", "style", "visible"} entries in layer panel order; None if the folder has no readable one."""
    if not folder:
        return None
    try:
        with open(os.path.join(folder, LAYOUT_FILE), encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return None
    tree = data.get("tree") if isinstance(data, dict) else None
    return tree if isinstance(tree, list) else None


def _children(entry):
    children = entry.get("children")
    return children if isinstance(children, list) else []


def _ids(entry, placed):
    return placed.get(str(entry.get("style") or "").casefold(), [])


def _has_layers(entries, placed):
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        if "group" in entry:
            if _has_layers(_children(entry), placed):
                return True
        elif _ids(entry, placed):
            return True
    return False


def _set_visible(node, entry):
    if isinstance(entry.get("visible"), bool):
        node.setItemVisibilityChecked(entry["visible"])


def arrange_layers(root, tree, placed, parent=None):
    """Moves layers into the groups and order of `tree`. `placed` maps a style file name (casefolded) to the ids
    of layers that got that style. Missing groups are created, groups without such layers are left alone, other
    layers stay below the arranged ones. Everything is put inside the group `parent` (default: `root`), so other
    top-level groups and layers of the project are left where they are. Returns the number of layers moved into place."""
    done = []
    _arrange(root, parent if parent is not None else root, tree, placed, done)
    return len(done)


def _move(parent, node, index):
    """Puts `node` at `index` of `parent` (clone + remove, the way QGIS moves layer tree nodes); returns the node there."""
    children = parent.children()
    if index < len(children) and children[index] == node:
        return node
    clone = node.clone()
    parent.insertChildNode(index, clone)
    node.parent().removeChildNode(node)
    return clone


def _arrange(root, parent, entries, placed, done):
    index = 0
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        if "group" in entry:
            if not _has_layers(_children(entry), placed):
                continue
            name = str(entry["group"])
            group = next(
                (c for c in parent.children()[index:] if QgsLayerTree.isGroup(c) and c.name() == name),
                None,
            )
            if group is None:
                group = parent.insertGroup(index, name)
            else:
                group = _move(parent, group, index)
            _set_visible(group, entry)
            index += 1
            _arrange(root, group, _children(entry), placed, done)
            continue
        for layer_id in _ids(entry, placed):
            node = root.findLayer(layer_id)
            if layer_id in done or node is None:
                continue
            node = _move(parent, node, index)
            _set_visible(node, entry)
            done.append(layer_id)
            index += 1


def layout_names(tree):
    """Style file name (casefolded) -> layer name it was saved from, the first one in `tree`."""
    names = {}
    for entry in tree or []:
        if not isinstance(entry, dict):
            continue
        if "group" in entry:
            for style, name in layout_names(_children(entry)).items():
                names.setdefault(style, name)
        elif isinstance(entry.get("name"), str) and entry["name"].strip():
            names.setdefault(str(entry.get("style") or "").casefold(), entry["name"])
    return names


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
