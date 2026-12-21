"""Análisis de rendimiento por fase de la partida a partir de las evaluaciones del motor.

Todas las métricas se calculan sobre las jugadas del propio jugador. La
'precisión' es una estimación propia (ver chess_utils.precision_jugada).
"""
from __future__ import annotations

from collections import defaultdict
from typing import Any, Dict, List, Optional, Sequence

from chess_utils import FASES, TIPOS_FINAL
from config import Config
from models import PartidaJugador
from stats_helpers import media, mediana, pov, resumen_resultados, tasa_por_100


def _estadisticas_jugadas(jugadas: List[dict]) -> Dict[str, Any]:
    n = len(jugadas)
    if n == 0:
        return {"n_jugadas": 0, "cpl_medio": None, "cpl_mediano": None, "precision": None,
                "imprecisiones_100": None, "errores_100": None, "blunders_100": None, "tacticos_100": None}
    return {
        "n_jugadas": n,
        "cpl_medio": media(m["cpl"] for m in jugadas),
        "cpl_mediano": mediana(m["cpl"] for m in jugadas),
        "precision": media(m["acc"] for m in jugadas),
        "imprecisiones_100": tasa_por_100(sum(m["cls"] == 1 for m in jugadas), n),
        "errores_100": tasa_por_100(sum(m["cls"] == 2 for m in jugadas), n),
        "blunders_100": tasa_por_100(sum(m["cls"] == 3 for m in jugadas), n),
        "tacticos_100": tasa_por_100(sum(1 for m in jugadas if m.get("tac")), n),
    }


def _ventaja_sostenida(evals_pov: List[float], umbral: float, minimo: int = 4) -> bool:
    """True si hay >= 'minimo' semijugadas consecutivas con evaluación >= umbral."""
    racha = 0
    for e in evals_pov:
        racha = racha + 1 if e >= umbral else 0
        if racha >= minimo:
            return True
    return False


def analizar_fases(pgs: Sequence[PartidaJugador], analisis: Dict[str, dict], cfg: Config) -> Dict[str, Any]:
    """Devuelve el análisis por fase, por color, por estructura, ventaja/inferioridad y finales."""
    # Jugadas del jugador agrupadas
    por_fase: Dict[str, List[dict]] = {f: [] for f in FASES}
    por_color: Dict[str, List[dict]] = {"w": [], "b": []}
    por_estructura: Dict[str, List[PartidaJugador]] = defaultdict(list)
    todas: List[dict] = []
    con_ventaja: List[dict] = []
    en_desventaja: List[dict] = []
    ventaja_total: List[PartidaJugador] = []
    desventaja_total: List[PartidaJugador] = []
    final_tipos: Dict[str, List[PartidaJugador]] = defaultdict(list)
    cpl_final_tipo: Dict[str, List[float]] = defaultdict(list)
    cpl_pocas_piezas: List[float] = []
    errores_final: List[dict] = []
    llegan_final = 0
    n_analizadas = 0
    perdidas_apertura: List[dict] = []

    for pg in pgs:
        a = analisis.get(pg.registro.game_id)
        if not a:
            continue
        n_analizadas += 1
        propias = [m for m in a["moves"] if m["c"] == pg.color]
        todas.extend(propias)
        por_color[pg.color].extend(propias)
        por_estructura[a["estructura"]].append(pg)
        evals_pov = [pov(e, pg.color) for e in a["evals"]]
        for m in propias:
            por_fase[m["ph"]].append(m)
            ev0 = pov(m["e0"], pg.color)
            (con_ventaja if ev0 >= 100 else en_desventaja if ev0 <= -100 else []).append(m)
            if m["ph"] == "final":
                if m["eg"]:
                    cpl_final_tipo[m["eg"]].append(m["cpl"])
                if m["pz"] <= 10:
                    cpl_pocas_piezas.append(m["cpl"])
                if m["cls"] >= 2:
                    errores_final.append(m)
        # Conversión / defensa a nivel de partida
        if _ventaja_sostenida(evals_pov, 150):
            ventaja_total.append(pg)
        if _ventaja_sostenida([-e for e in evals_pov], 150):
            desventaja_total.append(pg)
        # Tipo de final al entrar en la fase
        for m in a["moves"]:
            if m["ph"] == "final":
                if m["eg"]:
                    final_tipos[m["eg"]].append(pg)
                llegan_final += 1
                break

    stats_fase = {f: _estadisticas_jugadas(por_fase[f]) for f in FASES}
    stats_fase["global"] = _estadisticas_jugadas(todas)

    # Conversión: de las partidas con ventaja sostenida (+1.5 durante >= 4 semijugadas), cuántas se ganaron
    conv = resumen_resultados(ventaja_total)
    defe = resumen_resultados(desventaja_total)
    conversion = {"n": conv["n"], "ganadas": conv["v"], "tasa": (conv["v"] / conv["n"]) if conv["n"] else None,
                  "puntuacion": conv["puntuacion"]}
    salvadas = {"n": defe["n"], "salvadas": defe["t"] + defe["v"],
                "tasa": ((defe["t"] + defe["v"]) / defe["n"]) if defe["n"] else None,
                "puntuacion": defe["puntuacion"]}

    # Finales por tipo
    finales_tipo: Dict[str, Dict[str, Any]] = {}
    for tipo in TIPOS_FINAL:
        lista = final_tipos.get(tipo, [])
        r = resumen_resultados(lista)
        finales_tipo[tipo] = {"n": r["n"], "puntuacion": r["puntuacion"], "v": r["v"], "t": r["t"], "d": r["d"],
                              "cpl_medio": media(cpl_final_tipo.get(tipo, []))}

    estructura = {}
    for est in ("abierta", "semiabierta", "cerrada"):
        lista = por_estructura.get(est, [])
        r = resumen_resultados(lista)
        estructura[est] = {"n": r["n"], "puntuacion": r["puntuacion"],
                           "p": (r["n"] / n_analizadas) if n_analizadas else 0.0}

    return {
        "n_analizadas": n_analizadas,
        "por_fase": stats_fase,
        "por_color": {c: _estadisticas_jugadas(por_color[c]) for c in ("w", "b")},
        "estructura": estructura,
        "con_ventaja": _estadisticas_jugadas(con_ventaja),
        "en_desventaja": _estadisticas_jugadas(en_desventaja),
        "conversion": conversion,
        "salvadas": salvadas,
        "finales": {
            "llegan_a_final": llegan_final,
            "tasa_final": (llegan_final / n_analizadas) if n_analizadas else None,
            "por_tipo": finales_tipo,
            "cpl_pocas_piezas": media(cpl_pocas_piezas),
            "errores_finales": len(errores_final),
            "errores_finales_100": tasa_por_100(len(errores_final), stats_fase["final"]["n_jugadas"]),
            "precision_final": stats_fase["final"]["precision"],
        },
    }
