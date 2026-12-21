"""Simulación Monte Carlo del torneo Round Robin.

En cada simulación:
 1. Cada jugador recibe un ruido de rating N(0, sd_i) COMPARTIDO por todas sus
    partidas (propaga la incertidumbre del rating al resultado del torneo).
 2. Se recalculan las probabilidades V/T/D de cada partida y se sortea el resultado.
 3. Se suman puntos (1 / 0.5 / 0) y se aplican los desempates configurados.
Todo está vectorizado con numpy y se procesa por lotes para limitar la memoria.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np

from rating_model import Calibracion, probabilidades_wdl
from tournament_scheduler import Calendario
from utils import Progreso

EPS = 1e-9


@dataclass
class ResultadoMonteCarlo:
    n_sim: int
    ids: List[str]
    tabla: List[Dict[str, float]]                 # una fila por jugador
    matriz_posiciones: np.ndarray                 # [jugador, posición] probabilidades
    evolucion_rank: np.ndarray                    # [ronda, jugador] posición media tras cada ronda
    distribucion_puntos: List[np.ndarray]         # puntos finales por jugador (todas las simulaciones)
    desempates: Tuple[str, ...]
    top_k: int
    resultados_partidos: np.ndarray               # [partido, 3] frecuencia simulada (B, T, N)


def _ordenar_grupo(grupo: List[int], criterios: Sequence[str], s: int,
                   crit: Dict[str, np.ndarray], R: np.ndarray, azar: np.ndarray) -> List[int]:
    """Ordena un grupo empatado aplicando los criterios en cadena (recursivo)."""
    if len(grupo) <= 1:
        return list(grupo)
    if not criterios:
        return sorted(grupo, key=lambda i: -azar[s, i])          # sorteo
    c, resto = criterios[0], criterios[1:]
    if c == "sorteo":
        return sorted(grupo, key=lambda i: -azar[s, i])
    if c == "resultado_particular":
        sub = R[s][np.ix_(grupo, grupo)]
        valores = {i: float(sub[k].sum()) for k, i in enumerate(grupo)}
    else:
        valores = {i: float(crit[c][s, i]) for i in grupo}
    orden = sorted(grupo, key=lambda i: -valores[i])
    salida: List[int] = []
    k = 0
    while k < len(orden):
        j = k + 1
        while j < len(orden) and abs(valores[orden[j]] - valores[orden[k]]) < EPS:
            j += 1
        salida.extend(_ordenar_grupo(orden[k:j], resto, s, crit, R, azar))
        k = j
    return salida


def simular_torneo(cal: Calendario, predicciones: Dict[Tuple[int, int], object], sd_elo: np.ndarray,
                   calibracion: Calibracion, ids: List[str], n_sim: int, semilla: int,
                   desempates: Sequence[str], top_k: int = 4, lote: int = 5000) -> ResultadoMonteCarlo:
    """Ejecuta la simulación.

    predicciones: {(blancas, negras): Prediccion} con los datos base de cada partida.
    """
    N = cal.n
    partidos = cal.partidos()
    M = len(partidos)
    iw = np.array([p.blancas for p in partidos])
    ib = np.array([p.negras for p in partidos])
    ronda = np.array([p.ronda for p in partidos])
    n_rondas = max(ronda)
    diff0 = np.array([predicciones[(p.blancas, p.negras)].diff_efectiva for p in partidos])
    medio = np.array([predicciones[(p.blancas, p.negras)].rating_medio for p in partidos])
    desv = np.array([predicciones[(p.blancas, p.negras)].desv_tablas for p in partidos])
    sd = np.asarray(sd_elo, float)
    top_k = min(top_k, N)

    Wm = np.zeros((M, N)); Wm[np.arange(M), iw] = 1.0     # indicador de blancas
    Bm = np.zeros((M, N)); Bm[np.arange(M), ib] = 1.0     # indicador de negras

    rng = np.random.default_rng(semilla)
    pos_todas = np.zeros((n_sim, N), dtype=np.int16)
    pts_todas = np.zeros((n_sim, N), dtype=np.float32)
    suma_rank = np.zeros((n_rondas, N))
    frec_resultados = np.zeros((M, 3))
    hecho = 0
    with Progreso(n_sim, "Simulando torneo") as barra:
        while hecho < n_sim:
            S = min(lote, n_sim - hecho)
            ruido = rng.normal(0.0, 1.0, size=(S, N)) * sd
            diff = diff0[None, :] + ruido[:, iw] - ruido[:, ib]
            pw, pt, pl = probabilidades_wdl(diff, np.broadcast_to(medio, diff.shape),
                                            np.broadcast_to(desv, diff.shape), calibracion)
            u = rng.random((S, M))
            gana_b = u < pw
            tabla = (~gana_b) & (u < pw + pt)
            pts_b = np.where(gana_b, 1.0, np.where(tabla, 0.5, 0.0))     # puntos de blancas
            pts_n = 1.0 - pts_b
            frec_resultados += np.stack([gana_b.sum(0), tabla.sum(0), (~gana_b & ~tabla).sum(0)], axis=1)

            P = pts_b @ Wm + pts_n @ Bm                                   # puntos totales [S, N]
            crit: Dict[str, np.ndarray] = {}
            if "sonneborn_berger" in desempates:
                crit["sonneborn_berger"] = (pts_b * P[:, ib]) @ Wm + (pts_n * P[:, iw]) @ Bm
            if "buchholz" in desempates:
                crit["buchholz"] = P[:, ib] @ Wm + P[:, iw] @ Bm
            if "victorias" in desempates:
                crit["victorias"] = (pts_b == 1.0).astype(float) @ Wm + (pts_n == 1.0).astype(float) @ Bm
            if "victorias_negras" in desempates:
                crit["victorias_negras"] = (pts_n == 1.0).astype(float) @ Bm
            R = np.zeros((S, N, N))
            if "resultado_particular" in desempates:
                R[:, iw, ib] = pts_b
                R[:, ib, iw] = pts_n
            azar = rng.random((S, N))

            # Clasificación final de cada simulación
            for s in range(S):
                fila = P[s]
                orden_pts = sorted(range(N), key=lambda i: -fila[i])
                final: List[int] = []
                k = 0
                while k < N:
                    j = k + 1
                    while j < N and abs(fila[orden_pts[j]] - fila[orden_pts[k]]) < EPS:
                        j += 1
                    final.extend(_ordenar_grupo(orden_pts[k:j], desempates, s, crit, R, azar))
                    k = j
                for posicion, jugador in enumerate(final, start=1):
                    pos_todas[hecho + s, jugador] = posicion
            pts_todas[hecho:hecho + S] = P

            # Evolución de la clasificación (posición media por puntos tras cada ronda)
            acum = np.zeros((S, N))
            for r in range(1, n_rondas + 1):
                sel = np.where(ronda == r)[0]
                acum += pts_b[:, sel] @ Wm[sel] + pts_n[:, sel] @ Bm[sel]
                mejores = (acum[:, None, :] > acum[:, :, None]).sum(axis=2)      # cuántos tienen más puntos
                iguales = (np.abs(acum[:, None, :] - acum[:, :, None]) < EPS).sum(axis=2) - 1
                suma_rank[r - 1] += (1 + mejores + iguales / 2.0).sum(axis=0)
            hecho += S
            barra.update(S)

    matriz = np.zeros((N, N))
    for pos in range(1, N + 1):
        matriz[:, pos - 1] = (pos_todas == pos).mean(axis=0)
    tabla_res = []
    for i in range(N):
        pts = pts_todas[:, i]
        pos = pos_todas[:, i]
        tabla_res.append({
            "id": ids[i],
            "p_primero": float((pos == 1).mean()),
            "p_top2": float((pos <= 2).mean()),
            "p_top4": float((pos <= top_k).mean()),
            "p_ultimo": float((pos == N).mean()),
            "puntos_esperados": float(pts.mean()),
            "puntos_min": float(pts.min()),
            "puntos_max": float(pts.max()),
            "puntos_p10": float(np.percentile(pts, 10)),
            "puntos_p90": float(np.percentile(pts, 90)),
            "posicion_media": float(pos.mean()),
            "posicion_mediana": float(np.median(pos)),
        })
    return ResultadoMonteCarlo(
        n_sim=n_sim, ids=list(ids), tabla=tabla_res, matriz_posiciones=matriz,
        evolucion_rank=suma_rank / n_sim, distribucion_puntos=[pts_todas[:, i].copy() for i in range(N)],
        desempates=tuple(desempates), top_k=top_k, resultados_partidos=frec_resultados / n_sim)
