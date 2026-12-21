"""Análisis de gestión del tiempo a partir de las anotaciones de reloj del PGN.

Solo se usan partidas con reloj completo (>= 90 % de las jugadas). Los tiempos
por jugada se derivan de las diferencias de reloj; las dos primeras semijugadas
no se estiman. Nunca se inventan tiempos ausentes.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional, Sequence

from config import CAT_COMPLEMENTARIA, Config
from models import PartidaJugador
from stats_helpers import media, mediana, resumen_resultados, tasa_por_100
from utils import acotar, encoger

FACTOR_ELO_POR_PUNTO = 694.0   # ~ Elo por cada unidad de puntuación cerca de 0.5


def analizar_tiempo(pgs: Sequence[PartidaJugador], analisis: Dict[str, dict], cfg: Config) -> Dict[str, Any]:
    # El blitz complementario se excluye: los apuros de tiempo no son comparables con controles largos
    con_reloj = [pg for pg in pgs if pg.registro.tiene_reloj and pg.categoria != CAT_COMPLEMENTARIA]
    if not con_reloj:
        return {"partidas_con_reloj": 0, "disponible": False,
                "nota": "Ninguna partida incluye anotaciones de reloj utilizables."}

    tiempos_fase: Dict[str, List[float]] = {"apertura": [], "medio_juego": [], "final": []}
    todos: List[float] = []
    uso_incremento = []      # fracción de jugadas rápidas (<= incremento) por partida
    con_apuro: List[PartidaJugador] = []
    sin_apuro: List[PartidaJugador] = []
    min_reloj: List[float] = []
    reloj_j30: List[float] = []
    errores_con_poco = errores_con_tiempo = 0
    jugadas_poco = jugadas_tiempo = 0
    cpl_poco: List[float] = []
    cpl_tiempo: List[float] = []
    rapidas_pct = []
    umbral = cfg.apuro_segundos

    for pg in con_reloj:
        r = pg.registro
        inc = r.inc or 0
        a = analisis.get(r.game_id)
        fases = [m["ph"] for m in a["moves"]] if a else None
        propios_idx = [i for i in range(len(r.movimientos_uci)) if (i % 2 == 0) == (pg.color == "w")]
        tuvo_apuro = False
        rapidas = total = 0
        for i in propios_idx:
            reloj = r.relojes[i]
            t = r.tiempos_usados[i]
            if reloj is not None and reloj < umbral:
                tuvo_apuro = True
            if t is not None:
                todos.append(t)
                total += 1
                rapidas += t <= max(inc, 3)
                if fases:
                    tiempos_fase[fases[i]].append(t)
            if a and reloj is not None:
                m = a["moves"][i]
                if reloj < umbral:
                    jugadas_poco += 1
                    errores_con_poco += m["cls"] >= 2
                    cpl_poco.append(m["cpl"])
                else:
                    jugadas_tiempo += 1
                    errores_con_tiempo += m["cls"] >= 2
                    cpl_tiempo.append(m["cpl"])
        relojes_prop = [r.relojes[i] for i in propios_idx if r.relojes[i] is not None]
        if relojes_prop:
            min_reloj.append(min(relojes_prop))
        if len(propios_idx) > 30 and r.relojes[propios_idx[29]] is not None:
            reloj_j30.append(r.relojes[propios_idx[29]])
        if total:
            rapidas_pct.append(rapidas / total)
        (con_apuro if tuvo_apuro else sin_apuro).append(pg)

    res_apuro, res_sin = resumen_resultados(con_apuro), resumen_resultados(sin_apuro)
    tasa_apuro = len(con_apuro) / len(con_reloj)
    # Coste en Elo del apuro: diferencia de puntuación entre partidas sin y con apuro,
    # ponderada por la frecuencia del apuro y encogida por tamaño de muestra.
    penal = 0.0
    if res_apuro["puntuacion"] is not None and res_sin["puntuacion"] is not None:
        dif = max(0.0, res_sin["puntuacion"] - res_apuro["puntuacion"])
        penal = acotar(encoger(FACTOR_ELO_POR_PUNTO * dif * tasa_apuro, res_apuro["n"], 10.0), cfg.tope_ajuste_tiempo)

    tasa_err_poco = tasa_por_100(errores_con_poco, jugadas_poco)
    tasa_err_normal = tasa_por_100(errores_con_tiempo, jugadas_tiempo)
    return {
        "disponible": True,
        "partidas_con_reloj": len(con_reloj),
        "tiempo_medio_jugada": media(todos),
        "tiempo_mediano_jugada": mediana(todos),
        "tiempo_por_fase": {f: media(v) for f, v in tiempos_fase.items()},
        "jugadas_rapidas_pct": media(rapidas_pct),
        "tasa_apuros": tasa_apuro,
        "umbral_apuro": umbral,
        "reloj_minimo_medio": media(min_reloj),
        "reloj_en_jugada_30": media(reloj_j30),
        "errores_100_con_poco_tiempo": tasa_err_poco,
        "errores_100_con_tiempo": tasa_err_normal,
        "cpl_con_poco_tiempo": media(cpl_poco),
        "cpl_con_tiempo": media(cpl_tiempo),
        "rendimiento_con_apuros": res_apuro,
        "rendimiento_sin_apuros": res_sin,
        "penalizacion_elo_apuros": penal,
        "incremento": con_reloj[0].registro.inc,
        "tendencia": _tendencia(media(todos), con_reloj),
    }


def _tendencia(t_medio: Optional[float], pgs: Sequence[PartidaJugador]) -> Optional[str]:
    """Describe la velocidad de juego en términos del tiempo disponible (sin etiquetas relativas)."""
    if t_medio is None:
        return None
    base = pgs[0].registro.base or 0
    inc = pgs[0].registro.inc or 0
    # Tiempo "teórico" por jugada si se reparte uniformemente 40 jugadas
    uniforme = (base + 40 * inc) / 40.0 if base else None
    if not uniforme:
        return None
    ratio = t_medio / uniforme
    return "rápido" if ratio < 0.7 else "lento" if ratio > 1.3 else "intermedio"
