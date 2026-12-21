"""Gestión de PGN: parseo, identificación robusta, deduplicación y clasificación.

Puntos clave:
* La identidad de una partida se calcula con posición inicial, jugadores,
  fecha/hora UTC y secuencia de jugadas (NO solo con Site/Event/Date).
* Si dos partidas comparten id pero difieren en resultado se avisa y se
  conservan ambas.
* Los tiempos por jugada solo se calculan donde existe el reloj; nunca se inventan.
"""
from __future__ import annotations

import hashlib
import io
import math
import re
import shutil
import time
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Tuple

import chess
import chess.pgn

from config import (CAT_COMPLEMENTARIA, CAT_EXACTA, CAT_NO_APTA, CAT_REFERENCIA, CAT_SIMILAR, CATEGORIAS, Config)
from data_cache import CacheDatos
from models import Participante, PartidaJugador, RegistroPartida
from utils import log

FEN_INICIAL = chess.STARTING_FEN
RE_CONTROL = re.compile(r"^(\d+)(?:\+(\d+))?$")


# ----------------------------------------------------------------------------
# Control de tiempo
# ----------------------------------------------------------------------------
def parsear_control_tiempo(tc: str) -> Tuple[Optional[int], Optional[int]]:
    """'1800+30' -> (1800, 30); '600' -> (600, 0); '-', '1/86400' -> (None, None)."""
    m = RE_CONTROL.match((tc or "").strip())
    if not m:
        return None, None
    return int(m.group(1)), int(m.group(2) or 0)


def velocidad_por_estimado(estimado: int) -> str:
    """Categorías de velocidad de Lichess según duración estimada (base + 40*inc)."""
    if estimado < 180:
        return "bullet"
    if estimado < 480:
        return "blitz"
    if estimado < 1500:
        return "rapid"
    return "classical"


def clasificar_control(base: Optional[int], inc: Optional[int], cfg: Config) -> Tuple[str, str]:
    """Devuelve (velocidad, categoría) para un control de tiempo."""
    if base is None:
        return "correspondencia", CAT_NO_APTA
    inc = inc or 0
    estimado = base + 40 * inc
    velocidad = velocidad_por_estimado(estimado)
    if base == cfg.base_objetivo and inc == cfg.inc_objetivo:
        return velocidad, CAT_EXACTA
    objetivo = cfg.duracion_estimada_objetivo
    if (abs(estimado - objetivo) <= cfg.tolerancia_similar * objetivo
            and inc >= min(cfg.inc_min_similar, cfg.inc_objetivo)
            and base >= cfg.base_min_similar):
        return velocidad, CAT_SIMILAR
    if velocidad in ("rapid", "classical"):
        return velocidad, CAT_REFERENCIA
    if cfg.incluir_blitz and velocidad == "blitz":
        return velocidad, CAT_COMPLEMENTARIA
    return velocidad, CAT_NO_APTA


def calcular_tiempos_usados(relojes: List[Optional[float]], base: Optional[int],
                            inc: Optional[int]) -> List[Optional[float]]:
    """Tiempo gastado por jugada = reloj previo del mismo jugador + incremento - reloj actual.

    Las dos primeras semijugadas no se estiman (el tratamiento del reloj en el primer
    movimiento difiere entre plataformas). Valores incoherentes se dejan como None.
    """
    if base is None:
        return [None] * len(relojes)
    usados: List[Optional[float]] = []
    for i, c in enumerate(relojes):
        if c is None or i < 2 or relojes[i - 2] is None:
            usados.append(None)
            continue
        t = relojes[i - 2] + (inc or 0) - c
        usados.append(max(0.0, t) if t >= -0.75 else None)
    return usados


# ----------------------------------------------------------------------------
# Identificación y parseo
# ----------------------------------------------------------------------------
def calcular_id(fen_inicial: str, blancas: str, negras: str, fecha_hora: str,
                jugadas_uci: List[str]) -> str:
    """Identificador robusto de partida (SHA-1 truncado)."""
    crudo = "|".join([fen_inicial, blancas.lower(), negras.lower(), fecha_hora, " ".join(jugadas_uci)])
    return hashlib.sha1(crudo.encode("utf-8")).hexdigest()[:16]


def _entero(valor: Optional[str]) -> Optional[int]:
    try:
        return int(valor) if valor not in (None, "", "?") else None
    except ValueError:
        return None


def _apertura_desde_url(url: str) -> str:
    """Convierte la URL ECO de Chess.com en un nombre legible."""
    if not url:
        return ""
    slug = url.rstrip("/").split("/")[-1]
    palabras = slug.replace("-", " ").split()
    limpias = []
    for p in palabras:
        if re.match(r"^\d+\.", p) or re.match(r"^\d+\.\.\.", p):
            break
        limpias.append(p)
    return " ".join(limpias)


