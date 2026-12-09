import re

from qgis.core import Qgis, QgsFeatureRequest, QgsField, QgsFields

from .mapping import build_lookup, resolve_name


def _string_field(layer, name, length):
    try:
        from qgis.PyQt.QtCore import QMetaType

        field = QgsField(name, QMetaType.Type.QString, len=length)
    except (ImportError, AttributeError, TypeError):
        from qgis.PyQt.QtCore import QVariant

        field = QgsField(name, QVariant.String, len=length)
    type_names = [t.mTypeName for t in layer.dataProvider().nativeTypes() if t.mType in _string_types()]
    for preferred in ("varchar", "string", "text"):
        if preferred in type_names:
            field.setTypeName(preferred)
            break
    else:
        if type_names:
            field.setTypeName(type_names[0])
    return field


def _is_own_field(layer, idx):
    """True for fields stored in the layer itself (not joined, virtual or auxiliary)."""
    try:
        own = (Qgis.FieldOrigin.Provider, Qgis.FieldOrigin.Edit)
    except AttributeError:
        own = (QgsFields.OriginProvider, QgsFields.OriginEdit)
    return layer.fields().fieldOrigin(idx) in own


def _string_types():
    string_types = []
    try:
        from qgis.PyQt.QtCore import QMetaType

        string_types.append(QMetaType.Type.QString)
    except (ImportError, AttributeError):
        pass
    try:
        from qgis.PyQt.QtCore import QVariant

        string_types.append(QVariant.String)
    except (ImportError, AttributeError):
        pass
    return string_types


def _is_string_field(field):
    return field.type() in _string_types()


def _is_null(value):
    """True for None and for QGIS NULL (a null QVariant under PyQt5)."""
    if value is None:
        return True
    is_null = getattr(value, "isNull", None)
    return callable(is_null) and is_null()


class RenameResult:
    def __init__(self):
        self.updated = 0
        self.unchanged = 0
        self.unmapped = 0
        self.unmapped_values = set()

    @property
    def total(self):
        return self.updated + self.unchanged + self.unmapped


def _encoded_length(text, encoding):
    """Length of `text` in bytes in the given encoding, UTF-8 if the encoding is unknown."""
    try:
        return len(text.encode(encoding or "utf-8", errors="replace"))
    except LookupError:
        return len(text.encode("utf-8"))


def _encodable(text, encoding):
    """False only when the encoding is known and cannot represent `text`."""
    try:
        text.encode(encoding or "utf-8")
    except UnicodeEncodeError:
        return False
    except LookupError:
        pass
    return True


_FILEGDB_RESERVED = set(
    "OBJECTID ADD ALTER AND BETWEEN BY COLUMN CREATE DELETE DROP EXISTS FOR FROM GROUP IN INSERT "
    "INTO IS LIKE NOT NULL OR ORDER SELECT SET TABLE UPDATE VALUES WHERE".split()
)


def _check_new_field_name(layer, name):
    """Rejects names the provider would silently rewrite when creating the field."""
    provider = layer.dataProvider()
    if provider.storageType() == "ESRI Shapefile":
        if _encoded_length(name, provider.encoding()) > 10:
            raise RuntimeError("Имя поля в Shapefile не может быть длиннее 10 символов: «{}»".format(name))
        if ":" in name:
            raise RuntimeError("Имя поля в Shapefile не может содержать «:»: «{}»".format(name))
        if not _encodable(name, provider.encoding()):
            raise RuntimeError(
                "Имя поля «{}» нельзя записать в кодировке Shapefile {}".format(name, provider.encoding())
            )
    elif provider.storageType() == "MapInfo File" and not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]{0,30}", name):
        raise RuntimeError(
            "Имя поля в MapInfo TAB может содержать только латинские буквы, цифры и «_», "
            "не начинаться с цифры "
            "и быть не длиннее 31 символа: «{}»".format(name)
        )
    elif provider.storageType() in ("OpenFileGDB", "FileGDB") and (
        not re.fullmatch(r"(?!\d)\w{1,64}", name) or name.upper() in _FILEGDB_RESERVED
    ):
        raise RuntimeError(
            "Имя поля в File Geodatabase может содержать только буквы, цифры и «_», "
            "не начинаться с цифры, быть не длиннее 64 символов и не совпадать "
            "с зарезервированным словом: «{}»".format(name)
        )
    elif provider.name() == "postgres" and len(name.encode("utf-8")) > 63:
        raise RuntimeError("Имя поля в PostgreSQL не может быть длиннее 63 байт: «{}»".format(name))


