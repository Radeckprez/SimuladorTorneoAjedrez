"""Simulación predictiva de un torneo de ajedrez Round Robin a una vuelta.

Ejemplo (Windows PowerShell):
    python main.py --archivo participantes.xlsx --control "30+30" --simulaciones 10000 `
        --stockfish "C:\\stockfish\\stockfish.exe"

Cada etapa guarda su avance (caché de descargas, de partidas analizadas y estado.json),
por lo que si el proceso se interrumpe basta con volver a ejecutar el mismo comando.
"""
from __future__ import annotations

import argparse
import csv
import dataclasses
import json
import sys
import time
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional

import numpy as np

from config import CAT_COMPLEMENTARIA, DESEMPATES_VALIDOS, Config
from data_cache import CacheDatos, PuntoControl
from models import PartidaJugador, PerfilJugador, RegistroPartida
from utils import Cancelado, ErrorRed, ErrorValidacion, configurar_logging, evento, iterar, log


# ----------------------------------------------------------------------------
# Argumentos
# ----------------------------------------------------------------------------
def _fecha(txt: str) -> date:
    try:
        return datetime.strptime(txt, "%Y-%m-%d").date()
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"Fecha inválida '{txt}' (use AAAA-MM-DD)") from exc


def crear_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Simulación predictiva de un torneo Round Robin con datos de Lichess y Chess.com.")
    p.add_argument("--archivo", required=True, type=Path, help="CSV o XLSX con los participantes")
    p.add_argument("--control", default="30+30", help="Control de tiempo 'minutos+incremento' (por defecto 30+30)")
    p.add_argument("--simulaciones", type=int, default=10000, help="Número de simulaciones Monte Carlo (>= 1000)")
    p.add_argument("--stockfish", type=str, default=None, help="Ruta del ejecutable de Stockfish")
    p.add_argument("--nombre-torneo", default=None, help="Nombre del torneo (carpeta de salida). Por defecto, el nombre del archivo")
    p.add_argument("--salida", type=Path, default=Path("salida"), help="Carpeta base de salida")
    p.add_argument("--cache", type=Path, default=Path("cache"), help="Carpeta de caché (compartida entre torneos)")
    p.add_argument("--semilla", type=int, default=12345)
    p.add_argument("--top", type=int, default=4, help="Tamaño del grupo de cabeza a estimar (por defecto 4)")
    g = p.add_argument_group("filtros de datos")
    g.add_argument("--desde", type=_fecha, default=None, help="Fecha inicial AAAA-MM-DD (por defecto, últimos 24 meses)")
    g.add_argument("--hasta", type=_fecha, default=None, help="Fecha final AAAA-MM-DD")
    g.add_argument("--max-partidas-jugador", type=int, default=1500)
    g.add_argument("--max-descarga-lichess", type=int, default=3000)
    g.add_argument("--plataformas", nargs="+", choices=["lichess", "chesscom"], default=["lichess", "chesscom"])
    g.add_argument("--ritmos", nargs="+", choices=["blitz", "rapid", "classical"], default=["rapid", "classical"])
    g.add_argument("--incluir-blitz", action="store_true", help="Usa también partidas blitz (categoría complementaria de peso bajo)")
    g.add_argument("--peso-blitz", type=float, default=0.1, help="Peso estadístico del blitz frente a 1.0 de las exactas (por defecto 0.1)")
    g.add_argument("--vida-media-dias", type=int, default=365, help="Días en que una partida pierde la mitad de su prioridad por antigüedad")
    g.add_argument("--rating-min-oponente", type=int, default=None)
    g.add_argument("--clasificatorias", choices=["todas", "clasificatorias", "no_clasificatorias"], default="todas")
    g.add_argument("--lichess-token", default=None, help="Token personal de Lichess (opcional; sube el límite de peticiones)")
    g.add_argument("--contacto", default=None, help="Correo de contacto para el User-Agent (recomendado por Chess.com)")
    m = p.add_argument_group("motor")
    m.add_argument("--profundidad", type=int, default=None, help="Profundidad de Stockfish (por defecto 12)")
    m.add_argument("--tiempo-analisis", type=float, default=None, help="Segundos por posición (alternativa a la profundidad)")
    m.add_argument("--nucleos", type=int, default=None, help="Hilos totales de Stockfish")
    m.add_argument("--hash", type=int, default=256, dest="hash_mb", help="Memoria hash en MB")
    m.add_argument("--procesos", type=int, default=1, help="Procesos de análisis en paralelo")
    m.add_argument("--max-partidas-analisis", type=int, default=60, help="Máximo de partidas analizadas por jugador")
    m.add_argument("--sin-motor", action="store_true", help="Omitir el análisis con Stockfish (solo ratings y resultados)")
    s = p.add_argument_group("simulación")
    s.add_argument("--desempates", default="resultado_particular,victorias,sonneborn_berger",
                   help=f"Criterios en orden, separados por comas. Válidos: {', '.join(DESEMPATES_VALIDOS)}")
    p.add_argument("--solo-validar", action="store_true", help="Solo valida el archivo y las cuentas, sin descargar")
    p.add_argument("--nivel-log", default="INFO", choices=["DEBUG", "INFO", "WARNING", "ERROR"])
    return p


