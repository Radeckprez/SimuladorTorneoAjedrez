"""Tareas cortas en segundo plano (verificar Stockfish, cuentas, etc.) sin bloquear la ventana."""
from __future__ import annotations

import traceback
from typing import Any, Callable, Optional, Set

from PySide6.QtCore import QObject, QRunnable, QThreadPool, Signal


class _Senales(QObject):
    ok = Signal(object)
    error = Signal(str)


class _Tarea(QRunnable):
    def __init__(self, fn: Callable[..., Any], args: tuple) -> None:
        super().__init__()
        self.fn, self.args = fn, args
        self.senales = _Senales()
        self.setAutoDelete(False)

    def run(self) -> None:
        try:
            resultado = self.fn(*self.args)
        except Exception as exc:  # noqa: BLE001
            self.senales.error.emit(f"{exc}\n{traceback.format_exc(limit=3)}")
            return
        self.senales.ok.emit(resultado)


_vivas: Set[_Tarea] = set()


def en_fondo(fn: Callable[..., Any], *args: Any, ok: Optional[Callable[[Any], None]] = None,
             error: Optional[Callable[[str], None]] = None) -> None:
    """Ejecuta fn(*args) en un hilo del pool; ok/error se invocan en el hilo de la interfaz."""
    t = _Tarea(fn, args)
    _vivas.add(t)

    def _fin() -> None:
        _vivas.discard(t)

    if ok:
        t.senales.ok.connect(ok)
    if error:
        t.senales.error.connect(error)
    t.senales.ok.connect(lambda _r: _fin())
    t.senales.error.connect(lambda _m: _fin())
    QThreadPool.globalInstance().start(t)
