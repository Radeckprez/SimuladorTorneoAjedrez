"""Análisis de partidas con Stockfish mediante python-chess.

Cada posición se evalúa UNA sola vez: la evaluación tras la jugada k es la
evaluación antes de la jugada k+1. El resultado de cada partida se guarda
comprimido en la caché (clave = id de partida + ajustes del motor), de modo que
el análisis es reanudable y no se repite.

Formato del análisis de una partida (todas las evaluaciones en centipeones,
punto de vista de las BLANCAS, recortadas a +-MATE):
    {"id", "motor", "n", "estructura", "evals": [...],
     "moves": [{"c": "w"/"b", "san", "e0", "e1", "cpl", "wl", "acc", "cls",
                "ph", "eg", "mb", "npm", "pz", "dam", "cap", "chk", "cas",
                "best", "bt", "tac"}]}
    cls: 0 correcta, 1 imprecisión, 2 error, 3 blunder
"""
from __future__ import annotations

import atexit
import os
import sys
from concurrent.futures import ProcessPoolExecutor, as_completed
from typing import Any, Dict, List, Optional, Tuple

import chess
import chess.engine

from chess_utils import (estructura, fase, material, material_no_peones, num_damas,
                         num_piezas, precision_jugada, tipo_final, winpct)
from config import Config
from data_cache import CacheDatos
from models import RegistroPartida
from utils import Cancelado, ErrorValidacion, Progreso, log

MATE = 10000


# ----------------------------------------------------------------------------
# Núcleo de análisis (se ejecuta en el proceso principal o en los trabajadores)
# ----------------------------------------------------------------------------
def _evaluar(motor: chess.engine.SimpleEngine, tablero: chess.Board,
             limite: chess.engine.Limit) -> Tuple[int, Optional[chess.Move]]:
    """Evaluación (punto de vista de blancas) y mejor jugada de una posición."""
    if tablero.is_checkmate():
        return (-MATE if tablero.turn == chess.WHITE else MATE), None
    if tablero.is_game_over():
        return 0, None
    info = motor.analyse(tablero, limite)
    puntuacion = info["score"].white().score(mate_score=MATE)
    pv = info.get("pv")
    return int(puntuacion), (pv[0] if pv else None)


