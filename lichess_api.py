"""Descarga de partidas y datos de usuario desde la API pública oficial de Lichess.

Endpoints usados:
    GET /api/user/{usuario}              -> existencia de la cuenta y ratings
    GET /api/games/user/{usuario}        -> exportación de partidas en PGN (stream)

La descarga es REANUDABLE: las partidas se añaden a un PGN local a medida que
llegan (Lichess las devuelve de la más reciente a la más antigua). Si se
interrumpe, la siguiente ejecución continúa desde la partida más antigua ya
guardada (parámetro 'until'). Cuando la descarga histórica está completa, las
ejecuciones posteriores solo piden partidas nuevas (parámetro 'since').
"""
from __future__ import annotations

import re
from datetime import datetime, time as dtime, timezone
from pathlib import Path
from typing import Dict, Optional, Set

from config import Config
from data_cache import CacheDatos
from utils import ClienteHTTP, ErrorRed, comprobar_cancelacion, evento, log

BASE = "https://lichess.org"
RE_SITE = re.compile(r'^\[Site "https?://lichess\.org/([A-Za-z0-9]{8,12})')
RE_FECHA = re.compile(r'^\[UTCDate "(\d{4})\.(\d{2})\.(\d{2})"\]')
RE_HORA = re.compile(r'^\[UTCTime "(\d{2}):(\d{2}):(\d{2})"\]')


