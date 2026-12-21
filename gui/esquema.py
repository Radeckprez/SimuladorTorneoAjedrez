"""Esquema de parámetros de la GUI (sin dependencias de Qt).

Cada Campo corresponde a un argumento REAL de main.crear_parser(). La prueba
tests/test_gui_logica.py comprueba que no falta ni sobra ninguno.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from utils import ErrorValidacion


@dataclass(frozen=True)
class Campo:
    dest: str                 # nombre del atributo en el Namespace de argparse
    flag: str                 # opción de la línea de comandos
    tipo: str                 # texto|entero|decimal|fecha|bool|eleccion|multi|orden|ruta_exe|ruta_dir|secreto|archivo
    grupo: str
    etiqueta: str
    minimo: Optional[float] = None
    maximo: Optional[float] = None
    ayuda: str = ""
    opciones: Tuple[Tuple[str, str], ...] = ()    # (valor, texto visible)
    opcional: bool = False                        # None = usar el valor por defecto del programa
    texto_opcional: str = "Automático"
    guardar: bool = True                          # False: no se guarda en disco (credenciales)
    decimales: int = 2
    sufijo: str = ""


GRUPOS = {
    "participantes": "Participantes",
    "torneo": "Torneo y simulación",
    "datos": "Partidas históricas y filtros",
    "motor": "Motor de análisis (Stockfish)",
    "descarga": "Descarga desde las plataformas",
    "carpetas": "Carpetas y registro",
    "otros": "Otras opciones",
}

DESEMPATES = (
    ("resultado_particular", "Resultado particular"),
    ("victorias", "Número de victorias"),
    ("sonneborn_berger", "Sonneborn-Berger"),
    ("buchholz", "Buchholz"),
    ("victorias_negras", "Victorias con negras"),
    ("sorteo", "Sorteo"),
)

CAMPOS: Tuple[Campo, ...] = (
    Campo("archivo", "--archivo", "archivo", "participantes", "Archivo de participantes", guardar=False),
    # --- Torneo
    Campo("nombre_torneo", "--nombre-torneo", "texto", "torneo", "Nombre del torneo", opcional=True,
          texto_opcional="(nombre del archivo)", ayuda="Es también el nombre de la carpeta de resultados."),
    Campo("control", "--control", "texto", "torneo", "Control de tiempo",
          ayuda="Formato minutos+incremento en segundos, por ejemplo 30+30."),
    Campo("simulaciones", "--simulaciones", "entero", "torneo", "Simulaciones Monte Carlo", 1000, 1_000_000,
          ayuda="Mínimo 1.000. Se recomiendan 10.000 o más."),
    Campo("top", "--top", "entero", "torneo", "Tamaño del grupo de cabeza (Top N)", 1, 64),
    Campo("semilla", "--semilla", "entero", "torneo", "Semilla aleatoria", 0, 2_147_483_647,
          ayuda="Misma semilla = mismos sorteos. También afecta a la optimización de colores del calendario."),
    Campo("desempates", "--desempates", "orden", "torneo", "Criterios de desempate (en orden)",
          opciones=DESEMPATES, ayuda="Marque los criterios y ordénelos. Si persiste el empate, se sortea."),
    # --- Datos
    Campo("desde", "--desde", "fecha", "datos", "Fecha inicial", opcional=True,
          ayuda="Sin fecha: últimos 24 meses."),
    Campo("hasta", "--hasta", "fecha", "datos", "Fecha final", opcional=True, ayuda="Sin fecha: hasta hoy."),
    Campo("max_partidas_jugador", "--max-partidas-jugador", "entero", "datos", "Máx. partidas por jugador", 10, 100_000,
          ayuda="Tope tras clasificar; se priorizan las de ritmo más parecido y más recientes."),
    Campo("plataformas", "--plataformas", "multi", "datos", "Plataformas",
          opciones=(("lichess", "Lichess"), ("chesscom", "Chess.com"))),
    Campo("ritmos", "--ritmos", "multi", "datos", "Ritmos aceptados como referencia",
          opciones=(("blitz", "Blitz"), ("rapid", "Rapid"), ("classical", "Classical"))),
    Campo("incluir_blitz", "--incluir-blitz", "bool", "datos", "Incluir partidas blitz (peso bajo)",
          ayuda="Útil si faltan partidas rapid/classical."),
    Campo("peso_blitz", "--peso-blitz", "decimal", "datos", "Peso del blitz", 0.0, 1.0, decimales=2,
          ayuda="Frente a 1.0 de las partidas con control exacto."),
    Campo("vida_media_dias", "--vida-media-dias", "entero", "datos", "Vida media de la recencia (días)", 1, 3650,
          ayuda="Cada partida pierde la mitad de su prioridad por antigüedad en este plazo."),
    Campo("rating_min_oponente", "--rating-min-oponente", "entero", "datos", "Rating mínimo del oponente", 0, 3500,
          opcional=True, texto_opcional="Sin filtro"),
    Campo("clasificatorias", "--clasificatorias", "eleccion", "datos", "Partidas clasificatorias",
          opciones=(("todas", "Todas"), ("clasificatorias", "Solo clasificatorias"), ("no_clasificatorias", "Solo no clasificatorias"))),
    # --- Motor
    Campo("stockfish", "--stockfish", "ruta_exe", "motor", "Ejecutable de Stockfish"),
    Campo("sin_motor", "--sin-motor", "bool", "motor", "Omitir el análisis con Stockfish",
          ayuda="Solo usa ratings, resultados y color: no hay métricas de fases ni estilo."),
    Campo("profundidad", "--profundidad", "entero", "motor", "Profundidad de análisis", 1, 60, opcional=True,
          texto_opcional="Automática (12)"),
    Campo("tiempo_analisis", "--tiempo-analisis", "decimal", "motor", "Tiempo por posición (s)", 0.01, 600.0,
          opcional=True, texto_opcional="No usar", decimales=2, ayuda="Alternativa a la profundidad."),
    Campo("nucleos", "--nucleos", "entero", "motor", "Hilos de Stockfish (núcleos)", 1, 512, opcional=True,
          texto_opcional="Todos los disponibles"),
    Campo("hash_mb", "--hash", "entero", "motor", "Memoria hash (MB)", 16, 131072, sufijo=" MB"),
    Campo("procesos", "--procesos", "entero", "motor", "Procesos de análisis en paralelo", 1, 64),
    Campo("max_partidas_analisis", "--max-partidas-analisis", "entero", "motor", "Máx. partidas analizadas por jugador", 1, 10000),
    # --- Descarga
    Campo("max_descarga_lichess", "--max-descarga-lichess", "entero", "descarga", "Máx. partidas pedidas a Lichess", 1, 100_000),
    Campo("lichess_token", "--lichess-token", "secreto", "descarga", "Token personal de Lichess (opcional)", opcional=True,
          guardar=False, ayuda="Sube el límite de peticiones. No se guarda en disco; también puede usar la variable LICHESS_TOKEN."),
    Campo("contacto", "--contacto", "texto", "descarga", "Correo de contacto (User-Agent)", opcional=True,
          texto_opcional="", ayuda="Lo recomienda Chess.com para identificar las peticiones."),
    # --- Carpetas y registro
    Campo("salida", "--salida", "ruta_dir", "carpetas", "Carpeta de resultados"),
    Campo("cache", "--cache", "ruta_dir", "carpetas", "Carpeta de caché",
          ayuda="Guarda descargas y análisis. Si se interrumpe, al repetir la ejecución se reanuda desde aquí."),
    Campo("nivel_log", "--nivel-log", "eleccion", "carpetas", "Nivel del registro",
          opciones=(("DEBUG", "DEBUG (detallado)"), ("INFO", "INFO"), ("WARNING", "WARNING"), ("ERROR", "ERROR"))),
    # --- Otros
    Campo("solo_validar", "--solo-validar", "bool", "otros", "Solo validar archivo y cuentas",
          ayuda="No descarga partidas ni genera informe."),
)

POR_DEST: Dict[str, Campo] = {c.dest: c for c in CAMPOS}


# ----------------------------------------------------------------------------
# Valores por defecto
# ----------------------------------------------------------------------------
def crear_parser():
    """Parser real de main.py, con error() que lanza excepción en vez de salir del programa."""
    import main
    parser = main.crear_parser()

    def _error(mensaje: str) -> None:
        raise ErrorValidacion(f"Parámetros inválidos: {mensaje}")

    parser.error = _error  # type: ignore[assignment]
    return parser


def defaults_parser() -> Dict[str, Any]:
    p = crear_parser()
    out: Dict[str, Any] = {}
    for a in p._actions:
        if a.dest == "help":
            continue
        d = a.default
        out[a.dest] = list(d) if isinstance(d, list) else (str(d) if isinstance(d, Path) else d)
    return out


def dests_parser() -> List[str]:
    return [a.dest for a in crear_parser()._actions if a.dest != "help"]


def defaults_gui(carpeta_datos: Path) -> Dict[str, Any]:
    """Valores iniciales de la GUI: los del programa, salvo carpetas (absolutas y fijas)."""
    v = defaults_parser()
    v["salida"] = str(carpeta_datos / "salida")
    v["cache"] = str(carpeta_datos / "cache")
    if v.get("desempates") and isinstance(v["desempates"], str):
        v["desempates"] = [x for x in v["desempates"].split(",") if x]
    return v


# ----------------------------------------------------------------------------
# Validación y construcción de argumentos
# ----------------------------------------------------------------------------
def _vacio(v: Any) -> bool:
    return v is None or v == "" or v == []


def validar(valores: Dict[str, Any]) -> List[str]:
    """Errores comprensibles antes de ejecutar (lista vacía = todo correcto)."""
    e: List[str] = []
    archivo = valores.get("archivo")
    if _vacio(archivo):
        e.append("Seleccione el archivo de participantes (sección Participantes).")
    elif not Path(str(archivo)).exists():
        e.append(f"No se encuentra el archivo de participantes: {archivo}")
    if not re.fullmatch(r"\s*\d+(?:[.,]\d+)?\s*\+\s*\d+\s*", str(valores.get("control", ""))):
        e.append("El control de tiempo debe tener el formato minutos+incremento, por ejemplo 30+30.")
    if _vacio(valores.get("plataformas")):
        e.append("Seleccione al menos una plataforma (Lichess o Chess.com).")
    if _vacio(valores.get("ritmos")) and not valores.get("incluir_blitz"):
        e.append("Seleccione al menos un ritmo de juego.")
    d, h = valores.get("desde"), valores.get("hasta")
    if d and h and str(d) > str(h):
        e.append("La fecha inicial no puede ser posterior a la fecha final.")
    for f in (d, h):
        if f:
            try:
                datetime.strptime(str(f), "%Y-%m-%d")
            except ValueError:
                e.append(f"Fecha inválida: {f}")
    if int(valores.get("simulaciones") or 0) < 1000:
        e.append("Se necesitan al menos 1.000 simulaciones Monte Carlo.")
    necesita_motor = not valores.get("sin_motor") and not valores.get("solo_validar")
    sf = valores.get("stockfish")
    if necesita_motor:
        if _vacio(sf):
            e.append("Indique la ruta de Stockfish (Configuración avanzada) o active «Omitir el análisis con Stockfish».")
        elif not Path(str(sf)).is_file():
            e.append(f"No se encuentra el ejecutable de Stockfish: {sf}")
    if valores.get("profundidad") is None and valores.get("tiempo_analisis") is None:
        pass   # el programa usa profundidad 12 por defecto
    for clave in ("salida", "cache"):
        if _vacio(valores.get(clave)):
            e.append(f"Indique la carpeta de {'resultados' if clave == 'salida' else 'caché'}.")
    return e


def construir_argv(valores: Dict[str, Any], nombre_torneo_defecto: Optional[str] = None) -> List[str]:
    """Convierte los valores del formulario en la lista de argumentos de main.py.

    Solo se añade una opción cuando difiere del valor por defecto del programa, de modo
    que la ejecución sea idéntica a escribirla en la terminal.
    """
    defaults = defaults_parser()
    argv: List[str] = []
    for c in CAMPOS:
        v = valores.get(c.dest)
        d = defaults.get(c.dest)
        if c.tipo == "bool":
            if v:
                argv.append(c.flag)
            continue
        if c.dest == "nombre_torneo" and _vacio(v) and nombre_torneo_defecto:
            v = nombre_torneo_defecto
        if _vacio(v):
            continue
        if c.tipo == "multi":
            if list(v) != list(d or []):
                argv += [c.flag, *[str(x) for x in v]]
            continue
        if c.tipo == "orden":
            texto = ",".join(v) if isinstance(v, (list, tuple)) else str(v)
            if texto != d:
                argv += [c.flag, texto]
            continue
        if c.tipo in ("entero", "decimal"):
            if d is not None and float(v) == float(d):
                continue
            argv += [c.flag, str(int(v)) if c.tipo == "entero" else repr(float(v))]
            continue
        if str(v) == str(d):
            continue
        argv += [c.flag, str(v)]
    return argv


def parsear(argv: List[str]):
    """Namespace igual al de la terminal (lanza ErrorValidacion si algún valor es inválido)."""
    return crear_parser().parse_args(argv)


def config_desde_argv(argv: List[str]):
    import main
    return main.construir_config(parsear(argv))
