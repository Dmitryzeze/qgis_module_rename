import os

from qgis.core import Qgis, QgsLayerTree, QgsProject
from qgis.PyQt.QtCore import QSettings, Qt
from qgis.PyQt.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
)

from .export import build_mapping, layer_pattern, save_mapping

SETTINGS_FILE = "layer_name_exporter/file"
LAYER_COLUMN, KEY_COLUMN = range(2)


class LayerNameExporterDialog(QDialog):
    def __init__(self, iface, parent=None):
        super().__init__(parent)
        self.iface = iface
        self.setWindowTitle("Выгрузка имён слоёв в JSON")
        self.resize(760, 560)
        self._layer_items = []

        self.file_edit = QLineEdit(QSettings().value(SETTINGS_FILE, "", type=str))
        self.file_edit.setPlaceholderText("Файл .json для Layer Renamer")
        browse_btn = QPushButton("Обзор…")
        browse_btn.clicked.connect(self._browse)
        file_row = QHBoxLayout()
        file_row.addWidget(QLabel("Файл:"))
        file_row.addWidget(self.file_edit, 1)
        file_row.addWidget(browse_btn)

        info = QLabel(
            "Для каждого отмеченного слоя в файл записывается строка «часть layer_id → имя слоя». "
            "Часть layer_id — ID слоя без уникального окончания, её можно поправить. "
            "Файл загружается в Layer Renamer кнопкой загрузки таблицы."
        )
        info.setWordWrap(True)

        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["Слой (имя)", "Часть layer_id"])
        for column in (LAYER_COLUMN, KEY_COLUMN):
            self.tree.header().setSectionResizeMode(column, QHeaderView.ResizeMode.Stretch)

        all_btn = QPushButton("Отметить все")
        all_btn.clicked.connect(lambda: self._set_all_checked(True))
        none_btn = QPushButton("Снять все")
        none_btn.clicked.connect(lambda: self._set_all_checked(False))
        select_row = QHBoxLayout()
        select_row.addWidget(all_btn)
        select_row.addWidget(none_btn)
        select_row.addStretch(1)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        export_btn = buttons.addButton("Выгрузить", QDialogButtonBox.ButtonRole.ApplyRole)
        export_btn.clicked.connect(self._run)
        buttons.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.addLayout(file_row)
        layout.addWidget(info)
        layout.addWidget(self.tree, 1)
        layout.addLayout(select_row)
        layout.addWidget(buttons)

        project = QgsProject.instance()
        project.readProject.connect(self.refresh)
        project.cleared.connect(self.refresh)
        project.layerTreeRoot().addedChildren.connect(self.refresh)
        project.layerTreeRoot().removedChildren.connect(self.refresh)
        self.refresh()

    def disconnect_project(self):
        project = QgsProject.instance()
        root = project.layerTreeRoot()
        for signal in (project.readProject, project.cleared, root.addedChildren, root.removedChildren):
            try:
                signal.disconnect(self.refresh)
            except TypeError:
                pass

    # File

    def _browse(self):
        path, _ = QFileDialog.getSaveFileName(self, "Файл для Layer Renamer", self.file_edit.text(), "JSON (*.json)")
        if path:
            self.set_file(path)

    def set_file(self, path):
        self.file_edit.setText(path)

    # Layers

    def refresh(self, *args):
        """Rebuilds the layer list; checks and edited keys stay. A layer listed under several groups keeps each row's
        own state; a layer not listed before (all on first build) is checked."""
        state = {"check_all": not self._layer_items, "rows": {}, "layers": {}}
        for item, layer_id, edit in self._layer_items:
            checked = item.checkState(LAYER_COLUMN) == Qt.CheckState.Checked
            key = edit.text() if edit.text() != edit.default_key else None
            state["rows"][(item.data(LAYER_COLUMN, Qt.ItemDataRole.UserRole), layer_id)] = (checked, key)
            was_checked, was_key = state["layers"].get(layer_id, (False, None))
            state["layers"][layer_id] = (was_checked or checked, key if was_key is None else was_key)
        self.tree.clear()
        self._layer_items = []
        self._add_children(self.tree.invisibleRootItem(), QgsProject.instance().layerTreeRoot(), state, "")
        self.tree.expandAll()

    def _add_children(self, parent_item, node, state, path):
        seen = {}
        for child in node.children():
            if QgsLayerTree.isGroup(child):
                item = QTreeWidgetItem(parent_item, [child.name()])
                item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsAutoTristate)
                item.setCheckState(LAYER_COLUMN, Qt.CheckState.Unchecked)
                seen[child.name()] = seen.get(child.name(), 0) + 1
                self._add_children(item, child, state, "{}/{}#{}".format(path, child.name(), seen[child.name()]))
            elif QgsLayerTree.isLayer(child) and child.layer() is not None:
                layer_id = child.layerId()
                default = (True, None) if state["check_all"] else state["layers"].get(layer_id, (True, None))
                checked, key = state["rows"].get((path, layer_id), default)
                self._add_layer_item(parent_item, child.layer(), checked, key, path)

    def _add_layer_item(self, parent_item, layer, checked, key, path):
        item = QTreeWidgetItem(parent_item, [layer.name()])
        item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
        item.setCheckState(LAYER_COLUMN, Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked)
        item.setToolTip(LAYER_COLUMN, layer.id())
        item.setData(LAYER_COLUMN, Qt.ItemDataRole.UserRole, path)
        default_key = layer_pattern(layer)
        edit = QLineEdit(default_key if key is None else key)
        edit.default_key = default_key
        self.tree.setItemWidget(item, KEY_COLUMN, edit)
        self._layer_items.append((item, layer.id(), edit))

    def _checked_layer_ids(self):
        return [lid for item, lid, _ in self._layer_items if item.checkState(LAYER_COLUMN) == Qt.CheckState.Checked]

    def _set_all_checked(self, checked):
        state = Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked
        for item, _, _ in self._layer_items:
            item.setCheckState(LAYER_COLUMN, state)

    def set_layer_checked(self, layer_id, checked=True):
        for item, lid, _ in self._layer_items:
            if lid == layer_id:
                item.setCheckState(LAYER_COLUMN, Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked)

    def set_key(self, layer_id, key):
        for _, lid, edit in self._layer_items:
            if lid == layer_id:
                edit.setText(key)

    def key(self, layer_id):
        for _, lid, edit in self._layer_items:
            if lid == layer_id:
                return edit.text()
        return None

    def _update_default_keys(self):
        """Untouched keys follow a changed layer source; True if any shown key changed."""
        project, changed = QgsProject.instance(), False
        for _, layer_id, edit in self._layer_items:
            layer = project.mapLayer(layer_id)
            if layer is None or edit.text() != edit.default_key:
                continue
            default_key = layer_pattern(layer)
            if default_key != edit.default_key:
                edit.default_key = default_key
                edit.setText(default_key)
                changed = True
        return changed

    # Export

    def _run(self):
        path = self.file_edit.text().strip()
        if not path:
            QMessageBox.warning(self, self.windowTitle(), "Укажите файл .json.")
            return
        if not path.lower().endswith(".json"):
            path += ".json"
            self.file_edit.setText(path)
        if self._update_default_keys():
            QMessageBox.information(
                self,
                self.windowTitle(),
                "У некоторых слоёв сменился источник, часть layer_id обновлена. Проверьте её и нажмите «Выгрузить» ещё раз.",
            )
            return
        project = QgsProject.instance()
        pairs = []
        for item, layer_id, edit in self._layer_items:
            layer = project.mapLayer(layer_id)
            if layer is not None and item.checkState(LAYER_COLUMN) == Qt.CheckState.Checked:
                pairs.append((edit.text(), layer.name()))
        mapping, conflicts = build_mapping(pairs)
        if not mapping:
            QMessageBox.warning(self, self.windowTitle(), "Отметьте слои с заполненной частью layer_id.")
            return
        if os.path.exists(path):
            answer = QMessageBox.question(self, self.windowTitle(), "Файл уже есть:\n{}\n\nПерезаписать его?".format(path))
            if answer != QMessageBox.StandardButton.Yes:
                return
        try:
            folder = os.path.dirname(os.path.abspath(path))
            os.makedirs(folder, exist_ok=True)
            save_mapping(path, mapping)
        except (OSError, ValueError) as e:
            QMessageBox.warning(self, self.windowTitle(), "Не удалось сохранить файл: {}".format(e))
            return
        QSettings().setValue(SETTINGS_FILE, path)
        lines = ["Сохранено строк: {} в файл {}".format(len(mapping), path)]
        if conflicts:
            shown = "; ".join("{}: {}".format(key, " / ".join(names)) for key, names in conflicts)
            lines.append("У слоёв одинаковая часть layer_id, но разные имена, записано первое: " + shown)
        level = Qgis.MessageLevel.Warning if conflicts else Qgis.MessageLevel.Success
        self.iface.messageBar().pushMessage("Layer Name Exporter", "\n".join(lines), level=level, duration=15)
