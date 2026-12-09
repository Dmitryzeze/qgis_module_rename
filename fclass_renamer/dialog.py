import html
import json
import os

from qgis.core import QgsMapLayerProxyModel, QgsSettings, QgsVectorLayer, Qgis
from qgis.gui import QgsFieldComboBox, QgsMapLayerComboBox
from qgis.PyQt.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from .mapping import default_mapping, load_mapping, save_mapping
from .renamer import _field_index, rename_features

SETTINGS_PREFIX = "fclass_renamer/"


def _select_field(combo, name):
    """Selects the field named `name`; QgsFieldComboBox.setField prefers a field whose alias matches."""
    combo.setField(name)
    if name and combo.currentField() != name:
        for i in range(combo.count()):
            combo.setCurrentIndex(i)
            if combo.currentField() == name:
                break


class FclassRenamerDialog(QDialog):
    def __init__(self, iface, parent=None):
        super().__init__(parent)
        self.iface = iface
        self.settings = QgsSettings()
        self.setWindowTitle("Переименование объектов по fclass")
        self.resize(560, 520)

        self.layer_combo = QgsMapLayerComboBox()
        try:
            self.layer_combo.setFilters(Qgis.LayerFilter.VectorLayer)
        except AttributeError:
            self.layer_combo.setFilters(QgsMapLayerProxyModel.VectorLayer)
        self.source_field_combo = QgsFieldComboBox()
        self.target_field_combo = QComboBox()
        self.target_field_combo.setEditable(True)
        self.target_field_combo.setToolTip("Если поля нет, оно будет создано (текстовое)")
        self.selected_only_check = QCheckBox("Только выбранные объекты")
        self.case_insensitive_check = QCheckBox("Не учитывать регистр значений fclass")

        form = QFormLayout()
        form.addRow("Слой:", self.layer_combo)
        form.addRow("Поле с классом:", self.source_field_combo)
        form.addRow("Поле для имени:", self.target_field_combo)
        form.addRow(self.selected_only_check)
        form.addRow(self.case_insensitive_check)

        self.table = QTableWidget(0, 2)
        self.table.setHorizontalHeaderLabels(["Значение fclass", "Новое имя"])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)

        add_btn = QPushButton("Добавить")
        remove_btn = QPushButton("Удалить")
        from_layer_btn = QPushButton("Значения из слоя")
        from_layer_btn.setToolTip("Добавить в таблицу все значения поля, которых в ней ещё нет")
        load_btn = QPushButton("Загрузить…")
        save_btn = QPushButton("Сохранить…")
        reset_btn = QPushButton("По умолчанию")
        add_btn.clicked.connect(lambda: self._add_row("", ""))
        remove_btn.clicked.connect(self._remove_selected_rows)
        from_layer_btn.clicked.connect(self._add_values_from_layer)
        load_btn.clicked.connect(self._load_from_file)
        save_btn.clicked.connect(self._save_to_file)
        reset_btn.clicked.connect(lambda: self._set_mapping(default_mapping()))

        buttons_row = QHBoxLayout()
        for btn in (add_btn, remove_btn, from_layer_btn, load_btn, save_btn, reset_btn):
            buttons_row.addWidget(btn)

        mapping_box = QGroupBox("Соответствие значений")
        mapping_layout = QVBoxLayout(mapping_box)
        mapping_layout.addWidget(self.table)
        mapping_layout.addLayout(buttons_row)

        self.button_box = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        self.run_button = self.button_box.addButton("Переименовать", QDialogButtonBox.ButtonRole.AcceptRole)
        self.button_box.accepted.connect(self._run)
        self.button_box.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(mapping_box)
        layout.addWidget(self.button_box)

        self.layer_combo.layerChanged.connect(self._on_layer_changed)
        self._restore_settings()
        self._on_layer_changed(self.layer_combo.currentLayer())

    def set_layer(self, layer):
        if isinstance(layer, QgsVectorLayer):
            self.layer_combo.setLayer(layer)

    def _on_layer_changed(self, layer):
        self.source_field_combo.setLayer(layer)
        saved = self.settings.value(SETTINGS_PREFIX + "source_field", "fclass")
        indexes = [_field_index(layer.fields(), name) for name in (saved, "fclass")] if layer is not None else []
        indexes = [i for i in indexes if i >= 0]
        _select_field(self.source_field_combo, layer.fields().at(indexes[0]).name() if indexes else "")

        target = self.target_field_combo.currentText() or self.settings.value(
            SETTINGS_PREFIX + "target_field", "name"
        )
        self.target_field_combo.clear()
        if layer is not None:
            self.target_field_combo.addItems(layer.fields().names())
        self.target_field_combo.setEditText(target)

    def _add_row(self, key, value):
        row = self.table.rowCount()
        self.table.insertRow(row)
        self.table.setItem(row, 0, QTableWidgetItem(key))
        self.table.setItem(row, 1, QTableWidgetItem(value))
        return row

    def _remove_selected_rows(self):
        for row in sorted({i.row() for i in self.table.selectedIndexes()}, reverse=True):
            self.table.removeRow(row)

    def _set_mapping(self, mapping):
        self.table.setRowCount(0)
        for key, value in mapping.items():
            self._add_row(key, value)

    def _mapping(self):
        mapping = {}
        for row in range(self.table.rowCount()):
            key_item, value_item = self.table.item(row, 0), self.table.item(row, 1)
            key = key_item.text().strip() if key_item else ""
            if key:
                mapping[key] = value_item.text() if value_item else ""
        return mapping

    def _add_values_from_layer(self):
        layer = self.layer_combo.currentLayer()
        field = self.source_field_combo.currentField()
        if layer is None or not field:
            return
        existing = set(self._mapping())
        values = layer.uniqueValues(layer.fields().lookupField(field))
        for value in sorted(str(v) for v in values if v is not None and str(v) != "NULL"):
            if value not in existing:
                self._add_row(value, "")

    def _load_from_file(self):
        path, _ = QFileDialog.getOpenFileName(self, "Загрузить соответствия", "", "JSON (*.json)")
        if not path:
            return
        try:
            self._set_mapping(load_mapping(path))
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

    def _restore_settings(self):
        stored = self.settings.value(SETTINGS_PREFIX + "mapping", "")
        try:
            mapping = json.loads(stored) if stored else default_mapping()
        except ValueError:
            mapping = default_mapping()
        self._set_mapping(mapping)
        self.target_field_combo.setEditText(self.settings.value(SETTINGS_PREFIX + "target_field", "name"))
        self.selected_only_check.setChecked(
            self.settings.value(SETTINGS_PREFIX + "selected_only", False, type=bool)
        )
        self.case_insensitive_check.setChecked(
            self.settings.value(SETTINGS_PREFIX + "case_insensitive", False, type=bool)
        )

    def done(self, result):
        self._store_settings()
        super().done(result)

    def _store_settings(self):
        self.settings.setValue(SETTINGS_PREFIX + "mapping", json.dumps(self._mapping(), ensure_ascii=False))
        self.settings.setValue(SETTINGS_PREFIX + "source_field", self.source_field_combo.currentField())
        self.settings.setValue(SETTINGS_PREFIX + "target_field", self.target_field_combo.currentText())
        self.settings.setValue(SETTINGS_PREFIX + "selected_only", self.selected_only_check.isChecked())
        self.settings.setValue(SETTINGS_PREFIX + "case_insensitive", self.case_insensitive_check.isChecked())

    def _run(self):
        layer = self.layer_combo.currentLayer()
        source = self.source_field_combo.currentField()
        target = self.target_field_combo.currentText()
        if layer is None or _field_index(layer.fields(), target) < 0:
            target = target.strip()
        mapping = self._mapping()
        if layer is None or not source or not target:
            QMessageBox.warning(self, self.windowTitle(), "Выберите слой, поле с классом и поле для имени.")
            return
        if not mapping:
            QMessageBox.warning(self, self.windowTitle(), "Таблица соответствий пуста.")
            return
        if self.selected_only_check.isChecked() and layer.selectedFeatureCount() == 0:
            QMessageBox.warning(self, self.windowTitle(), "В слое нет выбранных объектов.")
            return
        self._store_settings()

        try:
            result = rename_features(
                layer,
                source,
                target,
                mapping,
                selected_only=self.selected_only_check.isChecked(),
                case_sensitive=not self.case_insensitive_check.isChecked(),
            )
        except Exception as e:
            QMessageBox.critical(self, self.windowTitle(), str(e))
            return

        layer.triggerRepaint()
        message = "Переименовано: {}, уже с нужным именем: {}, без соответствия: {}".format(
            result.updated, result.unchanged, result.unmapped
        )
        if result.unmapped_values:
            sample = sorted(result.unmapped_values)
            message += " ({}{})".format(html.escape(", ".join(sample[:10])), "…" if len(sample) > 10 else "")
        self.iface.messageBar().pushMessage("Fclass Renamer", message, level=Qgis.MessageLevel.Success, duration=10)
