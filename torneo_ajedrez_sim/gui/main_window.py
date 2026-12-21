"""Ventana principal: navegación lateral, páginas, temas, arrastrar y soltar."""
from __future__ import annotations

from pathlib import Path
from typing import Dict, List, Tuple

from PySide6.QtCore import QTimer, Qt
from PySide6.QtWidgets import (QApplication, QButtonGroup, QFrame, QHBoxLayout, QLabel, QMainWindow, QMessageBox,
                               QPushButton, QStackedWidget, QVBoxLayout, QWidget)

from gui.advanced_config import AdvancedConfigView
from gui.dashboard import Dashboard
from gui.estado import Estado
from gui.execution_view import ExecutionView
from gui.history_view import HistoryView
from gui.participants_view import ParticipantsView
from gui.results_view import ResultsView
from gui.servicios import Ajustes
from gui.styles.temas import PALETAS, hoja_estilo
from gui.tournament_config import TournamentConfigView


class VentanaPrincipal(QMainWindow):
    def __init__(self, ajustes: Ajustes) -> None:
        super().__init__()
        self.ajustes = ajustes
        self.estado = Estado(ajustes)
        self.setWindowTitle("Torneo Ajedrez Sim — Simulación predictiva Round Robin")
        self.resize(1280, 820)
        self.setMinimumSize(980, 640)
        self.setAcceptDrops(True)
        v = ajustes.ventana()
        if v and len(v) == 4:
            self.setGeometry(*v)

        raiz = QWidget()
        raiz.setObjectName("Raiz")
        self.setCentralWidget(raiz)
        horizontal = QHBoxLayout(raiz)
        horizontal.setContentsMargins(0, 0, 0, 0)
        horizontal.setSpacing(0)

        # --- Menú lateral
        nav = QFrame()
        nav.setObjectName("Nav")
        nav.setFixedWidth(234)
        lay_nav = QVBoxLayout(nav)
        lay_nav.setContentsMargins(14, 18, 14, 14)
        lay_nav.setSpacing(4)
        marca = QLabel("♞  Torneo Ajedrez Sim")
        marca.setObjectName("Marca")
        sub = QLabel("Análisis predictivo Round Robin")
        sub.setObjectName("MarcaSub")
        lay_nav.addWidget(marca)
        lay_nav.addWidget(sub)

        self.vistas: Dict[str, QWidget] = {
            "inicio": Dashboard(self.estado),
            "participantes": ParticipantsView(self.estado),
            "torneo": TournamentConfigView(self.estado),
            "avanzada": AdvancedConfigView(self.estado),
            "ejecutar": ExecutionView(self.estado),
            "resultados": ResultsView(self.estado),
            "historial": HistoryView(self.estado),
        }
        items: List[Tuple[str, str]] = [
            ("inicio", "⌂   Inicio"), ("participantes", "♟   Participantes"), ("torneo", "🏁   Configuración del torneo"),
            ("avanzada", "⚙   Configuración avanzada"), ("ejecutar", "▶   Ejecutar análisis"),
            ("resultados", "🏆   Resultados"), ("historial", "🕘   Historial"),
        ]
        self.pila = QStackedWidget()
        self.botones: Dict[str, QPushButton] = {}
        grupo = QButtonGroup(self)
        grupo.setExclusive(True)
        for clave, texto in items:
            b = QPushButton(texto)
            b.setProperty("nav", True)
            b.setCheckable(True)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(lambda _=False, k=clave: self.ir_a(k))
            grupo.addButton(b)
            lay_nav.addWidget(b)
            self.botones[clave] = b
            self.pila.addWidget(self.vistas[clave])
        lay_nav.addStretch(1)
        self.btn_tema = QPushButton()
        self.btn_tema.clicked.connect(self.alternar_tema)
        lay_nav.addWidget(self.btn_tema)
        horizontal.addWidget(nav)
        horizontal.addWidget(self.pila, 1)

        self.estado.navegar.connect(self.ir_a)
        self.estado.resultados_listos.connect(self.mostrar_resultados)
        self.estado.tema_cambiado.connect(self.aplicar_tema)
        self.aplicar_tema(ajustes.tema)
        self.ir_a("inicio")
        QTimer.singleShot(0, self._cargar_inicial)

    # ------------------------------------------------------------------
    def _cargar_inicial(self) -> None:
        ruta = self.estado.valores.get("archivo")
        if ruta and Path(ruta).exists():
            self.vistas["participantes"].cargar_archivo(ruta, silencioso=True)      # type: ignore[attr-defined]

    def ir_a(self, clave: str) -> None:
        if clave not in self.vistas:
            return
        self.botones[clave].setChecked(True)
        self.pila.setCurrentWidget(self.vistas[clave])
        self.vistas[clave].al_mostrar()                                           # type: ignore[attr-defined]

    def mostrar_resultados(self, ruta: str) -> None:
        self.vistas["resultados"].mostrar(ruta)                                   # type: ignore[attr-defined]
        self.ir_a("resultados")

    def aplicar_tema(self, tema: str) -> None:
        self.ajustes.tema = tema
        app = QApplication.instance()
        if app is not None:
            app.setStyleSheet(hoja_estilo(tema))
        for vista in self.vistas.values():
            vista.aplicar_tema(PALETAS[tema])                                     # type: ignore[attr-defined]
        self.btn_tema.setText("☀   Tema claro" if tema == "oscuro" else "🌙   Tema oscuro")

    def alternar_tema(self) -> None:
        self.estado.tema_cambiado.emit("claro" if self.ajustes.tema == "oscuro" else "oscuro")

    # ------------------------------------------------------------------ arrastrar y soltar
    def dragEnterEvent(self, ev) -> None:      # noqa: N802
        if ev.mimeData().hasUrls():
            ruta = ev.mimeData().urls()[0].toLocalFile().lower()
            if ruta.endswith((".csv", ".xlsx")):
                ev.acceptProposedAction()

    def dropEvent(self, ev) -> None:           # noqa: N802
        ruta = ev.mimeData().urls()[0].toLocalFile()
        if self.estado.ejecutando:
            QMessageBox.information(self, "Análisis en curso", "Espere a que termine el análisis antes de cambiar la lista de participantes.")
            return
        self.ir_a("participantes")
        self.vistas["participantes"].cargar_archivo(ruta)                         # type: ignore[attr-defined]

    # ------------------------------------------------------------------ cierre
    def closeEvent(self, ev) -> None:          # noqa: N802
        ejec: ExecutionView = self.vistas["ejecutar"]                              # type: ignore[assignment]
        if ejec.hay_proceso_activo():
            r = QMessageBox.question(self, "Análisis en curso",
                                     "Hay un análisis en ejecución. Se cancelará de forma segura (el avance queda guardado "
                                     "y podrá reanudarse). ¿Cancelar y salir?")
            if r != QMessageBox.StandardButton.Yes:
                ev.ignore()
                return
            ejec.ejecucion.cancelar()                                              # type: ignore[union-attr]
            ejec.ejecucion.esperar(20)                                             # type: ignore[union-attr]
        g = self.geometry()
        self.ajustes.guardar_ventana(g.x(), g.y(), g.width(), g.height())
        self.estado.guardar()
        ev.accept()
