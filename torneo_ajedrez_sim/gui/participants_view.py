"""Participantes: carga de CSV/Excel, tabla, verificación de cuentas y eliminación."""
from __future__ import annotations

from pathlib import Path
from typing import Any, List, Optional

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QAbstractItemView, QFileDialog, QHBoxLayout, QHeaderView, QLabel, QListWidget,
                               QListWidgetItem, QMessageBox, QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout)

from gui.estado import Estado
from gui.hilos import en_fondo
from gui.pagina import PaginaBase
from gui.servicios import rating_visible, verificar_cuentas
from gui.widgets.componentes import Tarjeta, encabezado_pagina, etiqueta
from utils import ErrorValidacion

COLUMNAS = ["Nombre real", "Lichess", "Chess.com", "Elo FIDE", "Rating Lichess", "Rating Chess.com", "Cuenta Lichess", "Cuenta Chess.com"]


class ParticipantsView(PaginaBase):
    def __init__(self, estado: Estado) -> None:
        super().__init__()
        self.estado = estado
        self.lay.addWidget(encabezado_pagina(
            "Participantes", "Cargue el archivo CSV o Excel (.xlsx). También puede arrastrarlo sobre la ventana. "
                             "El archivo original nunca se modifica."))

        # --- Carga de archivo
        t = Tarjeta("Archivo de participantes")
        fila = QHBoxLayout()
        self.lbl_archivo = etiqueta("Ningún archivo seleccionado.", "Suave")
        b_sel = QPushButton("📂  Seleccionar archivo…")
        b_sel.setObjectName("Primario")
        b_sel.clicked.connect(self.seleccionar)
        self.b_recargar = QPushButton("↻  Volver a cargar")
        self.b_recargar.clicked.connect(self.recargar)
        fila.addWidget(self.lbl_archivo, 1)
        fila.addWidget(self.b_recargar)
        fila.addWidget(b_sel)
        t.agregar_layout(fila)
        self.lbl_resumen = etiqueta("")
        t.agregar(self.lbl_resumen)
        self.lay.addWidget(t)

        # --- Tabla
        t2 = Tarjeta("Lista de participantes")
        self.tabla = QTableWidget(0, len(COLUMNAS))
        self.tabla.setHorizontalHeaderLabels(COLUMNAS)
        self.tabla.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.tabla.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.tabla.setAlternatingRowColors(True)
        self.tabla.verticalHeader().setVisible(False)
        self.tabla.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.tabla.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.tabla.setMinimumHeight(260)
        t2.agregar(self.tabla)
        fb = QHBoxLayout()
        self.b_verificar = QPushButton("✔  Verificar usuarios en Lichess y Chess.com")
        self.b_verificar.clicked.connect(self.verificar)
        self.b_eliminar = QPushButton("🗑  Eliminar seleccionado")
        self.b_eliminar.clicked.connect(self.eliminar)
        fb.addWidget(self.b_verificar)
        fb.addWidget(self.b_eliminar)
        fb.addStretch(1)
        t2.agregar_layout(fb)
        self.lbl_estado = etiqueta("")
        t2.agregar(self.lbl_estado)
        self.lay.addWidget(t2)

        # --- Avisos y errores
        self.t3 = Tarjeta("Avisos y errores de validación")
        self.lista = QListWidget()
        self.lista.setMinimumHeight(120)
        self.t3.agregar(self.lista)
        self.lay.addWidget(self.t3)
        self.lay.addStretch(1)
        estado.participantes_cambiados.connect(self.refrescar)
        self.refrescar()

    # ------------------------------------------------------------------
    def seleccionar(self) -> None:
        inicio = str(Path(self.estado.valores.get("archivo") or "").parent) if self.estado.valores.get("archivo") else ""
        ruta, _ = QFileDialog.getOpenFileName(self, "Seleccionar archivo de participantes", inicio,
                                              "Participantes (*.csv *.xlsx);;CSV (*.csv);;Excel (*.xlsx)")
        if ruta:
            self.cargar_archivo(ruta)

    def recargar(self) -> None:
        ruta = self.estado.valores.get("archivo")
        if ruta:
            self.cargar_archivo(ruta)

    def cargar_archivo(self, ruta: str, silencioso: bool = False) -> None:
        from participant_loader import cargar_participantes
        self.estado.problemas = []
        try:
            participantes, problemas = cargar_participantes(Path(ruta))
        except ErrorValidacion as exc:
            self.estado.participantes = []
            self.estado.problemas = list(getattr(exc, "problemas", []))
            self.estado.valores["archivo"] = ruta
            self.estado.cuentas = {}
            self.estado.participantes_cambiados.emit()
            self.lbl_estado.setText("")
            if not silencioso:
                QMessageBox.warning(self, "No se pudo cargar el archivo", str(exc))
            return
        except Exception as exc:  # noqa: BLE001 - archivo ilegible, Excel abierto, etc.
            if silencioso:
                return
            QMessageBox.critical(self, "Error al leer el archivo",
                                 f"No se pudo leer «{Path(ruta).name}».\n\n{exc}\n\n"
                                 "Si es un Excel, compruebe que no esté abierto en otro programa.")
            return
        self.estado.participantes = participantes
        self.estado.problemas = problemas
        self.estado.cuentas = {}
        self.estado.lista_modificada = False
        self.estado.valores["archivo"] = ruta
        self.estado.ajustes.ultimo_archivo = ruta
        self.estado.participantes_cambiados.emit()
        self.estado.valores_cambiados.emit()

    # ------------------------------------------------------------------
    def refrescar(self) -> None:
        ruta = self.estado.valores.get("archivo") or ""
        self.lbl_archivo.setText(ruta or "Ningún archivo seleccionado.")
        self.b_recargar.setEnabled(bool(ruta))
        ps = self.estado.participantes
        self.tabla.setRowCount(len(ps))
        for i, p in enumerate(ps):
            def celda(texto: Any, tip: str = "") -> QTableWidgetItem:
                it = QTableWidgetItem("" if texto is None else str(texto))
                if tip:
                    it.setToolTip(tip)
                return it
            rl, ol = rating_visible(p, "lichess")
            rc, oc = rating_visible(p, "chesscom")
            self.tabla.setItem(i, 0, celda(p.nombre_real))
            self.tabla.setItem(i, 1, celda(p.usuario_lichess or "—"))
            self.tabla.setItem(i, 2, celda(p.usuario_chesscom or "—"))
            self.tabla.setItem(i, 3, celda(p.elo_fide or "—"))
            self.tabla.setItem(i, 4, celda(f"{rl:.0f}" if rl else "—", ol))
            self.tabla.setItem(i, 5, celda(f"{rc:.0f}" if rc else "—", oc))
            for col, plat, usuario in ((6, "lichess", p.usuario_lichess), (7, "chesscom", p.usuario_chesscom)):
                if not usuario:
                    self.tabla.setItem(i, col, celda("— (sin cuenta)"))
                    continue
                est, detalle = self.estado.cuentas.get((p.id, plat), ("pendiente", "Pulse «Verificar usuarios»"))
                texto = {"ok": "✔ Existe", "mal": "✖ No válida", "pendiente": "Sin verificar"}[est]
                self.tabla.setItem(i, col, celda(texto, detalle))
        n = len(ps)
        self.lbl_resumen.setText(f"{n} participante(s) detectado(s)." if n else "No hay participantes cargados.")
        self.b_verificar.setEnabled(n > 0)
        self.b_eliminar.setEnabled(n > 0)
        self.lista.clear()
        for pr in self.estado.problemas:
            it = QListWidgetItem(("✖ " if pr.nivel == "error" else "⚠ " if pr.nivel == "advertencia" else "ℹ ") + pr.mensaje)
            self.lista.addItem(it)
        if self.estado.lista_modificada:
            self.lbl_estado.setText("La lista fue modificada: se usará una copia de trabajo (el archivo original no cambia).")
        self.t3.setVisible(bool(self.estado.problemas))

    def eliminar(self) -> None:
        filas = sorted({i.row() for i in self.tabla.selectedIndexes()}, reverse=True)
        if not filas:
            QMessageBox.information(self, "Eliminar participante", "Seleccione una o más filas de la tabla.")
            return
        nombres = ", ".join(self.estado.participantes[f].nombre_real for f in filas)
        if QMessageBox.question(self, "Eliminar participante", f"¿Quitar de la lista a: {nombres}?\n"
                                "(El archivo original no se modifica.)") != QMessageBox.StandardButton.Yes:
            return
        for f in filas:
            del self.estado.participantes[f]
        self.estado.lista_modificada = True
        self.estado.participantes_cambiados.emit()

    # ------------------------------------------------------------------
    def verificar(self) -> None:
        if not self.estado.participantes:
            return
        self.b_verificar.setEnabled(False)
        self.lbl_estado.setText("Verificando cuentas con las API públicas… (puede tardar unos segundos por participante)")
        originales = list(self.estado.participantes)

        def listo(res) -> None:
            copias, problemas = res
            por_id = {c.id: c for c in copias}
            for p in originales:
                c = por_id.get(p.id)
                for plat, usuario in p.cuentas().items():
                    valido = c is not None and plat in c.cuentas()
                    detalle = "Cuenta encontrada" if valido else next(
                        (pr.mensaje for pr in problemas if p.nombre_real in pr.mensaje and usuario in pr.mensaje), "Cuenta no válida")
                    self.estado.cuentas[(p.id, plat)] = ("ok" if valido else "mal", detalle)
                if c is not None:
                    p.ratings_api = c.ratings_api            # ratings actuales, solo para mostrar
            self.estado.problemas = [pr for pr in self.estado.problemas if "cuenta" not in pr.mensaje.lower()] + list(problemas)
            malas = sum(1 for v in self.estado.cuentas.values() if v[0] == "mal")
            self.lbl_estado.setText(f"Verificación terminada: {malas} cuenta(s) con problemas." if malas else
                                    "Verificación terminada: todas las cuentas existen.")
            self.b_verificar.setEnabled(True)
            self.estado.participantes_cambiados.emit()

        def fallo(msg: str) -> None:
            self.b_verificar.setEnabled(True)
            self.lbl_estado.setText("")
            QMessageBox.warning(self, "No se pudo verificar",
                                "No se pudo consultar Lichess o Chess.com. Compruebe su conexión a Internet.\n\n" + msg.splitlines()[0])

        en_fondo(verificar_cuentas, originales, dict(self.estado.valores), ok=listo, error=fallo)
