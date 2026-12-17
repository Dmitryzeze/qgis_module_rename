import json
import os

from qgis.core import Qgis, QgsLayerTree, QgsProject
from qgis.PyQt import sip
from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QMessageBox,
    QPushButton,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
)

from .renamer import key_matches, layer_pattern, layers_in_groups, load_mapping, rename_layers, save_mapping

PROJECT_SCOPE = "layer_renamer"
CHECKED_PROPERTY = "layer_renamer/checked"
ID_COLUMN, CURRENT_COLUMN, NEW_COLUMN = range(3)


class LayerRenamerDialog(QDialog):
    def __init__(self, iface, parent=None):
        super().__init__(parent)
        self.iface = iface
        self.setWindowTitle("Переименование слоёв по layer_id")
        self.resize(760, 520)
        self._group_items = []
        self._loading = False

        self.groups_tree = QTreeWidget()
        self.groups_tree.setHeaderHidden(True)
        self.groups_tree.itemChanged.connect(self._state_changed)
        groups_box = QGroupBox("Группы слоёв")
        groups_layout = QVBoxLayout(groups_box)
        groups_layout.addWidget(self.groups_tree)

        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(["Часть layer_id", "Подходящие слои", "Новое имя (layer_name)"])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.itemChanged.connect(self._on_item_changed)

        add_btn = QPushButton("Добавить")
        remove_btn = QPushButton("Удалить")
        from_groups_btn = QPushButton("Слои из групп")
        from_groups_btn.setToolTip("Добавить в таблицу ID (без уникального окончания) слоёв отмеченных групп, которые ещё не попадают ни под одну строку")
        load_btn = QPushButton("Загрузить…")
        save_btn = QPushButton("Сохранить…")
        add_btn.clicked.connect(lambda: self._add_row("", ""))
        remove_btn.clicked.connect(self._remove_selected_rows)
        from_groups_btn.clicked.connect(self._add_layers_from_groups)
        load_btn.clicked.connect(self._load_from_file)
        save_btn.clicked.connect(self._save_to_file)

        buttons_row = QHBoxLayout()
        for btn in (add_btn, remove_btn, from_groups_btn, load_btn, save_btn):
            buttons_row.addWidget(btn)

        mapping_box = QGroupBox("Если layer_id содержит текст → имя слоя")
        mapping_layout = QVBoxLayout(mapping_box)
        mapping_layout.addWidget(self.table)
        mapping_layout.addLayout(buttons_row)

        splitter = QSplitter()
        splitter.addWidget(groups_box)
        splitter.addWidget(mapping_box)
        splitter.setSizes([220, 540])

        self.button_box = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        self.run_button = self.button_box.addButton("Переименовать", QDialogButtonBox.ButtonRole.AcceptRole)
        self.button_box.accepted.connect(self._run)
        self.button_box.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.addWidget(splitter)
        layout.addWidget(self.button_box)

        self.refresh()
        QgsProject.instance().readProject.connect(self.refresh)
        QgsProject.instance().cleared.connect(self.refresh)

    def disconnect_project(self):
        QgsProject.instance().readProject.disconnect(self.refresh)
        QgsProject.instance().cleared.disconnect(self.refresh)

    def refresh(self, *args):
        """Reloads the groups and the stored table of the current project."""
        state = self._stored_state()
        self._loading = True
        try:
            self._fill_groups(state.get("all") is True)
            rows = state.get("rows", [])
            self._set_rows(rows if isinstance(rows, list) else [])
        finally:
            self._loading = False

    def _stored_state(self):
        stored, _ = QgsProject.instance().readEntry(PROJECT_SCOPE, "state", "")
        try:
            state = json.loads(stored) if stored else {}
        except ValueError:
            state = {}
        return state if isinstance(state, dict) else {}

    def store_state(self):
        self._mark_checked_groups()
        all_checked = bool(self._group_items) and self._group_items[0][0].checkState(0) == Qt.CheckState.Checked
        state = json.dumps({"rows": self._rows(), "all": all_checked}, ensure_ascii=False)
        project = QgsProject.instance()
        stored, found = project.readEntry(PROJECT_SCOPE, "state", "")
        if not found and not self._rows() and not all_checked:
            return
        if stored != state:
            project.writeEntry(PROJECT_SCOPE, "state", state)

    def _state_changed(self, *args):
        """Keeps the project entry in sync, so saving the project or switching it never loses or mixes up edits."""
        if not self._loading:
            self.store_state()

    def done(self, result):
        self.store_state()
        super().done(result)

    # Groups

    def _fill_groups(self, all_checked):
        """The root entry is kept in the project state: the layer tree root keeps its properties when the project is cleared."""
        self.groups_tree.clear()
        self._group_items = []
        root = QgsProject.instance().layerTreeRoot()
        root_item = self._add_group_item(self.groups_tree, root, "Все слои проекта", (), all_checked)
        self._add_child_groups(root_item, root, ())
        self.groups_tree.expandAll()

    @staticmethod
    def _is_marked(group):
        return str(group.customProperty(CHECKED_PROPERTY, False)).lower() in ("true", "1")

    def _mark_checked_groups(self):
        """The selection is kept on the group nodes themselves, so it follows the group when siblings are deleted or moved."""
        for item, group, path in self._group_items:
            if path and self._in_project(group):
                checked = item.checkState(0) == Qt.CheckState.Checked
                if checked and not self._is_marked(group):
                    group.setCustomProperty(CHECKED_PROPERTY, True)
                elif not checked and group.customProperty(CHECKED_PROPERTY) is not None:
                    group.removeCustomProperty(CHECKED_PROPERTY)

    def _add_child_groups(self, parent_item, node, path):
        """A group path is a tuple of (name, n): the n-th child group with that name, so same-named siblings differ."""
        seen = {}
        for child in node.children():
            if QgsLayerTree.isGroup(child):
                index = seen[child.name()] = seen.get(child.name(), -1) + 1
                child_path = path + ((child.name(), index),)
                item = self._add_group_item(parent_item, child, child.name(), child_path, self._is_marked(child))
                self._add_child_groups(item, child, child_path)

    def _add_group_item(self, parent, group, title, path, checked):
        item = QTreeWidgetItem(parent, [title])
        item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
        item.setCheckState(0, Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked)
        self._group_items.append((item, group, path))
        return item

    @staticmethod
    def _in_project(group):
        if sip.isdeleted(group):
            return False
        node = group
        while node.parent() is not None:
            node = node.parent()
        return node == QgsProject.instance().layerTreeRoot()

    def _checked_groups(self):
        """Checked groups still in the project; groups deleted since the list was filled are skipped."""
        return [
            group
            for item, group, _ in self._group_items
            if item.checkState(0) == Qt.CheckState.Checked and self._in_project(group)
        ]

    def _checked_path_tuples(self):
        return [path for item, _, path in self._group_items if item.checkState(0) == Qt.CheckState.Checked]

    def _checked_paths(self):
        return [[list(element) for element in path] for path in self._checked_path_tuples()]

    def set_group_checked(self, names, checked=True):
        """Checks the group reached by following the first child group with each of `names`."""
        path = tuple((name, 0) for name in names)
        for item, _, item_path in self._group_items:
            if item_path == path:
                item.setCheckState(0, Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked)

    # Table

    def _add_row(self, layer_id, new_name):
        row = self.table.rowCount()
        self.table.insertRow(row)
        current = QTableWidgetItem()
        current.setFlags(current.flags() & ~Qt.ItemFlag.ItemIsEditable)
        self.table.setItem(row, CURRENT_COLUMN, current)
        self.table.setItem(row, NEW_COLUMN, QTableWidgetItem(new_name))
        self.table.setItem(row, ID_COLUMN, QTableWidgetItem(layer_id))
        return row

    def _on_item_changed(self, item):
        if item.column() == NEW_COLUMN:
            self._state_changed()
        if item.column() != ID_COLUMN:
            return
        self._state_changed()
        current = self.table.item(item.row(), CURRENT_COLUMN)
        if current is not None:
            key = item.text().strip().casefold()
            names = [
                layer.name()
                for layer in QgsProject.instance().mapLayers().values()
                if key_matches(key, layer)
            ]
            current.setText("{}: {}".format(len(names), ", ".join(sorted(names))) if names else "— нет слоёв —")

    def _remove_selected_rows(self):
        for row in sorted({i.row() for i in self.table.selectedIndexes()}, reverse=True):
            self.table.removeRow(row)
        self._state_changed()

    def _set_mapping(self, mapping):
        self._set_rows(mapping.items())

    def _set_rows(self, rows):
        self.table.setRowCount(0)
        for row in rows:
            if isinstance(row, (list, tuple)) and len(row) == 2:
                self._add_row(str(row[0]), str(row[1]))

    def _rows(self):
        """All non-empty table rows as [layer_id part, new name], duplicates and unfinished rows included."""
        rows = []
        for row in range(self.table.rowCount()):
            texts = [item.text() if item else "" for item in (self.table.item(row, ID_COLUMN), self.table.item(row, NEW_COLUMN))]
            if any(text.strip() for text in texts):
                rows.append(texts)
        return rows

    def _mapping(self):
        mapping = {}
        for row in range(self.table.rowCount()):
            id_item, name_item = self.table.item(row, ID_COLUMN), self.table.item(row, NEW_COLUMN)
            layer_id = id_item.text().strip() if id_item else ""
            new_name = name_item.text() if name_item else ""
            if layer_id and (new_name.strip() or layer_id not in mapping):
                mapping[layer_id] = new_name
        return mapping

    def _add_layers_from_groups(self):
        groups = self._checked_groups()
        if not groups:
            QMessageBox.warning(self, self.windowTitle(), "Отметьте хотя бы одну группу слоёв.")
            return
        mapping = self._mapping()
        keys = [key.casefold() for key in mapping]
        active = [key.casefold() for key, name in mapping.items() if name.strip()]
        covered = []
        for layer in QgsProject.instance().mapLayers().values():
            longest = max((len(key) for key in active if key_matches(key, layer)), default=0)
            if longest:
                covered.append((layer, longest))
        patterns = {}
        for layer in layers_in_groups(groups):
            if not any(key_matches(key, layer) for key in keys):
                pattern = layer_pattern(layer)
                # A pattern at least as long as the rule that names a covered layer could take over that layer.
                if not any(len(pattern) >= longest and key_matches(pattern.casefold(), other) for other, longest in covered):
                    patterns.setdefault(pattern.casefold(), (pattern, set()))[1].add(layer.name())
        for pattern, names in patterns.values():
            # Layers sharing a pattern but named differently get a blank name: nothing is renamed until it is filled in.
            self._add_row(pattern, names.pop() if len(names) == 1 else "")
        self._state_changed()

    def _load_from_file(self):
        path, _ = QFileDialog.getOpenFileName(self, "Загрузить соответствия", "", "JSON (*.json)")
        if not path:
            return
        try:
            self._set_mapping(load_mapping(path))
            self._state_changed()
        except (OSError, ValueError) as e:
            QMessageBox.critical(self, self.windowTitle(), "Не удалось загрузить файл:\n{}".format(e))

    def _save_to_file(self):
        path, _ = QFileDialog.getSaveFileName(self, "Сохранить соответствия", "", "JSON (*.json)")
        if not path:
            return
        if not path.lower().endswith(".json"):
            path += ".json"
            if os.path.exists(path) and QMessageBox.question(
                self, self.windowTitle(), "Файл «{}» уже существует. Заменить?".format(path)
            ) != QMessageBox.StandardButton.Yes:
                return
        try:
            save_mapping(path, self._mapping())
        except OSError as e:
            QMessageBox.critical(self, self.windowTitle(), "Не удалось сохранить файл:\n{}".format(e))

    # Run

    def _run(self):
        groups = self._checked_groups()
        mapping = self._mapping()
        if not groups:
            QMessageBox.warning(self, self.windowTitle(), "Отметьте хотя бы одну группу слоёв.")
            return
        if not mapping:
            QMessageBox.warning(self, self.windowTitle(), "Таблица соответствий пуста.")
            return
        self.store_state()
        project = QgsProject.instance()
        layers = layers_in_groups(groups)
        # Embedded layers are reloaded from their source project, so a new name would be lost on save.
        embedded = [layer for layer in layers if project.layerIsEmbedded(layer.id())]
        result = rename_layers([layer for layer in layers if layer not in embedded], mapping)
        if result.updated:
            QgsProject.instance().setDirty(True)
        for row in range(self.table.rowCount()):
            self._on_item_changed(self.table.item(row, ID_COLUMN))
        self.iface.messageBar().pushMessage(
            "Layer Renamer",
            "Переименовано слоёв: {}, уже с нужным именем: {}, без соответствия: {}{}".format(
                result.updated,
                result.unchanged,
                result.unmapped,
                ", встроенных из других проектов (не меняются): {}".format(len(embedded)) if embedded else "",
            ),
            level=Qgis.MessageLevel.Success,
            duration=10,
        )
