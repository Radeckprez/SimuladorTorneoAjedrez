"""Calendario Round Robin a una vuelta (método del círculo) con colores equilibrados.

* N par: N-1 rondas, N/2 partidas por ronda.
* N impar: N rondas; en cada ronda un jugador descansa (bye).
* Los colores se optimizan por búsqueda local para evitar rachas largas con el
  mismo color y mantener el equilibrio blancas/negras (diferencia <= 1 cuando es posible).
"""
from __future__ import annotations

import random
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple


@dataclass
class Partido:
    ronda: int
    blancas: int
    negras: int


@dataclass
class Calendario:
    n: int
    rondas: List[List[Partido]]
    descansos: Dict[int, Optional[int]] = field(default_factory=dict)   # ronda -> jugador libre

    def partidos(self) -> List[Partido]:
        return [m for r in self.rondas for m in r]

    def secuencias_color(self) -> Dict[int, str]:
        """Secuencia de colores ('B'/'N') de cada jugador en orden de rondas."""
        seq: Dict[int, List[str]] = {i: [] for i in range(self.n)}
        for r in self.rondas:
            for m in r:
                seq[m.blancas].append("B")
                seq[m.negras].append("N")
        return {i: "".join(s) for i, s in seq.items()}


def _racha_max(s: str) -> int:
    mejor = actual = 0
    previo = ""
    for c in s:
        actual = actual + 1 if c == previo else 1
        previo = c
        mejor = max(mejor, actual)
    return mejor


def _penalizacion(secuencias: Dict[int, str]) -> float:
    total = 0.0
    for s in secuencias.values():
        # rachas > 2 se penalizan fuertemente; rachas de 2 levemente
        racha = 1
        for i in range(1, len(s) + 1):
            if i < len(s) and s[i] == s[i - 1]:
                racha += 1
            else:
                if racha > 2:
                    total += 50 * (racha - 2)
                elif racha == 2:
                    total += 1
                racha = 1
        desbalance = abs(s.count("B") - s.count("N"))
        total += 10 * max(0, desbalance - 1)
    return total


def generar_calendario(n: int, semilla: int = 0, intentos: int = 40) -> Calendario:
    """Genera el calendario para n jugadores (índices 0..n-1)."""
    if n < 2:
        raise ValueError("Se necesitan al menos 2 jugadores.")
    jugadores: List[Optional[int]] = list(range(n))
    if n % 2:
        jugadores.append(None)          # None = descanso
    m = len(jugadores)
    rondas: List[List[Partido]] = []
    descansos: Dict[int, Optional[int]] = {}
    rot = jugadores[:]
    for r in range(m - 1):
        partidos: List[Partido] = []
        libre: Optional[int] = None
        for i in range(m // 2):
            a, b = rot[i], rot[m - 1 - i]
            if a is None or b is None:
                libre = b if a is None else a
                continue
            # orientación inicial tipo Berger: alterna por ronda y por tablero
            blancas, negras = (a, b) if (r + i) % 2 == 0 else (b, a)
            partidos.append(Partido(r + 1, blancas, negras))
        rondas.append(partidos)
        descansos[r + 1] = libre
        rot = [rot[0]] + [rot[-1]] + rot[1:-1]
    cal = Calendario(n, rondas, descansos)
    return _optimizar_colores(cal, semilla, intentos)


def _optimizar_colores(cal: Calendario, semilla: int, intentos: int) -> Calendario:
    rng = random.Random(semilla)
    partidos = cal.partidos()

    def evaluar() -> float:
        return _penalizacion(cal.secuencias_color())

    def descenso() -> float:
        mejor = evaluar()
        mejoro = True
        while mejoro:
            mejoro = False
            for p in partidos:
                p.blancas, p.negras = p.negras, p.blancas
                nuevo = evaluar()
                if nuevo < mejor - 1e-9:
                    mejor, mejoro = nuevo, True
                else:
                    p.blancas, p.negras = p.negras, p.blancas
        return mejor

    mejor_val = descenso()
    mejor_estado = [(p.blancas, p.negras) for p in partidos]
    for _ in range(intentos):
        if mejor_val == 0:
            break
        for p in rng.sample(partidos, max(1, len(partidos) // 4)):
            p.blancas, p.negras = p.negras, p.blancas
        val = descenso()
        if val < mejor_val:
            mejor_val = val
            mejor_estado = [(p.blancas, p.negras) for p in partidos]
    for p, (b, n) in zip(partidos, mejor_estado):
        p.blancas, p.negras = b, n
    return cal


def resumen_colores(cal: Calendario) -> Dict[int, Dict[str, object]]:
    """Por jugador: secuencia, nº de blancas/negras y racha máxima."""
    out = {}
    for i, s in cal.secuencias_color().items():
        out[i] = {"secuencia": s, "blancas": s.count("B"), "negras": s.count("N"), "racha_max": _racha_max(s)}
    return out
