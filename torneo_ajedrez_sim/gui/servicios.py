"""Servicios de la GUI independientes de Qt: ajustes persistentes, Stockfish, historial y resultados."""
from __future__ import annotations

import csv
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import threading
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from gui.esquema import CAMPOS, POR_DEST, defaults_gui

VERSION_AJUSTES = 1


# ----------------------------------------------------------------------------
# Carpetas y ajustes persistentes
# ----------------------------------------------------------------------------
def carpeta_datos_usuario() -> Path:
    """Carpeta de datos de la aplicación (ajustes, resultados y caché por defecto)."""
    base = os.environ.get("LOCALAPPDATA")
    if base:
        return Path(base) / "TorneoAjedrezSim"
    return Path.home() / ".torneo_ajedrez_sim"


def carpeta_resultados_defecto() -> Path:
    docs = Path.home() / "Documents"
    return (docs if docs.exists() else Path.home()) / "TorneoAjedrezSim"


class Ajustes:
    """Preferencias de la interfaz y últimos parámetros (JSON). No guarda credenciales."""

    def __init__(self, ruta: Optional[Path] = None) -> None:
        self.ruta = Path(ruta) if ruta else carpeta_datos_usuario() / "gui_settings.json"
        self.datos: Dict[str, Any] = {}
        self.cargar()

    # ------------------------------------------------------------------
    def defaults(self) -> Dict[str, Any]:
        return defaults_gui(carpeta_resultados_defecto())

    def cargar(self) -> None:
        try:
            with open(self.ruta, "r", encoding="utf-8") as f:
                self.datos = json.load(f)
        except (FileNotFoundError, json.JSONDecodeError, OSError):
            self.datos = {}
        if self.datos.get("version") != VERSION_AJUSTES:
            self.datos = {"version": VERSION_AJUSTES}

    def guardar(self) -> None:
        self.ruta.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.ruta.with_suffix(".tmp")
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(self.datos, f, ensure_ascii=False, indent=1)
        os.replace(tmp, self.ruta)

    def restablecer(self) -> None:
        self.datos = {"version": VERSION_AJUSTES}
        self.guardar()

    # ------------------------------------------------------------------
    @property
    def tema(self) -> str:
        return self.datos.get("tema", "oscuro")

    @tema.setter
    def tema(self, valor: str) -> None:
        self.datos["tema"] = valor

    @property
    def ultimo_archivo(self) -> Optional[str]:
        return self.datos.get("ultimo_archivo")

    @ultimo_archivo.setter
    def ultimo_archivo(self, valor: Optional[str]) -> None:
        self.datos["ultimo_archivo"] = valor

    def valores(self) -> Dict[str, Any]:
        """Valores del formulario: los guardados sobre los de fábrica (solo claves conocidas)."""
        v = self.defaults()
        for k, x in (self.datos.get("valores") or {}).items():
            if k in POR_DEST and POR_DEST[k].guardar:
                v[k] = x
        return v

    def guardar_valores(self, valores: Dict[str, Any]) -> None:
        self.datos["valores"] = {k: x for k, x in valores.items() if k in POR_DEST and POR_DEST[k].guardar}

    def ventana(self) -> Optional[List[int]]:
        return self.datos.get("ventana")

    def guardar_ventana(self, x: int, y: int, ancho: int, alto: int) -> None:
        self.datos["ventana"] = [x, y, ancho, alto]


# ----------------------------------------------------------------------------
# Stockfish
# ----------------------------------------------------------------------------
def _flags_sin_ventana() -> int:
    return 0x08000000 if sys.platform == "win32" else 0     # CREATE_NO_WINDOW


def buscar_stockfish() -> List[str]:
    """Rutas probables de Stockfish en el equipo (no ejecuta nada)."""
    encontrados: List[str] = []
    en_path = shutil.which("stockfish")
    if en_path:
        encontrados.append(en_path)
    patrones = []
    if sys.platform == "win32":
        patrones = [Path("C:/stockfish"), Path("C:/Program Files/Stockfish"), Path.home() / "Downloads",
                    Path.home() / "Desktop"]
    else:
        patrones = [Path("/usr/games"), Path("/usr/local/bin"), Path.home() / "stockfish"]
    for base in patrones:
        if not base.exists():
            continue
        try:
            for ruta in list(base.glob("stockfish*.exe")) + list(base.glob("*/stockfish*.exe")) \
                    + list(base.glob("stockfish*")) + list(base.glob("*/stockfish*")):
                if ruta.is_file() and ruta.suffix.lower() in ("", ".exe") and str(ruta) not in encontrados:
                    encontrados.append(str(ruta))
        except OSError:
            continue
    return encontrados[:10]


