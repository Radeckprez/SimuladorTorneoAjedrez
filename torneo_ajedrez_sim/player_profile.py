"""Construcción del perfil completo de cada participante y comparación entre ellos."""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Sequence

from config import CAT_COMPLEMENTARIA, CAT_EXACTA, CAT_SIMILAR, CATEGORIAS, Config
from models import PartidaJugador, PerfilJugador, Participante, RatingResuelto
from opening_analyzer import analizar_aperturas
from phase_analyzer import analizar_fases
from pgn_manager import contar_categorias
from rating_model import Calibracion, rating_plataforma, residuos_elo
from stats_helpers import desviacion, mediana, pov, resumen_resultados, zscores
from style_analyzer import calcular_metricas
from time_analyzer import analizar_tiempo

DIMENSIONES = [
    ("apertura", "Apertura"), ("medio_juego", "Medio juego"), ("final", "Finales"),
    ("tactica", "Táctica"), ("conversion", "Conversión de ventajas"), ("defensa", "Defensa"),
    ("tiempo", "Gestión del tiempo"), ("rendimiento", "Rendimiento vs. rating"),
    ("consistencia", "Consistencia"),
]
NOMBRES_DIM = dict(DIMENSIONES)


def _bandas_rival(pgs: Sequence[PartidaJugador]) -> Dict[str, Dict[str, Any]]:
    bandas: Dict[str, List[PartidaJugador]] = {"rival_mas_debil": [], "rival_similar": [], "rival_mas_fuerte": []}
    for pg in pgs:
        if pg.elo_propio is None or pg.elo_rival is None:
            continue
        d = pg.elo_rival - pg.elo_propio
        bandas["rival_mas_debil" if d < -100 else "rival_mas_fuerte" if d > 100 else "rival_similar"].append(pg)
    return {k: resumen_resultados(v) for k, v in bandas.items()}


def _consistencia(pgs: Sequence[PartidaJugador], bloque: int = 10) -> Dict[str, Any]:
    ordenadas = sorted(pgs, key=lambda p: p.registro.timestamp)
    bloques = [ordenadas[i:i + bloque] for i in range(0, len(ordenadas) - bloque + 1, bloque)]
    puntos = [sum(p.puntos for p in b) / len(b) for b in bloques]
    return {"n_bloques": len(bloques), "sd": desviacion(puntos), "tamano_bloque": bloque}


def _evolucion_rating(pgs: Sequence[PartidaJugador]) -> Dict[str, Any]:
    """Mediana trimestral del rating propio (según los encabezados de las partidas)."""
    pools: Dict[tuple, List[PartidaJugador]] = defaultdict(list)
    for pg in pgs:
        if pg.elo_propio:
            pools[(pg.registro.plataforma, pg.registro.velocidad)].append(pg)
    if not pools:
        return {}
    salida: Dict[str, Any] = {}
    for plat in ("lichess", "chesscom"):
        candidatos = {k: v for k, v in pools.items() if k[0] == plat}
        if not candidatos:
            continue
        (_, vel), lista = max(candidatos.items(), key=lambda kv: len(kv[1]))
        trimestres: Dict[str, List[int]] = defaultdict(list)
        for pg in lista:
            d = datetime.fromtimestamp(pg.registro.timestamp, tz=timezone.utc)
            trimestres[f"{d.year}-T{(d.month - 1) // 3 + 1}"].append(pg.elo_propio)
        serie = [{"periodo": k, "mediana": mediana(v), "n": len(v)} for k, v in sorted(trimestres.items())]
        salida[plat] = {"modalidad": vel, "serie": serie,
                        "primero": serie[0]["mediana"] if serie else None,
                        "ultimo": serie[-1]["mediana"] if serie else None,
                        "maximo": max((s["mediana"] for s in serie), default=None)}
    return salida


def _errores_criticos(pgs: Sequence[PartidaJugador], analisis: Dict[str, dict], top: int = 5) -> List[Dict[str, Any]]:
    cand = []
    for pg in pgs:
        a = analisis.get(pg.registro.game_id)
        if not a:
            continue
        for i, m in enumerate(a["moves"]):
            if m["c"] == pg.color and m["cls"] == 3:
                cand.append({"fecha": pg.registro.fecha, "url": pg.registro.url, "jugada": i // 2 + 1,
                             "san": m["san"], "mejor": m["best"], "perdida_cp": m["cpl"], "fase": m["ph"],
                             "rival": pg.registro.negras if pg.color == "w" else pg.registro.blancas,
                             "wl": m["wl"]})
    cand.sort(key=lambda x: (-x["wl"], -x["perdida_cp"]))
    return cand[:top]


