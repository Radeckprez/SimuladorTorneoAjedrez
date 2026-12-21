"""Ejecutar análisis: revisión, confirmación, progreso real, registro y cancelación segura."""
from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from PySide6.QtCore import QTimer, Qt
from PySide6.QtWidgets import (QGridLayout, QHBoxLayout, QLabel, QMessageBox, QPlainTextEdit, QProgressBar, QPushButton,
                               QTableWidget, QTableWidgetItem, QTabWidget, QAbstractItemView, QHeaderView, QVBoxLayout, QWidget)

from gui.esquema import config_desde_argv, construir_argv, validar
from gui.estado import Estado
from gui.pagina import PaginaBase
from gui.proceso import Ejecucion
from gui.servicios import abrir_ruta, resumen_configuracion
from gui.widgets.componentes import Tarjeta, encabezado_pagina, etiqueta
from utils import ErrorValidacion


class ExecutionView(PaginaBase):
    def __init__(self, estado: Estado) -> None:
        super().__init__()
        self.estado = estado
        self.ejecucion: Optional[Ejecucion] = None
        self.etapa = (0, 9)
        self.ruta_torneo = ""
        self._terminado = True
        self._inicio: Optional[datetime] = None
        self.contadores: Dict[str, str] = {}
        self.lay.addWidget(encabezado_pagina("Ejecutar análisis", "Revise la configuración y pulse «Iniciar análisis». "
                                             "Puede minimizar la ventana: el trabajo continúa en segundo plano."))

        # --- Revisión
        self.t_rev = Tarjeta("Revisión de la configuración")
        self.tabla = QTableWidget(0, 2)
        self.tabla.setHorizontalHeaderLabels(["Parámetro", "Valor"])
        self.tabla.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.tabla.verticalHeader().setVisible(False)
        self.tabla.setAlternatingRowColors(True)
        self.tabla.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.tabla.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.tabla.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.tabla.setMinimumHeight(330)
        self.t_rev.agregar(self.tabla)
        self.lbl_errores = etiqueta("", "Error")
        self.t_rev.agregar(self.lbl_errores)
        self.lay.addWidget(self.t_rev)

        # --- Botones
        fb = QHBoxLayout()
        self.b_iniciar = QPushButton("▶  Iniciar análisis")
        self.b_iniciar.setObjectName("Primario")
        self.b_iniciar.clicked.connect(self.iniciar)
        self.b_cancelar = QPushButton("■  Cancelar proceso")
        self.b_cancelar.setObjectName("Peligro")
        self.b_cancelar.setEnabled(False)
        self.b_cancelar.clicked.connect(self.cancelar)
        self.b_forzar = QPushButton("Forzar cierre")
        self.b_forzar.setObjectName("Peligro")
        self.b_forzar.setVisible(False)
        self.b_forzar.clicked.connect(self.forzar)
        self.b_guardar = QPushButton("💾  Guardar configuración")
        self.b_guardar.clicked.connect(self.guardar)
        self.b_restaurar = QPushButton("↺  Restaurar valores predeterminados")
        self.b_restaurar.clicked.connect(self.restaurar)
        for b in (self.b_iniciar, self.b_cancelar, self.b_forzar):
            fb.addWidget(b)
        fb.addStretch(1)
        fb.addWidget(self.b_guardar)
        fb.addWidget(self.b_restaurar)
        self.lay.addLayout(fb)

        # --- Progreso
        self.t_prog = Tarjeta("Progreso")
        self.lbl_etapa = etiqueta("Sin análisis en curso.", "TituloTarjeta")
        self.lbl_jugador = etiqueta("")
        self.barra_general = QProgressBar()
        self.barra_general.setRange(0, 1000)
        self.barra_etapa = QProgressBar()
        self.barra_etapa.setRange(0, 1000)
        self.lbl_detalle = etiqueta("", "Suave")
        self.t_prog.agregar(self.lbl_etapa)
        self.t_prog.agregar(self.lbl_jugador)
        self.t_prog.agregar(etiqueta("General (etapas completadas)", "Ayuda"))
        self.t_prog.agregar(self.barra_general)
        self.t_prog.agregar(etiqueta("Etapa actual (indeterminada si el programa no conoce el total)", "Ayuda"))
        self.t_prog.agregar(self.barra_etapa)
        self.t_prog.agregar(self.lbl_detalle)
        rej = QGridLayout()
        self.lbls: Dict[str, QLabel] = {}
        for i, (clave, texto) in enumerate((("leidas", "Partidas leídas"), ("unicas", "Partidas únicas"),
                                            ("analizadas", "Partidas analizadas"), ("enfrentamientos", "Enfrentamientos"),
                                            ("sims", "Simulaciones Monte Carlo"), ("tiempo", "Tiempo transcurrido"))):
            rej.addWidget(etiqueta(texto, "Ayuda"), 0, i)
            v = etiqueta("—", "TituloTarjeta", False)
            self.lbls[clave] = v
            rej.addWidget(v, 1, i)
        self.t_prog.agregar_layout(rej)
        self.lay.addWidget(self.t_prog)

        # --- Registro
        self.t_log = Tarjeta("Actividad")
        self.tabs = QTabWidget()
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setMaximumBlockCount(5000)
        self.errores = QPlainTextEdit()
        self.errores.setReadOnly(True)
        self.errores.setMaximumBlockCount(1000)
        self.tabs.addTab(self.log, "Mensajes")
        self.tabs.addTab(self.errores, "Avisos y errores")
        self.tabs.setMinimumHeight(260)
        self.t_log.agregar(self.tabs)
        self.lay.addWidget(self.t_log)
        self.lay.addStretch(1)

        self.timer = QTimer(self)
        self.timer.setInterval(120)
        self.timer.timeout.connect(self._sondear)
        estado.valores_cambiados.connect(self._revisar_si_visible)
        estado.participantes_cambiados.connect(self._revisar_si_visible)

    # ------------------------------------------------------------------ revisión
    def al_mostrar(self) -> None:
        self.revisar()

    def _revisar_si_visible(self) -> None:
        if self.isVisible() and not self.estado.ejecutando:
            self.revisar()

    def _preparar(self) -> Tuple[Dict[str, Any], List[str], Optional[Any], str]:
        valores, nombre_defecto, original = self.estado.valores_para_ejecucion()
        errores = validar(valores)
        if self.estado.participantes and len(self.estado.participantes) < 2:
            errores.append("Se necesitan al menos 2 participantes en la lista.")
        argv: List[str] = []
        cfg = None
        if not errores:
            try:
                argv = construir_argv(valores, nombre_defecto)
                cfg = config_desde_argv(argv)
            except ErrorValidacion as exc:
                errores.append(str(exc))
        return {"argv": argv, "valores": valores}, errores, cfg, original

    def revisar(self) -> None:
        datos, errores, cfg, original = self._preparar()
        self.tabla.setRowCount(0)
        if cfg is not None:
            filas = resumen_configuracion(cfg, len(self.estado.participantes) or 0, original, self.estado.lista_modificada)
            if not self.estado.participantes:
                filas[1] = ("Número de jugadores", "sin cargar en la pestaña Participantes (se leerá del archivo)")
            self.tabla.setRowCount(len(filas))
            for i, (k, v) in enumerate(filas):
                self.tabla.setItem(i, 0, QTableWidgetItem(k))
                self.tabla.setItem(i, 1, QTableWidgetItem(v))
        self.lbl_errores.setText("\n".join("✖  " + e for e in errores))
        self.b_iniciar.setEnabled(not errores and not self.estado.ejecutando)

    # ------------------------------------------------------------------ acciones
    def guardar(self) -> None:
        self.estado.guardar()
        QMessageBox.information(self, "Configuración guardada", "Los parámetros se guardaron y se restaurarán al abrir la aplicación.")

    def restaurar(self) -> None:
        if QMessageBox.question(self, "Restaurar valores", "¿Volver a los valores predeterminados del programa? "
                                "(Se conservan el archivo de participantes y la ruta de Stockfish.)") \
                == QMessageBox.StandardButton.Yes:
            sf = self.estado.valores.get("stockfish")
            self.estado.restaurar_valores()
            if sf:
                self.estado.poner("stockfish", sf)
            self.revisar()

    def iniciar(self) -> None:
        datos, errores, cfg, original = self._preparar()
        if errores or cfg is None:
            QMessageBox.warning(self, "Revise la configuración", "\n".join(errores) or "Configuración inválida.")
            return
        resumen = "\n".join(f"• {k}: {v}" for k, v in resumen_configuracion(
            cfg, len(self.estado.participantes), original, self.estado.lista_modificada)[:14])
        aviso = ""
        if (cfg.dir_torneo / "informe.html").exists():
            aviso = ("\n\nYa existe un informe con este nombre: se reutilizará la caché y el informe se volverá a generar. "
                     "Cambie el nombre del torneo si quiere conservar el anterior.")
        if QMessageBox.question(self, "Confirmar inicio", f"Se iniciará el análisis con esta configuración:\n\n{resumen}{aviso}\n\n¿Continuar?") \
                != QMessageBox.StandardButton.Yes:
            return
        self.estado.guardar()
        self.ejecucion = Ejecucion()
        self.ruta_torneo = str(cfg.dir_torneo)
        self.log.clear()
        self.errores.clear()
        self.contadores = {}
        for v in self.lbls.values():
            v.setText("—")
        self.barra_general.setValue(0)
        self.barra_etapa.setRange(0, 0)
        self.etapa = (0, 9)
        self.lbl_etapa.setText("Iniciando…")
        self.lbl_jugador.setText("")
        self.lbl_detalle.setText("")
        self._terminado = False
        self._inicio = datetime.now()
        self.estado.ejecutando = True
        self.b_iniciar.setEnabled(False)
        self.b_cancelar.setEnabled(True)
        self.b_forzar.setVisible(False)
        try:
            self.ejecucion.iniciar(datos["argv"])
        except Exception as exc:  # noqa: BLE001
            self._finalizar()
            QMessageBox.critical(self, "No se pudo iniciar", f"No se pudo lanzar el proceso de análisis:\n{exc}")
            return
        self.timer.start()

    def cancelar(self) -> None:
        if not self.ejecucion or not self.ejecucion.activo():
            return
        if QMessageBox.question(self, "Cancelar análisis",
                                "El análisis se detendrá en el siguiente punto seguro (al terminar la partida o el mes en curso) "
                                "y se guardará todo lo ya procesado.\n\nPodrá reanudarlo más tarde ejecutándolo con la misma configuración.\n\n¿Cancelar?") \
                != QMessageBox.StandardButton.Yes:
            return
        self.ejecucion.cancelar()
        self.b_cancelar.setEnabled(False)
        self.lbl_etapa.setText("Cancelando… esperando un punto seguro para detenerse")
        self.barra_etapa.setRange(0, 0)
        QTimer.singleShot(20000, lambda: self.b_forzar.setVisible(bool(self.ejecucion and self.ejecucion.activo())))

    def forzar(self) -> None:
        if QMessageBox.warning(self, "Forzar cierre",
                               "Esto termina el proceso de inmediato. Lo ya guardado en la caché se conserva, pero se puede perder "
                               "la partida que se estaba analizando en este momento.\n\n¿Forzar el cierre?",
                               QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No) == QMessageBox.StandardButton.Yes:
            if self.ejecucion:
                self.ejecucion.forzar()

    # ------------------------------------------------------------------ eventos
    def _sondear(self) -> None:
        if not self.ejecucion:
            return
        for ev in self.ejecucion.sondear():
            self._manejar(ev)
        if self._inicio and not self._terminado:
            seg = int((datetime.now() - self._inicio).total_seconds())
            self.lbls["tiempo"].setText(f"{seg // 3600:d}:{seg % 3600 // 60:02d}:{seg % 60:02d}")
        if not self._terminado and not self.ejecucion.activo():
            # el proceso terminó: se vacían los últimos eventos y, si no llegó "fin", fue una caída
            for ev in self.ejecucion.sondear():
                self._manejar(ev)
            if not self._terminado:
                self._manejar(("error", "El proceso de análisis terminó de forma inesperada"
                               + (" (cierre forzado)." if self.ejecucion.cancelacion_solicitada else "."),
                               f"Código de salida: {self.ejecucion.proceso.exitcode if self.ejecucion.proceso else '?'}"))

    def _manejar(self, ev: tuple) -> None:
        tipo = ev[0]
        if tipo == "log":
            nivel, texto = ev[1], ev[2]
            self.log.appendPlainText(texto)
            if nivel in ("WARNING", "ERROR", "CRITICAL"):
                self.errores.appendPlainText(f"[{nivel}] {texto}")
        elif tipo == "etapa":
            self.etapa = (ev[1], ev[2])
            self.lbl_etapa.setText(f"Etapa {ev[1]} de {ev[2]}: {ev[3]}")
            self.barra_general.setValue(int(1000 * (ev[1] - 1) / ev[2]))
            self.barra_etapa.setRange(0, 0)
            self.lbl_detalle.setText("")
        elif tipo == "jugador":
            self.lbl_jugador.setText(f"Jugador: {ev[1]}")
        elif tipo == "contador":
            etiquetas = {"partidas_leidas": "leidas", "partidas_unicas": "unicas", "partidas_analizadas": "analizadas"}
            if ev[1] in etiquetas:
                self.lbls[etiquetas[ev[1]]].setText(f"{ev[2]:,}".replace(",", "."))
        elif tipo == "progreso_inicio":
            desc, total = ev[1], ev[2]
            if total:
                self.barra_etapa.setRange(0, 1000)
                self.barra_etapa.setValue(0)
            else:
                self.barra_etapa.setRange(0, 0)
            self.lbl_detalle.setText(desc)
        elif tipo == "progreso":
            desc, n, total = ev[1], ev[2], ev[3]
            if total:
                frac = min(1.0, n / total)
                self.barra_etapa.setRange(0, 1000)
                self.barra_etapa.setValue(int(1000 * frac))
                i, t = self.etapa
                if i:
                    self.barra_general.setValue(int(1000 * ((i - 1) + frac) / t))
            self.lbl_detalle.setText(f"{desc}: {n}" + (f" de {total}" if total else ""))
            if desc == "Analizando partidas" and total:
                self.lbls["analizadas"].setText(f"{n} / {total}")
            elif desc == "Enfrentamientos" and total:
                self.lbls["enfrentamientos"].setText(f"{n} / {total}")
            elif desc == "Simulando torneo" and total:
                self.lbls["sims"].setText(f"{n:,} / {total:,}".replace(",", "."))
        elif tipo == "fin":
            codigo, ruta = ev[1], ev[2]
            self._finalizar()
            if codigo == 0:
                self.barra_general.setValue(1000)
                self.barra_etapa.setRange(0, 1000)
                self.barra_etapa.setValue(1000)
                self.lbl_etapa.setText("✔  Análisis terminado")
                if (Path(ruta) / "informe.html").exists():
                    self.estado.resultados_listos.emit(ruta)
                else:
                    QMessageBox.information(self, "Terminado", "El proceso terminó (modo «solo validar» o sin informe).")
            else:
                self.lbl_etapa.setText("✖  El análisis terminó con errores")
                QMessageBox.warning(self, "El análisis no se completó",
                                    "El programa terminó sin generar el informe (código %d). Revise la pestaña «Avisos y errores» "
                                    "o el registro de ejecución. Lo descargado y analizado se conserva para reanudar." % codigo)
        elif tipo == "cancelado":
            self._finalizar()
            self.lbl_etapa.setText("■  Cancelado. El avance guardado se reutilizará al repetir el análisis.")
            self.barra_etapa.setRange(0, 1000)
            QMessageBox.information(self, "Análisis cancelado", "Se detuvo en un punto seguro. Todo lo procesado quedó guardado: "
                                    "puede reanudarlo pulsando de nuevo «Iniciar análisis» con la misma configuración.")
        elif tipo == "error":
            self._finalizar()
            self.lbl_etapa.setText("✖  Error")
            self.errores.appendPlainText(f"[ERROR] {ev[1]}\n{ev[2]}")
            self.barra_etapa.setRange(0, 1000)
            self.tabs.setCurrentIndex(1)
            QMessageBox.critical(self, "Error en el análisis", f"{ev[1]}\n\nLo ya descargado y analizado se conserva. "
                                 "Puede corregir el problema y volver a iniciar para continuar.")

    def _finalizar(self) -> None:
        self._terminado = True
        self.estado.ejecutando = False
        self.timer.stop()
        self.b_cancelar.setEnabled(False)
        self.b_forzar.setVisible(False)
        self.revisar()

    def hay_proceso_activo(self) -> bool:
        return bool(self.ejecucion and self.ejecucion.activo())

    def abrir_registro(self) -> None:
        if self.ruta_torneo and (Path(self.ruta_torneo) / "registro.log").exists():
            abrir_ruta(str(Path(self.ruta_torneo) / "registro.log"))