def verificar_stockfish(ruta: str, timeout: float = 10.0) -> Tuple[bool, str]:
    """Comprueba que el ejecutable responde al protocolo UCI. Devuelve (ok, mensaje)."""
    if not ruta:
        return False, "No se ha indicado la ruta de Stockfish."
    p = Path(ruta)
    if not p.is_file():
        return False, f"No existe el archivo: {ruta}"
    try:
        proc = subprocess.Popen([str(p)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                text=True, creationflags=_flags_sin_ventana())
    except OSError as exc:
        return False, f"No se pudo ejecutar el archivo ({exc}). ¿Es el ejecutable correcto para su Windows?"
    nombre = {"id": None, "ok": False}

    def leer() -> None:
        try:
            for linea in proc.stdout:                       # type: ignore[union-attr]
                if linea.startswith("id name"):
                    nombre["id"] = linea[7:].strip()
                if linea.strip() == "uciok":
                    nombre["ok"] = True
                    return
        except Exception:
            return

    hilo = threading.Thread(target=leer, daemon=True)
    hilo.start()
    try:
        proc.stdin.write("uci\n")                           # type: ignore[union-attr]
        proc.stdin.flush()                                  # type: ignore[union-attr]
    except OSError:
        pass
    hilo.join(timeout)
    try:
        if proc.poll() is None:
            try:
                proc.stdin.write("quit\n")                  # type: ignore[union-attr]
                proc.stdin.flush()                          # type: ignore[union-attr]
            except OSError:
                pass
            try:
                proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                proc.terminate()
    finally:
        try:
            proc.kill()
        except OSError:
            pass
        for flujo in (proc.stdin, proc.stdout):
            try:
                if flujo:
                    flujo.close()
            except OSError:
                pass
    if nombre["ok"]:
        return True, f"Stockfish funciona correctamente: {nombre['id'] or 'motor UCI'}"
    return False, "El archivo se ejecutó pero no respondió como un motor UCI (¿es realmente Stockfish?)."


# ----------------------------------------------------------------------------
# Estado del sistema
# ----------------------------------------------------------------------------
DEPENDENCIAS = (("chess", "python-chess"), ("numpy", "numpy"), ("scipy", "scipy"), ("pandas", "pandas"),
                ("openpyxl", "openpyxl (Excel)"), ("requests", "requests"), ("matplotlib", "matplotlib"),
                ("reportlab", "reportlab (PDF)"))


def estado_sistema(carpeta_salida: str) -> List[Tuple[str, bool, str]]:
    """Lista (nombre, correcto, detalle) con comprobaciones básicas del entorno."""
    filas: List[Tuple[str, bool, str]] = [("Python", True, sys.version.split()[0])]
    for modulo, nombre in DEPENDENCIAS:
        ok = importlib.util.find_spec(modulo) is not None
        filas.append((nombre, ok, "instalado" if ok else "NO instalado (pip install -r requirements.txt)"))
    try:
        Path(carpeta_salida).mkdir(parents=True, exist_ok=True)
        prueba = Path(carpeta_salida) / ".escritura"
        prueba.write_text("ok")
        prueba.unlink()
        filas.append(("Carpeta de resultados", True, str(carpeta_salida)))
    except OSError as exc:
        filas.append(("Carpeta de resultados", False, f"sin permiso de escritura: {exc}"))
    return filas


# ----------------------------------------------------------------------------
# Historial y resultados (leen los archivos que ya genera el programa)
# ----------------------------------------------------------------------------
def _leer_json(ruta: Path) -> Optional[Any]:
    try:
        with open(ruta, "r", encoding="utf-8") as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError, OSError):
        return None


def nombres_participantes(dir_torneo: Path) -> List[str]:
    v = _leer_json(dir_torneo / "datos" / "validacion.json") or {}
    return [p.get("nombre_real", "?") for p in v.get("participantes", [])]


