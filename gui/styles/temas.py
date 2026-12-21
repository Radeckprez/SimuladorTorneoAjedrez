"""Temas visuales (oscuro por defecto y claro) como hojas de estilo Qt (QSS)."""
from __future__ import annotations

from typing import Dict

PALETAS: Dict[str, Dict[str, str]] = {
    "oscuro": {
        "fondo": "#1b1a18", "panel": "#242320", "tarjeta": "#2c2a27", "borde": "#3d3a35",
        "texto": "#ebe9e4", "suave": "#a29e96", "acento": "#81b64c", "acento_hover": "#95c95f",
        "acento_texto": "#10170a", "peligro": "#d9534f", "aviso": "#e0a82e", "ok": "#81b64c",
        "entrada": "#1f1e1c", "seleccion": "#3b4a2c", "barra": "#81b64c", "barra_fondo": "#3a3733",
    },
    "claro": {
        "fondo": "#f2f0eb", "panel": "#e8e5de", "tarjeta": "#ffffff", "borde": "#d5d1c7",
        "texto": "#25231f", "suave": "#6c675d", "acento": "#4a8a1f", "acento_hover": "#5a9e2c",
        "acento_texto": "#ffffff", "peligro": "#c9302c", "aviso": "#b9821a", "ok": "#3f7d1a",
        "entrada": "#fbfaf7", "seleccion": "#dcebc9", "barra": "#4a8a1f", "barra_fondo": "#dedad0",
    },
}


def hoja_estilo(tema: str) -> str:
    p = PALETAS.get(tema, PALETAS["oscuro"])
    return """
* { font-family: "Segoe UI", "Inter", sans-serif; font-size: 13px; color: %(texto)s; }
QMainWindow, QWidget#Raiz, QStackedWidget, QScrollArea, QScrollArea > QWidget > QWidget { background: %(fondo)s; }
QWidget#Pagina { background: %(fondo)s; }
QFrame#Nav { background: %(panel)s; border-right: 1px solid %(borde)s; }
QLabel#Marca { font-size: 17px; font-weight: 700; color: %(texto)s; padding: 4px 6px; }
QLabel#MarcaSub { color: %(suave)s; font-size: 11px; padding: 0 6px 10px 6px; }
QPushButton[nav="true"] { text-align: left; padding: 10px 14px; border: none; border-radius: 8px;
    background: transparent; color: %(suave)s; font-size: 14px; }
QPushButton[nav="true"]:hover { background: %(tarjeta)s; color: %(texto)s; }
QPushButton[nav="true"]:checked { background: %(seleccion)s; color: %(texto)s; font-weight: 600; }
QLabel#Titulo { font-size: 24px; font-weight: 700; }
QLabel#Subtitulo { color: %(suave)s; font-size: 13px; }
QLabel#TituloTarjeta { font-size: 15px; font-weight: 600; }
QLabel#Suave { color: %(suave)s; }
QLabel#Ayuda { color: %(suave)s; font-size: 11px; }
QLabel#Valor { font-size: 22px; font-weight: 700; }
QLabel#Ok { color: %(ok)s; font-weight: 600; }
QLabel#Error { color: %(peligro)s; font-weight: 600; }
QLabel#Aviso { color: %(aviso)s; font-weight: 600; }
QFrame#Card { background: %(tarjeta)s; border: 1px solid %(borde)s; border-radius: 12px; }
QFrame#CardAcento { background: %(tarjeta)s; border: 1px solid %(acento)s; border-radius: 12px; }
QFrame#Cabecera { background: transparent; }
QPushButton { background: %(tarjeta)s; border: 1px solid %(borde)s; border-radius: 8px; padding: 7px 14px; }
QPushButton:hover { border-color: %(acento)s; }
QPushButton:disabled { color: %(suave)s; background: %(panel)s; }
QPushButton#Primario { background: %(acento)s; color: %(acento_texto)s; border: none; font-weight: 700; padding: 10px 22px; font-size: 14px; }
QPushButton#Primario:hover { background: %(acento_hover)s; }
QPushButton#Primario:disabled { background: %(barra_fondo)s; color: %(suave)s; }
QPushButton#Peligro { background: transparent; border: 1px solid %(peligro)s; color: %(peligro)s; }
QPushButton#Peligro:hover { background: %(peligro)s; color: white; }
QPushButton#Peligro:disabled { border-color: %(borde)s; color: %(suave)s; }
QToolButton#SeccionCab { background: transparent; border: none; font-weight: 600; font-size: 14px; text-align: left; padding: 6px 2px; }
QToolButton#SeccionCab:hover { color: %(acento)s; }
QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox, QDateEdit, QPlainTextEdit, QTextEdit {
    background: %(entrada)s; border: 1px solid %(borde)s; border-radius: 7px; padding: 5px 8px;
    selection-background-color: %(acento)s; selection-color: %(acento_texto)s; }
QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus, QDateEdit:focus { border-color: %(acento)s; }
QLineEdit:disabled, QSpinBox:disabled, QDoubleSpinBox:disabled, QDateEdit:disabled { color: %(suave)s; background: %(panel)s; }
QComboBox QAbstractItemView { background: %(tarjeta)s; selection-background-color: %(seleccion)s; border: 1px solid %(borde)s; }
QCheckBox { spacing: 8px; }
QCheckBox::indicator { width: 17px; height: 17px; border-radius: 4px; border: 1px solid %(borde)s; background: %(entrada)s; }
QCheckBox::indicator:checked { background: %(acento)s; border-color: %(acento)s; }
QTableWidget, QListWidget { background: %(entrada)s; border: 1px solid %(borde)s; border-radius: 8px;
    gridline-color: %(borde)s; alternate-background-color: %(tarjeta)s; selection-background-color: %(seleccion)s; selection-color: %(texto)s; }
QHeaderView::section { background: %(panel)s; color: %(suave)s; border: none; border-bottom: 1px solid %(borde)s; padding: 7px; font-weight: 600; }
QProgressBar { background: %(barra_fondo)s; border: none; border-radius: 6px; text-align: center; height: 14px; color: %(texto)s; }
QProgressBar::chunk { background: %(barra)s; border-radius: 6px; }
QTabWidget::pane { border: 1px solid %(borde)s; border-radius: 8px; top: -1px; }
QTabBar::tab { background: transparent; padding: 7px 16px; color: %(suave)s; }
QTabBar::tab:selected { color: %(texto)s; border-bottom: 2px solid %(acento)s; }
QScrollBar:vertical { background: transparent; width: 11px; }
QScrollBar::handle:vertical { background: %(borde)s; border-radius: 5px; min-height: 30px; }
QScrollBar::add-line, QScrollBar::sub-line { height: 0; width: 0; }
QScrollBar:horizontal { background: transparent; height: 11px; }
QScrollBar::handle:horizontal { background: %(borde)s; border-radius: 5px; min-width: 30px; }
QToolTip { background: %(tarjeta)s; color: %(texto)s; border: 1px solid %(borde)s; padding: 4px; }
QMessageBox { background: %(tarjeta)s; }
""" % p
