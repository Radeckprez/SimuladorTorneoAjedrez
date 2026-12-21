"""Descarga de partidas y datos de usuario desde la API pública oficial de Chess.com.

Endpoints usados (Published-Data API, sin autenticación):
    GET /pub/player/{usuario}                         -> existencia y estado
    GET /pub/player/{usuario}/stats                   -> ratings actuales
    GET /pub/player/{usuario}/games/archives          -> lista de archivos mensuales
    GET /pub/player/{usuario}/games/{AAAA}/{MM}       -> partidas del mes (JSON con PGN)

Cada mes se guarda como JSON original en la caché. Los meses ya cerrados no se
vuelven a descargar; el mes en curso y el anterior se refrescan cada 6 horas.
"""
from __future__ import annotations

import re
from datetime import date
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from config import Config
from data_cache import CacheDatos
from utils import ClienteHTTP, ErrorRed, log, iterar

BASE = "https://api.chess.com/pub"
RE_ARCHIVO = re.compile(r"/games/(\d{4})/(\d{2})$")


class ClienteChessCom:
    def __init__(self, cfg: Config, cache: CacheDatos) -> None:
        self.cfg = cfg
        self.cache = cache
        # Chess.com recomienda peticiones secuenciales y un User-Agent identificable
        self.http = ClienteHTTP(cfg.user_agent, intervalo_min=0.8)

    # ------------------------------------------------------------------ usuario
    def user_info(self, usuario: str) -> Dict:
        u = usuario.lower()
        ruta = self.cache.ruta("chesscom", f"usuario_{u}.json")
        edad = self.cache.edad_horas(ruta)
        if edad is not None and edad < 24:
            datos = self.cache.leer_json(ruta)
            if datos:
                return datos
        r = self.http.get(f"{BASE}/player/{u}", headers={"Accept": "application/json"})
        if r.status_code == 404:
            info = {"existe": False}
        elif r.status_code == 200:
            perfil = r.json()
            estado = str(perfil.get("status", "")).lower()
            info = {"existe": True, "cerrada": estado.startswith("closed") or estado == "banned",
                    "ratings": {}}
            rs = self.http.get(f"{BASE}/player/{u}/stats", headers={"Accept": "application/json"})
            if rs.status_code == 200:
                for clave, v in rs.json().items():
                    if clave.startswith("chess_") and isinstance(v, dict) and "last" in v:
                        info["ratings"][clave[len("chess_"):]] = {
                            "rating": v["last"].get("rating"),
                            "partidas": sum((v.get("record") or {}).get(k, 0) for k in ("win", "loss", "draw")),
                            "provisional": (v["last"].get("rd") or 0) > 110}
        else:
            raise ErrorRed(f"Chess.com devolvió HTTP {r.status_code} para el usuario {usuario}")
        self.cache.escribir_json(ruta, info)
        return info

    # ------------------------------------------------------------------ partidas
    def _meses_en_rango(self, archivos: List[str]) -> List[Tuple[int, int]]:
        desde = self.cfg.desde
        hasta = self.cfg.hasta
        meses = []
        for url in archivos:
            m = RE_ARCHIVO.search(url)
            if not m:
                continue
            a, mes = int(m.group(1)), int(m.group(2))
            if desde and (a, mes) < (desde.year, desde.month):
                continue
            if hasta and (a, mes) > (hasta.year, hasta.month):
                continue
            meses.append((a, mes))
        return sorted(meses)

    def ruta_mes(self, usuario: str, a: int, m: int) -> Path:
        return self.cache.ruta("chesscom", usuario.lower(), f"{a}-{m:02d}.json")

    def descargar_partidas(self, usuario: str) -> List[Path]:
        """Descarga los archivos mensuales del rango y devuelve las rutas JSON."""
        u = usuario.lower()
        r = self.http.get(f"{BASE}/player/{u}/games/archives", headers={"Accept": "application/json"})
        if r.status_code == 404:
            raise ErrorRed(f"La cuenta de Chess.com '{usuario}' no existe")
        if r.status_code != 200:
            raise ErrorRed(f"Chess.com devolvió HTTP {r.status_code} al listar archivos de {usuario}")
        meses = self._meses_en_rango(r.json().get("archives", []))
        hoy = date.today()
        rutas: List[Path] = []
        for a, m in iterar(meses, f"Chess.com/{usuario}", total=len(meses)):
            ruta = self.ruta_mes(usuario, a, m)
            # meses cerrados (más de un mes atrás) son definitivos
            reciente = (hoy.year * 12 + hoy.month) - (a * 12 + m) <= 1
            edad = self.cache.edad_horas(ruta)
            if edad is not None and (not reciente or edad < 6):
                rutas.append(ruta)
                continue
            rm = self.http.get(f"{BASE}/player/{u}/games/{a}/{m:02d}", headers={"Accept": "application/json"})
            if rm.status_code != 200:
                log.warning("Chess.com/%s %d-%02d: HTTP %d (se omite este mes)", usuario, a, m, rm.status_code)
                continue
            self.cache.escribir_json(ruta, rm.json())
            rutas.append(ruta)
        return rutas

    @staticmethod
    def leer_mes(ruta: Path, cache: CacheDatos) -> List[dict]:
        datos = cache.leer_json(ruta) or {}
        return datos.get("games", [])