def resumen_torneo(dir_torneo: Path) -> Dict[str, Any]:
    """Resumen de una carpeta de torneo (None en lo que no exista: nunca se inventan datos)."""
    estado = _leer_json(dir_torneo / "estado.json") or {}
    html, pdf, log = dir_torneo / "informe.html", dir_torneo / "informe.pdf", dir_torneo / "registro.log"
    fecha = None
    for ref in (html, dir_torneo / "estado.json"):
        if ref.exists():
            fecha = datetime.fromtimestamp(ref.stat().st_mtime)
            break
    nombres = nombres_participantes(dir_torneo)
    return {
        "nombre": dir_torneo.name, "ruta": str(dir_torneo), "fecha": fecha,
        "participantes": nombres, "n_participantes": len(nombres) or None,
        "completo": bool(estado.get("informe")),
        "html": str(html) if html.exists() else None, "pdf": str(pdf) if pdf.exists() else None,
        "log": str(log) if log.exists() else None,
        "configuracion": _leer_json(dir_torneo / "datos" / "configuracion.json"),
        "etapas": estado,
    }


def listar_historial(carpeta_salida: str) -> List[Dict[str, Any]]:
    base = Path(carpeta_salida)
    if not base.is_dir():
        return []
    items = []
    for d in base.iterdir():
        if d.is_dir() and ((d / "estado.json").exists() or (d / "informe.html").exists()):
            items.append(resumen_torneo(d))
    items.sort(key=lambda x: x["fecha"] or datetime.min, reverse=True)
    return items


def leer_resultados(dir_torneo: Path) -> Dict[str, Any]:
    """Datos que produjo el motor (simulacion.json, predicciones.json, estado.json). No recalcula nada."""
    base = resumen_torneo(dir_torneo)
    sim = _leer_json(dir_torneo / "datos" / "simulacion.json") or {}
    pred = _leer_json(dir_torneo / "datos" / "predicciones.json") or []
    tabla = sim.get("tabla", [])
    etapas = base["etapas"]
    base.update({
        "n_simulaciones": sim.get("n_sim"), "desempates": sim.get("desempates"),
        "n_enfrentamientos": len(pred) or None,
        "partidas_unicas": (etapas.get("descarga") or {}).get("unicas") if isinstance(etapas.get("descarga"), dict) else None,
        "partidas_analizadas": (etapas.get("analisis") or {}).get("partidas") if isinstance(etapas.get("analisis"), dict) else None,
        "tabla": tabla,
        "favoritos": sorted(tabla, key=lambda f: -f.get("p_primero", 0))[:3],
        "top": sorted(tabla, key=lambda f: -f.get("p_top4", 0)),
        "csv": str(dir_torneo / "datos" / "clasificacion_esperada.csv") if (dir_torneo / "datos" / "clasificacion_esperada.csv").exists() else None,
    })
    return base


# ----------------------------------------------------------------------------
# Utilidades de archivos
# ----------------------------------------------------------------------------
def abrir_ruta(ruta: str) -> None:
    """Abre un archivo o carpeta con la aplicación predeterminada del sistema."""
    if sys.platform == "win32":
        os.startfile(ruta)                                  # type: ignore[attr-defined]
    elif sys.platform == "darwin":
        subprocess.Popen(["open", ruta])
    else:
        subprocess.Popen(["xdg-open", ruta])


COLUMNAS_CSV = ["nombre_real", "usuario_lichess", "usuario_chesscom", "elo_fide", "elo_lichess", "elo_chesscom"]