def analizar_partida(motor: chess.engine.SimpleEngine, jugadas_uci: List[str],
                     limite: chess.engine.Limit, ajustes: Dict[str, Any]) -> Dict[str, Any]:
    """Analiza una partida completa y devuelve el diccionario de resultados."""
    tablero = chess.Board()
    evals: List[int] = []
    mejores: List[Optional[chess.Move]] = []
    filas: List[Dict[str, Any]] = []
    estructura_partida: Optional[str] = None

    # 1) Evaluaciones antes de cada jugada y datos de la jugada real
    for k, uci in enumerate(jugadas_uci):
        ev, mejor = _evaluar(motor, tablero, limite)
        evals.append(ev)
        mejores.append(mejor)
        mv = chess.Move.from_uci(uci)
        color = "w" if tablero.turn == chess.WHITE else "b"
        fila: Dict[str, Any] = {
            "c": color,
            "san": tablero.san(mv),
            "ph": fase(tablero, ajustes["umbral_final_npm"], ajustes["fin_apertura_jugada"]),
            "cap": tablero.is_capture(mv),
            "chk": tablero.gives_check(mv),
            "cas": ("K" if tablero.is_kingside_castling(mv) else "Q") if tablero.is_castling(mv) else None,
        }
        if mejor is not None and mejor != mv:
            fila["best"] = tablero.san(mejor)
            fila["bt"] = bool(tablero.is_capture(mejor) or tablero.gives_check(mejor))
        else:
            fila["best"] = None
            fila["bt"] = False
        tablero.push(mv)
        fila["eg"] = tipo_final(tablero) if fila["ph"] == "final" else None
        fila["mb"] = material(tablero)
        fila["npm"] = material_no_peones(tablero)
        fila["pz"] = num_piezas(tablero)
        fila["dam"] = num_damas(tablero)
        filas.append(fila)
        if k + 1 == 20:
            estructura_partida = estructura(tablero)
    ev_final, _ = _evaluar(motor, tablero, limite)
    evals.append(ev_final)
    if estructura_partida is None:
        estructura_partida = estructura(tablero)

    # 2) Pérdidas por jugada, clasificación y errores tácticos
    clip = ajustes["clip_cp"]
    u_imp, u_err, u_blu = ajustes["umbral_imprecision"], ajustes["umbral_error"], ajustes["umbral_blunder"]
    for k, fila in enumerate(filas):
        signo = 1 if fila["c"] == "w" else -1
        e0, e1 = evals[k], evals[k + 1]
        fila["e0"], fila["e1"] = e0, e1
        a = max(-clip, min(clip, signo * e0))
        b = max(-clip, min(clip, signo * e1))
        jugada_motor = fila["best"] is None
        fila["cpl"] = 0 if jugada_motor else max(0, a - b)
        wp_a, wp_b = winpct(signo * e0), winpct(signo * e1)
        fila["wl"] = 0.0 if jugada_motor else max(0.0, wp_a - wp_b)
        fila["acc"] = 100.0 if jugada_motor else precision_jugada(wp_a, wp_b)
        wl = fila["wl"]
        fila["cls"] = 3 if wl >= u_blu else 2 if wl >= u_err else 1 if wl >= u_imp else 0
        # Error táctico: error/blunder en el que el motor tenía una captura o jaque,
        # o tras el cual el rival gana >= 2 puntos de material en su respuesta.
        pierde_material = False
        if k + 1 < len(filas):
            mb_antes = filas[k - 1]["mb"] if k > 0 else 0
            mb_resp = filas[k + 1]["mb"]
            pierde_material = signo * (mb_antes - mb_resp) >= 2
        fila["tac"] = bool(fila["cls"] >= 2 and (fila["bt"] or pierde_material))

    return {"n": len(filas), "estructura": estructura_partida, "evals": evals, "moves": filas,
            "ajustes": {k: ajustes[k] for k in ("profundidad", "tiempo")}}


# ----------------------------------------------------------------------------
# Trabajadores (multiproceso)
# ----------------------------------------------------------------------------
_MOTOR: Optional[chess.engine.SimpleEngine] = None


def _abrir_motor(ruta: str, hilos: int, hash_mb: int) -> chess.engine.SimpleEngine:
    popen_args = {}
    if sys.platform == "win32" and (getattr(sys, "frozen", False) or os.environ.get("TORNEO_GUI")):
        popen_args["creationflags"] = 0x08000000   # CREATE_NO_WINDOW: sin consola emergente en la GUI
    motor = chess.engine.SimpleEngine.popen_uci(ruta, **popen_args)
    opciones = {}
    if "Threads" in motor.options:
        opciones["Threads"] = max(1, hilos)
    if "Hash" in motor.options:
        opciones["Hash"] = max(16, hash_mb)
    if opciones:
        motor.configure(opciones)
    return motor


def _cerrar_motor(motor: Optional[chess.engine.SimpleEngine]) -> None:
    """Cierra Stockfish sin esperar una salida ordenada (evita cuelgues al terminar).

    Todos los resultados ya están guardados en la caché, así que cerrar de forma
    forzada es seguro.
    """
    if motor is None:
        return
    try:
        motor.close()
    except Exception as exc:  # el motor ya terminó o el transporte está roto
        log.debug("Cierre del motor: %s", exc)


def _iniciar_trabajador(ruta: str, hilos: int, hash_mb: int) -> None:
    global _MOTOR
    _MOTOR = _abrir_motor(ruta, hilos, hash_mb)
    atexit.register(_cerrar_motor, _MOTOR)     # nunca dejar Stockfish abierto al terminar el trabajador


def _tarea(args: Tuple[str, List[str], Dict[str, Any]]) -> Tuple[str, Optional[Dict[str, Any]], Optional[str]]:
    game_id, jugadas, ajustes = args
    try:
        limite = chess.engine.Limit(depth=ajustes["profundidad"], time=ajustes["tiempo"])
        res = analizar_partida(_MOTOR, jugadas, limite, ajustes)  # type: ignore[arg-type]
        res["id"] = game_id
        res["motor"] = _MOTOR.id.get("name", "desconocido")  # type: ignore[union-attr]
        return game_id, res, None
    except Exception as exc:  # una partida problemática no debe detener todo el lote
        return game_id, None, f"{type(exc).__name__}: {exc}"


