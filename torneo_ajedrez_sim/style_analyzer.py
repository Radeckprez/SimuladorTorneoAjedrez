"""Estilo de juego: métricas medibles + etiquetas SOLO cuando hay evidencia estadística.

Las etiquetas son RELATIVAS al grupo de participantes (z-score) y exigen un mínimo
de partidas analizadas. No se usan umbrales absolutos inventados: si hay menos de
4 jugadores con datos suficientes, no se asigna ninguna etiqueta.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional, Sequence

from config import Config
from models import PerfilJugador, PartidaJugador
from stats_helpers import desviacion, media, pov, tasa_por_100, zscores

MIN_JUGADORES_COMPARACION = 4


def _sacrificios(movs: List[dict], color: str) -> int:
    """Sacrificios de material probables (heurística).

    Una jugada propia cuenta si, tras la respuesta rival, el balance de material
    propio cae >= 2 puntos, sigue así 2 semijugadas más tarde y la evaluación del
    motor para el jugador sigue siendo >= -50 cp (compensación), sin ser un error.
    """
    signo = 1 if color == "w" else -1
    n = len(movs)
    total, i = 0, 0
    while i < n:
        m = movs[i]
        if m["c"] == color and i + 3 < n and m["cls"] < 2:
            antes = signo * (movs[i - 1]["mb"] if i > 0 else 0)
            tras_resp = signo * movs[i + 1]["mb"]
            tras_3 = signo * movs[i + 3]["mb"]
            comp = pov(movs[i + 3]["e1"], color)
            if tras_resp <= antes - 2 and tras_3 <= antes - 2 and comp >= -50:
                total += 1
                i += 4
                continue
        i += 1
    return total


def calcular_metricas(pgs: Sequence[PartidaJugador], analisis: Dict[str, dict], fases: Dict[str, Any],
                      rendimiento: Dict[str, Any]) -> Dict[str, Any]:
    jug = chk = cap = sac = 0
    opuestos = ambos_enroque = 0
    victorias = victorias_cortas = 0
    n_partidas = 0
    damas_fuera = largas_validas = 0
    npm50: List[float] = []
    swings: List[float] = []
    ventaja_pct: List[float] = []
    longitudes: List[int] = []
    for pg in pgs:
        a = analisis.get(pg.registro.game_id)
        if not a:
            continue
        n_partidas += 1
        movs = a["moves"]
        propias = [m for m in movs if m["c"] == pg.color]
        jug += len(propias)
        chk += sum(1 for m in propias if m["chk"])
        cap += sum(1 for m in propias if m["cap"])
        sac += _sacrificios(movs, pg.color)
        longitudes.append(len(movs))
        lado = {c: next((m["cas"] for m in movs if m["c"] == c and m["cas"]), None) for c in ("w", "b")}
        if lado["w"] and lado["b"]:
            ambos_enroque += 1
            opuestos += lado["w"] != lado["b"]
        if pg.puntos == 1.0:
            victorias += 1
            victorias_cortas += len(movs) <= 70
        if len(movs) >= 40:
            largas_validas += 1
            damas_fuera += movs[39]["dam"] == 0
        if len(movs) >= 50:
            npm50.append(movs[49]["npm"])
        evs = [max(-1000, min(1000, e)) for e in a["evals"]]
        swings.append(sum(abs(evs[i + 1] - evs[i]) for i in range(len(evs) - 1)) / max(1, len(evs) - 1))
        medio = [m for m in propias if m["ph"] == "medio_juego"]
        if medio:
            ventaja_pct.append(sum(pov(m["e0"], pg.color) >= 50 for m in medio) / len(medio))
    g = fases.get("global", {}) if "global" in fases else fases.get("por_fase", {}).get("global", {})
    return {
        "n_partidas": n_partidas, "n_jugadas": jug,
        "jaques_100": tasa_por_100(chk, jug), "capturas_100": tasa_por_100(cap, jug),
        "sacrificios_total": sac, "sacrificios_100": tasa_por_100(sac, jug),
        "enroque_opuesto_pct": (opuestos / ambos_enroque) if ambos_enroque else None,
        "victorias_cortas_pct": (victorias_cortas / victorias) if victorias else None,
        "damas_fuera_40_pct": (damas_fuera / largas_validas) if largas_validas else None,
        "material_piezas_jugada25": media(npm50),
        "volatilidad_eval": media(swings),
        "ventaja_medio_juego_pct": media(ventaja_pct),
        "longitud_media_jugadas": (media(longitudes) / 2) if longitudes else None,
        "tasa_tablas": (rendimiento.get("global", {}) or {}).get("pct_t"),
        "tasa_final": fases.get("finales", {}).get("tasa_final"),
        "p_abiertas": fases.get("estructura", {}).get("abierta", {}).get("p"),
        "p_cerradas": fases.get("estructura", {}).get("cerrada", {}).get("p"),
        "defensa_cpl": fases.get("en_desventaja", {}).get("cpl_medio"),
        "salvadas_tasa": fases.get("salvadas", {}).get("tasa"),
        "conversion_tasa": fases.get("conversion", {}).get("tasa"),
        "blunders_100": fases.get("por_fase", {}).get("global", {}).get("blunders_100"),
    }


def _media_z(zs: List[Optional[float]]) -> Optional[float]:
    return media(zs)


def etiquetar_estilos(perfiles: List[PerfilJugador], cfg: Config) -> List[str]:
    """Asigna etiquetas de estilo comparando a los jugadores entre sí. Devuelve avisos."""
    avisos: List[str] = []
    elegibles = [p for p in perfiles
                 if p.estilo.get("metricas", {}).get("n_partidas", 0) >= cfg.min_partidas_estilo]
    for p in perfiles:
        p.estilo.setdefault("etiquetas", [])
        p.estilo["z"] = {}
    if len(elegibles) < MIN_JUGADORES_COMPARACION:
        avisos.append(
            f"Estilo: solo {len(elegibles)} participante(s) tienen >= {cfg.min_partidas_estilo} partidas analizadas "
            f"(se necesitan {MIN_JUGADORES_COMPARACION}); no se asignan etiquetas de estilo.")
        return avisos

    claves = ["jaques_100", "capturas_100", "sacrificios_100", "enroque_opuesto_pct", "victorias_cortas_pct",
              "damas_fuera_40_pct", "material_piezas_jugada25", "volatilidad_eval", "ventaja_medio_juego_pct",
              "tasa_tablas", "tasa_final", "p_abiertas", "defensa_cpl", "salvadas_tasa", "conversion_tasa",
              "blunders_100"]
    z: Dict[str, Dict[str, Optional[float]]] = {
        k: zscores({p.id: p.estilo["metricas"].get(k) for p in elegibles}) for k in claves}

    def comp(pid: str, positivos: List[str], negativos: Optional[List[str]] = None) -> Optional[float]:
        vals = [z[k][pid] for k in positivos]
        vals += [(-z[k][pid] if z[k][pid] is not None else None) for k in (negativos or [])]
        return _media_z(vals)

    umbral = cfg.z_etiqueta
    for p in elegibles:
        pid, m = p.id, p.estilo["metricas"]
        compuestos = {
            "dinamismo": comp(pid, ["capturas_100", "jaques_100", "sacrificios_100", "volatilidad_eval"]),
            "ataque_rey": comp(pid, ["jaques_100", "enroque_opuesto_pct", "victorias_cortas_pct"]),
            "tactico": comp(pid, ["capturas_100", "volatilidad_eval"]),
            "sacrificios": comp(pid, ["sacrificios_100"]),
            "iniciativa": comp(pid, ["ventaja_medio_juego_pct"]),
            "defensa": comp(pid, ["salvadas_tasa"], ["defensa_cpl"]),
            "conversion": comp(pid, ["conversion_tasa"]),
            "simplificar": comp(pid, ["damas_fuera_40_pct"], ["material_piezas_jugada25"]),
            "finales": comp(pid, ["tasa_final"]),
            "abiertas": comp(pid, ["p_abiertas"]),
            "riesgo": comp(pid, ["volatilidad_eval", "blunders_100", "sacrificios_100"], ["tasa_tablas"]),
        }
        p.estilo["z"] = compuestos
        et: List[Dict[str, str]] = []

        def poner(nombre: str, clave: str, alto: bool, detalle: str, bajo_nombre: Optional[str] = None) -> None:
            v = compuestos[clave]
            if v is None:
                return
            if alto and v >= umbral:
                et.append({"etiqueta": nombre, "evidencia": f"{detalle} (z={v:+.2f} frente al grupo)"})
            elif bajo_nombre and v <= -umbral:
                et.append({"etiqueta": bajo_nombre, "evidencia": f"{detalle} (z={v:+.2f} frente al grupo)"})

        def f(x: Optional[float], d: int = 1) -> str:
            return "n/d" if x is None else f"{x:.{d}f}"

        poner("Agresivo / dinámico", "dinamismo", True,
              f"{f(m['capturas_100'])} capturas y {f(m['jaques_100'])} jaques por 100 jugadas, "
              f"{f(m['sacrificios_100'], 2)} sacrificios por 100", "Posicional / prudente")
        poner("Atacante del rey", "ataque_rey", True,
              f"jaques {f(m['jaques_100'])}/100 jug., enroques opuestos "
              f"{'n/d' if m['enroque_opuesto_pct'] is None else format(m['enroque_opuesto_pct'], '.0%')}")
        poner("Táctico", "tactico", True,
              f"volatilidad media de evaluación {f(m['volatilidad_eval'], 0)} cp/jugada", "Estratégico")
        poner("Especialista en sacrificios", "sacrificios", True,
              f"{m['sacrificios_total']} sacrificios probables en {m['n_partidas']} partidas")
        poner("Jugador de iniciativa", "iniciativa", True,
              f"ventaja >= +0.5 en {'n/d' if m['ventaja_medio_juego_pct'] is None else format(m['ventaja_medio_juego_pct'], '.0%')} "
              "del medio juego")
        poner("Defensivo / contraataque", "defensa", True,
              f"salva {'n/d' if m['salvadas_tasa'] is None else format(m['salvadas_tasa'], '.0%')} de las posiciones inferiores")
        poner("Buen conversor de ventajas", "conversion", True,
              f"convierte {'n/d' if m['conversion_tasa'] is None else format(m['conversion_tasa'], '.0%')} de las ventajas sostenidas")
        poner("Tiende a simplificar", "simplificar", True,
              f"damas fuera antes de la jugada 20 en "
              f"{'n/d' if m['damas_fuera_40_pct'] is None else format(m['damas_fuera_40_pct'], '.0%')} de las partidas largas")
        poner("Prefiere finales", "finales", True,
              f"llega a final en {'n/d' if m['tasa_final'] is None else format(m['tasa_final'], '.0%')} de las partidas")
        poner("Prefiere posiciones abiertas", "abiertas", True,
              f"estructura abierta en {'n/d' if m['p_abiertas'] is None else format(m['p_abiertas'], '.0%')} de las partidas",
              "Prefiere posiciones cerradas")
        poner("Nivel de riesgo alto", "riesgo", True,
              f"volatilidad {f(m['volatilidad_eval'], 0)} cp, {f(m['blunders_100'], 2)} blunders/100 jug., "
              f"tablas {'n/d' if m['tasa_tablas'] is None else format(m['tasa_tablas'], '.0%')}",
              "Nivel de riesgo bajo")
        p.estilo["etiquetas"] = et
    avisos.append("Las etiquetas de estilo son relativas al grupo de participantes y se basan en proxies medibles "
                  "(capturas, jaques, sacrificios probables, volatilidad, etc.); no son juicios absolutos.")
    return avisos
