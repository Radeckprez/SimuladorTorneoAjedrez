"""Caché en disco y puntos de control para reanudar procesos interrumpidos.

Estructura de la caché (compartida entre torneos):
    cache/lichess/<usuario>__<firma>.pgn          PGN original (append-only)
    cache/lichess/<usuario>__<firma>.meta.json    estado de la descarga
    cache/lichess/usuario_<usuario>.json          perfil de la API (24 h)
    cache/chesscom/<usuario>/<AAAA-MM>.json       mes completo en JSON original
    cache/chesscom/usuario_<usuario>.json         perfil/estadísticas (24 h)
    cache/parsed/<hash>.json.gz                   partidas ya parseadas
    cache/analisis/<id>__<firma>.json.gz          análisis de Stockfish por partida
"""
from __future__ import annotations

import gzip
import hashlib
import json
import os
import time
from pathlib import Path
from typing import Any, Dict, Optional

from utils import log


def _escribir_atomico(ruta: Path, datos: bytes) -> None:
    ruta.parent.mkdir(parents=True, exist_ok=True)
    tmp = ruta.with_suffix(ruta.suffix + ".tmp")
    with open(tmp, "wb") as f:
        f.write(datos)
    os.replace(tmp, ruta)


class CacheDatos:
    def __init__(self, raiz: Path) -> None:
        self.raiz = Path(raiz)
        self.raiz.mkdir(parents=True, exist_ok=True)

    # ------------------------------------------------------------------ rutas
    def ruta(self, *partes: str) -> Path:
        return self.raiz.joinpath(*partes)

    @staticmethod
    def firma(*valores: Any) -> str:
        """Firma corta y estable de parámetros (para nombres de archivo)."""
        crudo = json.dumps(valores, sort_keys=True, default=str)
        return hashlib.sha1(crudo.encode("utf-8")).hexdigest()[:10]

    # ------------------------------------------------------------------- JSON
    def leer_json(self, ruta: Path) -> Optional[Any]:
        try:
            with open(ruta, "r", encoding="utf-8") as f:
                return json.load(f)
        except FileNotFoundError:
            return None
        except (json.JSONDecodeError, OSError) as exc:
            log.warning("Caché corrupta (%s): %s. Se ignorará.", ruta, exc)
            return None

    def escribir_json(self, ruta: Path, datos: Any) -> None:
        _escribir_atomico(ruta, json.dumps(datos, ensure_ascii=False).encode("utf-8"))

    def leer_json_gz(self, ruta: Path) -> Optional[Any]:
        try:
            with gzip.open(ruta, "rt", encoding="utf-8") as f:
                return json.load(f)
        except FileNotFoundError:
            return None
        except (json.JSONDecodeError, OSError, EOFError) as exc:
            log.warning("Caché comprimida corrupta (%s): %s. Se ignorará.", ruta, exc)
            return None

    def escribir_json_gz(self, ruta: Path, datos: Any) -> None:
        _escribir_atomico(ruta, gzip.compress(json.dumps(datos, ensure_ascii=False).encode("utf-8"), 5))

    # ----------------------------------------------------- vigencia de archivos
    @staticmethod
    def edad_horas(ruta: Path) -> Optional[float]:
        try:
            return (time.time() - ruta.stat().st_mtime) / 3600.0
        except FileNotFoundError:
            return None

    # --------------------------------------------------------- partidas parseadas
    def _ruta_parseado(self, fuente: Path, extra: str = "") -> Path:
        st = fuente.stat()
        h = self.firma(str(fuente.resolve()), st.st_size, int(st.st_mtime), extra)
        return self.ruta("parsed", f"{h}.json.gz")

    def obtener_parseado(self, fuente: Path, extra: str = "") -> Optional[list]:
        if not fuente.exists():
            return None
        return self.leer_json_gz(self._ruta_parseado(fuente, extra))

    def guardar_parseado(self, fuente: Path, registros: list, extra: str = "") -> None:
        self.escribir_json_gz(self._ruta_parseado(fuente, extra), registros)

    # ---------------------------------------------------------------- análisis
    def ruta_analisis(self, game_id: str, firma: str) -> Path:
        return self.ruta("analisis", f"{game_id}__{firma}.json.gz")

    def obtener_analisis(self, game_id: str, firma: str) -> Optional[Dict[str, Any]]:
        return self.leer_json_gz(self.ruta_analisis(game_id, firma))

    def guardar_analisis(self, game_id: str, firma: str, datos: Dict[str, Any]) -> None:
        self.escribir_json_gz(self.ruta_analisis(game_id, firma), datos)


class PuntoControl:
    """Registro de etapas completadas del pipeline (archivo estado.json del torneo)."""

    def __init__(self, ruta: Path) -> None:
        self.ruta = Path(ruta)
        try:
            with open(self.ruta, "r", encoding="utf-8") as f:
                self.estado: Dict[str, Any] = json.load(f)
        except (FileNotFoundError, json.JSONDecodeError):
            self.estado = {}

    def marcar(self, etapa: str, info: Any = True) -> None:
        self.estado[etapa] = info
        _escribir_atomico(self.ruta, json.dumps(self.estado, ensure_ascii=False, indent=1).encode("utf-8"))

    def hecho(self, etapa: str) -> bool:
        return bool(self.estado.get(etapa))