def parsear_pgn(texto: str, plataforma: str, fuente: str,
                extra_por_url: Optional[Dict[str, dict]] = None) -> List[RegistroPartida]:
    """Convierte texto PGN en registros normalizados.

    'extra_por_url' permite aportar datos que no están en el PGN (p. ej. 'rated'
    de Chess.com).
    """
    texto = texto.replace("\r\n", "\n")       # normaliza finales de línea de Windows
    registros: List[RegistroPartida] = []
    # Cada partida empieza en una línea '[Event "..."]'; así se conserva el PGN original exacto
    inicios = [m.start() for m in re.finditer(r'(?m)^\[Event ', texto)]
    inicios.append(len(texto))
    for k in range(len(inicios) - 1):
        raw = texto[inicios[k]:inicios[k + 1]].strip()
        try:
            juego = chess.pgn.read_game(io.StringIO(raw))
        except Exception as exc:  # PGN corrupto: se registra y se continúa
            log.warning("PGN ilegible en %s: %s", fuente, exc)
            continue
        if juego is None:
            continue
        h = juego.headers
        if juego.errors:
            log.debug("Partida con errores en %s: %s", fuente, juego.errors[0])
            continue
        variante = h.get("Variant", "Standard")
        if variante not in ("Standard", "Chess") or "FEN" in h:
            continue  # variantes, Chess960 y posiciones iniciales especiales
        resultado = h.get("Result", "*")
        if resultado not in ("1-0", "0-1", "1/2-1/2"):
            continue

        jugadas, relojes = [], []
        for nodo in juego.mainline():
            jugadas.append(nodo.move.uci())
            relojes.append(nodo.clock())
        if not jugadas:
            continue

        fecha_txt = h.get("UTCDate", h.get("Date", "????.??.??"))
        hora_txt = h.get("UTCTime", h.get("StartTime", "00:00:00"))
        try:
            dt = datetime.strptime(f"{fecha_txt} {hora_txt}", "%Y.%m.%d %H:%M:%S").replace(tzinfo=timezone.utc)
        except ValueError:
            try:
                dt = datetime.strptime(fecha_txt, "%Y.%m.%d").replace(tzinfo=timezone.utc)
            except ValueError:
                continue  # sin fecha válida no se puede identificar ni filtrar
        base, inc = parsear_control_tiempo(h.get("TimeControl", "-"))
        url = h.get("Link") or (h.get("Site") if str(h.get("Site", "")).startswith("http") else "")
        extra = (extra_por_url or {}).get(url, {})

        clasificada: Optional[bool] = extra.get("rated")
        if clasificada is None and plataforma == "lichess":
            evento = h.get("Event", "")
            clasificada = True if evento.startswith("Rated") else False if evento.startswith("Casual") else None

        apertura = h.get("Opening", "") or _apertura_desde_url(h.get("ECOUrl", ""))
        usados = calcular_tiempos_usados(relojes, base, inc)
        con_reloj = sum(1 for c in relojes if c is not None) >= 0.9 * len(relojes)
        blancas, negras = h.get("White", "?"), h.get("Black", "?")
        fecha_hora = dt.strftime("%Y-%m-%dT%H:%M:%S")
        gid = calcular_id(FEN_INICIAL, blancas, negras, fecha_hora, jugadas)
        registros.append(RegistroPartida(
            game_id=gid, plataforma=plataforma, url=url, fecha=dt.strftime("%Y-%m-%d"),
            timestamp=dt.timestamp(), blancas=blancas, negras=negras,
            elo_blancas=_entero(h.get("WhiteElo")), elo_negras=_entero(h.get("BlackElo")),
            resultado=resultado, control=h.get("TimeControl", "-"), base=base, inc=inc,
            velocidad="correspondencia" if base is None else velocidad_por_estimado(base + 40 * (inc or 0)),
            clasificada=clasificada, apertura=apertura, eco=h.get("ECO", ""),
            terminacion=h.get("Termination", ""), movimientos_uci=jugadas, relojes=relojes,
            tiempos_usados=usados, tiene_reloj=con_reloj, pgn=raw, fuentes=[fuente]))
    return registros


def cargar_lichess(ruta: Path, cache: CacheDatos) -> List[RegistroPartida]:
    """Parsea el PGN descargado de Lichess (con caché del resultado parseado)."""
    cacheado = cache.obtener_parseado(ruta)
    if cacheado is not None:
        return [RegistroPartida.desde_dict(d) for d in cacheado]
    texto = ruta.read_text(encoding="utf-8", errors="replace")
    regs = parsear_pgn(texto, "lichess", ruta.name)
    cache.guardar_parseado(ruta, [r.a_dict() for r in regs])
    return regs


