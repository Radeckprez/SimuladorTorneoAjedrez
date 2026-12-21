"""Análisis del repertorio de aperturas de un jugador.

Usa los nombres de apertura de los encabezados PGN (Lichess: 'Opening'; Chess.com:
derivado de 'ECOUrl'). Si una partida no trae nombre, se describe por sus
primeras jugadas, sin inventar un nombre.
"""
from __future__ import annotations

import math
from collections import Counter, defaultdict
from typing import Any, Dict, List, Optional, Sequence

from chess_utils import etiqueta_primer_movimiento, san_inicial, texto_jugadas
from models import PartidaJugador
from stats_helpers import media, mediana, pov, resumen_resultados

# Palabras que cierran el nombre "familia" en nombres sin ':' (estilo Chess.com)
_CIERRE_FAMILIA = {"Defense", "Defence", "Opening", "Game", "Gambit", "Attack", "System", "Countergambit"}
PRIMEROS = ("e4", "d4", "c4", "Nf3", "otros")


def familia_apertura(nombre: str) -> str:
    """Nombre de la familia de apertura ('Sicilian Defense: Najdorf' -> 'Sicilian Defense')."""
    if not nombre:
        return ""
    base = nombre.split(":")[0].strip().replace("'", "").replace("\u2019", "")
    palabras = base.split()
    if ":" not in nombre:
        for i, p in enumerate(palabras):
            if p in _CIERRE_FAMILIA:
                palabras = palabras[:i + 1]
                break
    return " ".join(palabras)


def clase3(primer: str) -> str:
    return primer if primer in ("e4", "d4") else "otros"


def _eval20(pg: PartidaJugador, analisis: Optional[dict]) -> Optional[float]:
    """Evaluación (cp, punto de vista del jugador) tras 20 semijugadas."""
    if not analisis:
        return None
    evals = analisis["evals"]
    ev = evals[min(20, len(evals) - 1)]
    return max(-1000, min(1000, pov(ev, pg.color)))


def _nombre_partida(pg: PartidaJugador) -> str:
    fam = familia_apertura(pg.registro.apertura)
    if fam:
        return fam
    san = san_inicial(pg.registro.movimientos_uci, 6)
    return f"Sin nombre ({texto_jugadas(san)})"


def _agrupar(pgs: Sequence[PartidaJugador], analisis: Dict[str, dict], total: int) -> List[Dict[str, Any]]:
    grupos: Dict[str, List[PartidaJugador]] = defaultdict(list)
    for pg in pgs:
        grupos[_nombre_partida(pg)].append(pg)
    filas = []
    for nombre, lista in grupos.items():
        res = resumen_resultados(lista)
        evs = [_eval20(pg, analisis.get(pg.registro.game_id)) for pg in lista]
        errores = 0
        cpl_ap: List[float] = []
        con_analisis = 0
        for pg in lista:
            a = analisis.get(pg.registro.game_id)
            if not a:
                continue
            con_analisis += 1
            for m in a["moves"]:
                if m["c"] == pg.color and m["ph"] == "apertura":
                    cpl_ap.append(m["cpl"])
                    errores += m["cls"] >= 2
        ecos = Counter(pg.registro.eco for pg in lista if pg.registro.eco)
        filas.append({
            "nombre": nombre, "eco": ecos.most_common(1)[0][0] if ecos else "",
            "n": res["n"], "p": res["n"] / total if total else 0.0, "puntuacion": res["puntuacion"],
            "v": res["v"], "t": res["t"], "d": res["d"],
            "eval20": media(evs), "n_eval": sum(1 for e in evs if e is not None),
            "errores_apertura": errores, "partidas_analizadas": con_analisis,
            "errores_por_partida": (errores / con_analisis) if con_analisis else None,
            "cpl_apertura": media(cpl_ap),
        })
    filas.sort(key=lambda f: -f["n"])
    return filas


def _profundidad(pgs: Sequence[PartidaJugador], max_plies: int = 40, minimo: int = 3) -> Dict[str, Any]:
    """Profundidad media (en semijugadas) hasta la que el jugador repite línea.

    Para cada partida se busca la mayor secuencia inicial compartida con al menos
    'minimo' partidas (incluida ella). Es un indicador indirecto de repertorio
    estable, NO una medida directa de preparación teórica.
    """
    if len(pgs) < 5:
        return {"media_plies": None, "mediana_plies": None, "n": len(pgs)}
    contador: Counter = Counter()
    claves: List[List[int]] = []
    for pg in pgs:
        acum = ""
        lista = []
        for u in pg.registro.movimientos_uci[:max_plies]:
            acum += u + " "
            h = hash(acum)
            contador[h] += 1
            lista.append(h)
        claves.append(lista)
    profundidades = []
    for lista in claves:
        d = 0
        for i, h in enumerate(lista):
            if contador[h] >= minimo:
                d = i + 1
            else:
                break
        profundidades.append(d)
    return {"media_plies": media(profundidades), "mediana_plies": mediana(profundidades), "n": len(pgs)}


