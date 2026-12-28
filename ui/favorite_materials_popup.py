"""Кнопка активного материала в статус-баре и выезжающее окно избранных материалов."""

from __future__ import annotations

from typing import TYPE_CHECKING, Callable

from PyQt6.QtCore import QEvent, QPoint, QSize, Qt, pyqtSignal
from PyQt6.QtGui import QAction, QColor, QFont, QIcon, QKeyEvent, QPainter, QPen, QPixmap
from PyQt6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QMessageBox,
    QPushButton,
    QSplitter,
    QStatusBar,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from infra.favorite_materials import (
    PROJECT_VIRTUAL_GROUP_UID,
    FavoriteMaterialStore,
    save_favorite_materials,
)
from infra.logging_setup import get_logger
from ui.catalog_browser import CatalogBrowserDialog
from ui.icon_utils import render_svg_icon
from ui.texture_picker import make_texture_preview_pixmap
from ui.theme import current_theme

if TYPE_CHECKING:
    from infra.catalog import CatalogService, Material

_log = get_logger("favorite_materials_ui")


def make_material_swatch_pixmap(mat, width: int = 18, height: int = 18) -> QPixmap:
    """Строит миниатюру материала (текстура или цвет RGB с рамкой темы)."""
    c = current_theme()
    pm = QPixmap(width, height)
    pm.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pm)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)

    tex_pm: QPixmap | None = None
    tex_path = str(getattr(mat, "texture_path", "") or "").strip() if mat is not None else ""
    if tex_path:
        raw_pm = make_texture_preview_pixmap(tex_path, width=width * 2, height=height * 2)
        if raw_pm is not None and not raw_pm.isNull():
            tex_pm = raw_pm.scaled(
                width,
                height,
                Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                Qt.TransformationMode.SmoothTransformation,
            )

    if tex_pm is not None:
        sx = max(0, (tex_pm.width() - width) // 2)
        sy = max(0, (tex_pm.height() - height) // 2)
        painter.drawPixmap(0, 0, tex_pm, sx, sy, width, height)
    elif mat is not None:
        rgb = getattr(mat, "color_rgb", (0.75, 0.72, 0.68))
        r = max(0, min(255, int(round(float(rgb[0]) * 255))))
        g = max(0, min(255, int(round(float(rgb[1]) * 255))))
        b = max(0, min(255, int(round(float(rgb[2]) * 255))))
        painter.fillRect(0, 0, width, height, QColor(r, g, b))
    else:
        painter.fillRect(0, 0, width, height, QColor(c.bg_alt))
        painter.setPen(QPen(QColor(c.text_dim), 1))
        painter.drawLine(2, height - 3, width - 3, 2)

    painter.setPen(QPen(QColor(c.border), 1))
    painter.drawRect(0, 0, width - 1, height - 1)
    painter.end()
    return pm


class ActiveMaterialStatusButton(QPushButton):
    """Центральная кнопка в статус-баре, показывающая активный материал построения."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._material = None
        self._material_id: str = ""
        self._popup_open: bool = False
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setCheckable(True)
        self.setFixedHeight(26)
        self.setMinimumWidth(220)
        self.setMaximumWidth(460)
        self.setIconSize(QSize(18, 18))
        self.setToolTip("Активный материал для построения панелей (клик — открыть избранное)")
        self._update_appearance()
        self.refresh_theme()

    def set_material(self, mat, *, material_id: str = "") -> None:
        """Обновляет отображаемый материал и его миниатюру."""
        self._material = mat
        self._material_id = str(material_id or (getattr(mat, "id", "") if mat is not None else ""))
        self._update_appearance()

    def set_popup_open(self, is_open: bool) -> None:
        """Синхронизирует шеврон и нажатое состояние кнопки с видимостью окна."""
        self._popup_open = bool(is_open)
        self.blockSignals(True)
        self.setChecked(self._popup_open)
        self.blockSignals(False)
        self._update_appearance()

    def _update_appearance(self) -> None:
        if self._material is not None:
            label = str(getattr(self._material, "display_name", "") or self._material.name)
            sku = str(getattr(self._material, "sku", "") or "").strip()
            tip = f"Активный материал: {label}"
            if sku:
                tip += f" (арт. {sku})"
            tip += "\nНажмите, чтобы выбрать из избранного или добавить группы"
            self.setToolTip(tip)
        elif self._material_id:
            label = f"{self._material_id} (не найден)"
            self.setToolTip("Выбранный материал не найден в базе — нажмите для выбора другого")
        else:
            label = "Материал не выбран"
            self.setToolTip("Нажмите, чтобы выбрать материал построения")
        self.setText(f" {label}")
        self.setIcon(QIcon(make_material_swatch_pixmap(self._material, 18, 18)))
        self.adjustSize()
        self.update()
        parent = self.parent()
        if isinstance(parent, CenteredMaterialStatusBar):
            parent.update_center_position()

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        c = current_theme()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        pen = QPen(QColor(c.select_fg if self._popup_open else c.text_dim), 1.6)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        cx = self.width() - 13
        cy = self.height() // 2
        if self._popup_open:
            painter.drawLine(cx - 4, cy - 2, cx, cy + 2)
            painter.drawLine(cx, cy + 2, cx + 4, cy - 2)
        else:
            painter.drawLine(cx - 4, cy + 2, cx, cy - 2)
            painter.drawLine(cx, cy - 2, cx + 4, cy + 2)
        painter.end()

    def refresh_theme(self) -> None:
        """Применяет цвета текущей темы из ui.theme."""
        c = current_theme()
        self.setStyleSheet(
            f"QPushButton {{"
            f"  background: {c.bg_alt};"
            f"  color: {c.text};"
            f"  border: 1px solid {c.border};"
            f"  border-radius: 4px;"
            f"  padding: 2px 28px 2px 8px;"
            f"  font-size: 12px;"
            f"  font-weight: 600;"
            f"  text-align: left;"
            f"}}"
            f"QPushButton:hover {{"
            f"  border-color: {c.accent};"
            f"  background: {c.bg_panel};"
            f"}}"
            f"QPushButton:checked {{"
            f"  border-color: {c.accent};"
            f"  background: {c.select_bg};"
            f"  color: {c.select_fg};"
            f"}}"
        )
        self.setIcon(QIcon(make_material_swatch_pixmap(self._material, 18, 18)))


class CenteredMaterialStatusBar(QStatusBar):
    """QStatusBar с виджетом, стабильно центрированным по горизонтали поверх строки."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setMinimumHeight(32)
        self._center_widget: QWidget | None = None

    def set_center_widget(self, widget: QWidget | None) -> None:
        self._center_widget = widget
        if widget is not None:
            widget.setParent(self)
            widget.raise_()
            self.update_center_position()

    def update_center_position(self) -> None:
        w = self._center_widget
        if w is None or w.isHidden():
            return
        w.adjustSize()
        desired_w = max(w.minimumWidth(), w.sizeHint().width())
        max_w = min(w.maximumWidth(), max(160, self.width() - 40))
        cw = min(desired_w, max_w)
        ch = min(w.height() or w.sizeHint().height(), max(22, self.height() - 4))
        x = max(8, (self.width() - cw) // 2)
        y = max(2, (self.height() - ch) // 2)
        w.setGeometry(x, y, cw, ch)
        w.raise_()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self.update_center_position()


class FavoriteMaterialsPopup(QFrame):
    """Выезжающее окно быстрого доступа к пользовательским группам избранных материалов."""

    material_selected = pyqtSignal(str)            # material_id — выбрать для построения
    apply_to_selected_requested = pyqtSignal(str)  # material_id — применить к выделенным
    store_changed = pyqtSignal()
    popup_closed = pyqtSignal()

    def __init__(
        self,
        parent: QWidget | None,
        *,
        store: FavoriteMaterialStore,
        catalog_getter: Callable[[], CatalogService | None],
        project_material_ids_getter: Callable[[], list[str]],
        selected_panels_count_getter: Callable[[], int],
        save_callback: Callable[[FavoriteMaterialStore], None] | None = None,
    ) -> None:
        super().__init__(
            parent,
            Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint,
        )
        self._store = store
        self._catalog_getter = catalog_getter
        self._project_material_ids_getter = project_material_ids_getter
        self._selected_panels_count_getter = selected_panels_count_getter
        self._save_callback = save_callback or (lambda st: save_favorite_materials(st))
        self._anchor_widget: QWidget | None = None
        self._modal_child_open = False
        self._filter_installed = False
        self._current_group_uid: str = ""

        self.setObjectName("FavoriteMaterialsPopup")
        self.setMinimumSize(700, 390)
        self.resize(780, 440)

        root = QVBoxLayout(self)
        root.setContentsMargins(10, 10, 10, 10)
        root.setSpacing(8)

        # Верхняя строка: заголовок + быстрый поиск + кнопка закрытия
        header = QHBoxLayout()
        header.setContentsMargins(0, 0, 0, 0)
        header.setSpacing(8)

        self.title_label = QLabel("Избранные материалы", self)
        header.addWidget(self.title_label)

        self.search_edit = QLineEdit(self)
        self.search_edit.setFixedHeight(28)
        self.search_edit.setPlaceholderText("Быстрый фильтр по названию, артикулу, толщине…")
        self.search_edit.setClearButtonEnabled(True)
        self.search_edit.textChanged.connect(self._reload_materials_table)
        header.addWidget(self.search_edit, 1)

        self.btn_close = QPushButton(self)
        self.btn_close.setFixedSize(28, 28)
        self.btn_close.setIconSize(QSize(14, 14))
        self.btn_close.setToolTip("Закрыть (Esc)")
        self.btn_close.clicked.connect(self.hide)
        header.addWidget(self.btn_close)
        root.addLayout(header)

        # Основная часть: слева группы, справа таблица материалов
        splitter = QSplitter(Qt.Orientation.Horizontal, self)
        splitter.setHandleWidth(6)

        # ── Левая колонка: группы ──
        left = QWidget(splitter)
        left_lay = QVBoxLayout(left)
        left_lay.setContentsMargins(0, 0, 0, 0)
        left_lay.setSpacing(6)

        self.groups_header = QLabel("Группы", left)
        self.groups_header.setFixedHeight(26)
        self.groups_header.setAlignment(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft)
        left_lay.addWidget(self.groups_header)

        self.group_list = QListWidget(left)
        self.group_list.setMinimumWidth(185)
        self.group_list.setIconSize(QSize(16, 16))
        self.group_list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.group_list.customContextMenuRequested.connect(self._on_group_context_menu)
        self.group_list.currentItemChanged.connect(self._on_group_changed)
        left_lay.addWidget(self.group_list, 1)

        grp_btns = QHBoxLayout()
        grp_btns.setContentsMargins(0, 0, 0, 0)
        grp_btns.setSpacing(6)

        self.btn_add_group = QPushButton("Группа", left)
        self.btn_add_group.setToolTip("Добавить группу избранного")
        self.btn_add_group.setFixedHeight(28)
        self.btn_add_group.setIconSize(QSize(14, 14))
        self.btn_add_group.clicked.connect(self._on_add_group)
        grp_btns.addWidget(self.btn_add_group, 1)

        self.btn_rename_group = QPushButton(left)
        self.btn_rename_group.setToolTip("Переименовать выбранную группу (F2)")
        self.btn_rename_group.setFixedSize(28, 28)
        self.btn_rename_group.setIconSize(QSize(14, 14))
        self.btn_rename_group.clicked.connect(self._on_rename_group)
        grp_btns.addWidget(self.btn_rename_group)

        self.btn_del_group = QPushButton(left)
        self.btn_del_group.setToolTip("Удалить выбранную группу (база материалов не затрагивается)")
        self.btn_del_group.setFixedSize(28, 28)
        self.btn_del_group.setIconSize(QSize(14, 14))
        self.btn_del_group.clicked.connect(self._on_delete_group)
        grp_btns.addWidget(self.btn_del_group)
        left_lay.addLayout(grp_btns)

        # ── Правая колонка: материалы выбранной группы ──
        right = QWidget(splitter)
        right_lay = QVBoxLayout(right)
        right_lay.setContentsMargins(0, 0, 0, 0)
        right_lay.setSpacing(6)

        self.mat_table = QTableWidget(0, 3, right)
        self.mat_table.setHorizontalHeaderLabels(["Материал", "Толщина", "Артикул"])
        self.mat_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.mat_table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.mat_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        vh = self.mat_table.verticalHeader()
        if vh is not None:
            vh.setVisible(False)
        self.mat_table.setAlternatingRowColors(True)
        self.mat_table.setIconSize(QSize(20, 20))
        hh = self.mat_table.horizontalHeader()
        if hh is not None:
            hh.setFixedHeight(26)
            hh.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
            hh.setSectionResizeMode(1, QHeaderView.ResizeMode.Fixed)
            hh.setSectionResizeMode(2, QHeaderView.ResizeMode.Interactive)
        self.mat_table.setColumnWidth(1, 80)
        self.mat_table.setColumnWidth(2, 115)
        self.mat_table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.mat_table.customContextMenuRequested.connect(self._on_material_context_menu)
        self.mat_table.itemSelectionChanged.connect(self._update_action_buttons)
        self.mat_table.doubleClicked.connect(self._on_material_double_clicked)
        right_lay.addWidget(self.mat_table, 1)

        actions = QHBoxLayout()
        actions.setContentsMargins(0, 0, 0, 0)
        actions.setSpacing(6)

        self.btn_add_from_catalog = QPushButton("Добавить из базы…", right)
        self.btn_add_from_catalog.setFixedHeight(28)
        self.btn_add_from_catalog.setIconSize(QSize(14, 14))
        self.btn_add_from_catalog.setToolTip(
            "Открыть основную базу материалов поверх этого окна: двойной клик добавляет материал в текущую группу"
        )
        self.btn_add_from_catalog.clicked.connect(self._on_add_from_catalog)
        actions.addWidget(self.btn_add_from_catalog)

        self.btn_remove_mat = QPushButton("Убрать", right)
        self.btn_remove_mat.setFixedHeight(28)
        self.btn_remove_mat.setIconSize(QSize(14, 14))
        self.btn_remove_mat.setToolTip("Убрать выбранный материал из группы (Delete)")
        self.btn_remove_mat.clicked.connect(self._on_remove_material)
        actions.addWidget(self.btn_remove_mat)

        actions.addStretch(1)

        self.btn_apply_selected = QPushButton("Применить к выделенным", right)
        self.btn_apply_selected.setFixedHeight(28)
        self.btn_apply_selected.setToolTip(
            "Переназначить материал выделенным панелям в сцене (с поддержкой Undo/Redo)"
        )
        self.btn_apply_selected.clicked.connect(self._on_apply_to_selected)
        actions.addWidget(self.btn_apply_selected)

        self.btn_choose = QPushButton("Выбрать", right)
        self.btn_choose.setFixedHeight(28)
        self.btn_choose.setToolTip("Сделать материал активным для построения новых панелей (двойной клик)")
        self.btn_choose.clicked.connect(self._on_choose_for_build)
        actions.addWidget(self.btn_choose)

        right_lay.addLayout(actions)

        splitter.addWidget(left)
        splitter.addWidget(right)
        splitter.setSizes([215, 545])
        root.addWidget(splitter, 1)

        self.refresh_theme()

    def set_store(self, store: FavoriteMaterialStore) -> None:
        self._store = store
        self.reload_all()

    def refresh_theme(self) -> None:
        """Обновляет оформление всплывающего окна по текущей теме."""
        c = current_theme()
        self.setStyleSheet(
            f"QFrame#FavoriteMaterialsPopup {{"
            f"  background: {c.bg_panel};"
            f"  border: 1px solid {c.border};"
            f"  border-radius: 6px;"
            f"}}"
        )
        self.title_label.setStyleSheet(
            f"color: {c.text_title}; font-weight: bold; font-size: 13px;"
        )
        self.groups_header.setStyleSheet(
            f"color: {c.text_title}; font-weight: 600; font-size: 12px; "
            f"background: {c.bg_alt}; border: 1px solid {c.border}; border-radius: 3px; "
            f"padding: 0px 8px;"
        )
        self.group_list.setStyleSheet(
            f"QListWidget {{ border: 1px solid {c.border}; background: {c.bg}; border-radius: 3px; }}"
            "QListWidget::item { padding: 5px 8px; }"
            f"QListWidget::item:selected {{ background: {c.select_bg}; color: {c.select_fg}; }}"
        )
        icon_btn_css = (
            f"QPushButton {{ padding: 0px; min-width: 28px; max-width: 28px; "
            f"background: {c.bg_alt}; border: 1px solid {c.border}; border-radius: 3px; }}"
            f"QPushButton:hover {{ border-color: {c.accent}; background: {c.bg_panel}; }}"
            f"QPushButton:disabled {{ opacity: 0.45; }}"
        )
        for btn in (self.btn_close, self.btn_rename_group, self.btn_del_group):
            btn.setStyleSheet(icon_btn_css)
        self.btn_add_group.setStyleSheet(
            f"QPushButton {{ padding: 2px 8px; background: {c.bg_alt}; "
            f"border: 1px solid {c.border}; border-radius: 3px; color: {c.text}; }}"
            f"QPushButton:hover {{ border-color: {c.accent}; background: {c.bg_panel}; }}"
        )

        ico_map = (
            (self.btn_close, "action_clear.svg"),
            (self.btn_add_group, "action_add.svg"),
            (self.btn_rename_group, "action_edit.svg"),
            (self.btn_del_group, "action_delete.svg"),
            (self.btn_add_from_catalog, "action_add.svg"),
            (self.btn_remove_mat, "action_delete.svg"),
        )
        for btn, fname in ico_map:
            ico = render_svg_icon(fname, c.text, 14)
            if ico is not None:
                btn.setIcon(ico)

    def show_above(self, anchor: QWidget) -> None:
        """Показывает всплывающее окно строго над кнопкой в статус-баре."""
        self._anchor_widget = anchor
        self.reload_all()

        pw = max(self.width(), self.minimumWidth())
        ph = max(self.height(), self.minimumHeight())
        anchor_top_center = anchor.mapToGlobal(QPoint(anchor.width() // 2, 0))
        x = anchor_top_center.x() - pw // 2
        y = anchor_top_center.y() - ph - 6

        screen = QApplication.screenAt(anchor_top_center) or QApplication.primaryScreen()
        if screen is not None:
            avail = screen.availableGeometry()
            x = max(avail.left() + 8, min(x, avail.right() - pw - 8))
            if y < avail.top() + 8:
                y = max(avail.top() + 8, avail.bottom() - ph - 8)

        self.move(x, y)
        self.show()
        self.raise_()
        self.activateWindow()

    def reload_all(self) -> None:
        """Перезагружает список групп (включая «В проекте») и таблицу материалов."""
        self._store.ensure_default_group()
        keep_uid = self._current_group_uid or (
            self._store.groups[0].uid if self._store.groups else PROJECT_VIRTUAL_GROUP_UID
        )
        self._reload_groups(select_uid=keep_uid)
        self._reload_materials_table()
        self._update_action_buttons()

    def _is_virtual_group(self, group_uid: str | None = None) -> bool:
        uid = self._current_group_uid if group_uid is None else group_uid
        return uid == PROJECT_VIRTUAL_GROUP_UID

    def _reload_groups(self, *, select_uid: str = "") -> None:
        c = current_theme()
        self.group_list.blockSignals(True)
        self.group_list.clear()

        proj_ids = self._project_material_ids_getter() or []
        proj_item = QListWidgetItem(f"В проекте ({len(proj_ids)})")
        proj_item.setData(Qt.ItemDataRole.UserRole, PROJECT_VIRTUAL_GROUP_UID)
        proj_item.setToolTip("Автоматический список всех материалов, использованных в открытой модели")
        proj_ico = render_svg_icon("action_library.svg", c.accent, 15)
        if proj_ico is not None:
            proj_item.setIcon(proj_ico)
        self.group_list.addItem(proj_item)

        folder_ico = render_svg_icon("action_folder.svg", c.text, 15)
        target_row = 1 if self._store.groups else 0
        for idx, grp in enumerate(self._store.groups, start=1):
            item = QListWidgetItem(f"{grp.name} ({len(grp.material_ids)})")
            item.setData(Qt.ItemDataRole.UserRole, grp.uid)
            if folder_ico is not None:
                item.setIcon(folder_ico)
            self.group_list.addItem(item)
            if grp.uid == select_uid:
                target_row = idx

        if select_uid == PROJECT_VIRTUAL_GROUP_UID:
            target_row = 0

        self.group_list.setCurrentRow(target_row)
        cur = self.group_list.currentItem()
        self._current_group_uid = str(cur.data(Qt.ItemDataRole.UserRole) or "") if cur is not None else ""
        self.group_list.blockSignals(False)

    def _current_group_material_ids(self) -> list[str]:
        if self._is_virtual_group():
            return list(self._project_material_ids_getter() or [])
        grp = self._store.get_group(self._current_group_uid)
        return list(grp.material_ids) if grp is not None else []

    def _reload_materials_table(self) -> None:
        cat = self._catalog_getter()
        query = self.search_edit.text().strip().lower()
        mids = self._current_group_material_ids()
        c = current_theme()
        active_mid = str(self._store.active_material_id or "")

        rows_data: list[tuple[str, Material | None]] = []
        for mid in mids:
            mat = cat.get_material(mid) if cat is not None else None
            if query:
                if mat is not None:
                    blob = f"{mat.display_name} {mat.name} {mat.sku} {mat.thickness_mm:g}".lower()
                else:
                    blob = f"{mid} не найден в базе".lower()
                if query not in blob:
                    continue
            rows_data.append((mid, mat))

        self.mat_table.setRowCount(len(rows_data))
        selected_row = -1
        for row, (mid, mat) in enumerate(rows_data):
            is_valid = mat is not None
            if mat is not None:
                name_text = str(mat.display_name)
                thick_text = f"{mat.thickness_mm:g} мм"
                sku_text = str(mat.sku or "—")
            else:
                name_text = f"{mid} (не найден в базе)"
                thick_text = "—"
                sku_text = "—"

            name_item = QTableWidgetItem(name_text)
            name_item.setIcon(QIcon(make_material_swatch_pixmap(mat, 20, 20)))
            name_item.setData(Qt.ItemDataRole.UserRole, mid)
            name_item.setData(Qt.ItemDataRole.UserRole + 1, is_valid)

            thick_item = QTableWidgetItem(thick_text)
            thick_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            sku_item = QTableWidgetItem(sku_text)

            if not is_valid:
                dim_brush = QColor(c.text_dim)
                italic_font = QFont()
                italic_font.setItalic(True)
                for it in (name_item, thick_item, sku_item):
                    it.setForeground(dim_brush)
                    it.setFont(italic_font)
            elif mid == active_mid:
                bold_font = QFont()
                bold_font.setBold(True)
                name_item.setFont(bold_font)
                selected_row = row

            self.mat_table.setItem(row, 0, name_item)
            self.mat_table.setItem(row, 1, thick_item)
            self.mat_table.setItem(row, 2, sku_item)
            self.mat_table.setRowHeight(row, 30)

        if selected_row >= 0:
            self.mat_table.selectRow(selected_row)
        elif rows_data:
            self.mat_table.selectRow(0)
        self._update_action_buttons()

    def _selected_row_info(self) -> tuple[str, bool]:
        items = self.mat_table.selectedItems()
        if not items:
            return "", False
        it = self.mat_table.item(items[0].row(), 0)
        if it is None:
            return "", False
        mid = str(it.data(Qt.ItemDataRole.UserRole) or "")
        is_valid = bool(it.data(Qt.ItemDataRole.UserRole + 1))
        return mid, is_valid

    def _update_action_buttons(self) -> None:
        is_virtual = self._is_virtual_group()
        mid, is_valid = self._selected_row_info()
        sel_panels_count = int(self._selected_panels_count_getter() or 0)

        self.btn_rename_group.setEnabled(not is_virtual)
        self.btn_del_group.setEnabled(not is_virtual)
        self.btn_add_from_catalog.setEnabled(not is_virtual)
        self.btn_remove_mat.setEnabled((not is_virtual) and bool(mid))
        self.btn_choose.setEnabled(bool(mid) and is_valid)

        can_apply = bool(mid) and is_valid and sel_panels_count > 0
        self.btn_apply_selected.setEnabled(can_apply)
        if sel_panels_count > 0:
            self.btn_apply_selected.setText(f"Применить к выделенным ({sel_panels_count})")
        else:
            self.btn_apply_selected.setText("Применить к выделенным")

    def _persist_store(self) -> None:
        try:
            self._save_callback(self._store)
        except Exception:  # noqa: BLE001 — граница файловой системы при сохранении JSON
            _log.exception("Не удалось сохранить файл избранных материалов")
        self.store_changed.emit()

    # ── Обработчики групп ──────────────────────────────────────

    def _on_group_changed(self, current: QListWidgetItem | None, _prev: QListWidgetItem | None) -> None:
        self._current_group_uid = (
            str(current.data(Qt.ItemDataRole.UserRole) or "") if current is not None else ""
        )
        self._reload_materials_table()
        self._update_action_buttons()

    def _on_add_group(self) -> None:
        self._modal_child_open = True
        try:
            name, ok = QInputDialog.getText(self, "Новая группа", "Название группы избранного:")
        finally:
            self._modal_child_open = False
        if ok and name.strip():
            grp = self._store.add_group(name.strip())
            self._persist_store()
            self._current_group_uid = grp.uid
            self.reload_all()
        self.raise_()
        self.activateWindow()

    def _on_rename_group(self) -> None:
        if self._is_virtual_group():
            return
        grp = self._store.get_group(self._current_group_uid)
        if grp is None:
            return
        self._modal_child_open = True
        try:
            name, ok = QInputDialog.getText(
                self, "Переименовать группу", "Новое название:", text=grp.name
            )
        finally:
            self._modal_child_open = False
        if ok and name.strip() and self._store.rename_group(grp.uid, name.strip()):
            self._persist_store()
            self.reload_all()
        self.raise_()
        self.activateWindow()

    def _on_delete_group(self) -> None:
        if self._is_virtual_group():
            return
        grp = self._store.get_group(self._current_group_uid)
        if grp is None:
            return
        self._modal_child_open = True
        try:
            ans = QMessageBox.question(
                self,
                "Удалить группу избранного",
                f"Удалить группу «{grp.name}» из быстрого доступа?\n"
                "Материалы в основной базе данных не будут затронуты.",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
        finally:
            self._modal_child_open = False
        if ans == QMessageBox.StandardButton.Yes and self._store.delete_group(grp.uid):
            self._persist_store()
            self._current_group_uid = (
                self._store.groups[0].uid if self._store.groups else PROJECT_VIRTUAL_GROUP_UID
            )
            self.reload_all()
        self.raise_()
        self.activateWindow()

    def _on_group_context_menu(self, pos: QPoint) -> None:
        item = self.group_list.itemAt(pos)
        if item is not None:
            self.group_list.setCurrentItem(item)
        is_virtual = self._is_virtual_group()
        menu = QMenu(self)
        act_add = QAction("Добавить группу…", self)
        act_add.triggered.connect(self._on_add_group)
        menu.addAction(act_add)
        if not is_virtual:
            menu.addSeparator()
            act_ren = QAction("Переименовать (F2)", self)
            act_ren.triggered.connect(self._on_rename_group)
            menu.addAction(act_ren)
            act_del = QAction("Удалить группу", self)
            act_del.triggered.connect(self._on_delete_group)
            menu.addAction(act_del)
        vp = self.group_list.viewport()
        if vp is not None:
            menu.exec(vp.mapToGlobal(pos))

    # ── Обработчики материалов ─────────────────────────────────

    def _on_add_from_catalog(self) -> None:
        if self._is_virtual_group():
            return
        grp = self._store.get_group(self._current_group_uid)
        if grp is None:
            return
        cat = self._catalog_getter()
        self._modal_child_open = True
        added_count = 0
        try:
            # Открываем основную базу поверх окна избранного, не скрывая его
            dlg = CatalogBrowserDialog(
                self,
                catalog=cat,
                favorite_group_name=grp.name,
            )

            def _on_picked(material_id: str) -> None:
                nonlocal added_count
                mat = cat.get_material(material_id) if cat is not None else None
                label = mat.display_name if mat is not None else material_id
                if self._store.add_material(grp.uid, material_id):
                    added_count += 1
                    self._persist_store()
                    self.reload_all()
                    dlg.set_favorite_feedback(
                        f"Добавлено в «{grp.name}»: {added_count}  ·  «{label}»"
                    )
                else:
                    dlg.set_favorite_feedback(f"Уже в группе «{grp.name}»: «{label}»")

            dlg.favorite_material_picked.connect(_on_picked)
            dlg.exec()
        finally:
            self._modal_child_open = False
        self.reload_all()
        self.raise_()
        self.activateWindow()

    def _on_remove_material(self) -> None:
        if self._is_virtual_group():
            return
        mid, _ = self._selected_row_info()
        if not mid:
            return
        if self._store.remove_material(self._current_group_uid, mid):
            self._persist_store()
            self.reload_all()

    def _on_material_double_clicked(self, _index) -> None:
        self._on_choose_for_build()

    def _on_choose_for_build(self) -> None:
        mid, is_valid = self._selected_row_info()
        if not mid or not is_valid:
            return
        self.hide()
        self.material_selected.emit(mid)

    def _on_apply_to_selected(self) -> None:
        mid, is_valid = self._selected_row_info()
        if not mid or not is_valid:
            return
        if int(self._selected_panels_count_getter() or 0) <= 0:
            return
        self.apply_to_selected_requested.emit(mid)
        self.reload_all()

    def _on_material_context_menu(self, pos: QPoint) -> None:
        idx = self.mat_table.indexAt(pos)
        if idx.isValid():
            self.mat_table.selectRow(idx.row())
        mid, is_valid = self._selected_row_info()
        if not mid:
            return
        menu = QMenu(self)
        act_choose = QAction("Выбрать для построения", self)
        act_choose.setEnabled(is_valid)
        act_choose.triggered.connect(self._on_choose_for_build)
        menu.addAction(act_choose)

        sel_cnt = int(self._selected_panels_count_getter() or 0)
        apply_label = (
            f"Применить к выделенным ({sel_cnt})" if sel_cnt > 0 else "Применить к выделенным"
        )
        act_apply = QAction(apply_label, self)
        act_apply.setEnabled(is_valid and sel_cnt > 0)
        act_apply.triggered.connect(self._on_apply_to_selected)
        menu.addAction(act_apply)

        if not self._is_virtual_group():
            menu.addSeparator()
            act_rem = QAction("Убрать из группы (Delete)", self)
            act_rem.triggered.connect(self._on_remove_material)
            menu.addAction(act_rem)

        vp = self.mat_table.viewport()
        if vp is not None:
            menu.exec(vp.mapToGlobal(pos))

    # ── Клавиатура, автозакрытие по клику вне окна и события ──

    def eventFilter(self, obj, event) -> bool:
        if (
            self.isVisible()
            and not self._modal_child_open
            and event.type() == QEvent.Type.MouseButtonPress
        ):
            if QApplication.activeModalWidget() is not None or QApplication.activePopupWidget() is not None:
                return False
            gpos = event.globalPosition().toPoint()
            if not self.frameGeometry().contains(gpos):
                anchor = self._anchor_widget
                if anchor is not None and anchor.isVisible():
                    anchor_rect = anchor.rect()
                    top_left = anchor.mapToGlobal(anchor_rect.topLeft())
                    if anchor_rect.translated(top_left).contains(gpos):
                        return False
                self.hide()
        return super().eventFilter(obj, event)

    def keyPressEvent(self, event: QKeyEvent | None) -> None:
        if event is None:
            return
        key = event.key()
        if key == Qt.Key.Key_Escape:
            self.hide()
            event.accept()
            return
        if key == Qt.Key.Key_F2 and self.group_list.hasFocus() and not self._is_virtual_group():
            self._on_rename_group()
            event.accept()
            return
        if key == Qt.Key.Key_Delete and self.mat_table.hasFocus() and not self._is_virtual_group():
            self._on_remove_material()
            event.accept()
            return
        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and self.mat_table.hasFocus():
            self._on_choose_for_build()
            event.accept()
            return
        super().keyPressEvent(event)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        app = QApplication.instance()
        if app is not None and not self._filter_installed:
            app.installEventFilter(self)
            self._filter_installed = True

    def hideEvent(self, event) -> None:
        app = QApplication.instance()
        if app is not None and self._filter_installed:
            app.removeEventFilter(self)
            self._filter_installed = False
        super().hideEvent(event)
        self.popup_closed.emit()