def cargar_chesscom_mes(ruta: Path, cache: CacheDatos) -> List[RegistroPartida]:
    """Parsea un archivo mensual JSON de Chess.com, conservando 'rated' y el PGN original."""
    cacheado = cache.obtener_parseado(ruta)
    if cacheado is not None:
        return [RegistroPartida.desde_dict(d) for d in cacheado]
    datos = cache.leer_json(ruta) or {}
    partidas = [g for g in datos.get("games", []) if g.get("pgn") and g.get("rules", "chess") == "chess"]
    extra = {g.get("url", ""): {"rated": g.get("rated")} for g in partidas}
    texto = "\n\n".join(g["pgn"] for g in partidas)
    regs = parsear_pgn(texto, "chesscom", ruta.parent.name + "/" + ruta.name, extra)
    cache.guardar_parseado(ruta, [r.a_dict() for r in regs])
    return regs


# ----------------------------------------------------------------------------
# Almacén con deduplicación
# ----------------------------------------------------------------------------
class AlmacenPartidas:
    """Conjunto de partidas únicas, indexadas por su id robusto."""

    def __init__(self) -> None:
        self.por_id: Dict[str, RegistroPartida] = {}
        self.duplicadas = 0
        self.conflictos = 0

    def agregar(self, p: RegistroPartida) -> bool:
        previo = self.por_id.get(p.game_id)
        if previo is None:
            self.por_id[p.game_id] = p
            return True
        if previo.resultado != p.resultado or previo.plataforma != p.plataforma:
            # Mismo id pero datos distintos: se conservan ambas y se avisa
            self.conflictos += 1
            log.warning("Posible coincidencia dudosa (id %s): %s vs %s, resultados %s / %s",
                        p.game_id, p.blancas, p.negras, previo.resultado, p.resultado)
            p.game_id = f"{p.game_id}-{self.conflictos}"
            self.por_id[p.game_id] = p
            return True
        self.duplicadas += 1
        for f in p.fuentes:
            if f not in previo.fuentes:
                previo.fuentes.append(f)
        return False

    def agregar_varias(self, partidas: Iterable[RegistroPartida]) -> int:
        return sum(1 for p in partidas if self.agregar(p))

    def __len__(self) -> int:
        return len(self.por_id)

    def todas(self) -> List[RegistroPartida]:
        return list(self.por_id.values())


# ----------------------------------------------------------------------------
# Asignación a participantes y filtros
# ----------------------------------------------------------------------------
class IndiceJugadores:
    """Relaciona (plataforma, usuario) con el id del participante."""

    def __init__(self, participantes: List[Participante]) -> None:
        self.mapa: Dict[Tuple[str, str], str] = {}
        for p in participantes:
            for plat, usuario in p.cuentas().items():
                self.mapa[(plat, usuario.lower())] = p.id

    def buscar(self, plataforma: str, usuario: str) -> Optional[str]:
        return self.mapa.get((plataforma, usuario.lower()))


def asignar_partidas(almacen: AlmacenPartidas, participantes: List[Participante],
                     cfg: Config) -> Dict[str, List[PartidaJugador]]:
    """Asocia cada partida a los participantes que la jugaron (y clasifica su control).

    Se aplican aquí los filtros de plataforma y fechas. Las partidas no aptas se
    conservan en la lista para poder informar cuántas hay de cada categoría.
    """
    indice = IndiceJugadores(participantes)
    out: Dict[str, List[PartidaJugador]] = {p.id: [] for p in participantes}
    desde = cfg.desde.isoformat() if cfg.desde else None
    hasta = cfg.hasta.isoformat() if cfg.hasta else None
    for reg in almacen.todas():
        if reg.plataforma not in cfg.plataformas:
            continue
        if (desde and reg.fecha < desde) or (hasta and reg.fecha > hasta):
            continue
        reg.velocidad, reg.categoria = clasificar_control(reg.base, reg.inc, cfg)
        id_b = indice.buscar(reg.plataforma, reg.blancas)
        id_n = indice.buscar(reg.plataforma, reg.negras)
        peso = cfg.pesos_categoria.get(reg.categoria, 0.0)
        if id_b:
            out[id_b].append(PartidaJugador(reg, "w", peso, id_n))
        if id_n:
            out[id_n].append(PartidaJugador(reg, "b", peso, id_b))
    return out


def contar_categorias(pgs: List[PartidaJugador]) -> Dict[str, Dict[str, int]]:
    """Conteo por categoría y plataforma (incluye las no aptas)."""
    conteo: Dict[str, Dict[str, int]] = {c: Counter() for c in CATEGORIAS}  # type: ignore[assignment]
    for pg in pgs:
        conteo[pg.categoria][pg.registro.plataforma] += 1
        conteo[pg.categoria]["total"] += 1
    return {c: dict(v) for c, v in conteo.items()}


