"""Escala común de ratings y calibración del modelo de resultados (V/T/D).

* Los ratings de Lichess, Chess.com y FIDE NO son escalas idénticas. Se
  convierten a una escala común solo cuando hay datos para estimar la
  diferencia (>= 3 participantes con ambos ratings). Si no, se marca el rating
  como 'sin calibrar' y se aumenta la incertidumbre.
* El modelo de resultados tiene dos partes calibradas con las partidas
  históricas (estimación MAP con priors declarados en config.py):
    1) Puntuación esperada de blancas: E = 1 / (1 + 10^(-(d + c) / s))
       con d = diferencia de rating, c = ventaja de blancas (Elo), s = escala.
    2) Probabilidad de tablas: logística en |d + c|/100 y rating medio.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np
from scipy.optimize import minimize

from config import Config
from models import Participante, PartidaJugador, RatingResuelto, RegistroPartida
from utils import elo_desde_puntuacion, esperado_elo, log

MIN_PARA_OFFSET = 3


# ----------------------------------------------------------------------------
# Ratings actuales por plataforma
# ----------------------------------------------------------------------------
def rating_plataforma(p: Participante, plataforma: str, cfg: Config) -> Tuple[Optional[float], bool, str]:
    """(rating, provisional, origen) de una plataforma. El Elo declarado tiene prioridad."""
    declarado = p.elo_lichess if plataforma == "lichess" else p.elo_chesscom
    if declarado:
        return float(declarado), False, "declarado"
    api = p.ratings_api.get(plataforma, {})
    objetivo_largo = cfg.duracion_estimada_objetivo >= 1500
    orden = ["classical", "rapid"] if objetivo_largo else ["rapid", "classical"]
    if plataforma == "chesscom":
        orden = ["rapid"]
    for modalidad in orden:
        v = api.get(modalidad)
        if v and v.get("rating"):
            return float(v["rating"]), bool(v.get("provisional")), f"API ({modalidad})"
    return None, False, ""


@dataclass
class EscalaRatings:
    referencia: str = "ninguna"
    offsets: Dict[str, Optional[float]] = field(default_factory=dict)
    n_offsets: Dict[str, int] = field(default_factory=dict)
    dispersion: Dict[str, Optional[float]] = field(default_factory=dict)
    advertencias: List[str] = field(default_factory=list)


def resolver_ratings(participantes: List[Participante], cfg: Config
                     ) -> Tuple[Dict[str, RatingResuelto], EscalaRatings]:
    """Calcula el rating compuesto de cada participante en una escala común."""
    datos: Dict[str, dict] = {}
    for p in participantes:
        rl = rating_plataforma(p, "lichess", cfg)
        rc = rating_plataforma(p, "chesscom", cfg)
        datos[p.id] = {"fide": float(p.elo_fide) if p.elo_fide else None, "lichess": rl, "chesscom": rc}

    escala = EscalaRatings()
    n_fide = sum(1 for d in datos.values() if d["fide"])

    def offset(destino: str, origen: str) -> Tuple[Optional[float], int, Optional[float]]:
        difs = []
        for d in datos.values():
            a = d["fide"] if destino == "fide" else d[destino][0]
            b = d[origen][0]
            if a is not None and b is not None:
                difs.append(a - b)
        if len(difs) < MIN_PARA_OFFSET:
            return None, len(difs), None
        return float(np.mean(difs)), len(difs), float(np.std(difs))

    if n_fide >= MIN_PARA_OFFSET:
        escala.referencia = "FIDE"
        for plat in ("lichess", "chesscom"):
            o, n, sd = offset("fide", plat)
            escala.offsets[plat], escala.n_offsets[plat], escala.dispersion[plat] = o, n, sd
    else:
        escala.referencia = "Lichess"
        o, n, sd = offset("lichess", "chesscom")
        escala.offsets["lichess"], escala.n_offsets["lichess"], escala.dispersion["lichess"] = 0.0, 0, None
        escala.offsets["chesscom"], escala.n_offsets["chesscom"], escala.dispersion["chesscom"] = o, n, sd
        if n_fide:
            escala.advertencias.append(
                f"Solo {n_fide} participante(s) tienen Elo FIDE (< {MIN_PARA_OFFSET}): no se puede convertir "
                "entre FIDE y las plataformas online; se usa la escala de Lichess como referencia.")

    resultado: Dict[str, RatingResuelto] = {}
    for p in participantes:
        d = datos[p.id]
        if d["fide"] and escala.referencia == "FIDE":
            resultado[p.id] = RatingResuelto(d["fide"], cfg.sd_rating_fide, "FIDE", "Elo FIDE declarado")
            continue
        piezas, pesos, notas = [], [], []
        calibrado = True
        for plat, etiqueta in (("lichess", "Lichess"), ("chesscom", "Chess.com")):
            r, prov, origen = d[plat]
            if r is None:
                continue
            off = escala.offsets.get(plat)
            if off is None:
                calibrado = False
                off = 0.0
            piezas.append(r + off)
            pesos.append(0.5 if prov else 1.0)
            notas.append(f"{etiqueta} {r:.0f} ({origen}{', provisional' if prov else ''})"
                         + (f" {off:+.0f}" if off else ""))
        if not piezas and d["fide"]:
            # FIDE existe pero no hay escala FIDE común: se usa tal cual, sin calibrar
            resultado[p.id] = RatingResuelto(
                d["fide"], cfg.sd_rating_sin_calibrar, "online_sin_calibrar", "Solo Elo FIDE; escala mezclada",
                "Escala FIDE no comparable con el resto de participantes.")
            continue
        if not piezas:
            resultado[p.id] = RatingResuelto(None, 0.0, "sin_datos", "Sin rating disponible",
                                             "No hay Elo declarado ni rating en las plataformas.")
            continue
        valor = float(np.average(piezas, weights=pesos))
        if calibrado:
            resultado[p.id] = RatingResuelto(valor, cfg.sd_rating_calibrado, "online_calibrado",
                                             "; ".join(notas) + f" -> escala {escala.referencia}")
        else:
            resultado[p.id] = RatingResuelto(
                valor, cfg.sd_rating_sin_calibrar, "online_sin_calibrar", "; ".join(notas),
                "No hay datos suficientes para convertir entre escalas de rating: mayor incertidumbre.")
    return resultado, escala


# ----------------------------------------------------------------------------
# Calibración del modelo
# ----------------------------------------------------------------------------
@dataclass
class Calibracion:
    ventaja_blancas: float
    escala: float
    tablas: Tuple[float, float, float]
    n_partidas: float
    origen: str                       # 'ajustado' | 'prior'
    tabla_fiabilidad: List[dict] = field(default_factory=list)
    tasa_tablas_datos: Optional[float] = None
    resumen: str = ""

    def esperado_blancas(self, d: float) -> float:
        """Puntuación esperada de blancas para una diferencia de rating d (blancas - negras)."""
        return esperado_elo(d + self.ventaja_blancas, self.escala)


def _datos_calibracion(registros: Sequence[RegistroPartida], cfg: Config
                       ) -> Tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    d, y, w, m = [], [], [], []
    for r in registros:
        if r.elo_blancas is None or r.elo_negras is None:
            continue
        peso = cfg.pesos_categoria.get(r.categoria, 0.0)
        if peso <= 0 or abs(r.elo_blancas - r.elo_negras) > 800:
            continue
        d.append(r.elo_blancas - r.elo_negras)
        y.append({"1-0": 1.0, "1/2-1/2": 0.5, "0-1": 0.0}[r.resultado])
        w.append(peso)
        m.append((r.elo_blancas + r.elo_negras) / 2)
    return np.array(d, float), np.array(y, float), np.array(w, float), np.array(m, float)


def _bce(y: np.ndarray, p: np.ndarray, w: np.ndarray) -> float:
    p = np.clip(p, 1e-9, 1 - 1e-9)
    return float(-(w * (y * np.log(p) + (1 - y) * np.log(1 - p))).sum())


def calibrar(registros: Sequence[RegistroPartida], cfg: Config) -> Calibracion:
    """Ajusta (c, s) y el modelo de tablas por MAP con los priors de config."""
    d, y, w, m = _datos_calibracion(registros, cfg)
    n_ef = float(w.sum())
    c0, s0 = cfg.ventaja_blancas_prior, cfg.escala_elo_prior
    a0 = np.array(cfg.prior_tablas, float)
    lam = cfg.peso_prior_calibracion

    if len(d) < cfg.min_partidas_calibracion:
        log.warning("Pocas partidas con ratings de ambos jugadores (%d < %d): se usan los parámetros "
                    "prior del modelo.", len(d), cfg.min_partidas_calibracion)
        return Calibracion(c0, s0, tuple(a0), n_ef, "prior", [], None,
                           f"Parámetros por defecto (solo {len(d)} partidas utilizables).")

    # --- Puntuación esperada -------------------------------------------------
    def perdida_e(theta: np.ndarray) -> float:
        c, r = theta
        s = s0 * math.exp(r)
        p = 1.0 / (1.0 + 10.0 ** (-(d + c) / s))
        prior = 0.5 * lam * (((c - c0) / 25.0) ** 2 + (r / 0.25) ** 2)
        return _bce(y, p, w) + prior

    ajuste = minimize(perdida_e, x0=np.array([c0, 0.0]), method="L-BFGS-B",
                      bounds=[(-50, 150), (-0.6, 0.6)])
    c_hat, s_hat = float(ajuste.x[0]), s0 * math.exp(float(ajuste.x[1]))

    # --- Tablas ---------------------------------------------------------------
    es_tabla = (y == 0.5).astype(float)
    x = np.column_stack([np.ones_like(d), np.abs(d + c_hat) / 100.0, (m - 2000.0) / 400.0])
    sig = np.array([0.7, 0.3, 0.7])

    def perdida_t(a: np.ndarray) -> float:
        p = 1.0 / (1.0 + np.exp(-(x @ a)))
        return _bce(es_tabla, p, w) + 0.5 * lam * float((((a - a0) / sig) ** 2).sum())

    aj_t = minimize(perdida_t, x0=a0.copy(), method="L-BFGS-B")
    a_hat = tuple(float(v) for v in aj_t.x)

    cal = Calibracion(c_hat, s_hat, a_hat, n_ef, "ajustado")
    cal.tasa_tablas_datos = float(np.average(es_tabla, weights=w))

    # Tabla de fiabilidad (observado vs predicho) en 10 intervalos
    pred = 1.0 / (1.0 + 10.0 ** (-(d + c_hat) / s_hat))
    bordes = np.linspace(0, 1, 11)
    for i in range(10):
        sel = (pred >= bordes[i]) & (pred < bordes[i + 1] if i < 9 else pred <= 1.0)
        if sel.sum() >= 5:
            cal.tabla_fiabilidad.append({
                "intervalo": f"{bordes[i]:.1f}-{bordes[i + 1]:.1f}", "n": int(sel.sum()),
                "predicho": float(np.average(pred[sel], weights=w[sel])),
                "observado": float(np.average(y[sel], weights=w[sel]))})
    cal.resumen = (f"Ajuste MAP con {len(d)} partidas ({n_ef:.0f} ponderadas): ventaja de blancas "
                   f"{c_hat:+.0f} Elo, escala {s_hat:.0f}.")
    log.info(cal.resumen)
    return cal


# ----------------------------------------------------------------------------
# Probabilidades V/T/D
# ----------------------------------------------------------------------------
def probabilidades_wdl(diff_efectiva: np.ndarray, rating_medio: np.ndarray,
                       desv_tablas: np.ndarray, cal: Calibracion
                       ) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Probabilidades (blancas, tablas, negras) para arrays de enfrentamientos.

    diff_efectiva: diferencia de rating total (blancas - negras) YA incluyendo la
    ventaja de color y todos los ajustes. desv_tablas: desviación (log-odds) de
    tablas específica de la pareja de jugadores.
    """
    e = 1.0 / (1.0 + 10.0 ** (-np.asarray(diff_efectiva, float) / cal.escala))
    a0, a1, a2 = cal.tablas
    lin = a0 + a1 * np.abs(diff_efectiva) / 100.0 + a2 * (np.asarray(rating_medio, float) - 2000.0) / 400.0 + desv_tablas
    t = 1.0 / (1.0 + np.exp(-lin))
    t = np.minimum(t, 1.98 * np.minimum(e, 1 - e))   # coherencia: pw, pl >= 0
    pw = e - t / 2
    pl = 1 - e - t / 2
    return pw, t, pl


