"""Generación de formularios a partir del esquema de parámetros (un control por parámetro real)."""
from __future__ import annotations

from typing import Any, Dict, List, Optional, Sequence

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QCheckBox, QComboBox, QFormLayout, QLabel, QLineEdit, QVBoxLayout, QWidget)

from gui.esquema import POR_DEST, Campo
from gui.estado import Estado
from gui.widgets.componentes import (CampoFecha, CampoMulti, CampoOrden, CampoRuta, DecimalOpcional,
                                     EnteroOpcional)


def _crear_control(c: Campo) -> QWidget:
    t = c.tipo
    if t in ("texto", "secreto"):
        w = QLineEdit()
        if c.opcional and c.texto_opcional:
            w.setPlaceholderText(c.texto_opcional)
        if t == "secreto":
            w.setEchoMode(QLineEdit.EchoMode.Password)
        return w
    if t == "entero":
        return EnteroOpcional(int(c.minimo or 0), int(c.maximo or 1_000_000), c.opcional, c.texto_opcional, c.sufijo)
    if t == "decimal":
        return DecimalOpcional(float(c.minimo or 0), float(c.maximo or 1e6), c.decimales, c.opcional, c.texto_opcional)
    if t == "fecha":
        return CampoFecha()
    if t == "bool":
        return QCheckBox(c.etiqueta)
    if t == "eleccion":
        w = QComboBox()
        for valor, texto in c.opciones:
            w.addItem(texto, valor)
        return w
    if t == "multi":
        return CampoMulti(c.opciones)
    if t == "orden":
        return CampoOrden(c.opciones)
    if t == "ruta_exe":
        return CampoRuta("ejecutable")
    if t == "ruta_dir":
        return CampoRuta("directorio")
    raise ValueError(f"Tipo de campo no soportado: {t}")


def leer(c: Campo, w: QWidget) -> Any:
    t = c.tipo
    if t in ("texto", "secreto"):
        v = w.text().strip()                           # type: ignore[attr-defined]
        return v if v or not c.opcional else None
    if t == "bool":
        return w.isChecked()                           # type: ignore[attr-defined]
    if t == "eleccion":
        return w.currentData()                         # type: ignore[attr-defined]
    return w.valor()                                   # type: ignore[attr-defined]


def poner(c: Campo, w: QWidget, v: Any) -> None:
    t = c.tipo
    if t in ("texto", "secreto"):
        nuevo = "" if v is None else str(v)
        if w.text() != nuevo:                          # type: ignore[attr-defined]
            w.setText(nuevo)                           # type: ignore[attr-defined]
    elif t == "bool":
        w.setChecked(bool(v))                          # type: ignore[attr-defined]
    elif t == "eleccion":
        i = w.findData(v)                              # type: ignore[attr-defined]
        w.setCurrentIndex(max(0, i))                   # type: ignore[attr-defined]
    else:
        w.poner(v)                                     # type: ignore[attr-defined]


def _conectar(c: Campo, w: QWidget, fn) -> None:
    t = c.tipo
    if t in ("texto", "secreto"):
        w.textChanged.connect(lambda _=None: fn())     # type: ignore[attr-defined]
    elif t == "bool":
        w.toggled.connect(lambda _=None: fn())         # type: ignore[attr-defined]
    elif t == "eleccion":
        w.currentIndexChanged.connect(lambda _=None: fn())   # type: ignore[attr-defined]
    elif t in ("entero", "decimal"):
        w.valueChanged.connect(lambda _=None: fn())    # type: ignore[attr-defined]
    else:
        w.cambiado.connect(fn)                         # type: ignore[attr-defined]


class Formulario(QWidget):
    """Formulario para una lista de parámetros. Mantiene sincronizado Estado.valores."""

    def __init__(self, estado: Estado, dests: Sequence[str], parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.estado = estado
        self.campos: List[Campo] = [POR_DEST[d] for d in dests]
        self.controles: Dict[str, QWidget] = {}
        self._sincronizando = False
        lay = QFormLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setHorizontalSpacing(18)
        lay.setVerticalSpacing(12)
        lay.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        lay.setLabelAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        for c in self.campos:
            ctrl = _crear_control(c)
            self.controles[c.dest] = ctrl
            caja = QWidget()
            v = QVBoxLayout(caja)
            v.setContentsMargins(0, 0, 0, 0)
            v.setSpacing(2)
            v.addWidget(ctrl)
            if c.ayuda:
                a = QLabel(c.ayuda)
                a.setObjectName("Ayuda")
                a.setWordWrap(True)
                v.addWidget(a)
            if c.tipo == "bool":
                lay.addRow("", caja)
            else:
                et = QLabel(c.etiqueta)
                et.setMinimumWidth(230)
                lay.addRow(et, caja)
            _conectar(c, ctrl, self._cambio)
        estado.valores_cambiados.connect(self.refrescar)
        self.refrescar()

    def _cambio(self) -> None:
        if self._sincronizando:
            return
        for c in self.campos:
            self.estado.valores[c.dest] = leer(c, self.controles[c.dest])
        self.estado.valores_cambiados.emit()

    def refrescar(self) -> None:
        """Vuelca Estado.valores en los controles (p. ej. al restaurar valores)."""
        self._sincronizando = True
        try:
            for c in self.campos:
                poner(c, self.controles[c.dest], self.estado.valores.get(c.dest))
        finally:
            self._sincronizando = False
