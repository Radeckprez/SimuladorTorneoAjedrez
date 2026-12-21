"""Configuración central del proyecto.

Todos los parámetros ajustables viven aquí. Los valores marcados como SUPUESTO
son hipótesis de modelado (no datos medidos) y se documentan en el informe.
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Optional, Tuple

# ----------------------------------------------------------------------------
# Categorías de partidas según su control de tiempo
# ----------------------------------------------------------------------------
CAT_EXACTA = "exacta"            # mismo control que el torneo (p. ej. 30+30)
CAT_SIMILAR = "similar"          # control cercano (duración estimada parecida)
CAT_REFERENCIA = "referencia"    # rapid/classical sin ser similar
CAT_COMPLEMENTARIA = "complementaria"  # blitz, solo si se activa --incluir-blitz (peso bajo)
CAT_NO_APTA = "no_apta"          # bullet, correspondencia y blitz si no se incluye
CATEGORIAS = (CAT_EXACTA, CAT_SIMILAR, CAT_REFERENCIA, CAT_COMPLEMENTARIA, CAT_NO_APTA)

NOMBRES_CATEGORIA = {
    CAT_EXACTA: "1. Partidas con control exacto",
    CAT_SIMILAR: "2. Partidas con control similar",
    CAT_REFERENCIA: "3. Partidas rapid/classical de referencia",
    CAT_COMPLEMENTARIA: "4. Partidas blitz complementarias (peso bajo)",
    CAT_NO_APTA: "5. No adecuadas para el análisis principal",
}

# Criterios de desempate admitidos
DESEMPATES_VALIDOS = (
    "resultado_particular", "sonneborn_berger", "victorias",
    "buchholz", "victorias_negras", "sorteo",
)


def parsear_control(texto: str) -> Tuple[int, int]:
    """Convierte '30+30' (minutos+segundos) en (1800, 30) segundos.

    Si el primer número es >= 180 se interpreta que ya está en segundos
    (por ejemplo '1800+30').
    """
    m = re.fullmatch(r"\s*(\d+(?:[.,]\d+)?)\s*\+\s*(\d+)\s*", str(texto))
    if not m:
        raise ValueError(
            f"Control de tiempo inválido: '{texto}'. Use el formato 'minutos+incremento', p. ej. '30+30'.")
    base = float(m.group(1).replace(",", "."))
    inc = int(m.group(2))
    base_s = int(round(base if base >= 180 else base * 60))
    return base_s, inc


@dataclass
class Config:
    # --- Entradas / salidas -------------------------------------------------
    archivo: Path = Path("participantes.xlsx")
    nombre_torneo: str = "torneo"
    directorio_salida: Path = Path("salida")
    directorio_cache: Path = Path("cache")

    # --- Torneo -------------------------------------------------------------
    control: str = "30+30"
    base_objetivo: int = 1800
    inc_objetivo: int = 30
    simulaciones: int = 10000
    semilla: int = 12345
    desempates: Tuple[str, ...] = ("resultado_particular", "victorias", "sonneborn_berger")
    puestos_top: int = 4

    # --- Descarga y filtros -------------------------------------------------
    plataformas: Tuple[str, ...] = ("lichess", "chesscom")
    desde: Optional[date] = None
    hasta: Optional[date] = None
    max_partidas_jugador: int = 1500       # tope tras clasificar (prioriza exactas)
    max_descarga_lichess: int = 3000       # tope de partidas pedidas a Lichess
    ritmos: Tuple[str, ...] = ("rapid", "classical")
    rating_min_oponente: Optional[int] = None
    clasificatorias: str = "todas"         # 'todas' | 'clasificatorias' | 'no_clasificatorias'
    min_jugadas: int = 12                  # semijugadas mínimas para considerar una partida
    lichess_token: Optional[str] = field(default_factory=lambda: os.environ.get("LICHESS_TOKEN"))
    user_agent: str = "TorneoAjedrezSim/1.0 (simulacion predictiva; contacto: configure --contacto)"

    # --- Clasificación del control de tiempo -------------------------------
    # Duración estimada = base + 40*incremento (convención de Lichess).
    tolerancia_similar: float = 0.25       # +-25 % de la duración estimada del objetivo
    base_min_similar: int = 900            # 15 min
    inc_min_similar: int = 10              # al menos 10 s de incremento
    # SUPUESTO: peso estadístico de cada categoría en perfiles y calibración
    pesos_categoria: dict = field(default_factory=lambda: {
        CAT_EXACTA: 1.0, CAT_SIMILAR: 0.6, CAT_REFERENCIA: 0.25, CAT_COMPLEMENTARIA: 0.1, CAT_NO_APTA: 0.0})
    incluir_blitz: bool = False            # usar blitz como categoría complementaria (peso bajo)
    vida_media_dias: int = 365             # recencia: una partida pierde la mitad de prioridad cada X días
    min_exactas_recomendadas: int = 20     # por debajo se advierte menor precisión

    # --- Motor --------------------------------------------------------------
    stockfish: Optional[str] = None
    profundidad: Optional[int] = 12
    tiempo_analisis: Optional[float] = None   # segundos por posición (alternativa a profundidad)
    nucleos: int = field(default_factory=lambda: max(1, os.cpu_count() or 1))
    hash_mb: int = 256
    procesos: int = 1
    max_partidas_analisis: int = 60           # por jugador
    sin_motor: bool = False

    # --- Análisis de jugadas -----------------------------------------------
    # Pérdida de probabilidad de ganar (puntos porcentuales) por jugada
    umbral_imprecision: float = 10.0
    umbral_error: float = 20.0
    umbral_blunder: float = 30.0
    clip_cp: int = 1000                        # recorte de evaluaciones para CPL
    umbral_final_npm: int = 26                 # material no peón total (ambos bandos)
    fin_apertura_jugada: int = 12              # jugada completa donde termina la apertura
    apuro_segundos: int = 60                   # reloj por debajo = apuro de tiempo
    min_partidas_estilo: int = 15              # mínimo para etiquetar estilo
    z_etiqueta: float = 0.75                   # |z| mínimo para asignar etiqueta

    # --- Modelo de predicción (SUPUESTOS declarados) ------------------------
    ventaja_blancas_prior: float = 35.0        # Elo
    escala_elo_prior: float = 400.0
    prior_tablas: Tuple[float, float, float] = (-1.10, -0.15, 0.25)   # a0, a1, a2
    peso_prior_calibracion: float = 20.0       # equivale a ~20 partidas
    min_partidas_calibracion: int = 30
    sd_rating_fide: float = 60.0
    sd_rating_calibrado: float = 90.0
    sd_rating_sin_calibrar: float = 130.0
    tope_ajuste_forma: float = 120.0
    tope_ajuste_color: float = 40.0
    tope_ajuste_aperturas: float = 35.0
    tope_ajuste_estructura: float = 30.0
    tope_ajuste_tiempo: float = 40.0
    tope_ajuste_calidad: float = 40.0
    tope_ajuste_h2h: float = 60.0

    # --- Salida -------------------------------------------------------------
    nivel_log: str = "INFO"
    solo_validar: bool = False

    # ------------------------------------------------------------------
    def __post_init__(self) -> None:
        self.archivo = Path(self.archivo)
        self.directorio_salida = Path(self.directorio_salida)
        self.directorio_cache = Path(self.directorio_cache)
        self.base_objetivo, self.inc_objetivo = parsear_control(self.control)
        self.desempates = tuple(self.desempates)
        if self.incluir_blitz and "blitz" not in self.ritmos:
            self.ritmos = tuple(self.ritmos) + ("blitz",)   # también se descarga de Lichess
        for d in self.desempates:
            if d not in DESEMPATES_VALIDOS:
                raise ValueError(f"Desempate desconocido '{d}'. Válidos: {', '.join(DESEMPATES_VALIDOS)}")
        if self.simulaciones < 1000:
            raise ValueError("Use al menos 1000 simulaciones (el requisito es >= 10000).")
        if self.profundidad is None and self.tiempo_analisis is None:
            self.profundidad = 12
        if self.clasificatorias not in ("todas", "clasificatorias", "no_clasificatorias"):
            raise ValueError("clasificatorias debe ser 'todas', 'clasificatorias' o 'no_clasificatorias'")

    @property
    def duracion_estimada_objetivo(self) -> int:
        return self.base_objetivo + 40 * self.inc_objetivo

    @property
    def dir_torneo(self) -> Path:
        return self.directorio_salida / self.nombre_torneo
