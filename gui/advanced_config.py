"""Configuración avanzada: Stockfish, descarga, caché y registro."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtWidgets import QHBoxLayout, QMessageBox, QPushButton

from gui.estado import Estado
from gui.formulario import Formulario
from gui.hilos import en_fondo
from gui.pagina import PaginaBase
from gui.servicios import abrir_ruta, buscar_stockfish, verificar_stockfish
from gui.widgets.componentes import Seccion, Tarjeta, encabezado_pagina, etiqueta


class AdvancedConfigView(PaginaBase):
    def __init__(self, estado: Estado) -> None:
        super().__init__()
        self.estado = estado
        self.lay.addWidget(encabezado_pagina("Configuración avanzada",
                                             "Parámetros técnicos. Los valores por defecto funcionan bien para empezar."))

        # --- Stockfish
        t1 = Tarjeta("Stockfish")
        self.form_sf = Formulario(estado, ["stockfish", "sin_motor"])
        t1.agregar(self.form_sf)
        fila = QHBoxLayout()
        b_buscar = QPushButton("🔎  Buscar automáticamente")
        b_buscar.clicked.connect(self.buscar)
        self.b_verif = QPushButton("✔  Verificar Stockfish")
        self.b_verif.clicked.connect(self.verificar)
        fila.addWidget(b_buscar)
        fila.addWidget(self.b_verif)
        fila.addStretch(1)
        t1.agregar_layout(fila)
        self.lbl_sf = etiqueta("")
        t1.agregar(self.lbl_sf)
        t1.agregar(etiqueta("Stockfish no se incluye con el programa (licencia GPL). Descárguelo de stockfishchess.org y "
                            "seleccione aquí su propio ejecutable.", "Ayuda"))
        self.lay.addWidget(t1)

        t2 = Tarjeta("Análisis del motor")
        t2.agregar(Formulario(estado, ["max_partidas_analisis", "profundidad", "tiempo_analisis"]))
        sec = Seccion("Rendimiento (hilos, memoria y procesos)")
        sec.agregar(Formulario(estado, ["nucleos", "hash_mb", "procesos"]))
        t2.agregar(sec)
        self.lay.addWidget(t2)

        t3 = Tarjeta("Descarga desde las plataformas")
        t3.agregar(Formulario(estado, ["max_descarga_lichess"]))
        sec2 = Seccion("Identificación y límites de las API")
        sec2.agregar(Formulario(estado, ["lichess_token", "contacto"]))
        t3.agregar(sec2)
        self.lay.addWidget(t3)

        t4 = Tarjeta("Carpetas, caché y reanudación")
        t4.agregar(Formulario(estado, ["salida", "cache", "nivel_log"]))
        t4.agregar(etiqueta("Reanudación: es automática. Las descargas y cada partida analizada se guardan en la caché; si un "
                            "análisis se cancela o se interrumpe, al iniciarlo de nuevo continúa desde lo ya guardado.", "Ayuda"))
        fb = QHBoxLayout()
        b1 = QPushButton("Abrir carpeta de caché")
        b1.clicked.connect(lambda: self._abrir("cache"))
        b2 = QPushButton("Abrir carpeta de resultados")
        b2.clicked.connect(lambda: self._abrir("salida"))
        fb.addWidget(b1)
        fb.addWidget(b2)
        fb.addStretch(1)
        t4.agregar_layout(fb)
        self.lay.addWidget(t4)

        t5 = Tarjeta("Otras opciones")
        t5.agregar(Formulario(estado, ["solo_validar"]))
        self.lay.addWidget(t5)

        t6 = Tarjeta("Aplicación")
        b_rest = QPushButton("Restablecer toda la configuración de la aplicación")
        b_rest.setObjectName("Peligro")
        b_rest.clicked.connect(self.restablecer)
        t6.agregar(b_rest)
        t6.agregar(etiqueta("Borra los ajustes guardados (rutas, parámetros y tema). No elimina resultados ni caché.", "Ayuda"))
        self.lay.addWidget(t6)
        self.lay.addStretch(1)

    def _abrir(self, dest: str) -> None:
        ruta = self.estado.valores.get(dest) or ""
        if not ruta:
            return
        Path(ruta).mkdir(parents=True, exist_ok=True)
        abrir_ruta(ruta)

    def buscar(self) -> None:
        rutas = buscar_stockfish()
        if not rutas:
            self.lbl_sf.setText("No se encontró Stockfish automáticamente. Use «Examinar…» para seleccionar el .exe.")
            return
        self.estado.poner("stockfish", rutas[0])
        extra = f" (otras: {len(rutas) - 1})" if len(rutas) > 1 else ""
        self.lbl_sf.setText(f"Encontrado: {rutas[0]}{extra}. Pulse «Verificar Stockfish» para confirmar.")

    def verificar(self) -> None:
        ruta = self.estado.valores.get("stockfish") or ""
        self.b_verif.setEnabled(False)
        self.lbl_sf.setText("Comprobando…")

        def listo(res) -> None:
            ok, msg = res
            self.b_verif.setEnabled(True)
            self.lbl_sf.setText(("✔  " if ok else "✖  ") + msg)

        en_fondo(verificar_stockfish, ruta, ok=listo,
                 error=lambda m: (self.b_verif.setEnabled(True), self.lbl_sf.setText(f"✖  Error: {m.splitlines()[0]}")))

    def restablecer(self) -> None:
        if QMessageBox.question(self, "Restablecer configuración",
                                "Se borrarán los ajustes guardados y se volverá a los valores de fábrica. ¿Continuar?") \
                == QMessageBox.StandardButton.Yes:
            self.estado.restablecer_todo()