# ----------------------------------------------------------------------------
# Interfaz de alto nivel
# ----------------------------------------------------------------------------
class AnalizadorMotor:
    def __init__(self, cfg: Config, cache: CacheDatos) -> None:
        self.cfg = cfg
        self.cache = cache
        if not cfg.stockfish or not os.path.isfile(cfg.stockfish):
            raise ErrorValidacion(
                f"No se encontró Stockfish en '{cfg.stockfish}'. Use --stockfish con la ruta del ejecutable "
                "o --sin-motor para omitir el análisis.")
        self.ajustes: Dict[str, Any] = {
            "profundidad": cfg.profundidad, "tiempo": cfg.tiempo_analisis,
            "umbral_final_npm": cfg.umbral_final_npm, "fin_apertura_jugada": cfg.fin_apertura_jugada,
            "clip_cp": cfg.clip_cp, "umbral_imprecision": cfg.umbral_imprecision,
            "umbral_error": cfg.umbral_error, "umbral_blunder": cfg.umbral_blunder,
        }
        self.firma = CacheDatos.firma(self.ajustes)

    def cargar_cacheados(self, partidas: List[RegistroPartida]) -> Dict[str, Dict[str, Any]]:
        out: Dict[str, Dict[str, Any]] = {}
        for p in partidas:
            a = self.cache.obtener_analisis(p.game_id, self.firma)
            if a is not None:
                out[p.game_id] = a
        return out

    def analizar(self, partidas: List[RegistroPartida]) -> Dict[str, Dict[str, Any]]:
        """Analiza las partidas pendientes y devuelve {game_id: análisis} de todas."""
        resultados = self.cargar_cacheados(partidas)
        pendientes = [p for p in partidas if p.game_id not in resultados]
        log.info("Análisis con Stockfish: %d en caché, %d pendientes", len(resultados), len(pendientes))
        if not pendientes:
            return resultados

        procesos = max(1, self.cfg.procesos)
        hilos = max(1, self.cfg.nucleos // procesos)
        hash_mb = max(16, self.cfg.hash_mb // procesos)
        tareas = [(p.game_id, p.movimientos_uci, self.ajustes) for p in pendientes]
        fallidas = 0
        with Progreso(len(tareas), "Analizando partidas") as barra:
            if procesos == 1:
                global _MOTOR
                _MOTOR = _abrir_motor(self.cfg.stockfish, hilos, hash_mb)  # type: ignore[arg-type]
                try:
                    for t in tareas:
                        gid, res, err = _tarea(t)
                        fallidas += self._registrar(gid, res, err, resultados)
                        barra.update(1)
                finally:
                    _cerrar_motor(_MOTOR)
                    _MOTOR = None
            else:
                with ProcessPoolExecutor(max_workers=procesos, initializer=_iniciar_trabajador,
                                         initargs=(self.cfg.stockfish, hilos, hash_mb)) as pool:
                    futuros = [pool.submit(_tarea, t) for t in tareas]
                    try:
                        for fut in as_completed(futuros):
                            gid, res, err = fut.result()
                            fallidas += self._registrar(gid, res, err, resultados)
                            barra.update(1)
                    except (KeyboardInterrupt, Cancelado):
                        for f in futuros:
                            f.cancel()
                        raise
        if fallidas:
            log.warning("%d partidas no pudieron analizarse (se omiten).", fallidas)
        return resultados

    def _registrar(self, gid: str, res: Optional[Dict[str, Any]], err: Optional[str],
                   resultados: Dict[str, Dict[str, Any]]) -> int:
        if res is None:
            log.warning("Fallo al analizar %s: %s", gid, err)
            return 1
        self.cache.guardar_analisis(gid, self.firma, res)  # guardado inmediato = reanudable
        resultados[gid] = res
        return 0