def _diversidad(filas: List[Dict[str, Any]]) -> Optional[float]:
    """Entropía normalizada del repertorio (0 = una sola línea, 1 = muy variado)."""
    total = sum(f["n"] for f in filas)
    if total == 0 or len(filas) < 2:
        return 0.0 if total else None
    h = -sum((f["n"] / total) * math.log(f["n"] / total) for f in filas)
    return h / math.log(len(filas))


def analizar_aperturas(pgs: Sequence[PartidaJugador], analisis: Dict[str, dict]) -> Dict[str, Any]:
    blancas = [pg for pg in pgs if pg.color == "w"]
    negras = [pg for pg in pgs if pg.color == "b"]
    res_b, res_n = resumen_resultados(blancas), resumen_resultados(negras)

    # Primer movimiento de blancas (como blancas) y rendimiento de negras frente a cada uno
    primeros_blancas: Dict[str, Dict[str, Any]] = {}
    c3_blancas: Dict[str, Dict[str, Any]] = {}
    for etiqueta in PRIMEROS:
        sel = [pg for pg in blancas if etiqueta_primer_movimiento(pg.registro.movimientos_uci) == etiqueta]
        r = resumen_resultados(sel)
        primeros_blancas[etiqueta] = {"n": r["n"], "p": r["n"] / len(blancas) if blancas else 0.0,
                                       "puntuacion": r["puntuacion"]}
    for c in ("e4", "d4", "otros"):
        sel = [pg for pg in blancas if clase3(etiqueta_primer_movimiento(pg.registro.movimientos_uci)) == c]
        r = resumen_resultados(sel)
        c3_blancas[c] = {"n": r["n"], "p": r["n"] / len(blancas) if blancas else 0.0, "puntuacion": r["puntuacion"]}

    negras_por_primer: Dict[str, Dict[str, Any]] = {}
    negras_vs: Dict[str, List[Dict[str, Any]]] = {}
    for c in ("e4", "d4", "otros"):
        sel = [pg for pg in negras if clase3(etiqueta_primer_movimiento(pg.registro.movimientos_uci)) == c]
        r = resumen_resultados(sel)
        negras_por_primer[c] = {"n": r["n"], "p": r["n"] / len(negras) if negras else 0.0, "puntuacion": r["puntuacion"]}
        negras_vs[c] = _agrupar(sel, analisis, len(sel))[:6]

    filas_blancas = _agrupar(blancas, analisis, len(blancas))
    filas_negras = _agrupar(negras, analisis, len(negras))

    # Variantes en las que suele quedar inferior (mínimo 3 partidas)
    inferiores = []
    for lado, filas in (("blancas", filas_blancas), ("negras", filas_negras)):
        for f in filas:
            if f["n"] < 3:
                continue
            if f["n_eval"] >= 3 and f["eval20"] is not None and f["eval20"] <= -40:
                inferiores.append({"lado": lado, "nombre": f["nombre"], "n": f["n"],
                                   "eval20": f["eval20"], "puntuacion": f["puntuacion"], "criterio": "evaluación"})
            elif f["n_eval"] < 3 and f["puntuacion"] is not None and f["puntuacion"] <= 0.35:
                inferiores.append({"lado": lado, "nombre": f["nombre"], "n": f["n"],
                                   "eval20": None, "puntuacion": f["puntuacion"], "criterio": "resultados"})
    errores = sorted(
        [{"lado": lado, **{k: f[k] for k in ("nombre", "n", "errores_apertura", "errores_por_partida", "cpl_apertura")}}
         for lado, filas in (("blancas", filas_blancas), ("negras", filas_negras))
         for f in filas if f["errores_apertura"] >= 2 and f["partidas_analizadas"] >= 3],
        key=lambda x: -(x["errores_por_partida"] or 0))[:6]

    evs_b = [_eval20(pg, analisis.get(pg.registro.game_id)) for pg in blancas]
    evs_n = [_eval20(pg, analisis.get(pg.registro.game_id)) for pg in negras]
    return {
        "n_blancas": len(blancas), "n_negras": len(negras),
        "puntuacion_blancas": res_b["puntuacion"], "puntuacion_negras": res_n["puntuacion"],
        "primer_movimiento_blancas": primeros_blancas, "clase3_blancas": c3_blancas,
        "negras_por_primer": negras_por_primer, "negras_vs": negras_vs,
        "blancas": filas_blancas[:8], "negras_todas": filas_negras[:8],
        "inferiores": inferiores, "errores_apertura": errores,
        "profundidad": {"blancas": _profundidad(blancas), "negras": _profundidad(negras)},
        "diversidad": {"blancas": _diversidad(filas_blancas), "negras": _diversidad(filas_negras)},
        "eval20_medio": {"blancas": media(evs_b), "negras": media(evs_n)},
    }