def escribir_participantes_csv(participantes: List[Any], ruta: Path) -> Path:
    """Guarda una copia de trabajo de la lista (el archivo original del usuario nunca se modifica)."""
    ruta = Path(ruta)
    ruta.parent.mkdir(parents=True, exist_ok=True)
    with open(ruta, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(COLUMNAS_CSV)
        for p in participantes:
            w.writerow([p.nombre_real, p.usuario_lichess or "", p.usuario_chesscom or "",
                        p.elo_fide or "", p.elo_lichess or "", p.elo_chesscom or ""])
    return ruta


def formato_fecha(d: Optional[datetime]) -> str:
    return d.strftime("%d/%m/%Y %H:%M") if d else "—"


# ----------------------------------------------------------------------------
# Revisión de la configuración y verificación de cuentas (reutilizan la lógica existente)
# ----------------------------------------------------------------------------
def resumen_configuracion(cfg: Any, n_jugadores: int, archivo: str, lista_modificada: bool) -> List[Tuple[str, str]]:
    """Filas (etiqueta, valor) para la pantalla de revisión, tomadas de la Config real."""
    def fecha(d: Any, defecto: str) -> str:
        return d.strftime("%d/%m/%Y") if d else defecto
    motor = "Omitido (solo ratings y resultados)" if cfg.sin_motor else (cfg.stockfish or "NO indicado")
    nombres = {"lichess": "Lichess", "chesscom": "Chess.com"}
    return [
        ("Archivo de participantes", archivo + (" (con participantes eliminados: se usa una copia de trabajo)" if lista_modificada else "")),
        ("Número de jugadores", str(n_jugadores)),
        ("Nombre del torneo", cfg.nombre_torneo),
        ("Control de tiempo", f"{cfg.control}  ({cfg.base_objetivo} s + {cfg.inc_objetivo} s)"),
        ("Plataformas", ", ".join(nombres.get(p, p) for p in cfg.plataformas)),
        ("Periodo de partidas", f"{fecha(cfg.desde, 'sin límite')} → {fecha(cfg.hasta, 'hoy')}"),
        ("Ritmos aceptados", ", ".join(cfg.ritmos) + (f"  (blitz con peso {cfg.pesos_categoria.get('complementaria', 0):g})" if cfg.incluir_blitz else "")),
        ("Máx. partidas por jugador", str(cfg.max_partidas_jugador)),
        ("Rating mínimo del oponente", str(cfg.rating_min_oponente) if cfg.rating_min_oponente else "sin filtro"),
        ("Partidas clasificatorias", cfg.clasificatorias),
        ("Simulaciones Monte Carlo", f"{cfg.simulaciones:,}".replace(",", ".")),
        ("Desempates", ", ".join(cfg.desempates) or "solo sorteo"),
        ("Stockfish", motor),
        ("Análisis del motor", f"profundidad {cfg.profundidad or '—'}, tiempo/pos. {cfg.tiempo_analisis or '—'}, hilos {cfg.nucleos}, "
                               f"hash {cfg.hash_mb} MB, procesos {cfg.procesos}"),
        ("Partidas analizadas por jugador", f"hasta {cfg.max_partidas_analisis}"),
        ("Carpeta de resultados", str(cfg.dir_torneo)),
        ("Carpeta de caché", str(cfg.directorio_cache)),
        ("Solo validar", "sí" if cfg.solo_validar else "no"),
    ]


def verificar_cuentas(participantes: List[Any], valores: Dict[str, Any]) -> Tuple[List[Any], List[Any]]:
    """Comprueba las cuentas con las API (misma función que usa el programa).

    Trabaja sobre COPIAS de los participantes. Devuelve (copias_validadas, problemas).
    """
    import copy
    from config import Config
    from chesscom_api import ClienteChessCom
    from data_cache import CacheDatos
    from lichess_api import ClienteLichess
    from participant_loader import validar_cuentas_online

    ua = f"TorneoAjedrezSim/1.0 (simulacion predictiva; contacto: {valores.get('contacto')})" if valores.get("contacto") else None
    kw: Dict[str, Any] = {"directorio_cache": Path(valores.get("cache") or carpeta_datos_usuario() / "cache")}
    if ua:
        kw["user_agent"] = ua
    if valores.get("lichess_token"):
        kw["lichess_token"] = valores["lichess_token"]
    cfg = Config(**kw)
    cache = CacheDatos(cfg.directorio_cache)
    copias = copy.deepcopy(participantes)
    problemas = validar_cuentas_online(copias, {"lichess": ClienteLichess(cfg, cache), "chesscom": ClienteChessCom(cfg, cache)})
    return copias, problemas


def rating_visible(p: Any, plataforma: str) -> Tuple[Optional[float], str]:
    """Rating a mostrar (declarado o de la API) con su origen, usando la misma función del modelo."""
    from config import Config
    from rating_model import rating_plataforma
    r, _prov, origen = rating_plataforma(p, plataforma, Config())
    return r, origen
