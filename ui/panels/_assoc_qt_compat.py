# -*- coding: utf-8 -*-
"""Слой совместимости PyQt6 / headless-заглушки для панели ассоциаций."""

from __future__ import annotations

from typing import Any, Callable

try:
    from PyQt6.QtCore import Qt, pyqtSignal
    from PyQt6.QtWidgets import (
        QComboBox,
        QDockWidget,
        QDoubleSpinBox,
        QFormLayout,
        QHBoxLayout,
        QLabel,
        QListWidget,
        QListWidgetItem,
        QPushButton,
        QVBoxLayout,
        QWidget,
    )
except ImportError:  # Headless
    class _HeadlessSignalInstance:
        def __init__(self) -> None:
            self._slots: list[Callable[..., Any]] = []

        def connect(self, slot: Callable[..., Any]) -> None:
            if slot not in self._slots:
                self._slots.append(slot)

        def emit(self, *args: Any) -> None:
            for slot in list(self._slots):
                slot(*args)

    class _HeadlessSignalDescriptor:
        def __set_name__(self, owner: Any, name: str) -> None:
            self._attr_name = f"__as_sig_{name}"

        def __get__(self, instance: Any, owner: Any = None) -> Any:
            if instance is None:
                return self
            sig = getattr(instance, self._attr_name, None)
            if sig is None:
                sig = _HeadlessSignalInstance()
                setattr(instance, self._attr_name, sig)
            return sig

    def pyqtSignal(*_types: Any) -> Any:  # type: ignore[no-redef]
        return _HeadlessSignalDescriptor()

    class Qt:  # type: ignore[no-redef]
        class DockWidgetArea:
            LeftDockWidgetArea = 1
            RightDockWidgetArea = 2

        class ItemDataRole:
            UserRole = 256

    class QWidget:  # type: ignore[no-redef]
        def __init__(self, parent: Any = None) -> None:
            pass

        def setEnabled(self, _e: bool) -> None:
            pass

        def setToolTip(self, _t: str) -> None:
            pass

    class QDockWidget(QWidget):  # type: ignore[no-redef]
        def __init__(self, title: str = "", parent: Any = None) -> None:
            super().__init__(parent)
            self._title = title

        def setAllowedAreas(self, *_a: Any) -> None:
            pass

        def setWidget(self, _w: Any) -> None:
            pass

        def setWindowTitle(self, title: str | None) -> None:
            self._title = str(title or "")

    class QVBoxLayout:  # type: ignore[no-redef]
        def __init__(self, *_a: Any) -> None:
            pass

        def setContentsMargins(self, *_a: Any) -> None:
            pass

        def setSpacing(self, *_a: Any) -> None:
            pass

        def addLayout(self, *_a: Any) -> None:
            pass

        def addWidget(self, *_a: Any, **_k: Any) -> None:
            pass

    class QHBoxLayout(QVBoxLayout):  # type: ignore[no-redef]
        pass

    class QFormLayout(QVBoxLayout):  # type: ignore[no-redef]
        def addRow(self, *_a: Any) -> None:
            pass

    class QLabel(QWidget):  # type: ignore[no-redef]
        def __init__(self, text: str = "", parent: Any = None) -> None:
            super().__init__(parent)
            self._text = str(text)

        def setText(self, text: str) -> None:
            self._text = str(text)

        def text(self) -> str:
            return self._text

        def setWordWrap(self, _v: bool) -> None:
            pass

        def setStyleSheet(self, _s: str | None) -> None:
            pass

    class QPushButton(QWidget):  # type: ignore[no-redef]
        clicked = pyqtSignal()

        def __init__(self, text: str = "", parent: Any = None) -> None:
            super().__init__(parent)
            self._text = str(text)

        def setText(self, text: str) -> None:
            self._text = str(text)

        def text(self) -> str:
            return self._text

    class QListWidgetItem:  # type: ignore[no-redef]
        def __init__(self, text: str = "") -> None:
            self._text = text
            self._data: dict[int, Any] = {}
            self._tooltip = ""

        def text(self) -> str:
            return self._text

        def setToolTip(self, tip: str) -> None:
            self._tooltip = str(tip)

        def toolTip(self) -> str:
            return self._tooltip

        def setData(self, role: int, value: Any) -> None:
            self._data[int(role)] = value

        def data(self, role: int) -> Any:
            return self._data.get(int(role))

        def setForeground(self, _b: Any) -> None:
            pass

    class QListWidget(QWidget):  # type: ignore[no-redef]
        currentItemChanged = pyqtSignal(object, object)
        itemDoubleClicked = pyqtSignal(object)

        def __init__(self, parent: Any = None) -> None:
            super().__init__(parent)
            self._items: list[QListWidgetItem] = []
            self._row = -1

        def clear(self) -> None:
            self._items.clear()
            self._row = -1

        def addItem(self, item: QListWidgetItem | str) -> None:
            it = item if isinstance(item, QListWidgetItem) else QListWidgetItem(str(item))
            self._items.append(it)

        def count(self) -> int:
            return len(self._items)

        def item(self, row: int) -> QListWidgetItem | None:
            if 0 <= row < len(self._items):
                return self._items[row]
            return None

        def currentItem(self) -> QListWidgetItem | None:
            return self.item(self._row)

        def setCurrentRow(self, row: int) -> None:
            prev = self.currentItem()
            self._row = int(row) if 0 <= int(row) < len(self._items) else -1
            self.currentItemChanged.emit(self.currentItem(), prev)

    class QComboBox(QWidget):  # type: ignore[no-redef]
        currentIndexChanged = pyqtSignal(int)

        def __init__(self, parent: Any = None) -> None:
            super().__init__(parent)
            self._entries: list[tuple[str, Any]] = []
            self._index = -1

        def addItem(self, text: str, userData: Any = None) -> None:
            self._entries.append((str(text), userData))
            if self._index < 0:
                self._index = 0

        def findData(self, data: Any) -> int:
            for i, (_t, ud) in enumerate(self._entries):
                if ud == data:
                    return i
            return -1

        def itemData(self, index: int) -> Any:
            if 0 <= index < len(self._entries):
                return self._entries[index][1]
            return None

        def currentIndex(self) -> int:
            return self._index

        def setCurrentIndex(self, index: int) -> None:
            self._index = int(index)
            self.currentIndexChanged.emit(self._index)

        def currentData(self) -> Any:
            return self.itemData(self._index)

        def blockSignals(self, _b: bool) -> bool:
            return False

    class QDoubleSpinBox(QWidget):  # type: ignore[no-redef]
        editingFinished = pyqtSignal()

        def __init__(self, parent: Any = None) -> None:
            super().__init__(parent)
            self._val = 0.0

        def setRange(self, *_a: Any) -> None:
            pass

        def setDecimals(self, *_a: Any) -> None:
            pass

        def setSingleStep(self, *_a: Any) -> None:
            pass

        def setSuffix(self, *_a: Any) -> None:
            pass

        def setValue(self, val: float) -> None:
            self._val = float(val)

        def value(self) -> float:
            return self._val


__all__ = [
    "QComboBox",
    "QDockWidget",
    "QDoubleSpinBox",
    "QFormLayout",
    "QHBoxLayout",
    "QLabel",
    "QListWidget",
    "QListWidgetItem",
    "QPushButton",
    "QVBoxLayout",
    "QWidget",
    "Qt",
    "pyqtSignal",
]