def construir_perfil(part: Participante, rating: RatingResuelto, todas: List[PartidaJugador],
                     utiles: List[PartidaJugador], analisis: Dict[str, dict],
                     cal: Calibracion, cfg: Config) -> PerfilJugador:
    perfil = PerfilJugador(participante=part, ratings=rating, juegos=utiles)
    perfil.conteo = {"por_categoria": contar_categorias(todas), "utiles": len(utiles),
                     "descargadas": len(todas)}
    perfil.n_eff = sum(pg.peso for pg in utiles)
    analizadas = [pg for pg in utiles if pg.registro.game_id in analisis]
    perfil.n_analizadas = len(analizadas)
    n_exactas = sum(1 for pg in utiles if pg.categoria == CAT_EXACTA)
    n_similares = sum(1 for pg in utiles if pg.categoria == CAT_SIMILAR)

    # ---- Advertencias de calidad de datos ----
    adv = perfil.advertencias
    if not utiles:
        adv.append("Sin partidas utilizables: la predicción se basa solo en rating (mayor incertidumbre).")
    elif n_exactas < cfg.min_exactas_recomendadas:
        adv.append(f"Solo {n_exactas} partidas con control exacto {cfg.control} "
                   f"({n_similares} similares): la predicción es menos precisa.")
    if utiles and not analisis:
        adv.append("Sin análisis de motor: no hay métricas de precisión, fases ni estilo.")
    elif utiles and perfil.n_analizadas < 15:
        adv.append(f"Solo {perfil.n_analizadas} partidas analizadas con motor: métricas de fase poco fiables.")
    n_blitz = sum(1 for pg in utiles if pg.categoria == CAT_COMPLEMENTARIA)
    if n_blitz:
        adv.append(f"Incluye {n_blitz} partidas blitz complementarias con peso bajo "
                   f"({cfg.pesos_categoria.get(CAT_COMPLEMENTARIA, 0):g} frente a 1.0 de las exactas).")
    if rating.advertencia:
        adv.append(rating.advertencia)
    for plat in part.cuentas_invalidas:
        adv.append(f"La cuenta de {'Lichess' if plat == 'lichess' else 'Chess.com'} indicada no existe o está cerrada.")

    # ---- Rendimiento ----
    res = {
        "global": resumen_resultados(utiles),
        "global_ponderado": resumen_resultados(utiles, ponderar=True),
        "blancas": resumen_resultados([p for p in utiles if p.color == "w"]),
        "negras": resumen_resultados([p for p in utiles if p.color == "b"]),
        "por_categoria": {c: resumen_resultados([p for p in utiles if p.categoria == c]) for c in CATEGORIAS[:4]},
        "por_plataforma": {}, "rivales": _bandas_rival(utiles),
        "consistencia": _consistencia(utiles), "evolucion_rating": _evolucion_rating(utiles),
        "residuo_elo": residuos_elo(utiles, cal),
    }
    for plat in ("lichess", "chesscom"):
        sub = [p for p in utiles if p.registro.plataforma == plat]
        if sub:
            r = resumen_resultados(sub)
            r["residuo_elo"] = residuos_elo(sub, cal)["total"]
            res["por_plataforma"][plat] = r
    if len(res["por_plataforma"]) == 2:
        res["dif_plataformas_elo"] = (res["por_plataforma"]["lichess"]["residuo_elo"]
                                      - res["por_plataforma"]["chesscom"]["residuo_elo"])
    # Ratings actuales por plataforma (declarado o API)
    actuales = {}
    for plat in ("lichess", "chesscom"):
        r, prov, origen = rating_plataforma(part, plat, cfg)
        if r is not None:
            actuales[plat] = {"rating": r, "provisional": prov, "origen": origen}
    res["ratings_actuales"] = actuales
    res["elo_fide"] = part.elo_fide
    perfil.rendimiento = res

    # ---- Análisis con motor ----
    perfil.aperturas = analizar_aperturas(utiles, analisis)
    perfil.fases = analizar_fases(utiles, analisis, cfg)
    perfil.finales = perfil.fases.get("finales", {})
    perfil.tiempo = analizar_tiempo(utiles, analisis, cfg)
    perfil.estilo = {"metricas": calcular_metricas(utiles, analisis, perfil.fases, res), "etiquetas": []}
    perfil.errores_criticos = _errores_criticos(utiles, analisis)
    return perfil


# ----------------------------------------------------------------------------
# Comparación entre participantes
# ----------------------------------------------------------------------------
def _componentes(p: PerfilJugador) -> Dict[str, List[tuple]]:
    pf = p.fases.get("por_fase", {})
    t = p.tiempo
    return {
        "apertura": [(pf.get("apertura", {}).get("precision"), 1)],
        "medio_juego": [(pf.get("medio_juego", {}).get("precision"), 1)],
        "final": [(pf.get("final", {}).get("precision"), 1)],
        "tactica": [(pf.get("global", {}).get("tacticos_100"), -1)],
        "conversion": [(p.fases.get("conversion", {}).get("tasa"), 1)],
        "defensa": [(p.fases.get("salvadas", {}).get("tasa"), 1)],
        "tiempo": [(t.get("tasa_apuros"), -1), (t.get("penalizacion_elo_apuros"), -1)] if t.get("disponible") else [],
        "rendimiento": [((p.rendimiento.get("residuo_elo") or {}).get("total")
                         if (p.rendimiento.get("residuo_elo") or {}).get("n_total", 0) > 0 else None, 1)],
        "consistencia": [(p.rendimiento.get("consistencia", {}).get("sd"), -1)],
    }


