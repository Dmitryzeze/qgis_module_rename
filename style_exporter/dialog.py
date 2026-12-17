import json
import os

from qgis.core import Qgis, QgsLayerTree, QgsProject, QgsVectorLayer
from qgis.PyQt.QtCore import QSettings, Qt
from qgis.PyQt.QtWidgets import (
    QComboBox,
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

from .export import (
    LAYOUT_FILE,
    applier_key,
    export_styles,
    find_group,
    group_choices,
    layer_key,
    layout_tree,
    save_layout,
    style_file_name,
)

SETTINGS_FOLDER = "style_exporter/folder"
APPLIER_FOLDER = "style_applier/folder"
LAYER_COLUMN, KEY_COLUMN, FILE_COLUMN = range(3)


class StyleExporterDialog(QDialog):
    def __init__(self, iface, parent=None):
        super().__init__(parent)
        self.iface = iface
        self.setWindowTitle("Выгрузка стилей в папку")
        self.resize(860, 560)
        self._layer_items = []

        settings = QSettings()
        folder = settings.value(SETTINGS_FOLDER, "", type=str) or settings.value(APPLIER_FOLDER, "", type=str)
        self.folder_edit = QLineEdit(folder)
        self.folder_edit.setPlaceholderText("Папка, куда сохранить стили .qml")
        self.folder_edit.editingFinished.connect(self._folder_changed)
        browse_btn = QPushButton("Обзор…")
        browse_btn.clicked.connect(self._browse)
        folder_row = QHBoxLayout()
        folder_row.addWidget(QLabel("Папка стилей:"))
        folder_row.addWidget(self.folder_edit, 1)
        folder_row.addWidget(browse_btn)

        info = QLabel(
            "Стиль каждого отмеченного слоя сохраняется в файл «Имя слоя (ключ).qml». Ключ — имя файла "
            "источника, его можно поправить. Style Applier подберёт такой стиль слоям, у которых ключ "
            "(без номера в конце) есть в ID, имени или файле источника."
        )
        info.setWordWrap(True)

        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["Слой", "Ключ", "Файл"])
        for column in (LAYER_COLUMN, KEY_COLUMN, FILE_COLUMN):
            self.tree.header().setSectionResizeMode(column, QHeaderView.ResizeMode.Stretch)

        all_btn = QPushButton("Отметить все")
        all_btn.clicked.connect(lambda: self._set_all_checked(True))
        none_btn = QPushButton("Снять все")
        none_btn.clicked.connect(lambda: self._set_all_checked(False))
        select_row = QHBoxLayout()
        select_row.addWidget(all_btn)
        select_row.addWidget(none_btn)
        select_row.addStretch(1)

        self.start_combo = QComboBox()
        self.start_combo.setToolTip(
            "Группы и порядок слоёв сохраняются начиная с этой группы; Style Applier расставит их внутри группы, "
            "которую вы выберете в другом проекте"
        )
        start_row = QHBoxLayout()
        start_row.addWidget(QLabel("Сохранить расположение слоёв, начиная с:"))
        start_row.addWidget(self.start_combo, 1)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        export_btn = buttons.addButton("Выгрузить", QDialogButtonBox.ButtonRole.ApplyRole)
        export_btn.clicked.connect(self._run)
        buttons.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.addLayout(folder_row)
        layout.addWidget(info)
        layout.addWidget(self.tree, 1)
        layout.addLayout(select_row)
        layout.addLayout(start_row)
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

    # Folder

    def _browse(self):
        folder = QFileDialog.getExistingDirectory(self, "Папка для стилей", self.folder_edit.text())
        if folder:
            self.set_folder(folder)

    def set_folder(self, folder):
        self.folder_edit.setText(folder)
        self._folder_changed()

    def _folder_changed(self):
        QSettings().setValue(SETTINGS_FOLDER, self.folder_edit.text().strip())

    # Layers

    def refresh(self, *args):
        """Rebuilds the layer list; checks and edited keys stay. Layers not listed before (all on first build) are checked."""
        check_all = not self._layer_items
        checked = set(self._checked_layer_ids())
        known = {layer_id for _, layer_id, _ in self._layer_items}
        keys = self._edited_keys()
        self._fill_starts()
        self.tree.clear()
        self._layer_items = []
        self._add_children(self.tree.invisibleRootItem(), QgsProject.instance().layerTreeRoot(), checked, keys, check_all, known)
        self.tree.expandAll()

    def _fill_starts(self):
        """Groups of the project for «начиная с»; the chosen one stays chosen while it exists, else none is chosen."""
        current = self.start_combo.currentData()
        self.start_combo.clear()
        self.start_combo.addItem("весь проект", "[]")
        for label, path in group_choices(QgsProject.instance().layerTreeRoot()):
            self.start_combo.addItem(label, json.dumps(path, ensure_ascii=False))
        self.start_combo.setCurrentIndex(self.start_combo.findData(current) if current else 0)

    def set_start_group(self, path):
        self._fill_starts()
        self.start_combo.setCurrentIndex(max(self.start_combo.findData(json.dumps(path, ensure_ascii=False)), 0))

    def _edited_keys(self):
        return {layer_id: edit.text() for _, layer_id, edit in self._layer_items if edit.text() != edit.default_key}

    def _add_children(self, parent_item, node, checked, keys, check_all, known):
        for child in node.children():
            if QgsLayerTree.isGroup(child):
                item = QTreeWidgetItem(parent_item, [child.name()])
                item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsAutoTristate)
                item.setCheckState(LAYER_COLUMN, Qt.CheckState.Unchecked)
                self._add_children(item, child, checked, keys, check_all, known)
            elif QgsLayerTree.isLayer(child):
                layer = child.layer()
                if layer is not None and isinstance(layer, QgsVectorLayer) and layer.isSpatial():
                    new = check_all or layer.id() not in known
                    self._add_layer_item(parent_item, layer, new or layer.id() in checked, keys)

    def _add_layer_item(self, parent_item, layer, checked, keys):
        item = QTreeWidgetItem(parent_item, [layer.name()])
        item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
        item.setCheckState(LAYER_COLUMN, Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked)
        key = keys.get(layer.id(), layer_key(layer))
        item.setText(FILE_COLUMN, style_file_name(layer.name(), key))
        edit = QLineEdit(key)
        edit.default_key = layer_key(layer)
        edit.textChanged.connect(lambda text, it=item, name=layer.name(): it.setText(FILE_COLUMN, style_file_name(name, text)))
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

    # Export

    def _run(self):
        folder = self.folder_edit.text().strip()
        if not folder:
            QMessageBox.warning(self, self.windowTitle(), "Укажите папку для стилей.")
            return
        project = QgsProject.instance()
        pairs, taken, same_file, by_key, keys = [], set(), [], {}, {}
        for item, layer_id, edit in self._layer_items:
            if item.checkState(LAYER_COLUMN) != Qt.CheckState.Checked:
                continue
            layer = project.mapLayer(layer_id)
            if layer is None:
                continue
            key = layer_key(layer) if edit.text() == edit.default_key else edit.text()
            file_name = style_file_name(layer.name(), key)
            if file_name.casefold() in taken:
                same_file.append(layer.name())
                continue
            taken.add(file_name.casefold())
            pairs.append((layer, file_name))
            keys[layer_id] = file_name, key
            if applier_key(key):
                by_key.setdefault(applier_key(key).casefold(), []).append(layer.name())
        if not pairs:
            QMessageBox.warning(self, self.windowTitle(), "Отметьте слои, стили которых нужно выгрузить.")
            return
        try:
            os.makedirs(folder, exist_ok=True)
        except OSError as e:
            QMessageBox.warning(self, self.windowTitle(), "Не удалось создать папку: {}".format(e))
            return
        existing = [name for _, name in pairs if os.path.exists(os.path.join(folder, name))]
        if existing:
            shown = "\n".join(existing[:10]) + ("\n…" if len(existing) > 10 else "")
            answer = QMessageBox.question(
                self, self.windowTitle(), "В папке уже есть файлы ({}):\n{}\n\nПерезаписать их?".format(len(existing), shown)
            )
            if answer != QMessageBox.StandardButton.Yes:
                return
        result = export_styles(pairs, folder)
        saved = {os.path.normcase(path) for path in result.saved}
        styles = {lid: value for lid, value in keys.items() if os.path.normcase(os.path.join(folder, value[0])) in saved}
        lines = ["Сохранено стилей: {} в папку {}".format(len(result.saved), folder)]
        start_path = self.start_combo.currentData()
        start = find_group(project.layerTreeRoot(), json.loads(start_path)) if start_path else None
        if styles and start is not None:
            try:
                save_layout(folder, layout_tree(start, styles))
            except OSError as e:
                result.failed.append("{}: {}".format(LAYOUT_FILE, e))
        elif styles:
            result.failed.append("{}: группа «начиная с» не выбрана или перемещена, расположение не сохранено".format(LAYOUT_FILE))
        if same_file:
            lines.append("Пропущены (то же имя файла, что у другого слоя): " + ", ".join(same_file))
        shared = [" / ".join(names) for names in by_key.values() if len(names) > 1]
        if shared:
            lines.append("Одинаковый ключ, Style Applier выберет один из стилей: " + "; ".join(shared))
        if result.failed:
            lines.append("Ошибки: " + "; ".join(result.failed))
        level = Qgis.MessageLevel.Success if len(lines) == 1 else Qgis.MessageLevel.Warning
        self.iface.messageBar().pushMessage("Style Exporter", "\n".join(lines), level=level, duration=15)
