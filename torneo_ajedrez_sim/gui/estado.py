"""Estado compartido de la aplicación (participantes, valores del formulario, señales)."""
from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from PySide6.QtCore import QObject, Signal

from gui.servicios import Ajustes, carpeta_datos_usuario, escribir_participantes_csv


class Estado(QObject):
    participantes_cambiados = Signal()
    valores_cambiados = Signal()
    tema_cambiado = Signal(str)
    resultados_listos = Signal(str)       # ruta de la carpeta del torneo
    navegar = Signal(str)                 # nombre de la página destino

    def __init__(self, ajustes: Ajustes) -> None:
        super().__init__()
        self.ajustes = ajustes
        self.valores: Dict[str, Any] = ajustes.valores()
        ult = ajustes.ultimo_archivo
        self.valores["archivo"] = ult if ult and Path(ult).exists() else ""
        self.participantes: List[Any] = []
        self.problemas: List[Any] = []
        self.cuentas: Dict[Tuple[str, str], Tuple[str, str]] = {}   # (id, plataforma) -> (estado, detalle)
        self.lista_modificada = False
        self.ejecutando = False

    # ------------------------------------------------------------------
    def poner(self, dest: str, valor: Any) -> None:
        if self.valores.get(dest) != valor:
            self.valores[dest] = valor
            self.valores_cambiados.emit()

    def guardar(self) -> None:
        self.ajustes.guardar_valores(self.valores)
        self.ajustes.ultimo_archivo = self.valores.get("archivo") or None
        self.ajustes.guardar()

    def restaurar_valores(self) -> None:
        archivo = self.valores.get("archivo", "")
        self.valores = self.ajustes.defaults()
        self.valores["archivo"] = archivo
        self.valores_cambiados.emit()

    def restablecer_todo(self) -> None:
        """Borra la configuración guardada y vuelve a los valores de fábrica."""
        self.ajustes.restablecer()
        self.ajustes.tema = "oscuro"
        self.valores = self.ajustes.defaults()
        self.valores["archivo"] = ""
        self.participantes, self.problemas, self.cuentas = [], [], {}
        self.lista_modificada = False
        self.participantes_cambiados.emit()
        self.valores_cambiados.emit()
        self.tema_cambiado.emit("oscuro")

    # ------------------------------------------------------------------
    def valores_para_ejecucion(self) -> Tuple[Dict[str, Any], Optional[str], str]:
        """(valores, nombre de torneo por defecto, ruta del archivo original).

        Si se eliminaron participantes se escribe una copia de trabajo y se usa esa ruta;
        el archivo original del usuario nunca se modifica.
        """
        v = dict(self.valores)
        original = v.get("archivo") or ""
        nombre_defecto = Path(original).stem if original else None
        if self.lista_modificada and self.participantes:
            copia = carpeta_datos_usuario() / "trabajo" / f"{nombre_defecto or 'participantes'}_filtrado.csv"
            escribir_participantes_csv(self.participantes, copia)
            v["archivo"] = str(copia)
        return v, nombre_defecto, original
