import json
import os

from qgis.core import Qgis, QgsLayerTree, QgsProject, QgsVectorLayer
from qgis.PyQt.QtCore import QSettings, Qt
from qgis.PyQt.QtWidgets import (
    QCheckBox,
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

from .layout import LAYOUT_FILE, ancestor_at, arrange_layers, find_group, group_levels, group_path, layout_names, read_layout
from .styles import apply_styles, find_styles, match_layer_style, style_key, style_layer_name

SETTINGS_FOLDER = "style_applier/folder"
SETTINGS_LEVEL = "style_applier/level"
LAYER_COLUMN, STYLE_COLUMN = range(2)


class StyleApplierDialog(QDialog):
    def __init__(self, iface, parent=None):
        super().__init__(parent)
        self.iface = iface
        self.setWindowTitle("Применение стилей из папки")
        self.resize(760, 560)
        self._styles = []
        self._layout = None
        self._layer_items = []

        self.folder_edit = QLineEdit(QSettings().value(SETTINGS_FOLDER, "", type=str))
        self.folder_edit.setPlaceholderText("Папка с файлами стилей .qml")
        self.folder_edit.editingFinished.connect(self._folder_changed)
        browse_btn = QPushButton("Обзор…")
        browse_btn.clicked.connect(self._browse)
        folder_row = QHBoxLayout()
        folder_row.addWidget(QLabel("Папка стилей:"))
        folder_row.addWidget(self.folder_edit, 1)
        folder_row.addWidget(browse_btn)

        self.info_label = QLabel()
        self.info_label.setWordWrap(True)

        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["Слой", "Стиль"])
        self.tree.header().setSectionResizeMode(LAYER_COLUMN, QHeaderView.ResizeMode.Stretch)
        self.tree.header().setSectionResizeMode(STYLE_COLUMN, QHeaderView.ResizeMode.Stretch)

        matched_btn = QPushButton("Отметить подходящие")
        matched_btn.setToolTip("Отметить слои, для которых в папке нашёлся стиль")
        matched_btn.clicked.connect(self._check_matched)
        none_btn = QPushButton("Снять все")
        none_btn.clicked.connect(lambda: self._set_all_checked(False))
        select_row = QHBoxLayout()
        select_row.addWidget(matched_btn)
        select_row.addWidget(none_btn)
        select_row.addStretch(1)

        self.layout_check = QCheckBox("Расставить слои по группам и в порядке, как в исходной карте")
        self.layout_check.setToolTip(
            "Порядок и группы берутся из файла {} в папке стилей; его сохраняет Style Exporter".format(LAYOUT_FILE)
        )
        self.layout_check.setChecked(True)
        self.target_combo = QComboBox()
        self.target_combo.setToolTip(
            "Группы и порядок исходной карты восстанавливаются внутри каждой группы этого уровня (например, в каждом "
            "округе) отдельно; всё, что выше, не трогается"
        )
        self.target_combo.activated.connect(
            lambda: QSettings().setValue(SETTINGS_LEVEL, self.target_combo.currentData())
        )
        target_row = QHBoxLayout()
        target_row.addWidget(QLabel("Расставлять внутри каждой группы уровня:"))
        target_row.addWidget(self.target_combo, 1)
        self.layout_check.toggled.connect(self.target_combo.setEnabled)
        self.rename_check = QCheckBox("Назвать слои как в исходной карте")
        self.rename_check.setToolTip(
            "Имя берётся из файла {}, а если его нет — из имени файла стиля до скобок".format(LAYOUT_FILE)
        )
        self.rename_check.setChecked(True)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        apply_btn = buttons.addButton("Применить", QDialogButtonBox.ButtonRole.ApplyRole)
        apply_btn.clicked.connect(self._run)
        buttons.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.addLayout(folder_row)
        layout.addWidget(self.info_label)
        layout.addWidget(self.tree, 1)
        layout.addLayout(select_row)
        layout.addWidget(self.rename_check)
        layout.addWidget(self.layout_check)
        layout.addLayout(target_row)
        layout.addWidget(buttons)

        project = QgsProject.instance()
        project.readProject.connect(self.refresh)
        project.cleared.connect(self.refresh)
        self.refresh()

    def disconnect_project(self):
        project = QgsProject.instance()
        for signal in (project.readProject, project.cleared):
            try:
                signal.disconnect(self.refresh)
            except TypeError:
                pass

    # Folder

    def _browse(self):
        folder = QFileDialog.getExistingDirectory(self, "Папка со стилями", self.folder_edit.text())
        if folder:
            self.set_folder(folder)

    def set_folder(self, folder):
        self.folder_edit.setText(folder)
        self._folder_changed()

    def _folder_changed(self):
        QSettings().setValue(SETTINGS_FOLDER, self.folder_edit.text())
        self.refresh()

    # Layers

    def refresh(self, *args):
        """Rescans the folder and rebuilds the layer list; checked layers stay checked."""
        checked = set(self._checked_layer_ids())
        manual = self._manual_choices()
        folder = self.folder_edit.text().strip()
        self._styles = find_styles(folder)
        self._layout = read_layout(folder)
        self.layout_check.setEnabled(self._layout is not None)
        if not folder:
            self.info_label.setText("Укажите папку с файлами стилей.")
        elif not os.path.isdir(folder):
            self.info_label.setText("Папка не найдена.")
        else:
            self.info_label.setText(
                "Найдено стилей: {}. Стиль подбирается по тексту в скобках в имени файла, "
                "например «Автодороги (gis_osm_roads_free_1).qml» подходит слоям с gis_osm_roads_free "
                "в ID, имени или файле источника и с той же геометрией (точки, линии, полигоны).{}".format(
                    len(self._styles),
                    "" if self._layout is None else " Порядок слоёв и группы исходной карты найдены.",
                )
            )
        self._fill_targets()
        self.tree.clear()
        self._layer_items = []
        self._add_children(self.tree.invisibleRootItem(), QgsProject.instance().layerTreeRoot(), checked, manual)
        self.tree.expandAll()

    def _fill_targets(self):
        """Levels of the project's groups for «Расставлять внутри»; the chosen level stays chosen while it exists and
        comes back when a project that has it is opened."""
        current = QSettings().value(SETTINGS_LEVEL, 0, type=int)
        self.target_combo.clear()
        self.target_combo.addItem("весь проект (верхний уровень)", 0)
        for depth, names in sorted(group_levels(QgsProject.instance().layerTreeRoot()).items()):
            shown = ", ".join(dict.fromkeys(names[:4])) + ("…" if len(names) > 4 else "")
            self.target_combo.addItem("{}: {} ({})".format(depth, shown, len(names)), depth)
        self.target_combo.setCurrentIndex(max(self.target_combo.findData(current), 0))

    def set_target_level(self, depth):
        QSettings().setValue(SETTINGS_LEVEL, depth)
        self._fill_targets()
        self.target_combo.setCurrentIndex(max(self.target_combo.findData(depth), 0))

    def _manual_choices(self):
        """Layer id -> style chosen in the list where it differs from the match it was built with (None: do not apply)."""
        project, manual = QgsProject.instance(), {}
        for _, layer_id, combo in self._layer_items:
            if project.mapLayer(layer_id) is not None and combo.currentData() != combo.auto_style:
                manual[layer_id] = combo.currentData()
        return manual

    def _add_children(self, parent_item, node, checked, manual):
        for child in node.children():
            if QgsLayerTree.isGroup(child):
                item = QTreeWidgetItem(parent_item, [child.name()])
                item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsAutoTristate)
                item.setCheckState(LAYER_COLUMN, Qt.CheckState.Unchecked)
                self._add_children(item, child, checked, manual)
            elif QgsLayerTree.isLayer(child):
                layer = child.layer()
                if layer is not None and isinstance(layer, QgsVectorLayer) and layer.isSpatial():
                    self._add_layer_item(parent_item, layer, layer.id() in checked, manual)

    def _add_layer_item(self, parent_item, layer, checked, manual):
        item = QTreeWidgetItem(parent_item, [layer.name()])
        item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
        item.setCheckState(LAYER_COLUMN, Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked)
        combo = QComboBox()
        combo.addItem("— не применять —", None)
        for path in self._styles:
            combo.addItem("{} [{}]".format(os.path.basename(path), style_key(path)), path)
        matched = combo.auto_style = match_layer_style(layer, self._styles)
        if layer.id() in manual and (manual[layer.id()] is None or manual[layer.id()] in self._styles):
            matched = manual[layer.id()]
        if matched is not None:
            combo.setCurrentIndex(self._styles.index(matched) + 1)
        self.tree.setItemWidget(item, STYLE_COLUMN, combo)
        self._layer_items.append((item, layer.id(), combo))

    def _checked_layer_ids(self):
        return [lid for item, lid, _ in self._layer_items if item.checkState(LAYER_COLUMN) == Qt.CheckState.Checked]

    def _check_matched(self):
        for item, _, combo in self._layer_items:
            if combo.currentData() is not None:
                item.setCheckState(LAYER_COLUMN, Qt.CheckState.Checked)

    def _set_all_checked(self, checked):
        state = Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked
        for item, _, _ in self._layer_items:
            item.setCheckState(LAYER_COLUMN, state)

    def set_layer_checked(self, layer_id, checked=True):
        for item, lid, _ in self._layer_items:
            if lid == layer_id:
                item.setCheckState(LAYER_COLUMN, Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked)

    def chosen_style(self, layer_id):
        for _, lid, combo in self._layer_items:
            if lid == layer_id:
                return combo.currentData()
        return None

    # Apply

    def _run(self):
        project = QgsProject.instance()
        pairs, no_style = [], []
        for item, layer_id, combo in self._layer_items:
            if item.checkState(LAYER_COLUMN) != Qt.CheckState.Checked:
                continue
            layer = project.mapLayer(layer_id)
            if layer is None:
                continue
            if combo.currentData() is None:
                no_style.append(layer.name())
            else:
                pairs.append((layer, combo.currentData()))
        if not pairs:
            QMessageBox.warning(self, self.windowTitle(), "Отметьте слои, для которых выбран стиль.")
            return
        result = apply_styles(pairs)
        renamed = 0
        if self.rename_check.isChecked():
            names = layout_names(self._layout)
            for layer, path in result.applied_pairs:
                name = names.get(os.path.basename(path).casefold()) or style_layer_name(path)
                if name and layer.name() != name:
                    layer.setName(name)
                    renamed += 1
        arranged, shallow = 0, []
        if result.applied_pairs and self._layout is not None and self.layout_check.isChecked():
            root, depth = project.layerTreeRoot(), self.target_combo.currentData() or 0
            by_group = {}
            for layer, path in result.applied_pairs:
                group = ancestor_at(root, layer.id(), depth)
                if group is None:
                    shallow.append(layer.name())
                    continue
                placed = by_group.setdefault(json.dumps(group_path(group), ensure_ascii=False), {})
                placed.setdefault(os.path.basename(path).casefold(), []).append(layer.id())
            for key, placed in by_group.items():
                group = find_group(root, json.loads(key))
                if group is not None:
                    arranged += arrange_layers(root, self._layout, placed, group)
        if renamed or arranged:
            self.refresh()
        if result.applied:
            project.setDirty(True)
        lines = ["Стиль применён к слоям: {}".format(len(result.applied))]
        if renamed:
            lines[0] += ", переименовано: {}".format(renamed)
        if arranged:
            lines[0] += ", расставлено по группам: {}".format(arranged)
        if shallow:
            lines.append("Не расставлены (слой выше выбранного уровня групп): " + ", ".join(shallow))
        if result.wrong_geometry:
            lines.append("Пропущены (другой тип геометрии, чем у стиля): " + ", ".join(result.wrong_geometry))
        if no_style:
            lines.append("Без выбранного стиля: " + ", ".join(no_style))
        if result.without_fclass:
            lines.append("Нет поля fclass, правила по fclass не сработают: " + ", ".join(result.without_fclass))
        if result.failed:
            lines.append("Ошибки: " + "; ".join(result.failed))
        level = Qgis.MessageLevel.Success if len(lines) == 1 else Qgis.MessageLevel.Warning
        self.iface.messageBar().pushMessage("Style Applier", "\n".join(lines), level=level, duration=15)
