"""Utilidades compartidas: logging, barras de progreso, cliente HTTP y fórmulas Elo."""
from __future__ import annotations

import logging
import math
import re
import threading
import time
import unicodedata
from pathlib import Path
from typing import Any, Callable, Iterable, Iterator, List, Optional

import requests

try:  # la barra de progreso es opcional
    from tqdm import tqdm
except ImportError:  # pragma: no cover
    tqdm = None

log = logging.getLogger("torneo")


class ErrorRed(RuntimeError):
    """Fallo de red no recuperable tras varios reintentos."""


class ErrorValidacion(ValueError):
    """La entrada del usuario contiene errores que impiden continuar."""


class Cancelado(Exception):
    """El usuario pidió cancelar el proceso (cancelación cooperativa, en puntos seguros)."""


# ----------------------------------------------------------------------------
# Eventos de progreso y cancelación (usados por la interfaz gráfica; inertes en terminal)
# ----------------------------------------------------------------------------
CONSOLA = True                         # False: sin tqdm ni impresión (p. ej. GUI sin consola)
CANCELACION: Any = threading.Event()   # cualquier objeto con is_set(); la GUI usa un multiprocessing.Event
_observadores: List[Callable[..., None]] = []


def registrar_observador(fn: Callable[..., None]) -> None:
    """Registra una función fn(tipo, *datos) que recibirá los eventos de progreso."""
    _observadores.append(fn)


def limpiar_observadores() -> None:
    _observadores.clear()


def evento(tipo: str, *datos: Any) -> None:
    """Emite un evento a los observadores. Nunca interrumpe el proceso si un observador falla."""
    for fn in list(_observadores):
        try:
            fn(tipo, *datos)
        except Exception:  # pragma: no cover
            pass


def comprobar_cancelacion() -> None:
    """Lanza Cancelado si se solicitó cancelar. Se llama solo en puntos donde es seguro parar."""
    if CANCELACION.is_set():
        raise Cancelado()


def dormir(segundos: float) -> None:
    """time.sleep interrumpible por cancelación (comprueba cada 0.5 s)."""
    fin = time.monotonic() + segundos
    while True:
        restante = fin - time.monotonic()
        if restante <= 0:
            return
        comprobar_cancelacion()
        time.sleep(min(0.5, restante))


# ----------------------------------------------------------------------------
# Logging y progreso
# ----------------------------------------------------------------------------
def configurar_logging(ruta_log: Optional[Path] = None, nivel: str = "INFO", consola: bool = True) -> None:
    raiz = logging.getLogger()
    raiz.setLevel(getattr(logging, nivel.upper(), logging.INFO))
    for h in list(raiz.handlers):
        if not getattr(h, "persistente", False):     # los handlers de la GUI se conservan
            raiz.removeHandler(h)
    fmt = logging.Formatter("%(asctime)s [%(levelname)s] %(name)s: %(message)s", "%H:%M:%S")
    if consola:
        salida = logging.StreamHandler()
        salida.setFormatter(fmt)
        raiz.addHandler(salida)
    if ruta_log is not None:
        ruta_log.parent.mkdir(parents=True, exist_ok=True)
        archivo = logging.FileHandler(ruta_log, encoding="utf-8")
        archivo.setFormatter(fmt)
        raiz.addHandler(archivo)


