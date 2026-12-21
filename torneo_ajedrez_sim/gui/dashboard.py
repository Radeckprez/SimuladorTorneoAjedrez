"""Inicio / Dashboard."""
from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Optional

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QGridLayout, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from gui.estado import Estado
from gui.hilos import en_fondo
from gui.pagina import PaginaBase
from gui.servicios import (abrir_ruta, estado_sistema, formato_fecha, listar_historial, verificar_stockfish)
from gui.widgets.componentes import Tarjeta, encabezado_pagina, etiqueta


class Dashboard(PaginaBase):
    def __init__(self, estado: Estado) -> None:
        super().__init__()
        self.estado = estado
        self.lay.addWidget(encabezado_pagina(
            "♞  Torneo Ajedrez Sim",
            "Simulación predictiva de torneos Round Robin con partidas de Lichess y Chess.com, "
            "análisis con Stockfish y 10.000 simulaciones Monte Carlo."))

        hero = Tarjeta("", acento=True)
        fila = QHBoxLayout()
        txt = QVBoxLayout()
        txt.addWidget(etiqueta("¿Listo para analizar un torneo?", "TituloTarjeta"))
        txt.addWidget(etiqueta("Cargue la lista de participantes, ajuste los parámetros y obtenga el informe en HTML y PDF.", "Suave"))
        fila.addLayout(txt, 1)
        btn = QPushButton("＋  Crear nuevo torneo")
        btn.setObjectName("Primario")
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        btn.clicked.connect(lambda: self.estado.navegar.emit("participantes"))
        fila.addWidget(btn)
        hero.agregar_layout(fila)
        self.lay.addWidget(hero)

        rejilla = QGridLayout()
        rejilla.setSpacing(16)
        # Estado del sistema
        self.tarj_sistema = Tarjeta("Estado del sistema")
        self.lbl_sistema = etiqueta("")
        self.tarj_sistema.agregar(self.lbl_sistema)
        # Stockfish
        self.tarj_sf = Tarjeta("Stockfish")
        self.lbl_sf = etiqueta("Sin comprobar")
        self.btn_sf = QPushButton("Verificar Stockfish")
        self.btn_sf.clicked.connect(self.verificar_stockfish)
        self.tarj_sf.agregar(self.lbl_sf)
        self.tarj_sf.agregar(self.btn_sf)
        # Último torneo
        self.tarj_ultimo = Tarjeta("Último análisis")
        self.lbl_ultimo = etiqueta("Todavía no hay análisis guardados.")
        self.tarj_ultimo.agregar(self.lbl_ultimo)
        fila_b = QHBoxLayout()
        self.btn_informe = QPushButton("Abrir informe")
        self.btn_carpeta = QPushButton("Abrir carpeta")
        self.btn_ver = QPushButton("Ver resultados")
        for b in (self.btn_informe, self.btn_carpeta, self.btn_ver):
            fila_b.addWidget(b)
            b.setEnabled(False)
        self.tarj_ultimo.agregar_layout(fila_b)
        # Historial
        self.tarj_hist = Tarjeta("Resultados anteriores")
        self.lbl_hist = etiqueta("")
        btn_h = QPushButton("Abrir historial")
        btn_h.clicked.connect(lambda: self.estado.navegar.emit("historial"))
        self.tarj_hist.agregar(self.lbl_hist)
        self.tarj_hist.agregar(btn_h)

        rejilla.addWidget(self.tarj_sistema, 0, 0)
        rejilla.addWidget(self.tarj_sf, 0, 1)
        rejilla.addWidget(self.tarj_ultimo, 1, 0)
        rejilla.addWidget(self.tarj_hist, 1, 1)
        rejilla.setColumnStretch(0, 1)
        rejilla.setColumnStretch(1, 1)
        self.lay.addLayout(rejilla)
        self.lay.addStretch(1)
        self._ultimo: Optional[Dict[str, Any]] = None

    def al_mostrar(self) -> None:
        salida = self.estado.valores.get("salida") or ""
        filas = estado_sistema(salida) if salida else []
        self.lbl_sistema.setText("\n".join(f"{'✔' if ok else '✖'}  {nombre}: {detalle}" for nombre, ok, detalle in filas))
        sf = self.estado.valores.get("stockfish") or ""
        if not sf:
            self.lbl_sf.setText("Ruta no configurada (Configuración avanzada).")
        elif self.lbl_sf.text() in ("Sin comprobar", "Ruta no configurada (Configuración avanzada)."):
            self.lbl_sf.setText(f"Ruta: {sf}\nPulse «Verificar Stockfish» para comprobarlo.")
        historial = listar_historial(salida) if salida else []
        self.lbl_hist.setText(f"{len(historial)} torneo(s) guardado(s) en la carpeta de resultados." if historial
                              else "Aún no hay torneos anteriores.")
        if historial:
            u = historial[0]
            self._ultimo = u
            n = u["n_participantes"] if u["n_participantes"] is not None else "—"
            self.lbl_ultimo.setText(f"{u['nombre']}\nFecha: {formato_fecha(u['fecha'])}\nParticipantes: {n}\n"
                                    f"Estado: {'completo' if u['completo'] else 'incompleto'}\nCarpeta: {u['ruta']}")
            informe = u["pdf"] or u["html"]
            self.btn_informe.setEnabled(bool(informe))
            self.btn_carpeta.setEnabled(True)
            self.btn_ver.setEnabled(u["completo"])
            for b in (self.btn_informe, self.btn_carpeta, self.btn_ver):
                try:
                    b.clicked.disconnect()
                except (RuntimeError, TypeError):
                    pass
            self.btn_informe.clicked.connect(lambda: abrir_ruta(informe))
            self.btn_carpeta.clicked.connect(lambda: abrir_ruta(u["ruta"]))
            self.btn_ver.clicked.connect(lambda: self.estado.resultados_listos.emit(u["ruta"]))

    def verificar_stockfish(self) -> None:
        ruta = self.estado.valores.get("stockfish") or ""
        self.btn_sf.setEnabled(False)
        self.lbl_sf.setText("Comprobando…")

        def listo(res) -> None:
            ok, msg = res
            self.btn_sf.setEnabled(True)
            self.lbl_sf.setText(("✔  " if ok else "✖  ") + msg)

        en_fondo(verificar_stockfish, ruta, ok=listo,
                 error=lambda m: (self.btn_sf.setEnabled(True), self.lbl_sf.setText(f"✖  Error: {m}")))