def seleccionar_utiles(pgs: List[PartidaJugador], cfg: Config) -> List[PartidaJugador]:
    """Aplica los filtros de usuario y el tope por jugador, priorizando categorías."""
    utiles: List[PartidaJugador] = []
    for pg in pgs:
        r = pg.registro
        if pg.categoria == CAT_NO_APTA:
            continue
        if pg.categoria not in (CAT_EXACTA, CAT_SIMILAR) and r.velocidad not in cfg.ritmos:
            continue
        if len(r.movimientos_uci) < cfg.min_jugadas:
            continue
        if cfg.clasificatorias == "clasificatorias" and r.clasificada is False:
            continue
        if cfg.clasificatorias == "no_clasificatorias" and r.clasificada is True:
            continue
        if cfg.rating_min_oponente is not None and pg.elo_rival is not None and pg.elo_rival < cfg.rating_min_oponente:
            continue
        utiles.append(pg)
    ahora = time.time()
    utiles.sort(key=lambda pg: -puntaje_prioridad(pg, cfg, ahora))
    return utiles[:cfg.max_partidas_jugador]


def puntaje_prioridad(pg: PartidaJugador, cfg: Config, ahora: float) -> float:
    """Prioridad de una partida para el tope por jugador y para el análisis con motor.

    puntaje = peso de la categoría x (0.5 + 0.5 x cercanía del ritmo) x (0.25 + 0.75 x recencia)
    * cercanía: 1 si la duración estimada (base + 40 x inc) coincide con la del objetivo y
      decrece con la distancia relativa.
    * recencia: 1 para hoy; se reduce a la mitad cada 'vida_media_dias' días.
    Así una partida 30+30 antigua sigue pesando más que un blitz reciente, y dentro de
    cada categoría pasan primero el ritmo más parecido y las partidas más actuales.
    """
    r = pg.registro
    peso = cfg.pesos_categoria.get(pg.categoria, 0.0)
    estimado = max(1, (r.base or 0) + 40 * (r.inc or 0))
    cercania = math.exp(-abs(math.log(estimado / cfg.duracion_estimada_objetivo)))
    edad_dias = max(0.0, (ahora - r.timestamp) / 86400.0)
    recencia = 0.5 ** (edad_dias / max(1, cfg.vida_media_dias))
    return peso * (0.5 + 0.5 * cercania) * (0.25 + 0.75 * recencia)


# ----------------------------------------------------------------------------
# Exportación de PGN
# ----------------------------------------------------------------------------
def _pgn_con_etiquetas(reg: RegistroPartida) -> str:
    """PGN original con etiquetas adicionales (id, categoría, plataforma)."""
    extra = (f'[GameId "{reg.game_id}"]\n[CategoriaControl "{reg.categoria}"]\n'
             f'[PlataformaOrigen "{reg.plataforma}"]\n')
    cabecera, sep, resto = reg.pgn.partition("\n\n")
    return f"{cabecera}\n{extra}{sep}{resto}\n"


def exportar_pgn(participantes: List[Participante], utiles: Dict[str, List[PartidaJugador]],
                 dir_salida: Path, cache: CacheDatos, cliente_lichess=None) -> None:
    """Guarda copias de los PGN originales y de los procesados en la carpeta del torneo."""
    orig = dir_salida / "pgn_originales"
    proc = dir_salida / "pgn_procesados"
    orig.mkdir(parents=True, exist_ok=True)
    proc.mkdir(parents=True, exist_ok=True)
    for p in participantes:
        pgs = utiles.get(p.id, [])
        with open(proc / f"{p.id}.pgn", "w", encoding="utf-8") as f:
            for pg in sorted(pgs, key=lambda x: x.registro.timestamp):
                f.write(_pgn_con_etiquetas(pg.registro) + "\n")
        for plat, usuario in p.cuentas().items():
            destino = orig / f"{p.id}_{plat}.pgn"
            if plat == "lichess" and cliente_lichess is not None:
                origen = cliente_lichess.ruta_pgn(usuario)
                if origen.exists():
                    shutil.copyfile(origen, destino)
            elif plat == "chesscom":
                carpeta = cache.ruta("chesscom", usuario.lower())
                with open(destino, "w", encoding="utf-8") as f:
                    for js in sorted(carpeta.glob("*.json")):
                        for g in (cache.leer_json(js) or {}).get("games", []):
                            if g.get("pgn"):
                                f.write(g["pgn"].strip() + "\n\n")
