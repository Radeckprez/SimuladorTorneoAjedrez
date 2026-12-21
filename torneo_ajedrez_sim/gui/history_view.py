"""Historial de torneos anteriores (se lee de la carpeta de resultados; no se inventa nada)."""
from __future__ import annotations

import json
from typing import Any, Dict, List

from PySide6.QtWidgets import (QAbstractItemView, QDialog, QHBoxLayout, QHeaderView, QMessageBox, QPlainTextEdit,
                               QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout)

from gui.estado import Estado
from gui.pagina import PaginaBase
from gui.servicios import abrir_ruta, formato_fecha, listar_historial
from gui.widgets.componentes import Tarjeta, encabezado_pagina, etiqueta


class HistoryView(PaginaBase):
    def __init__(self, estado: Estado) -> None:
        super().__init__()
        self.estado = estado
        self.items: List[Dict[str, Any]] = []
        self.lay.addWidget(encabezado_pagina("Historial de torneos", "Torneos guardados en la carpeta de resultados."))
        t = Tarjeta()
        self.tabla = QTableWidget(0, 4)
        self.tabla.setHorizontalHeaderLabels(["Torneo", "Fecha", "Participantes", "Estado"])
        self.tabla.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.tabla.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.tabla.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.tabla.verticalHeader().setVisible(False)
        self.tabla.setAlternatingRowColors(True)
        self.tabla.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.tabla.setMinimumHeight(320)
        t.agregar(self.tabla)
        self.lbl = etiqueta("", "Suave")
        t.agregar(self.lbl)
        fb = QHBoxLayout()
        for texto, fn in (("🏆  Ver resultados", self.ver), ("📄  Informe PDF", lambda: self._abrir("pdf")),
                          ("🌐  Informe HTML", lambda: self._abrir("html")), ("📁  Carpeta", lambda: self._abrir("ruta")),
                          ("👥  Participantes", self.participantes), ("⚙  Configuración usada", self.configuracion)):
            b = QPushButton(texto)
            b.clicked.connect(fn)
            fb.addWidget(b)
        fb.addStretch(1)
        t.agregar_layout(fb)
        self.lay.addWidget(t)
        self.lay.addStretch(1)

    def al_mostrar(self) -> None:
        self.items = listar_historial(self.estado.valores.get("salida") or "")
        self.tabla.setRowCount(len(self.items))
        for i, it in enumerate(self.items):
            vals = (it["nombre"], formato_fecha(it["fecha"]), str(it["n_participantes"] or "—"),
                    "Completo" if it["completo"] else "Incompleto")
            for j, v in enumerate(vals):
                self.tabla.setItem(i, j, QTableWidgetItem(v))
        self.lbl.setText("" if self.items else "No hay torneos guardados todavía en la carpeta de resultados.")

    def _sel(self) -> Dict[str, Any]:
        fila = self.tabla.currentRow()
        if fila < 0 or fila >= len(self.items):
            QMessageBox.information(self, "Historial", "Seleccione un torneo de la lista.")
            return {}
        return self.items[fila]

    def ver(self) -> None:
        it = self._sel()
        if it:
            self.estado.resultados_listos.emit(it["ruta"])

    def _abrir(self, clave: str) -> None:
        it = self._sel()
        if not it:
            return
        if not it.get(clave):
            QMessageBox.information(self, "Historial", "Ese archivo no existe para este torneo.")
            return
        abrir_ruta(it[clave])

    def _dialogo(self, titulo: str, texto: str) -> None:
        d = QDialog(self)
        d.setWindowTitle(titulo)
        d.resize(640, 460)
        lay = QVBoxLayout(d)
        ed = QPlainTextEdit(texto)
        ed.setReadOnly(True)
        lay.addWidget(ed)
        b = QPushButton("Cerrar")
        b.clicked.connect(d.accept)
        lay.addWidget(b)
        d.exec()

    def participantes(self) -> None:
        it = self._sel()
        if it:
            self._dialogo(f"Participantes de {it['nombre']}", "\n".join(it["participantes"]) or "No hay lista de participantes registrada.")

    def configuracion(self) -> None:
        it = self._sel()
        if not it:
            return
        cfg = it.get("configuracion")
        self._dialogo(f"Configuración de {it['nombre']}",
                      json.dumps(cfg, ensure_ascii=False, indent=2) if cfg else
                      "Este torneo se ejecutó antes de que el programa guardara su configuración (datos/configuracion.json).")
