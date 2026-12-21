"""Funciones estadísticas pequeñas compartidas por los analizadores."""
from __future__ import annotations

import math
import statistics
from typing import Any, Dict, Iterable, List, Optional, Sequence

from models import PartidaJugador


def resumen_resultados(pgs: Sequence[PartidaJugador], ponderar: bool = False) -> Dict[str, Any]:
    """Victorias/tablas/derrotas y puntuación de un conjunto de partidas."""
    v = t = d = 0
    pts = peso_total = 0.0
    for pg in pgs:
        p = pg.puntos
        v += p == 1.0
        t += p == 0.5
        d += p == 0.0
        w = pg.peso if ponderar else 1.0
        pts += w * p
        peso_total += w
    n = len(pgs)
    return {
        "n": n, "v": int(v), "t": int(t), "d": int(d),
        "pct_v": v / n if n else None, "pct_t": t / n if n else None, "pct_d": d / n if n else None,
        "puntuacion": (pts / peso_total) if peso_total > 0 else None,
        "n_ponderado": peso_total,
    }


def media(valores: Iterable[Optional[float]]) -> Optional[float]:
    v = [x for x in valores if x is not None]
    return sum(v) / len(v) if v else None


def mediana(valores: Iterable[Optional[float]]) -> Optional[float]:
    v = [x for x in valores if x is not None]
    return float(statistics.median(v)) if v else None


def desviacion(valores: Iterable[Optional[float]]) -> Optional[float]:
    v = [x for x in valores if x is not None]
    return float(statistics.pstdev(v)) if len(v) >= 2 else None


def tasa_por_100(cuenta: float, jugadas: float) -> Optional[float]:
    return 100.0 * cuenta / jugadas if jugadas > 0 else None


def suavizada(exitos: float, n: float, prior: float = 0.5, k: float = 10.0) -> float:
    """Proporción suavizada hacia 'prior' con k pseudo-observaciones."""
    return (exitos + prior * k) / (n + k)


def pov(eval_blancas: float, color: str) -> float:
    """Evaluación desde el punto de vista del jugador."""
    return eval_blancas if color == "w" else -eval_blancas


def zscores(valores: Dict[str, Optional[float]]) -> Dict[str, Optional[float]]:
    """z-score de cada valor respecto al grupo (None si no hay dispersión o datos)."""
    v = [x for x in valores.values() if x is not None]
    if len(v) < 2:
        return {k: None for k in valores}
    mu = sum(v) / len(v)
    sd = math.sqrt(sum((x - mu) ** 2 for x in v) / len(v))
    if sd < 1e-12:
        return {k: (0.0 if x is not None else None) for k, x in valores.items()}
    return {k: ((x - mu) / sd if x is not None else None) for k, x in valores.items()}
