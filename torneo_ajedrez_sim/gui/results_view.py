"""Resultados del análisis: muestra los datos que generó el motor (no recalcula nada)."""
from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, Optional

from PySide6.QtWidgets import (QAbstractItemView, QGridLayout, QHBoxLayout, QHeaderView, QLabel, QMessageBox,
                               QPushButton, QTableWidget, QTableWidgetItem)

from gui.estado import Estado
from gui.pagina import PaginaBase
from gui.servicios import abrir_ruta, formato_fecha, leer_resultados
from gui.styles.temas import PALETAS
from gui.widgets.componentes import BarrasHorizontales, Tarjeta, encabezado_pagina, etiqueta


def _pct(x: Optional[float]) -> str:
    return "—" if x is None else f"{100 * x:.1f}%"


class ResultsView(PaginaBase):
    def __init__(self, estado: Estado) -> None:
        super().__init__()
        self.estado = estado
        self.datos: Dict[str, Any] = {}
        self.lay.addWidget(encabezado_pagina("Resultados", "Datos generados por el análisis. Es una estimación estadística, no una certeza."))
        self.lbl_vacio = etiqueta("Todavía no hay resultados. Ejecute un análisis o abra uno desde el Historial.", "Suave")
        self.lay.addWidget(self.lbl_vacio)

        self.t_estado = Tarjeta("Estado")
        self.lbl_estado = etiqueta("")
        self.t_estado.agregar(self.lbl_estado)
        rej = QGridLayout()
        self.cifras: Dict[str, QLabel] = {}
        for i, (k, txt) in enumerate((("participantes", "Participantes"), ("partidas", "Partidas históricas analizadas"),
                                      ("enfrentamientos", "Enfrentamientos simulados"), ("sims", "Simulaciones Monte Carlo"))):
            rej.addWidget(etiqueta(txt, "Ayuda"), 0, i)
            v = etiqueta("—", "Valor", False)
            self.cifras[k] = v
            rej.addWidget(v, 1, i)
        self.t_estado.agregar_layout(rej)
        self.lay.addWidget(self.t_estado)

        self.t_fav = Tarjeta("Favoritos al primer puesto")
        self.lbl_fav = etiqueta("")
        self.t_fav.agregar(self.lbl_fav)
        self.lay.addWidget(self.t_fav)

        self.t_top = Tarjeta("Predicción del Top 4")
        self.barras = BarrasHorizontales()
        self.t_top.agregar(self.barras)
        self.tabla = QTableWidget(0, 6)
        self.tabla.setHorizontalHeaderLabels(["Jugador", "Puntos esperados", "1.º", "Top 2", "Top 4", "Posición media"])
        self.tabla.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.tabla.verticalHeader().setVisible(False)
        self.tabla.setAlternatingRowColors(True)
        self.tabla.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.tabla.setMinimumHeight(300)
        self.t_top.agregar(self.tabla)
        self.lay.addWidget(self.t_top)

        self.t_arch = Tarjeta("Informes y archivos")
        self.lbl_ruta = etiqueta("")
        self.t_arch.agregar(self.lbl_ruta)
        fb = QHBoxLayout()
        self.botones: Dict[str, QPushButton] = {}
        for clave, texto, fn in (("pdf", "📄  Abrir informe PDF", lambda: self._abrir("pdf")),
                                 ("html", "🌐  Abrir informe HTML", lambda: self._abrir("html")),
                                 ("carpeta", "📁  Abrir carpeta", lambda: self._abrir("ruta")),
                                 ("log", "📜  Registro de ejecución", lambda: self._abrir("log")),
                                 ("csv", "📊  Clasificación (CSV)", lambda: self._abrir("csv"))):
            b = QPushButton(texto)
            b.clicked.connect(fn)
            self.botones[clave] = b
            fb.addWidget(b)
        fb.addStretch(1)
        self.t_arch.agregar_layout(fb)
        b_inicio = QPushButton("⌂  Volver al inicio")
        b_inicio.setObjectName("Primario")
        b_inicio.clicked.connect(lambda: self.estado.navegar.emit("inicio"))
        self.t_arch.agregar(b_inicio)
        self.lay.addWidget(self.t_arch)
        self.lay.addStretch(1)
        for t in (self.t_estado, self.t_fav, self.t_top, self.t_arch):
            t.setVisible(False)
        self.aplicar_tema(PALETAS[estado.ajustes.tema])

    def aplicar_tema(self, p: dict) -> None:
        self.barras.poner_colores(p["barra"], p["barra_fondo"], p["texto"])

    def mostrar(self, ruta: str) -> None:
        d = leer_resultados(Path(ruta))
        self.datos = d
        hay = bool(d.get("tabla"))
        self.lbl_vacio.setVisible(not hay)
        for t in (self.t_estado, self.t_fav, self.t_top, self.t_arch):
            t.setVisible(True)
        n = d["n_participantes"] or len(d.get("tabla", [])) or None
        self.lbl_estado.setText(("✔  Completado" if d["completo"] else "⚠  Incompleto (no se generó el informe)")
                                + f"  ·  {d['nombre']}  ·  {formato_fecha(d['fecha'])}")
        self.cifras["participantes"].setText(str(n) if n else "—")
        self.cifras["partidas"].setText(f"{d['partidas_analizadas']:,}".replace(",", ".") if d["partidas_analizadas"] is not None else "—")
        self.cifras["enfrentamientos"].setText(str(d["n_enfrentamientos"]) if d["n_enfrentamientos"] else "—")
        self.cifras["sims"].setText(f"{d['n_simulaciones']:,}".replace(",", ".") if d["n_simulaciones"] else "—")
        fav = d.get("favoritos", [])
        self.lbl_fav.setText("\n".join(f"{i + 1}. {f['jugador']}: {_pct(f['p_primero'])} de ganar el torneo, "
                                       f"{f['puntos_esperados']:.1f} puntos esperados" for i, f in enumerate(fav)) or "Sin datos de simulación.")
        top = d.get("top", [])
        self.barras.poner([(f["jugador"], f["p_top4"], _pct(f["p_top4"])) for f in top])
        self.tabla.setRowCount(len(top))
        for i, f in enumerate(top):
            for j, v in enumerate((f["jugador"], f"{f['puntos_esperados']:.2f}", _pct(f["p_primero"]), _pct(f["p_top2"]),
                                   _pct(f["p_top4"]), f"{f['posicion_media']:.2f}")):
                self.tabla.setItem(i, j, QTableWidgetItem(v))
        self.lbl_ruta.setText(f"Carpeta de resultados: {d['ruta']}")
        for clave, b in self.botones.items():
            b.setEnabled(bool(d.get("ruta" if clave == "carpeta" else clave)))

    def _abrir(self, clave: str) -> None:
        ruta = self.datos.get(clave)
        if ruta:
            try:
                abrir_ruta(ruta)
            except OSError as exc:
                QMessageBox.warning(self, "No se pudo abrir", f"No se pudo abrir el archivo:\n{exc}")