class ClienteLichess:
    def __init__(self, cfg: Config, cache: CacheDatos) -> None:
        self.cfg = cfg
        self.cache = cache
        # Con token se permite mayor velocidad; sin token se es más conservador
        intervalo = 0.6 if cfg.lichess_token else 1.5
        self.http = ClienteHTTP(cfg.user_agent, intervalo_min=intervalo, token=cfg.lichess_token)

    # ------------------------------------------------------------------ usuario
    def user_info(self, usuario: str) -> Dict:
        """Devuelve {'existe', 'cerrada', 'ratings': {modalidad: {...}}}."""
        ruta = self.cache.ruta("lichess", f"usuario_{usuario.lower()}.json")
        edad = self.cache.edad_horas(ruta)
        if edad is not None and edad < 24:
            datos = self.cache.leer_json(ruta)
            if datos:
                return datos
        r = self.http.get(f"{BASE}/api/user/{usuario}", headers={"Accept": "application/json"})
        if r.status_code == 404:
            info = {"existe": False}
        elif r.status_code == 200:
            d = r.json()
            ratings = {}
            for modalidad, v in (d.get("perfs") or {}).items():
                if isinstance(v, dict) and "rating" in v:
                    ratings[modalidad] = {"rating": v["rating"], "partidas": v.get("games", 0),
                                          "provisional": bool(v.get("prov", False))}
            info = {"existe": True, "cerrada": bool(d.get("closed") or d.get("disabled") or d.get("tosViolation")),
                    "ratings": ratings, "partidas_totales": (d.get("count") or {}).get("all")}
        else:
            raise ErrorRed(f"Lichess devolvió HTTP {r.status_code} para el usuario {usuario}")
        self.cache.escribir_json(ruta, info)
        return info

    # ------------------------------------------------------------------ partidas
    def _firma(self) -> str:
        c = self.cfg
        return self.cache.firma(sorted(self._perf_types()), str(c.desde), str(c.hasta),
                                c.max_descarga_lichess, c.clasificatorias)

    def _perf_types(self) -> Set[str]:
        validos = {"bullet", "blitz", "rapid", "classical"}
        tipos = {r for r in self.cfg.ritmos if r in validos}
        # Un control similar a 30+30 es 'classical' en Lichess; se incluye 'rapid' por seguridad
        return tipos or {"rapid", "classical"}

    def ruta_pgn(self, usuario: str) -> Path:
        return self.cache.ruta("lichess", f"{usuario.lower()}__{self._firma()}.pgn")

    def descargar_partidas(self, usuario: str) -> Path:
        """Descarga (o completa) las partidas del usuario y devuelve la ruta del PGN."""
        ruta = self.ruta_pgn(usuario)
        ruta_meta = ruta.with_suffix(".meta.json")
        meta = self.cache.leer_json(ruta_meta) or {
            "retroceso_completo": False, "mas_nuevo_ms": None, "mas_antiguo_ms": None, "n": 0}
        ids = self._ids_existentes(ruta)
        desde_ms = self._ms(self.cfg.desde, inicio=True)
        hasta_ms = self._ms(self.cfg.hasta, inicio=False)

        if not meta["retroceso_completo"]:
            until = (meta["mas_antiguo_ms"] - 1) if meta["mas_antiguo_ms"] else hasta_ms
            restantes = self.cfg.max_descarga_lichess - meta["n"]
            if restantes > 0:
                log.info("Lichess/%s: descargando historial (%d guardadas, hasta %d más)...",
                         usuario, meta["n"], restantes)
                self._stream(usuario, ruta, ruta_meta, meta, ids, desde_ms, until, restantes)
            meta["retroceso_completo"] = True
            self.cache.escribir_json(ruta_meta, meta)
        else:
            nuevo_desde = (meta["mas_nuevo_ms"] + 1) if meta["mas_nuevo_ms"] else desde_ms
            if hasta_ms is None or nuevo_desde < hasta_ms:
                log.info("Lichess/%s: buscando partidas nuevas...", usuario)
                self._stream(usuario, ruta, ruta_meta, meta, ids, nuevo_desde, hasta_ms,
                             self.cfg.max_descarga_lichess)
        return ruta

    # ----------------------------------------------------------------- internos
    @staticmethod
    def _ms(d, inicio: bool) -> Optional[int]:
        if d is None:
            return None
        t = dtime.min if inicio else dtime.max
        return int(datetime.combine(d, t, tzinfo=timezone.utc).timestamp() * 1000)

    @staticmethod
    def _ids_existentes(ruta: Path) -> Set[str]:
        ids: Set[str] = set()
        if ruta.exists():
            with open(ruta, "r", encoding="utf-8", errors="replace") as f:
                for linea in f:
                    m = RE_SITE.match(linea)
                    if m:
                        ids.add(m.group(1))
        return ids

    def _stream(self, usuario: str, ruta: Path, ruta_meta: Path, meta: dict, ids: Set[str],
                since: Optional[int], until: Optional[int], maximo: int) -> None:
        params = {
            "perfType": ",".join(sorted(self._perf_types())),
            "max": maximo, "moves": "true", "tags": "true", "clocks": "true",
            "evals": "false", "opening": "true", "ongoing": "false", "finished": "true",
        }
        if since is not None:
            params["since"] = since
        if until is not None:
            params["until"] = until
        if self.cfg.clasificatorias == "clasificatorias":
            params["rated"] = "true"
        elif self.cfg.clasificatorias == "no_clasificatorias":
            params["rated"] = "false"

        r = self.http.get(f"{BASE}/api/games/user/{usuario}", params=params,
                          headers={"Accept": "application/x-chess-pgn"}, stream=True)
        if r.status_code == 404:
            raise ErrorRed(f"La cuenta de Lichess '{usuario}' no existe")
        if r.status_code != 200:
            raise ErrorRed(f"Lichess devolvió HTTP {r.status_code} al exportar partidas de {usuario}")

        ruta.parent.mkdir(parents=True, exist_ok=True)
        buffer: list = []
        hay_jugadas = False
        nuevas = 0

        def volcar(f) -> None:
            nonlocal buffer, hay_jugadas, nuevas
            if not buffer:
                return
            texto = "\n".join(buffer).strip("\n")
            id_partida, ts = None, None
            fecha = hora = None
            for linea in buffer:
                m = RE_SITE.match(linea)
                if m:
                    id_partida = m.group(1)
                m = RE_FECHA.match(linea)
                if m:
                    fecha = tuple(int(x) for x in m.groups())
                m = RE_HORA.match(linea)
                if m:
                    hora = tuple(int(x) for x in m.groups())
            if fecha:
                h = hora or (0, 0, 0)
                ts = int(datetime(*fecha, *h, tzinfo=timezone.utc).timestamp() * 1000)
            if id_partida is None or id_partida not in ids:
                f.write(texto + "\n\n")
                if id_partida:
                    ids.add(id_partida)
                nuevas += 1
                meta["n"] += 1
                if ts is not None:
                    meta["mas_antiguo_ms"] = ts if meta["mas_antiguo_ms"] is None else min(meta["mas_antiguo_ms"], ts)
                    meta["mas_nuevo_ms"] = ts if meta["mas_nuevo_ms"] is None else max(meta["mas_nuevo_ms"], ts)
                if nuevas % 200 == 0:
                    f.flush()
                    self.cache.escribir_json(ruta_meta, meta)
                    log.info("Lichess/%s: %d partidas nuevas...", usuario, nuevas)
            buffer, hay_jugadas = [], False

        try:
            with open(ruta, "a", encoding="utf-8") as f:
                for crudo in r.iter_lines(decode_unicode=False):
                    comprobar_cancelacion()      # el bloque finally guarda el estado y permite reanudar
                    linea = crudo.decode("utf-8", errors="replace")
                    if linea.startswith("[Event ") and hay_jugadas:
                        volcar(f)
                    buffer.append(linea)
                    if linea and not linea.startswith("["):
                        hay_jugadas = True
                volcar(f)
        finally:
            r.close()
            self.cache.escribir_json(ruta_meta, meta)
        log.info("Lichess/%s: %d partidas nuevas guardadas (total %d)", usuario, nuevas, meta["n"])