def construir_config(a: argparse.Namespace) -> Config:
    kw: Dict[str, Any] = dict(
        archivo=a.archivo, nombre_torneo=a.nombre_torneo or a.archivo.stem, directorio_salida=a.salida,
        directorio_cache=a.cache, control=a.control, simulaciones=a.simulaciones, semilla=a.semilla,
        desempates=tuple(x.strip() for x in a.desempates.split(",") if x.strip()), puestos_top=a.top,
        plataformas=tuple(a.plataformas), desde=a.desde or (date.today() - timedelta(days=730)), hasta=a.hasta,
        max_partidas_jugador=a.max_partidas_jugador, max_descarga_lichess=a.max_descarga_lichess,
        ritmos=tuple(a.ritmos), rating_min_oponente=a.rating_min_oponente, clasificatorias=a.clasificatorias,
        stockfish=a.stockfish, tiempo_analisis=a.tiempo_analisis, hash_mb=a.hash_mb, procesos=max(1, a.procesos),
        max_partidas_analisis=a.max_partidas_analisis, sin_motor=a.sin_motor, nivel_log=a.nivel_log,
        solo_validar=a.solo_validar, incluir_blitz=a.incluir_blitz, vida_media_dias=a.vida_media_dias)
    pesos = dict(Config().pesos_categoria)
    pesos[CAT_COMPLEMENTARIA] = a.peso_blitz
    kw["pesos_categoria"] = pesos
    if a.profundidad is not None:
        kw["profundidad"] = a.profundidad
    elif a.tiempo_analisis is not None:
        kw["profundidad"] = None      # solo límite de tiempo por posición
    if a.nucleos:
        kw["nucleos"] = a.nucleos
    if a.lichess_token:
        kw["lichess_token"] = a.lichess_token
    if a.contacto:
        kw["user_agent"] = f"TorneoAjedrezSim/1.0 (simulacion predictiva; contacto: {a.contacto})"
    return Config(**kw)


# ----------------------------------------------------------------------------
# Utilidades de salida
# ----------------------------------------------------------------------------
def _json_default(o: Any) -> Any:
    if isinstance(o, (np.integer,)):
        return int(o)
    if isinstance(o, (np.floating,)):
        return float(o)
    if isinstance(o, np.ndarray):
        return o.tolist()
    if dataclasses.is_dataclass(o) and not isinstance(o, type):
        return dataclasses.asdict(o)
    if isinstance(o, (date, datetime)):
        return o.isoformat()
    if isinstance(o, Path):
        return str(o)
    return str(o)


def guardar_json(ruta: Path, datos: Any) -> None:
    ruta.parent.mkdir(parents=True, exist_ok=True)
    ruta.write_text(json.dumps(datos, ensure_ascii=False, indent=1, default=_json_default), encoding="utf-8")


