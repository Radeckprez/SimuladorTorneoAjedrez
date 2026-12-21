"""Predicción de cada enfrentamiento (victoria blancas / tablas / victoria negras).

Diferencia efectiva de rating (puntos Elo, perspectiva de blancas):

    d = (R_b + aj_b) - (R_n + aj_n) + c

* R: rating compuesto en escala común (ver rating_model).
* c: ventaja de blancas calibrada con los datos.
* aj: ajustes ACOTADOS y ENCOGIDOS según el tamaño de muestra:
    forma en controles similares (residuo vs. rating), tendencia por color,
    aperturas (primer movimiento), estructura de peones, gestión del tiempo,
    calidad con motor y enfrentamientos directos.
Si un jugador no tiene datos suficientes, sus ajustes tienden a 0 (modelo de
respaldo basado en rating) y su incertidumbre aumenta.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

import numpy as np

from config import Config
from models import PerfilJugador
from rating_model import Calibracion, probabilidades_wdl, residuos_elo
from utils import acotar, encoger, esperado_elo, elo_desde_puntuacion, log

FACTOR_ELO = 694.0   # Elo aproximados por unidad de puntuación cerca de 0.5


@dataclass
class Prediccion:
    blancas: str
    negras: str
    p_blancas: float
    p_tablas: float
    p_negras: float
    esperado_blancas: float
    diff_efectiva: float
    factores: Dict[str, float]           # contribuciones en Elo (perspectiva de blancas)
    sd_elo: float
    confianza: str                       # 'alta' | 'media' | 'baja'
    puntaje_confianza: float
    n_eff_blancas: float
    n_eff_negras: float
    n_h2h: float
    modelo: str                          # 'completo' | 'respaldo_rating'
    desv_tablas: float = 0.0
    rating_medio: float = 2000.0

    @property
    def resultado_probable(self) -> str:
        m = max(self.p_blancas, self.p_tablas, self.p_negras)
        return "blancas" if m == self.p_blancas else "tablas" if m == self.p_tablas else "negras"


class ModeloEnfrentamientos:
    def __init__(self, perfiles: List[PerfilJugador], cal: Calibracion, cfg: Config) -> None:
        self.cfg, self.cal = cfg, cal
        self.perfiles = {p.id: p for p in perfiles}
        self.resid = {p.id: residuos_elo(p.juegos, cal) for p in perfiles}
        # Tasa de tablas esperada y observada por jugador (para su desviación específica)
        self.desv_tablas_jugador: Dict[str, float] = {}
        tasa_base = cal.tasa_tablas_datos
        for p in perfiles:
            g = p.rendimiento.get("global_ponderado", {})
            n = g.get("n_ponderado", 0.0) if g else 0.0
            if tasa_base is None or not n or g.get("pct_t") is None:
                self.desv_tablas_jugador[p.id] = 0.0
                continue
            obs = min(max(g["pct_t"], 0.02), 0.98)
            base = min(max(tasa_base, 0.02), 0.98)
            lo = math.log(obs / (1 - obs)) - math.log(base / (1 - base))
            self.desv_tablas_jugador[p.id] = encoger(lo, n, 20.0)
        self.z_calidad_disponible = sum(p.z_calidad is not None for p in perfiles) >= 4
        self._cache: Dict[Tuple[str, str], Prediccion] = {}

    # ---------------------------------------------------------------- ajustes
    def _forma(self, pid: str) -> float:
        r = self.resid[pid]
        return acotar(encoger(r["total"], r["n_total"], 25.0), self.cfg.tope_ajuste_forma)

    def _color(self, pid: str, color: str) -> float:
        r = self.resid[pid]
        clave = "blancas" if color == "w" else "negras"
        extra = r[clave] - r["total"]
        return acotar(encoger(extra, r[f"n_{clave}"], 20.0), self.cfg.tope_ajuste_color)

    def _aperturas(self, w: PerfilJugador, b: PerfilJugador) -> float:
        aw, ab = w.aperturas, b.aperturas
        if not aw.get("n_blancas") or not ab.get("n_negras"):
            return 0.0
        sw, sb = aw.get("puntuacion_blancas"), ab.get("puntuacion_negras")
        if sw is None or sb is None:
            return 0.0
        total = 0.0
        for c in ("e4", "d4", "otros"):
            pw = aw["clase3_blancas"][c]
            pb = ab["negras_por_primer"][c]
            if pw["n"] == 0 or pw["puntuacion"] is None:
                continue
            dev_w = encoger(pw["puntuacion"] - sw, pw["n"], 10.0)
            dev_b = encoger(pb["puntuacion"] - sb, pb["n"], 10.0) if pb["n"] and pb["puntuacion"] is not None else 0.0
            total += pw["p"] * (dev_w - dev_b)
        return acotar(FACTOR_ELO * total, self.cfg.tope_ajuste_aperturas)

    def _estructura(self, w: PerfilJugador, b: PerfilJugador) -> float:
        ew, eb = w.fases.get("estructura"), b.fases.get("estructura")
        if not ew or not eb or not w.fases.get("n_analizadas") or not b.fases.get("n_analizadas"):
            return 0.0
        total = 0.0
        pw_glob = w.rendimiento["global"]["puntuacion"]
        pb_glob = b.rendimiento["global"]["puntuacion"]
        if pw_glob is None or pb_glob is None:
            return 0.0
        for est in ("abierta", "semiabierta", "cerrada"):
            prob = (ew[est]["p"] + eb[est]["p"]) / 2     # estructura esperada: promedio de ambos jugadores
            dw = encoger(ew[est]["puntuacion"] - pw_glob, ew[est]["n"], 10.0) if ew[est]["n"] and ew[est]["puntuacion"] is not None else 0.0
            db = encoger(eb[est]["puntuacion"] - pb_glob, eb[est]["n"], 10.0) if eb[est]["n"] and eb[est]["puntuacion"] is not None else 0.0
            total += prob * (dw - db)
        return acotar(FACTOR_ELO * total, self.cfg.tope_ajuste_estructura)

    def _tiempo(self, w: PerfilJugador, b: PerfilJugador) -> float:
        pw = w.tiempo.get("penalizacion_elo_apuros", 0.0) if w.tiempo.get("disponible") else 0.0
        pb = b.tiempo.get("penalizacion_elo_apuros", 0.0) if b.tiempo.get("disponible") else 0.0
        return acotar(pb - pw, self.cfg.tope_ajuste_tiempo)

    def _calidad(self, w: PerfilJugador, b: PerfilJugador) -> float:
        if not self.z_calidad_disponible or w.z_calidad is None or b.z_calidad is None:
            return 0.0
        cw = w.n_analizadas / (w.n_analizadas + 15.0)
        cb = b.n_analizadas / (b.n_analizadas + 15.0)
        return acotar(12.0 * (w.z_calidad * cw - b.z_calidad * cb), self.cfg.tope_ajuste_calidad)

    def _h2h(self, w: PerfilJugador, b: PerfilJugador) -> Tuple[float, float]:
        """Ajuste por enfrentamientos directos en el historial (resultado vs. lo esperado)."""
        directos = [pg for pg in w.juegos if pg.rival_id == b.id]
        if not directos:
            return 0.0, 0.0
        r = residuos_elo(directos, self.cal)
        n = r["n_total"]
        return acotar(encoger(r["total"], n, 8.0), self.cfg.tope_ajuste_h2h), n

    def _sd_jugador(self, p: PerfilJugador) -> float:
        base = p.ratings.sd
        return math.sqrt(base ** 2 + (150.0 / math.sqrt(1.0 + p.n_eff)) ** 2)

    # -------------------------------------------------------------- predicción
    def predecir(self, id_blancas: str, id_negras: str) -> Prediccion:
        clave = (id_blancas, id_negras)
        if clave in self._cache:
            return self._cache[clave]
        w, b = self.perfiles[id_blancas], self.perfiles[id_negras]
        rw, rb = w.ratings.rating, b.ratings.rating
        factores = {
            "Rating base": rw - rb,
            "Ventaja de blancas": self.cal.ventaja_blancas,
            "Forma en controles similares": self._forma(w.id) - self._forma(b.id),
            "Rendimiento por color": self._color(w.id, "w") - self._color(b.id, "b"),
            "Aperturas": self._aperturas(w, b),
            "Estructura de peones": self._estructura(w, b),
            "Gestión del tiempo": self._tiempo(w, b),
            "Calidad de juego (motor)": self._calidad(w, b),
        }
        h2h, n_h2h = self._h2h(w, b)
        factores["Enfrentamientos directos"] = h2h
        diff = float(sum(factores.values()))
        medio = (rw + rb) / 2
        desv = (self.desv_tablas_jugador.get(w.id, 0.0) + self.desv_tablas_jugador.get(b.id, 0.0)) / 2
        pw, pt, pl = probabilidades_wdl(np.array([diff]), np.array([medio]), np.array([desv]), self.cal)
        sd = math.sqrt(self._sd_jugador(w) ** 2 + self._sd_jugador(b) ** 2)
        # Confianza: depende de datos efectivos de ambos y de la incertidumbre en Elo
        n_min = min(w.n_eff, b.n_eff)
        puntaje = 0.5 * min(1.0, n_min / 40.0) + 0.5 * max(0.0, 1.0 - sd / 250.0)
        confianza = "alta" if puntaje >= 0.7 else "media" if puntaje >= 0.45 else "baja"
        modelo = "completo" if (w.n_eff >= 10 and b.n_eff >= 10) else "respaldo_rating"
        pred = Prediccion(
            blancas=id_blancas, negras=id_negras, p_blancas=float(pw[0]), p_tablas=float(pt[0]),
            p_negras=float(pl[0]), esperado_blancas=float(pw[0] + pt[0] / 2), diff_efectiva=diff,
            factores=factores, sd_elo=sd, confianza=confianza, puntaje_confianza=puntaje,
            n_eff_blancas=w.n_eff, n_eff_negras=b.n_eff, n_h2h=n_h2h, modelo=modelo,
            desv_tablas=desv, rating_medio=medio)
        self._cache[clave] = pred
        return pred

    def sd_jugadores(self) -> Dict[str, float]:
        return {pid: self._sd_jugador(p) for pid, p in self.perfiles.items()}
