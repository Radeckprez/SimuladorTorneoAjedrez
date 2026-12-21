"""Funciones auxiliares de ajedrez basadas en python-chess."""
from __future__ import annotations

import math
from typing import List, Optional

import chess

VALORES = {chess.PAWN: 1, chess.KNIGHT: 3, chess.BISHOP: 3, chess.ROOK: 5, chess.QUEEN: 9}
FASES = ("apertura", "medio_juego", "final")
TIPOS_FINAL = ("peones", "torres", "piezas_menores", "damas", "mixto")


def material(tablero: chess.Board) -> int:
    """Balance de material (blancas - negras) con valores 1/3/3/5/9."""
    total = 0
    for tipo, v in VALORES.items():
        total += v * (len(tablero.pieces(tipo, chess.WHITE)) - len(tablero.pieces(tipo, chess.BLACK)))
    return total


def material_no_peones(tablero: chess.Board) -> int:
    """Suma del material de piezas (sin peones ni reyes) de ambos bandos."""
    total = 0
    for tipo in (chess.KNIGHT, chess.BISHOP, chess.ROOK, chess.QUEEN):
        total += VALORES[tipo] * (len(tablero.pieces(tipo, chess.WHITE)) + len(tablero.pieces(tipo, chess.BLACK)))
    return total


def num_piezas(tablero: chess.Board) -> int:
    return chess.popcount(tablero.occupied)


def num_damas(tablero: chess.Board) -> int:
    return len(tablero.pieces(chess.QUEEN, chess.WHITE)) + len(tablero.pieces(chess.QUEEN, chess.BLACK))


def fase(tablero: chess.Board, umbral_final: int = 26, fin_apertura: int = 12) -> str:
    """Clasifica la posición en 'apertura', 'medio_juego' o 'final'.

    Final: material de piezas total <= umbral_final. Apertura: hasta la jugada
    'fin_apertura' si todavía no se está en final. El resto es medio juego.
    """
    if material_no_peones(tablero) <= umbral_final:
        return "final"
    if tablero.fullmove_number <= fin_apertura:
        return "apertura"
    return "medio_juego"


def tipo_final(tablero: chess.Board) -> str:
    """Tipo de final según las piezas que quedan (además de reyes y peones)."""
    caballos = sum(len(tablero.pieces(chess.KNIGHT, c)) for c in (chess.WHITE, chess.BLACK))
    alfiles = sum(len(tablero.pieces(chess.BISHOP, c)) for c in (chess.WHITE, chess.BLACK))
    torres = sum(len(tablero.pieces(chess.ROOK, c)) for c in (chess.WHITE, chess.BLACK))
    damas = num_damas(tablero)
    if caballos + alfiles + torres + damas == 0:
        return "peones"
    if damas == 0 and caballos + alfiles == 0:
        return "torres"
    if damas == 0 and torres == 0:
        return "piezas_menores"
    if torres == 0 and caballos + alfiles == 0:
        return "damas"
    return "mixto"


def estructura(tablero: chess.Board) -> str:
    """Clasifica la estructura de peones: 'abierta', 'semiabierta' o 'cerrada'.

    Heurística: se cuentan los pares de peones bloqueados frente a frente y el
    total de peones. Pocos peones o casi ningún bloqueo = abierta; muchos
    bloqueos con muchos peones = cerrada.
    """
    peones_b = tablero.pieces(chess.PAWN, chess.WHITE)
    peones_n = tablero.pieces(chess.PAWN, chess.BLACK)
    bloqueados = sum(1 for sq in peones_b if (sq + 8) in peones_n)
    total = len(peones_b) + len(peones_n)
    if total <= 12 or bloqueados <= 1:
        return "abierta"
    if bloqueados >= 3:
        return "cerrada"
    return "semiabierta"


def tablero_desde_uci(jugadas_uci: List[str], n: Optional[int] = None) -> chess.Board:
    tablero = chess.Board()
    for u in (jugadas_uci if n is None else jugadas_uci[:n]):
        tablero.push_uci(u)
    return tablero


def san_inicial(jugadas_uci: List[str], n: int) -> List[str]:
    """SAN de las primeras n semijugadas."""
    tablero = chess.Board()
    out: List[str] = []
    for u in jugadas_uci[:n]:
        mv = chess.Move.from_uci(u)
        out.append(tablero.san(mv))
        tablero.push(mv)
    return out


def texto_jugadas(san: List[str]) -> str:
    """['e4','e5','Nf3'] -> '1.e4 e5 2.Nf3'."""
    partes = []
    for i, s in enumerate(san):
        partes.append(f"{i // 2 + 1}.{s}" if i % 2 == 0 else s)
    return " ".join(partes)


def etiqueta_primer_movimiento(jugadas_uci: List[str]) -> str:
    """Primer movimiento de blancas como etiqueta: 'e4', 'd4', 'c4', 'Nf3' u 'otros'."""
    if not jugadas_uci:
        return "otros"
    mapa = {"e2e4": "e4", "d2d4": "d4", "c2c4": "c4", "g1f3": "Nf3"}
    return mapa.get(jugadas_uci[0], "otros")


def winpct(cp: float) -> float:
    """Probabilidad de ganar (0-100) a partir de centipeones, con la curva logística
    publicada por Lichess (se usa solo como transformación, no como precisión oficial)."""
    return 50.0 + 50.0 * (2.0 / (1.0 + math.exp(-0.00368208 * cp)) - 1.0)


def precision_jugada(wp_antes: float, wp_despues: float) -> float:
    """Precisión estimada de una jugada (0-100) según la caída de win%.

    Estimación PROPIA basada en una fórmula pública; no es la precisión oficial
    de Chess.com ni de Lichess.
    """
    caida = max(0.0, wp_antes - wp_despues)
    return max(0.0, min(100.0, 103.1668 * math.exp(-0.04354 * caida) - 3.1669))