def calcular_indices_relativos(perfiles: List[PerfilJugador], cfg: Config) -> List[str]:
    """Índices 0-100 por dimensión (50 = media del grupo, +-20 por desviación típica).

    Requieren al menos 4 jugadores con datos en la dimensión. Se usan para
    fortalezas/debilidades y radares; son relativos al grupo del torneo.
    """
    avisos: List[str] = []
    comps = {p.id: _componentes(p) for p in perfiles}
    zdim: Dict[str, Dict[str, Optional[float]]] = {}
    for dim, _ in DIMENSIONES:
        n_comp = max((len(c[dim]) for c in comps.values()), default=0)
        zs_por_comp = []
        for k in range(n_comp):
            valores = {pid: (c[dim][k][0] * c[dim][k][1] if len(c[dim]) > k and c[dim][k][0] is not None else None)
                       for pid, c in comps.items()}
            if sum(v is not None for v in valores.values()) >= 4:
                zs_por_comp.append(zscores(valores))
        zdim[dim] = {}
        for p in perfiles:
            vals = [z[p.id] for z in zs_por_comp if z.get(p.id) is not None]
            zdim[dim][p.id] = (sum(vals) / len(vals)) if vals else None
    for p in perfiles:
        p.indices = {d: (None if zdim[d][p.id] is None else max(0.0, min(100.0, 50 + 20 * zdim[d][p.id])))
                     for d, _ in DIMENSIONES}
        calidad = [zdim[d][p.id] for d in ("apertura", "medio_juego", "final") if zdim[d][p.id] is not None]
        p.z_calidad = (sum(calidad) / len(calidad)) if calidad else None
        validos = sorted(((v, d) for d, v in p.indices.items() if v is not None), reverse=True)
        p.fortalezas = [f"{NOMBRES_DIM[d]} (índice {v:.0f}/100 relativo al grupo)" for v, d in validos if v >= 60][:3]
        p.debilidades = [f"{NOMBRES_DIM[d]} (índice {v:.0f}/100 relativo al grupo)" for v, d in reversed(validos) if v <= 40][:3]
    if sum(any(v is not None for v in p.indices.values()) for p in perfiles) < 4:
        avisos.append("Menos de 4 participantes con métricas de motor: los índices de fortalezas/debilidades "
                      "no son comparables y se omiten.")
    return avisos


def generar_recomendaciones(p: PerfilJugador, cfg: Config) -> None:
    """Recomendaciones basadas en reglas y en datos del propio perfil (sin inventar)."""
    rec: List[str] = []
    ap = p.aperturas
    for inf in (ap.get("inferiores") or [])[:2]:
        crit = (f"evaluación media {inf['eval20']:+.0f} cp tras 20 semijugadas" if inf["eval20"] is not None
                else f"puntuación {100 * inf['puntuacion']:.0f}%")
        rec.append(f"Revisar o evitar {inf['nombre']} con {inf['lado']} ({inf['n']} partidas, {crit}).")
    for er in (ap.get("errores_apertura") or [])[:1]:
        rec.append(f"Reforzar la preparación en {er['nombre']} con {er['lado']}: acumula errores en la apertura.")
    t = p.tiempo
    if t.get("disponible"):
        if t["tasa_apuros"] >= 0.3:
            rec.append(f"Distribuir mejor el reloj: cae por debajo de {t['umbral_apuro']} s en "
                       f"{100 * t['tasa_apuros']:.0f}% de las partidas.")
        pe, nt = t.get("errores_100_con_poco_tiempo"), t.get("errores_100_con_tiempo")
        if pe is not None and nt is not None and pe > nt * 1.5 and pe > 0:
            rec.append(f"Con poco tiempo comete {pe:.1f} errores graves por 100 jugadas frente a {nt:.1f} con tiempo: "
                       "conviene jugar la apertura más deprisa para llegar con margen al medio juego.")
    conv = p.fases.get("conversion", {})
    if conv.get("n", 0) >= 5 and conv.get("tasa") is not None and conv["tasa"] < 0.6:
        rec.append(f"Mejorar la conversión: ganó {conv['ganadas']} de {conv['n']} partidas con ventaja sostenida.")
    for d in p.debilidades[:2]:
        rec.append(f"Punto débil relativo al grupo: {d}.")
    if p.fortalezas:
        rec.append(f"Apoyarse en su fortaleza: {p.fortalezas[0]}.")
    if not rec:
        rec.append("No hay datos suficientes para formular recomendaciones específicas con evidencia.")
    p.recomendaciones = rec