class Progreso:
    """Barra de progreso manual (usa tqdm si está disponible)."""

    def __init__(self, total: Optional[int], desc: str = "") -> None:
        self.total, self.desc, self.n = total, desc, 0
        self._b = tqdm(total=total, desc=desc, unit="it", leave=True) if (tqdm and CONSOLA) else None
        evento("progreso_inicio", desc, total)

    def update(self, n: int = 1) -> None:
        self.n += n
        if self._b is not None:
            self._b.update(n)
        elif CONSOLA and self.total and (self.n == self.total or self.n % max(1, self.total // 10) == 0):
            print(f"{self.desc}: {self.n}/{self.total}", flush=True)
        evento("progreso", self.desc, self.n, self.total)
        comprobar_cancelacion()

    def close(self) -> None:
        if self._b is not None:
            self._b.close()
        evento("progreso_fin", self.desc)

    def __enter__(self) -> "Progreso":
        return self

    def __exit__(self, *exc) -> None:
        self.close()


def iterar(iterable: Iterable, desc: str = "", total: Optional[int] = None) -> Iterator:
    """Itera mostrando una barra de progreso."""
    if total is None:
        try:
            total = len(iterable)  # type: ignore[arg-type]
        except TypeError:
            total = None
    with Progreso(total, desc) as p:
        for x in iterable:
            yield x
            p.update(1)


# ----------------------------------------------------------------------------
# Texto
# ----------------------------------------------------------------------------
def normalizar_texto(s: str) -> str:
    """Minúsculas, sin acentos y con espacios colapsados."""
    s = unicodedata.normalize("NFKD", str(s))
    s = "".join(c for c in s if not unicodedata.combining(c))
    return re.sub(r"\s+", " ", s).strip().lower()


def slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", normalizar_texto(s)).strip("_") or "x"


def pct(x: Optional[float], dec: int = 1) -> str:
    return "n/d" if x is None else f"{100 * x:.{dec}f}%"


def num(x: Optional[float], dec: int = 1) -> str:
    return "n/d" if x is None else f"{x:.{dec}f}"


# ----------------------------------------------------------------------------
# Elo
# ----------------------------------------------------------------------------
def esperado_elo(diff: float, escala: float = 400.0) -> float:
    """Puntuación esperada para una diferencia de rating 'diff' (propio - rival)."""
    return 1.0 / (1.0 + 10.0 ** (-diff / escala))


def elo_desde_puntuacion(p: float, escala: float = 400.0, eps: float = 0.03) -> float:
    """Diferencia de Elo que corresponde a una puntuación p (recortada a [eps, 1-eps])."""
    p = min(max(p, eps), 1 - eps)
    return escala * math.log10(p / (1 - p))


def encoger(valor: float, n: float, k: float) -> float:
    """Encogimiento hacia cero según el tamaño de muestra (n / (n + k))."""
    return valor * n / (n + k) if (n + k) > 0 else 0.0


def acotar(x: float, tope: float) -> float:
    return max(-tope, min(tope, x))


# ----------------------------------------------------------------------------
# Cliente HTTP con límite de tasa y reintentos
# ----------------------------------------------------------------------------
class ClienteHTTP:
    """Envoltorio de requests con pausas, reintentos y manejo de HTTP 429."""

    def __init__(self, user_agent: str, intervalo_min: float = 1.0,
                 token: Optional[str] = None, reintentos: int = 5,
                 timeout: tuple = (15, 120)) -> None:
        self.sesion = requests.Session()
        self.sesion.headers.update({"User-Agent": user_agent})
        if token:
            self.sesion.headers.update({"Authorization": f"Bearer {token}"})
        self.intervalo_min = intervalo_min
        self.reintentos = reintentos
        self.timeout = timeout
        self._ultimo = 0.0

    def get(self, url: str, params: Optional[dict] = None, headers: Optional[dict] = None,
            stream: bool = False) -> requests.Response:
        ultimo_error = ""
        for intento in range(1, self.reintentos + 1):
            espera = self.intervalo_min - (time.monotonic() - self._ultimo)
            if espera > 0:
                dormir(espera)
            try:
                r = self.sesion.get(url, params=params, headers=headers,
                                    stream=stream, timeout=self.timeout)
            except requests.RequestException as exc:
                ultimo_error = str(exc)
                pausa = min(60, 2 ** intento)
                log.warning("Error de red (%s). Reintento %d/%d en %ds", exc, intento, self.reintentos, pausa)
                dormir(pausa)
                continue
            self._ultimo = time.monotonic()
            if r.status_code == 429:
                # Lichess pide esperar un minuto completo tras un 429
                pausa = int(r.headers.get("Retry-After", 60) or 60)
                log.warning("Límite de peticiones (429). Esperando %ds...", pausa)
                r.close()
                dormir(pausa)
                ultimo_error = "HTTP 429"
                continue
            if r.status_code >= 500:
                pausa = min(60, 2 ** intento)
                log.warning("Error del servidor %d. Reintento en %ds", r.status_code, pausa)
                r.close()
                dormir(pausa)
                ultimo_error = f"HTTP {r.status_code}"
                continue
            return r
        raise ErrorRed(f"No se pudo obtener {url} tras {self.reintentos} intentos ({ultimo_error})")