def _field_index(fields, name):
    """Index of the field named exactly `name`, else of one differing only in case (aliases ignored)."""
    idx = fields.indexFromName(name)
    if idx >= 0:
        return idx
    lowered = name.lower()
    for i, field_name in enumerate(fields.names()):
        if field_name.lower() == lowered:
            return i
    return -1


def _prepare_target(layer, source_field, target_field, field_length):
    """Returns (target index, source index), creating the target text field if needed."""
    src_idx = layer.fields().lookupField(source_field)
    dst_idx = _field_index(layer.fields(), target_field)
    if dst_idx < 0:
        _check_new_field_name(layer, target_field)
        if not layer.addAttribute(_string_field(layer, target_field, field_length)):
            raise RuntimeError("Не удалось создать поле «{}»".format(target_field))
        layer.updateFields()
        dst_idx = _field_index(layer.fields(), target_field)
        src_idx = layer.fields().lookupField(source_field)
    elif not _is_own_field(layer, dst_idx):
        raise RuntimeError("Поле «{}» присоединённое или виртуальное, запись в него невозможна".format(target_field))
    elif layer.fields().at(dst_idx).isReadOnly():
        raise RuntimeError("Поле «{}» только для чтения (например, вычисляемое в базе данных)".format(target_field))
    elif not _is_string_field(layer.fields().at(dst_idx)):
        raise RuntimeError("Поле «{}» не текстовое, выберите текстовое поле".format(target_field))
    return dst_idx, src_idx


def _collect_changes(layer, src_idx, dst_idx, lookup, selected_only, case_sensitive, result):
    request = QgsFeatureRequest()
    try:
        request.setFlags(Qgis.FeatureRequestFlag.NoGeometry)
    except AttributeError:
        request.setFlags(QgsFeatureRequest.NoGeometry)
    request.setSubsetOfAttributes([src_idx, dst_idx])
    features = layer.getSelectedFeatures(request) if selected_only else layer.getFeatures(request)

    changes = []
    for feature in features:
        value = feature.attribute(src_idx)
        new_name = None if _is_null(value) else resolve_name(value, lookup, case_sensitive)
        if new_name is None:
            result.unmapped += 1
            if not _is_null(value):
                result.unmapped_values.add(str(value))
        elif feature.attribute(dst_idx) == new_name:
            result.unchanged += 1
        else:
            changes.append((feature.id(), feature.attribute(dst_idx), new_name))
    return changes


def rename_features(
    layer,
    source_field,
    target_field,
    mapping,
    selected_only=False,
    case_sensitive=True,
    field_length=254,
):
    """Writes mapping[feature[source_field]] into target_field for every matching feature.

    The target field is created if it does not exist. If the layer was not in edit mode,
    changes are committed; otherwise they stay in the edit buffer so the user can undo them.
    """
    src_idx = layer.fields().lookupField(source_field)
    if src_idx < 0:
        raise ValueError("В слое нет поля «{}»".format(source_field))
    if not target_field:
        raise ValueError("Не указано поле для записи имени")

    lookup = build_lookup(mapping, case_sensitive)
    was_editing = layer.isEditable()
    if not was_editing and not (layer.startEditing() and layer.isEditable()):
        raise RuntimeError("Не удалось включить режим редактирования слоя")

    result = RenameResult()
    try:
        layer.beginEditCommand("Fclass Renamer: {} -> {}".format(source_field, target_field))
        try:
            dst_idx, src_idx = _prepare_target(layer, source_field, target_field, field_length)
            changes = _collect_changes(
                layer, src_idx, dst_idx, lookup, selected_only, case_sensitive, result
            )
            max_length = layer.fields().at(dst_idx).length()
            too_long = sorted({name for _, _, name in changes if 0 < max_length < len(name)})
            if too_long:
                raise RuntimeError(
                    "Имена длиннее {} символов не помещаются в поле «{}»: {}".format(
                        max_length, target_field, ", ".join(too_long)
                    )
                )
            for fid, old_value, new_name in changes:
                if not layer.changeAttributeValue(fid, dst_idx, new_name, old_value):
                    raise RuntimeError("Не удалось записать значение в поле «{}»".format(target_field))
        except Exception:
            layer.destroyEditCommand()
            raise
        layer.endEditCommand()
        result.updated = len(changes)

        if not was_editing and not layer.commitChanges():
            raise RuntimeError("Не удалось сохранить изменения: " + "; ".join(layer.commitErrors()))
    except Exception:
        if not was_editing:
            layer.rollBack()
        raise
    return result
