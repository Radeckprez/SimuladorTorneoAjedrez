"""Componentes visuales reutilizables."""
from __future__ import annotations

from typing import Any, Dict, List, Optional, Sequence, Tuple

from PySide6.QtCore import QDate, QRect, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QDateEdit, QDoubleSpinBox, QFileDialog, QFrame,
                               QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem, QPushButton,
                               QSpinBox, QToolButton, QVBoxLayout, QWidget)


class Tarjeta(QFrame):
    """Panel con borde redondeado y título opcional."""

    def __init__(self, titulo: str = "", acento: bool = False, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setObjectName("CardAcento" if acento else "Card")
        self.cuerpo = QVBoxLayout(self)
        self.cuerpo.setContentsMargins(18, 16, 18, 16)
        self.cuerpo.setSpacing(10)
        if titulo:
            t = QLabel(titulo)
            t.setObjectName("TituloTarjeta")
            self.cuerpo.addWidget(t)

    def agregar(self, w: QWidget) -> None:
        self.cuerpo.addWidget(w)

    def agregar_layout(self, lay) -> None:
        self.cuerpo.addLayout(lay)


def etiqueta(texto: str, nombre: str = "", ajustar: bool = True) -> QLabel:
    lb = QLabel(texto)
    if nombre:
        lb.setObjectName(nombre)
    lb.setWordWrap(ajustar)
    return lb


def encabezado_pagina(titulo: str, subtitulo: str = "") -> QWidget:
    w = QWidget()
    lay = QVBoxLayout(w)
    lay.setContentsMargins(0, 0, 0, 6)
    lay.setSpacing(2)
    lay.addWidget(etiqueta(titulo, "Titulo", False))
    if subtitulo:
        lay.addWidget(etiqueta(subtitulo, "Subtitulo"))
    return w


class Seccion(QWidget):
    """Sección desplegable para ocultar opciones avanzadas."""

    def __init__(self, titulo: str, abierta: bool = False, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(4)
        self.boton = QToolButton()
        self.boton.setObjectName("SeccionCab")
        self.boton.setCheckable(True)
        self.boton.setChecked(abierta)
        self.boton.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.boton.setCursor(Qt.CursorShape.PointingHandCursor)
        self._titulo = titulo
        self.boton.toggled.connect(self._alternar)
        lay.addWidget(self.boton)
        self.contenido = QWidget()
        self.contenido_lay = QVBoxLayout(self.contenido)
        self.contenido_lay.setContentsMargins(8, 0, 0, 4)
        lay.addWidget(self.contenido)
        self._alternar(abierta)

    def _alternar(self, abierta: bool) -> None:
        self.boton.setText(("▾  " if abierta else "▸  ") + self._titulo)
        self.contenido.setVisible(abierta)

    def agregar(self, w: QWidget) -> None:
        self.contenido_lay.addWidget(w)


class CampoRuta(QWidget):
    """Cuadro de texto con botón «Examinar…». modo: archivo | directorio | ejecutable."""

    cambiado = Signal()

    def __init__(self, modo: str = "archivo", filtro: str = "Todos los archivos (*)", parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.modo, self.filtro = modo, filtro
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.edit = QLineEdit()
        self.edit.textChanged.connect(lambda _: self.cambiado.emit())
        self.boton = QPushButton("Examinar…")
        self.boton.clicked.connect(self._examinar)
        lay.addWidget(self.edit, 1)
        lay.addWidget(self.boton)

    def _examinar(self) -> None:
        actual = self.edit.text() or ""
        if self.modo == "directorio":
            ruta = QFileDialog.getExistingDirectory(self, "Seleccionar carpeta", actual)
        else:
            filtro = "Ejecutables (*.exe);;Todos los archivos (*)" if self.modo == "ejecutable" else self.filtro
            ruta, _ = QFileDialog.getOpenFileName(self, "Seleccionar archivo", actual, filtro)
        if ruta:
            self.edit.setText(ruta)

    def valor(self) -> str:
        return self.edit.text().strip()

    def poner(self, v: Optional[str]) -> None:
        if self.edit.text() != (v or ""):
            self.edit.setText(v or "")


class CampoFecha(QWidget):
    """Selector de fecha opcional (casilla «Usar» + calendario)."""

    cambiado = Signal()

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.usar = QCheckBox("Usar")
        self.fecha = QDateEdit()
        self.fecha.setCalendarPopup(True)
        self.fecha.setDisplayFormat("dd/MM/yyyy")
        self.fecha.setDate(QDate.currentDate())
        self.fecha.setEnabled(False)
        self.usar.toggled.connect(self.fecha.setEnabled)
        self.usar.toggled.connect(lambda _: self.cambiado.emit())
        self.fecha.dateChanged.connect(lambda _: self.cambiado.emit())
        lay.addWidget(self.usar)
        lay.addWidget(self.fecha, 1)

    def valor(self) -> Optional[str]:
        return self.fecha.date().toString("yyyy-MM-dd") if self.usar.isChecked() else None

    def poner(self, v: Optional[str]) -> None:
        if v:
            d = QDate.fromString(str(v), "yyyy-MM-dd")
            if d.isValid():
                self.fecha.setDate(d)
                self.usar.setChecked(True)
                return
        self.usar.setChecked(False)


class CampoMulti(QWidget):
    """Grupo de casillas (selección múltiple)."""

    cambiado = Signal()

    def __init__(self, opciones: Sequence[Tuple[str, str]], parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.casillas: Dict[str, QCheckBox] = {}
        for valor, texto in opciones:
            c = QCheckBox(texto)
            c.toggled.connect(lambda _: self.cambiado.emit())
            self.casillas[valor] = c
            lay.addWidget(c)
        lay.addStretch(1)

    def valor(self) -> List[str]:
        return [k for k, c in self.casillas.items() if c.isChecked()]

    def poner(self, v: Optional[Sequence[str]]) -> None:
        marcados = set(v or [])
        for k, c in self.casillas.items():
            c.setChecked(k in marcados)


class CampoOrden(QWidget):
    """Lista de criterios marcables y reordenables (desempates)."""

    cambiado = Signal()

    def __init__(self, opciones: Sequence[Tuple[str, str]], parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.textos = dict(opciones)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.lista = QListWidget()
        self.lista.setMaximumHeight(150)
        self.lista.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.lista.itemChanged.connect(lambda _: self.cambiado.emit())
        botones = QVBoxLayout()
        sube, baja = QPushButton("▲"), QPushButton("▼")
        sube.setFixedWidth(40)
        baja.setFixedWidth(40)
        sube.clicked.connect(lambda: self._mover(-1))
        baja.clicked.connect(lambda: self._mover(1))
        botones.addWidget(sube)
        botones.addWidget(baja)
        botones.addStretch(1)
        lay.addWidget(self.lista, 1)
        lay.addLayout(botones)
        self.poner([k for k, _ in opciones[:3]])

    def _mover(self, d: int) -> None:
        fila = self.lista.currentRow()
        nueva = fila + d
        if fila < 0 or not 0 <= nueva < self.lista.count():
            return
        self.lista.blockSignals(True)
        item = self.lista.takeItem(fila)
        self.lista.insertItem(nueva, item)
        self.lista.setCurrentRow(nueva)
        self.lista.blockSignals(False)
        self.cambiado.emit()

    def valor(self) -> List[str]:
        out = []
        for i in range(self.lista.count()):
            it = self.lista.item(i)
            if it.checkState() == Qt.CheckState.Checked:
                out.append(it.data(Qt.ItemDataRole.UserRole))
        return out

    def poner(self, v: Optional[Sequence[str]]) -> None:
        elegidos = list(v or [])
        resto = [k for k in self.textos if k not in elegidos]
        self.lista.blockSignals(True)
        self.lista.clear()
        for k in elegidos + resto:
            if k not in self.textos:
                continue
            it = QListWidgetItem(self.textos[k])
            it.setData(Qt.ItemDataRole.UserRole, k)
            it.setFlags(it.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            it.setCheckState(Qt.CheckState.Checked if k in elegidos else Qt.CheckState.Unchecked)
            self.lista.addItem(it)
        self.lista.blockSignals(False)
        self.cambiado.emit()


class EnteroOpcional(QSpinBox):
    """Entero con valor «automático» (None) en el mínimo."""

    def __init__(self, minimo: int, maximo: int, opcional: bool, texto_opcional: str, sufijo: str = "") -> None:
        super().__init__()
        self.opcional = opcional
        self.setRange(minimo - 1 if opcional else minimo, maximo)
        if opcional:
            self.setSpecialValueText(texto_opcional or "—")
        self.setSuffix(sufijo)
        self.setGroupSeparatorShown(True)      # separador de miles según la configuración regional

    def valor(self) -> Optional[int]:
        if self.opcional and self.value() == self.minimum():
            return None
        return self.value()

    def poner(self, v: Optional[int]) -> None:
        self.setValue(self.minimum() if (v is None and self.opcional) else int(v if v is not None else self.minimum()))


class DecimalOpcional(QDoubleSpinBox):
    def __init__(self, minimo: float, maximo: float, decimales: int, opcional: bool, texto_opcional: str) -> None:
        super().__init__()
        self.opcional = opcional
        self.paso = 10 ** (-decimales)
        self.setDecimals(decimales)
        self.setSingleStep(max(self.paso, 0.01 if maximo <= 1 else 0.5))
        self.setRange(minimo - self.paso if opcional else minimo, maximo)
        if opcional:
            self.setSpecialValueText(texto_opcional or "—")

    def valor(self) -> Optional[float]:
        if self.opcional and self.value() <= self.minimum() + 1e-12:
            return None
        return round(self.value(), self.decimals())

    def poner(self, v: Optional[float]) -> None:
        self.setValue(self.minimum() if (v is None and self.opcional) else float(v if v is not None else self.minimum()))


class BarrasHorizontales(QWidget):
    """Gráfico de barras horizontales (0-100 %) dibujado con QPainter, sin dependencias extra."""

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.datos: List[Tuple[str, float, str]] = []      # (etiqueta, fracción 0-1, texto a la derecha)
        self.colores = {"barra": "#81b64c", "fondo": "#3a3733", "texto": "#ebe9e4"}
        self.setMinimumHeight(80)

    def poner(self, datos: List[Tuple[str, float, str]]) -> None:
        self.datos = datos
        self.setMinimumHeight(max(80, 30 * len(datos) + 10))
        self.update()

    def poner_colores(self, barra: str, fondo: str, texto: str) -> None:
        self.colores = {"barra": barra, "fondo": fondo, "texto": texto}
        self.update()

    def paintEvent(self, _evento) -> None:      # noqa: N802
        if not self.datos:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        fm = p.fontMetrics()
        ancho_et = min(220, max(fm.horizontalAdvance(d[0]) for d in self.datos) + 12)
        ancho_val = max(fm.horizontalAdvance(d[2]) for d in self.datos) + 10
        x0, x1 = ancho_et, self.width() - ancho_val - 6
        alto_fila = 28
        for i, (nombre, frac, texto) in enumerate(self.datos):
            y = 4 + i * 30
            p.setPen(QColor(self.colores["texto"]))
            p.drawText(QRect(0, y, ancho_et - 8, alto_fila), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                       fm.elidedText(nombre, Qt.TextElideMode.ElideRight, ancho_et - 10))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(self.colores["fondo"]))
            p.drawRoundedRect(x0, y + 6, max(1, x1 - x0), alto_fila - 12, 5, 5)
            p.setBrush(QColor(self.colores["barra"]))
            p.drawRoundedRect(x0, y + 6, max(2, int((x1 - x0) * max(0.0, min(1.0, frac)))), alto_fila - 12, 5, 5)
            p.setPen(QColor(self.colores["texto"]))
            p.drawText(QRect(x1 + 6, y, ancho_val, alto_fila), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, texto)
        p.end()