def perfil_a_dict(p: PerfilJugador) -> Dict[str, Any]:
    d = {f.name: getattr(p, f.name) for f in dataclasses.fields(p) if f.name not in ("juegos", "participante")}
    d["participante"] = dataclasses.asdict(p.participante)
    d["n_partidas_utilizadas"] = len(p.juegos)
    return d


# ----------------------------------------------------------------------------
# Pipeline
# ----------------------------------------------------------------------------
def ejecutar(cfg: Config, consola: bool = True) -> int:
    from chesscom_api import ClienteChessCom
    from engine_analyzer import AnalizadorMotor
    from lichess_api import ClienteLichess
    from matchup_predictor import ModeloEnfrentamientos
    from matchup_summary import resumen_partida
    from monte_carlo import simular_torneo
    from participant_loader import cargar_participantes, validar_cuentas_online
    from pgn_manager import (AlmacenPartidas, asignar_partidas, cargar_chesscom_mes, cargar_lichess,
                             exportar_pgn, seleccionar_utiles)
    from player_profile import DIMENSIONES, calcular_indices_relativos, construir_perfil, generar_recomendaciones
    from rating_model import calibrar, resolver_ratings
    from report_generator import ContextoInforme, generar_informes
    from style_analyzer import etiquetar_estilos
    from tournament_scheduler import generar_calendario

    t0 = time.time()
    dir_t = cfg.dir_torneo
    dir_t.mkdir(parents=True, exist_ok=True)
    configurar_logging(dir_t / "registro.log", cfg.nivel_log, consola)
    estado = PuntoControl(dir_t / "estado.json")
    cache = CacheDatos(cfg.directorio_cache)
    log.info("Torneo '%s' | control %s | salida: %s", cfg.nombre_torneo, cfg.control, dir_t)

    # Configuración utilizada (sin credenciales): la consulta el historial de la interfaz gráfica
    cfg_guardable = {k: v for k, v in dataclasses.asdict(cfg).items() if k != "lichess_token"}
    guardar_json(dir_t / "datos" / "configuracion.json", cfg_guardable)
    TOTAL_ETAPAS = 9

    # 1) Participantes ---------------------------------------------------------
    evento("etapa", 1, TOTAL_ETAPAS, "Validando participantes y cuentas")
    participantes, problemas = cargar_participantes(cfg.archivo)
    log.info("%d participantes cargados", len(participantes))
    clientes: Dict[str, Any] = {}
    if "lichess" in cfg.plataformas:
        clientes["lichess"] = ClienteLichess(cfg, cache)
    if "chesscom" in cfg.plataformas:
        clientes["chesscom"] = ClienteChessCom(cfg, cache)
    try:
        problemas += validar_cuentas_online(participantes, clientes)
    except ErrorRed as exc:
        log.error("No se pudieron validar las cuentas (sin conexión?): %s", exc)
        return 3
    guardar_json(dir_t / "datos" / "validacion.json",
                 {"participantes": participantes, "problemas": [str(p) for p in problemas]})
    estado.marcar("validacion", datetime.now().isoformat())
    if cfg.solo_validar:
        log.info("Validación terminada (--solo-validar).")
        return 0

    # 2) Descarga y parseo -----------------------------------------------------
    evento("etapa", 2, TOTAL_ETAPAS, "Descargando partidas")
    leidas_total = 0
    almacen = AlmacenPartidas()
    for p in participantes:
        evento("jugador", p.nombre_real)
        for plat, usuario in p.cuentas().items():
            if plat not in clientes:
                continue
            try:
                if plat == "lichess":
                    ruta = clientes["lichess"].descargar_partidas(usuario)
                    regs = cargar_lichess(ruta, cache) if ruta.exists() else []
                else:
                    rutas = clientes["chesscom"].descargar_partidas(usuario)
                    regs = []
                    for r in rutas:
                        regs += cargar_chesscom_mes(r, cache)
                nuevas = almacen.agregar_varias(regs)
                leidas_total += len(regs)
                evento("contador", "partidas_leidas", leidas_total)
                evento("contador", "partidas_unicas", len(almacen))
                log.info("%s/%s (%s): %d partidas leídas, %d nuevas únicas", plat, usuario, p.nombre_real, len(regs), nuevas)
            except (ErrorRed, OSError) as exc:
                log.error("Fallo al obtener partidas de %s/%s: %s (se continúa con los demás)", plat, usuario, exc)
                p.cuentas_invalidas.append(f"{plat}:descarga_incompleta")
    log.info("Partidas únicas: %d (duplicadas descartadas: %d, coincidencias dudosas: %d)",
             len(almacen), almacen.duplicadas, almacen.conflictos)
    estado.marcar("descarga", {"unicas": len(almacen)})

    # 3) Asignación, filtros y clasificación -------------------------------------
    evento("etapa", 3, TOTAL_ETAPAS, "Clasificando partidas y exportando PGN")
    todas = asignar_partidas(almacen, participantes, cfg)
    utiles = {pid: seleccionar_utiles(pgs, cfg) for pid, pgs in todas.items()}
    exportar_pgn(participantes, utiles, dir_t, cache, clientes.get("lichess"))
    estado.marcar("pgn", True)

    # 4) Ratings y calibración ---------------------------------------------------
    evento("etapa", 4, TOTAL_ETAPAS, "Calibrando el modelo de probabilidades")
    ratings, escala = resolver_ratings(participantes, cfg)
    sin_rating = [p.nombre_real for p in participantes if ratings[p.id].rating is None]
    if sin_rating:
        raise ErrorValidacion("Sin ningún rating (declarado ni de las plataformas) para: " + ", ".join(sin_rating)
                              + ". Indique elo_fide/elo_lichess/elo_chesscom en el archivo.")
    unicas: Dict[str, RegistroPartida] = {}
    for pgs in utiles.values():
        for pg in pgs:
            unicas[pg.registro.game_id] = pg.registro
    cal = calibrar(list(unicas.values()), cfg)

    # 5) Análisis con Stockfish --------------------------------------------------
    evento("etapa", 5, TOTAL_ETAPAS, "Analizando partidas con Stockfish" if not cfg.sin_motor else "Análisis con motor omitido")
    analisis: Dict[str, dict] = {}
    if cfg.sin_motor:
        log.warning("Análisis con motor omitido (--sin-motor): no habrá métricas de fases ni estilo.")
    else:
        if not cfg.stockfish:
            raise ErrorValidacion("Indique --stockfish con la ruta del ejecutable, o use --sin-motor.")
        analizador = AnalizadorMotor(cfg, cache)
        seleccion: Dict[str, RegistroPartida] = {}
        for pgs in utiles.values():
            for pg in pgs[:cfg.max_partidas_analisis]:
                seleccion[pg.registro.game_id] = pg.registro
        log.info("Partidas únicas a analizar: %d", len(seleccion))
        analisis = analizador.analizar(list(seleccion.values()))
        estado.marcar("analisis", {"partidas": len(analisis)})
        evento("contador", "partidas_analizadas", len(analisis))

    # 6) Perfiles ------------------------------------------------------------------
    evento("etapa", 6, TOTAL_ETAPAS, "Construyendo perfiles de los jugadores")
    perfiles: List[PerfilJugador] = []
    for p in iterar(participantes, "Perfiles"):
        evento("jugador", p.nombre_real)
        perfiles.append(construir_perfil(p, ratings[p.id], todas[p.id], utiles[p.id], analisis, cal, cfg))
    avisos = list(escala.advertencias)
    avisos += calcular_indices_relativos(perfiles, cfg)
    avisos += etiquetar_estilos(perfiles, cfg)
    for pf in perfiles:
        generar_recomendaciones(pf, cfg)
    if cal.origen == "prior":
        avisos.append("El modelo usa parámetros por defecto (pocas partidas con ratings de ambos jugadores): menor precisión.")
    if cfg.sin_motor:
        avisos.append("Sin análisis de motor: las predicciones usan solo rating, rendimiento y color.")
    estado.marcar("perfiles", True)

    # 7) Calendario, predicciones y resúmenes -------------------------------------
    evento("etapa", 7, TOTAL_ETAPAS, "Prediciendo cada enfrentamiento")
    ids = [p.id for p in participantes]
    calendario = generar_calendario(len(ids), cfg.semilla)
    modelo = ModeloEnfrentamientos(perfiles, cal, cfg)
    predicciones: Dict[Any, Any] = {}
    resumenes: Dict[Any, Any] = {}
    for m in iterar(calendario.partidos(), "Enfrentamientos"):
        pred = modelo.predecir(ids[m.blancas], ids[m.negras])
        predicciones[(m.blancas, m.negras)] = pred
        resumenes[(m.blancas, m.negras)] = resumen_partida(pred, perfiles[m.blancas], perfiles[m.negras])

    # 8) Monte Carlo ----------------------------------------------------------------
    evento("etapa", 8, TOTAL_ETAPAS, "Simulación Monte Carlo")
    sd = modelo.sd_jugadores()
    mc = simular_torneo(calendario, predicciones, np.array([sd[i] for i in ids]), cal, ids, cfg.simulaciones,
                        cfg.semilla, cfg.desempates, cfg.puestos_top)
    estado.marcar("simulacion", {"n": cfg.simulaciones})

    # 9) Datos y informe --------------------------------------------------------------
    evento("etapa", 9, TOTAL_ETAPAS, "Generando informes HTML y PDF")
    nombres = [p.nombre_real for p in participantes]
    guardar_json(dir_t / "datos" / "perfiles.json", [perfil_a_dict(p) for p in perfiles])
    guardar_json(dir_t / "datos" / "calibracion.json", {"calibracion": cal, "escala_ratings": escala})
    guardar_json(dir_t / "datos" / "predicciones.json", [
        {"ronda": m.ronda, "blancas": nombres[m.blancas], "negras": nombres[m.negras],
         **dataclasses.asdict(predicciones[(m.blancas, m.negras)])} for m in calendario.partidos()])
    guardar_json(dir_t / "datos" / "simulacion.json", {
        "n_sim": mc.n_sim, "desempates": mc.desempates, "tabla": [{"jugador": nombres[i], **f} for i, f in enumerate(mc.tabla)]})
    with open(dir_t / "datos" / "clasificacion_esperada.csv", "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f, delimiter=";")
        w.writerow(["jugador", "puntos_esperados", "p_primero", "p_top2", f"p_top{mc.top_k}", "p_ultimo", "posicion_media"])
        for i, fila in enumerate(mc.tabla):
            w.writerow([nombres[i], f"{fila['puntos_esperados']:.3f}", f"{fila['p_primero']:.4f}", f"{fila['p_top2']:.4f}",
                        f"{fila['p_top4']:.4f}", f"{fila['p_ultimo']:.4f}", f"{fila['posicion_media']:.3f}"])
    ctx = ContextoInforme(
        cfg=cfg, perfiles=perfiles, escala=escala, cal=cal, calendario=calendario, predicciones=predicciones,
        resumenes=resumenes, mc=mc, avisos=avisos, dims=DIMENSIONES,
        totales={"unicas": len(almacen), "duplicadas": almacen.duplicadas,
                 "utiles": sum(len(v) for v in utiles.values()), "analizadas": len(analisis)})
    ruta_html, ruta_pdf = generar_informes(ctx, dir_t)
    estado.marcar("informe", True)
    log.info("Informe HTML: %s", ruta_html)
    log.info("Informe PDF: %s", ruta_pdf or "no generado")
    log.info("Terminado en %.1f minutos.", (time.time() - t0) / 60)
    return 0


def main(argv: Optional[List[str]] = None) -> int:
    args = crear_parser().parse_args(argv)
    try:
        cfg = construir_config(args)
        return ejecutar(cfg)
    except ErrorValidacion as exc:
        print(f"\nERROR DE VALIDACIÓN: {exc}", file=sys.stderr)
        return 2
    except Cancelado:
        print("\nCancelado. Vuelva a ejecutar el mismo comando para reanudar desde la caché.", file=sys.stderr)
        return 130
    except KeyboardInterrupt:
        print("\nInterrumpido. Vuelva a ejecutar el mismo comando para reanudar desde la caché.", file=sys.stderr)
        return 130


if __name__ == "__main__":
    sys.exit(main())