# ----------------------------------------------------------------------------
# Residuos de rendimiento respecto a lo esperado
# ----------------------------------------------------------------------------
def residuos_elo(pgs: Sequence[PartidaJugador], cal: Calibracion) -> Dict[str, float]:
    """Rendimiento por encima/debajo de lo esperado (en Elo) según los ratings de cada partida.

    Devuelve claves 'total', 'blancas', 'negras' (Elo) y 'n_total', 'n_blancas',
    'n_negras' (partidas ponderadas). Solo cuentan partidas con ambos ratings.
    """
    acum = {"total": [0.0, 0.0, 0.0], "w": [0.0, 0.0, 0.0], "b": [0.0, 0.0, 0.0]}  # real, esperado, peso
    for pg in pgs:
        r = pg.registro
        if r.elo_blancas is None or r.elo_negras is None or pg.peso <= 0:
            continue
        e_blancas = cal.esperado_blancas(r.elo_blancas - r.elo_negras)
        esperado = e_blancas if pg.color == "w" else 1 - e_blancas
        for clave in ("total", pg.color):
            acum[clave][0] += pg.peso * pg.puntos
            acum[clave][1] += pg.peso * esperado
            acum[clave][2] += pg.peso
    out: Dict[str, float] = {}
    for clave, nombre in (("total", "total"), ("w", "blancas"), ("b", "negras")):
        real, esp, peso = acum[clave]
        out[f"n_{nombre}"] = peso
        out[nombre] = (cal.escala * (elo_desde_puntuacion(real / peso, 1.0) - elo_desde_puntuacion(esp / peso, 1.0))
                       ) if peso > 0 else 0.0
    return out
