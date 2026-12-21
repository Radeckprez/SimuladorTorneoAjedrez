"""Ejecución del análisis en un proceso hijo, con eventos de progreso y cancelación cooperativa.

El hijo ejecuta exactamente main.ejecutar(cfg) con la Config construida por los mismos
parser y construir_config que usa la terminal. Se comunica con la GUI mediante una cola.

Eventos (tuplas) que recibe la GUI:
    ("log", nivel, texto)                        mensaje del registro
    ("etapa", indice, total, texto)              etapa del pipeline (1..9)
    ("jugador", nombre)                          jugador en proceso
    ("contador", clave, valor)                   partidas_leidas / partidas_unicas / partidas_analizadas
    ("progreso_inicio"|"progreso"|"progreso_fin", descripcion, [n, total])
    ("fin", codigo_salida, ruta_torneo)          terminó (0 = correcto)
    ("cancelado", ruta_torneo)                   cancelación segura completada
    ("error", mensaje_comprensible, detalle)     error
"""
from __future__ import annotations

import logging
import multiprocessing
import os
import sys
import traceback
from typing import Any, Callable, List, Optional, Tuple


class _ManejadorCola(logging.Handler):
    persistente = True      # configurar_logging() no lo elimina

    def __init__(self, cola: Any) -> None:
        super().__init__(logging.INFO)
        self.cola = cola
        self.setFormatter(logging.Formatter("%(asctime)s %(message)s", "%H:%M:%S"))

    def emit(self, record: logging.LogRecord) -> None:
        try:
            self.cola.put(("log", record.levelname, self.format(record)))
        except Exception:
            pass


def mensaje_comprensible(exc: BaseException) -> str:
    """Traduce excepciones técnicas a un texto útil para el usuario."""
    from utils import ErrorRed, ErrorValidacion
    if isinstance(exc, ErrorValidacion):
        return str(exc)
    if isinstance(exc, ErrorRed):
        return (f"Problema de conexión con Lichess o Chess.com: {exc}\n"
                "Compruebe su conexión a Internet y vuelva a intentarlo. Lo ya descargado se conserva.")
    if isinstance(exc, ModuleNotFoundError):
        return (f"Falta una dependencia de Python: {exc.name}. "
                "Instálela con «pip install -r requirements.txt» o use el ejecutable completo.")
    if isinstance(exc, PermissionError):
        return f"Sin permiso para escribir en una carpeta o archivo: {exc}. Elija otra carpeta de resultados."
    if isinstance(exc, FileNotFoundError):
        return f"No se encontró un archivo necesario: {exc}"
    return f"Error inesperado ({type(exc).__name__}): {exc}"


def _hijo(argv: List[str], cola: Any, cancelacion: Any) -> None:
    """Punto de entrada del proceso hijo."""
    os.environ["TORNEO_GUI"] = "1"
    # Sin consola (ejecutable con --windowed) stdout/stderr pueden ser None
    for nombre in ("stdout", "stderr"):
        if getattr(sys, nombre) is None:
            setattr(sys, nombre, open(os.devnull, "w", encoding="utf-8"))
    import utils
    utils.CONSOLA = False
    utils.CANCELACION = cancelacion
    utils.limpiar_observadores()
    utils.registrar_observador(lambda tipo, *datos: cola.put((tipo,) + tuple(datos)))
    logging.getLogger().addHandler(_ManejadorCola(cola))
    ruta = ""
    try:
        from gui.esquema import config_desde_argv
        cfg = config_desde_argv(argv)
        ruta = str(cfg.dir_torneo)
        import main
        codigo = main.ejecutar(cfg, consola=False)
        cola.put(("fin", int(codigo), ruta))
    except utils.Cancelado:
        cola.put(("cancelado", ruta))
    except BaseException as exc:              # noqa: BLE001 - todo error llega a la GUI
        cola.put(("error", mensaje_comprensible(exc), traceback.format_exc()))


class Ejecucion:
    """Gestiona el proceso hijo desde la GUI (sin Qt: se puede probar por separado)."""

    def __init__(self, objetivo: Callable[..., None] = _hijo, contexto: str = "spawn") -> None:
        self._ctx = multiprocessing.get_context(contexto)
        self._objetivo = objetivo
        self.cola = self._ctx.Queue()
        self.cancelacion = self._ctx.Event()
        self.proceso: Optional[Any] = None
        self.cancelacion_solicitada = False

    def iniciar(self, argv: List[str]) -> None:
        if self.activo():
            raise RuntimeError("Ya hay un análisis en ejecución.")
        self.cancelacion.clear()
        self.cancelacion_solicitada = False
        # No es daemon: el hijo puede lanzar sus propios procesos (--procesos > 1)
        self.proceso = self._ctx.Process(target=self._objetivo, args=(argv, self.cola, self.cancelacion), daemon=False)
        self.proceso.start()

    def activo(self) -> bool:
        return self.proceso is not None and self.proceso.is_alive()

    def sondear(self, maximo: int = 500) -> List[Tuple[Any, ...]]:
        """Eventos pendientes (no bloquea)."""
        out: List[Tuple[Any, ...]] = []
        import queue
        for _ in range(maximo):
            try:
                out.append(self.cola.get_nowait())
            except queue.Empty:
                break
        return out

    def cancelar(self) -> None:
        """Cancelación cooperativa: el proceso se detiene en el siguiente punto seguro."""
        self.cancelacion_solicitada = True
        self.cancelacion.set()

    def forzar(self) -> None:
        """Último recurso: termina el proceso. Puede perderse la partida que se estaba analizando."""
        if self.proceso is not None and self.proceso.is_alive():
            self.proceso.terminate()
            self.proceso.join(5)

    def esperar(self, timeout: Optional[float] = None) -> None:
        if self.proceso is not None:
            self.proceso.join(timeout)
