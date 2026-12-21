"""Configuración del torneo (parámetros habituales)."""
from __future__ import annotations

from gui.estado import Estado
from gui.formulario import Formulario
from gui.pagina import PaginaBase
from gui.widgets.componentes import Seccion, Tarjeta, encabezado_pagina, etiqueta


class TournamentConfigView(PaginaBase):
    def __init__(self, estado: Estado) -> None:
        super().__init__()
        self.lay.addWidget(encabezado_pagina("Configuración del torneo",
                                             "Ajuste los parámetros principales. Los valores se recuerdan al cerrar la aplicación."))
        t1 = Tarjeta("Torneo")
        t1.agregar(Formulario(estado, ["nombre_torneo", "control", "top"]))
        self.lay.addWidget(t1)

        t2 = Tarjeta("Simulación y clasificación")
        t2.agregar(Formulario(estado, ["simulaciones", "desempates", "semilla"]))
        t2.agregar(etiqueta("Calendario: el Round Robin a una vuelta se genera automáticamente (método del círculo) con colores "
                            "alternados y rachas limitadas. No tiene parámetros propios; la semilla fija el sorteo y la "
                            "optimización de colores.", "Ayuda"))
        self.lay.addWidget(t2)

        t3 = Tarjeta("Partidas históricas")
        t3.agregar(Formulario(estado, ["plataformas", "desde", "hasta", "max_partidas_jugador"]))
        self.lay.addWidget(t3)

        t4 = Tarjeta("Filtros de partidas")
        t4.agregar(Formulario(estado, ["ritmos", "clasificatorias", "rating_min_oponente"]))
        sec = Seccion("Partidas blitz y recencia (opcional)")
        sec.agregar(Formulario(estado, ["incluir_blitz", "peso_blitz", "vida_media_dias"]))
        t4.agregar(sec)
        self.lay.addWidget(t4)
        self.lay.addStretch(1)
