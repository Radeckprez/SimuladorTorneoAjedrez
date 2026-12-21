"""Resumen estratégico previo de cada enfrentamiento.

Todo el texto se construye con plantillas condicionadas a evidencia medida. No se
inventan jugadas ni partidas: es una predicción estratégica.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from matchup_predictor import Prediccion
from models import PerfilJugador
from utils import pct


def _primer_movimiento_probable(p: PerfilJugador) -> Optional[tuple]:
    d = p.aperturas.get("primer_movimiento_blancas", {})
    cand = [(k, v) for k, v in d.items() if v["n"] > 0]
    if p.aperturas.get("n_blancas", 0) < 5 or not cand:
        return None
    k, v = max(cand, key=lambda kv: kv[1]["n"])
    return k, v["p"]


def _aperturas_probables(w: PerfilJugador, b: PerfilJugador) -> List[str]:
    out: List[str] = []
    pm = _primer_movimiento_probable(w)
    if pm is None:
        return ["No hay partidas suficientes con blancas para anticipar la apertura."]
    primero, prob = pm
    out.append(f"{w.nombre} suele abrir con 1.{primero if primero != 'otros' else '(otras jugadas)'} "
               f"({pct(prob, 0)} de sus partidas con blancas).")
    fam = w.aperturas.get("blancas", [])
    if fam and fam[0]["n"] >= 3:
        out.append(f"Su apertura más frecuente con blancas es {fam[0]['nombre']} ({pct(fam[0]['p'], 0)}, "
                   f"puntuación {pct(fam[0]['puntuacion'], 0)}).")
    clase = primero if primero in ("e4", "d4") else "otros"
    resp = b.aperturas.get("negras_vs", {}).get(clase, [])
    if resp and resp[0]["n"] >= 3:
        out.append(f"{b.nombre} responde habitualmente con {resp[0]['nombre']} "
                   f"({pct(resp[0]['p'], 0)} de sus partidas contra ese primer movimiento).")
    else:
        out.append(f"No hay muestra suficiente de {b.nombre} contra ese primer movimiento.")
    return out


def _fortalezas_frente_rival(a: PerfilJugador, rival: PerfilJugador) -> List[str]:
    """Dimensiones donde a supera claramente al rival (índices relativos al grupo)."""
    out = []
    from player_profile import NOMBRES_DIM
    for dim, nombre in NOMBRES_DIM.items():
        va, vr = a.indices.get(dim), rival.indices.get(dim)
        if va is not None and vr is not None and va - vr >= 15:
            out.append(f"{nombre} (índice {va:.0f} vs. {vr:.0f})")
    return out[:3]


def _estilos(p: PerfilJugador) -> str:
    et = [e["etiqueta"] for e in p.estilo.get("etiquetas", [])]
    return ", ".join(et[:3]) if et else "sin etiquetas con evidencia suficiente"


def resumen_partida(pred: Prediccion, w: PerfilJugador, b: PerfilJugador) -> Dict[str, Any]:
    """Diccionario con todos los apartados del resumen previo."""
    ganador = {"blancas": f"victoria de {w.nombre}", "tablas": "tablas", "negras": f"victoria de {b.nombre}"}[
        pred.resultado_probable]
    escenarios: List[str] = []

    # Estructura de la posición
    ew, eb = w.fases.get("estructura", {}), b.fases.get("estructura", {})
    for est, texto in (("abierta", "se abre el juego"), ("cerrada", "la posición se cierra")):
        pw = ew.get(est, {}).get("puntuacion") if ew.get(est, {}).get("n", 0) >= 5 else None
        pb = eb.get(est, {}).get("puntuacion") if eb.get(est, {}).get("n", 0) >= 5 else None
        if pw is not None and pb is not None and abs(pw - pb) >= 0.12:
            mejor, peor = (w, b) if pw > pb else (b, w)
            escenarios.append(f"Si {texto}, {mejor.nombre} parte mejor: puntúa {pct(max(pw, pb), 0)} en ese tipo de "
                              f"posiciones frente a {pct(min(pw, pb), 0)} de {peor.nombre}.")

    # Finales y conversión
    cw, cb = w.fases.get("conversion", {}), b.fases.get("conversion", {})
    if cw.get("n", 0) >= 5 and cb.get("n", 0) >= 5 and abs((cw["tasa"] or 0) - (cb["tasa"] or 0)) >= 0.15:
        mejor = w if cw["tasa"] > cb["tasa"] else b
        escenarios.append(f"Una pequeña ventaja pesa más a favor de {mejor.nombre}, que convierte "
                          f"{pct(max(cw['tasa'], cb['tasa']), 0)} de las ventajas sostenidas.")
    sw, sb = w.fases.get("salvadas", {}), b.fases.get("salvadas", {})
    if sw.get("n", 0) >= 5 and sb.get("n", 0) >= 5 and abs((sw["tasa"] or 0) - (sb["tasa"] or 0)) >= 0.15:
        mejor = w if sw["tasa"] > sb["tasa"] else b
        escenarios.append(f"En posiciones inferiores resiste mejor {mejor.nombre} "
                          f"(salva {pct(max(sw['tasa'], sb['tasa']), 0)} de ellas).")

    # Tiempo
    tw, tb = w.tiempo, b.tiempo
    if tw.get("disponible") and tb.get("disponible"):
        for yo, otro in ((w, b), (b, w)):
            if yo.tiempo["tasa_apuros"] >= 0.3 and yo.tiempo["tasa_apuros"] - otro.tiempo["tasa_apuros"] >= 0.15:
                escenarios.append(f"{yo.nombre} cae en apuros de tiempo en {pct(yo.tiempo['tasa_apuros'], 0)} de sus "
                                  f"partidas; una partida larga y compleja favorece a {otro.nombre}.")
    if not escenarios:
        escenarios.append("Los datos no muestran un factor diferencial claro más allá del rating y el color; "
                          "se espera una partida decidida por el rendimiento del día.")

    debilidades_w = [d for d in w.debilidades][:2]
    debilidades_b = [d for d in b.debilidades][:2]
    recom_w = w.recomendaciones[:2] or ["Sin recomendación específica con los datos disponibles."]
    recom_b = b.recomendaciones[:2] or ["Sin recomendación específica con los datos disponibles."]
    # Los puntos débiles de uno son oportunidades del otro
    return {
        "blancas": w.nombre, "negras": b.nombre,
        "probabilidades": {"blancas": pred.p_blancas, "tablas": pred.p_tablas, "negras": pred.p_negras},
        "ventaja_color_elo": pred.factores["Ventaja de blancas"],
        "ventaja_color_texto": (
            f"La ventaja de blancas calibrada es de {pred.factores['Ventaja de blancas']:+.0f} Elo"
            + (f"; además {w.nombre} puntúa {pct(w.aperturas.get('puntuacion_blancas'), 0)} con blancas y "
               f"{b.nombre} {pct(b.aperturas.get('puntuacion_negras'), 0)} con negras en su historial."
               if w.aperturas.get("n_blancas", 0) >= 10 and b.aperturas.get("n_negras", 0) >= 10 else ".")),
        "aperturas": _aperturas_probables(w, b),
        "choque_estilos": f"{w.nombre}: {_estilos(w)}. {b.nombre}: {_estilos(b)}.",
        "fortalezas_blancas": _fortalezas_frente_rival(w, b),
        "fortalezas_negras": _fortalezas_frente_rival(b, w),
        "explotables_blancas": debilidades_w, "explotables_negras": debilidades_b,
        "escenarios": escenarios,
        "recomendacion_blancas": recom_w, "recomendacion_negras": recom_b,
        "resultado_probable": ganador,
        "confianza": pred.confianza,
        "texto_confianza": (
            f"Confianza {pred.confianza}: {w.nombre} aporta {pred.n_eff_blancas:.0f} partidas efectivas y "
            f"{b.nombre} {pred.n_eff_negras:.0f}; incertidumbre de rating de ±{pred.sd_elo:.0f} Elo"
            + (f"; {pred.n_h2h:.0f} partidas directas previas" if pred.n_h2h else "")
            + ("; modelo de respaldo basado en rating por falta de datos." if pred.modelo == "respaldo_rating" else ".")),
        "factores": pred.factores,
    }
