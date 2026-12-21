"""Generación del informe final en HTML y PDF (en español).

El contenido se construye una sola vez como una lista de bloques (títulos,
párrafos, tablas, imágenes) y se renderiza a HTML (autocontenido, con gráficos
embebidos en base64) y a PDF (reportlab, sin dependencias externas del sistema).
"""
from __future__ import annotations

import base64
import html
import io
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

from config import (CAT_COMPLEMENTARIA, CAT_EXACTA, CAT_NO_APTA, CAT_REFERENCIA, CAT_SIMILAR, CATEGORIAS,
                    NOMBRES_CATEGORIA, Config)
from models import PerfilJugador
from monte_carlo import ResultadoMonteCarlo
from rating_model import Calibracion, EscalaRatings
from tournament_scheduler import Calendario, resumen_colores
from utils import log, num, pct

NOMBRES_FASE = {"apertura": "Apertura", "medio_juego": "Medio juego", "final": "Finales"}
NOMBRES_FINAL = {"peones": "Finales de peones", "torres": "Finales de torres",
                 "piezas_menores": "Finales de piezas menores", "damas": "Finales de damas", "mixto": "Finales mixtos"}
PALETA = ["#2a6f97", "#e07a1f", "#3a9d5d", "#b23a48", "#6a4c93", "#8d6e63", "#00838f", "#c0a000"]


# ----------------------------------------------------------------------------
# Documento neutro (bloques)
# ----------------------------------------------------------------------------
class Documento:
    def __init__(self, titulo: str) -> None:
        self.titulo = titulo
        self.bloques: List[Tuple[str, Any]] = []

    def h1(self, t: str) -> None: self.bloques.append(("h1", t))
    def h2(self, t: str) -> None: self.bloques.append(("h2", t))
    def h3(self, t: str) -> None: self.bloques.append(("h3", t))
    def p(self, t: str) -> None: self.bloques.append(("p", t))
    def ul(self, items: List[str]) -> None:
        if items:
            self.bloques.append(("ul", list(items)))
    def tabla(self, enc: List[str], filas: List[List[Any]], pie: str = "") -> None:
        self.bloques.append(("tabla", (enc, [[str(c) for c in f] for f in filas], pie)))
    def img(self, png: Optional[bytes], pie: str = "") -> None:
        if png:
            self.bloques.append(("img", (png, pie)))
    def salto(self) -> None: self.bloques.append(("salto", None))


CSS = """
body{font-family:Segoe UI,Arial,sans-serif;max-width:1000px;margin:24px auto;padding:0 18px;color:#1d2733;line-height:1.5}
h1{border-bottom:3px solid #2a6f97;padding-bottom:6px;margin-top:40px;color:#16415f}
h2{color:#2a6f97;margin-top:28px}h3{color:#33495e;margin-top:20px}
table{border-collapse:collapse;width:100%;margin:10px 0;font-size:13px}
th{background:#2a6f97;color:#fff;text-align:left;padding:5px 7px}
td{border-bottom:1px solid #d9e1e8;padding:4px 7px;vertical-align:top}tr:nth-child(even) td{background:#f4f8fb}
img{max-width:100%;display:block;margin:10px auto}.pie{font-size:12px;color:#5a6b7b;text-align:center}
.aviso{background:#fff7e0;border-left:4px solid #e0a800;padding:8px 12px;margin:10px 0}
@media print{h1{page-break-before:always}}
"""


def a_html(doc: Documento) -> str:
    e = html.escape
    out = [f"<!DOCTYPE html><html lang='es'><head><meta charset='utf-8'><title>{e(doc.titulo)}</title>"
           f"<style>{CSS}</style></head><body><h1 style='page-break-before:avoid'>{e(doc.titulo)}</h1>"]
    for tipo, d in doc.bloques:
        if tipo == "h1": out.append(f"<h1>{e(d)}</h1>")
        elif tipo == "h2": out.append(f"<h2>{e(d)}</h2>")
        elif tipo == "h3": out.append(f"<h3>{e(d)}</h3>")
        elif tipo == "p": out.append(f"<p>{e(d)}</p>")
        elif tipo == "ul": out.append("<ul>" + "".join(f"<li>{e(x)}</li>" for x in d) + "</ul>")
        elif tipo == "tabla":
            enc, filas, pie = d
            out.append("<table><tr>" + "".join(f"<th>{e(h)}</th>" for h in enc) + "</tr>")
            out += ["<tr>" + "".join(f"<td>{e(c)}</td>" for c in f) + "</tr>" for f in filas]
            out.append("</table>" + (f"<p class='pie'>{e(pie)}</p>" if pie else ""))
        elif tipo == "img":
            png, pie = d
            out.append(f"<img src='data:image/png;base64,{base64.b64encode(png).decode()}' alt='{e(pie)}'>"
                       + (f"<p class='pie'>{e(pie)}</p>" if pie else ""))
    out.append("</body></html>")
    return "\n".join(out)


def a_pdf(doc: Documento, ruta: Path) -> None:
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import cm
    from reportlab.lib.utils import ImageReader
    from reportlab.platypus import (Image, ListFlowable, ListItem, PageBreak, Paragraph,
                                    SimpleDocTemplate, Spacer, Table, TableStyle)
    est = getSampleStyleSheet()
    normal = ParagraphStyle("n", parent=est["BodyText"], fontSize=9.5, leading=13)
    celda = ParagraphStyle("c", parent=normal, fontSize=7.5, leading=9.5)
    celda_h = ParagraphStyle("ch", parent=celda, textColor=colors.white, fontName="Helvetica-Bold")
    pie_est = ParagraphStyle("pie", parent=normal, fontSize=8, alignment=1, textColor=colors.HexColor("#5a6b7b"))
    e = html.escape
    story: List[Any] = [Paragraph(e(doc.titulo), est["Title"])]
    ancho = A4[0] - 3.4 * cm
    primero = True
    for tipo, d in doc.bloques:
        if tipo == "h1":
            if not primero:
                story.append(PageBreak())
            story.append(Paragraph(e(d), est["Heading1"]))
        elif tipo == "h2": story.append(Paragraph(e(d), est["Heading2"]))
        elif tipo == "h3": story.append(Paragraph(e(d), est["Heading3"]))
        elif tipo == "p": story.append(Paragraph(e(d), normal))
        elif tipo == "ul":
            story.append(ListFlowable([ListItem(Paragraph(e(x), normal)) for x in d], bulletType="bullet", leftIndent=14))
        elif tipo == "tabla":
            enc, filas, pie = d
            datos = [[Paragraph(e(h), celda_h) for h in enc]] + [[Paragraph(e(c), celda) for c in f] for f in filas]
            t = Table(datos, colWidths=[ancho / len(enc)] * len(enc), repeatRows=1)
            t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#2a6f97")),
                                   ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#b8c6d2")),
                                   ("VALIGN", (0, 0), (-1, -1), "TOP"),
                                   ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f2f6f9")])]))
            story += [t, Spacer(1, 6)]
            if pie:
                story.append(Paragraph(e(pie), pie_est))
        elif tipo == "img":
            png, pie = d
            w, h = ImageReader(io.BytesIO(png)).getSize()
            escala = min(ancho / w, 12 * cm / h)
            story += [Image(io.BytesIO(png), width=w * escala, height=h * escala)]
            if pie:
                story.append(Paragraph(e(pie), pie_est))
        elif tipo == "salto":
            story.append(PageBreak())
        primero = False
    SimpleDocTemplate(str(ruta), pagesize=A4, leftMargin=1.7 * cm, rightMargin=1.7 * cm,
                      topMargin=1.5 * cm, bottomMargin=1.5 * cm, title=doc.titulo).build(story)


# ----------------------------------------------------------------------------
# Gráficos
# ----------------------------------------------------------------------------
def _png(fig) -> bytes:
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=130, bbox_inches="tight")
    plt.close(fig)
    return buf.getvalue()


def g_top4(mc: ResultadoMonteCarlo, nombres: List[str]) -> bytes:
    orden = sorted(range(len(nombres)), key=lambda i: mc.tabla[i]["p_top4"])
    fig, ax = plt.subplots(figsize=(8, max(3, 0.45 * len(nombres) + 1)))
    ax.barh([nombres[i] for i in orden], [100 * mc.tabla[i]["p_top4"] for i in orden], color="#2a6f97", label=f"Top {mc.top_k}")
    ax.barh([nombres[i] for i in orden], [100 * mc.tabla[i]["p_primero"] for i in orden], color="#e07a1f", height=0.4, label="1.º puesto")
    for k, i in enumerate(orden):
        ax.text(100 * mc.tabla[i]["p_top4"] + 1, k, f"{100 * mc.tabla[i]['p_top4']:.0f}%", va="center", fontsize=8)
    ax.set_xlim(0, 108); ax.set_xlabel("Probabilidad (%)"); ax.set_title(f"Probabilidad de Top {mc.top_k} y de ganar el torneo")
    ax.legend(loc="lower right")
    return _png(fig)


def g_puntos(mc: ResultadoMonteCarlo, nombres: List[str]) -> bytes:
    orden = sorted(range(len(nombres)), key=lambda i: mc.tabla[i]["puntos_esperados"])
    fig, ax = plt.subplots(figsize=(8, max(3, 0.45 * len(nombres) + 1)))
    x = [mc.tabla[i]["puntos_esperados"] for i in orden]
    lo = [mc.tabla[i]["puntos_esperados"] - mc.tabla[i]["puntos_p10"] for i in orden]
    hi = [mc.tabla[i]["puntos_p90"] - mc.tabla[i]["puntos_esperados"] for i in orden]
    ax.barh([nombres[i] for i in orden], x, xerr=[lo, hi], color="#3a9d5d", capsize=3)
    ax.set_xlabel("Puntos esperados (barras: percentiles 10-90)"); ax.set_title("Puntos esperados")
    return _png(fig)


def g_ratings(perfiles: List[PerfilJugador]) -> bytes:
    validos = [p for p in perfiles if p.ratings.rating]
    validos.sort(key=lambda p: p.ratings.rating)
    fig, ax = plt.subplots(figsize=(8, max(3, 0.45 * len(validos) + 1)))
    nombres = [p.nombre for p in validos]
    ax.barh(nombres, [p.ratings.rating for p in validos], xerr=[p.ratings.sd for p in validos],
            color="#8fb8d6", capsize=2, label="Rating compuesto (± incertidumbre)")
    for k, p in enumerate(validos):
        if p.participante.elo_fide:
            ax.plot(p.participante.elo_fide, k, "D", color="#16415f", label="FIDE" if k == 0 else None)
        for plat, color, marca in (("lichess", "#e07a1f", "o"), ("chesscom", "#3a9d5d", "s")):
            r = p.rendimiento.get("ratings_actuales", {}).get(plat)
            if r:
                ax.plot(r["rating"], k, marca, color=color, label=("Lichess" if plat == "lichess" else "Chess.com") if k == 0 else None)
    lo = min(p.ratings.rating - p.ratings.sd for p in validos)
    hi = max(p.ratings.rating + p.ratings.sd for p in validos)
    ax.set_xlim(lo - 50, hi + 50)
    ax.set_title("Comparación de ratings (escalas distintas: ver metodología)")
    h, l = ax.get_legend_handles_labels()
    ax.legend(dict(zip(l, h)).values(), dict(zip(l, h)).keys(), loc="lower right", fontsize=8)
    return _png(fig)


def g_heatmap_fortalezas(perfiles: List[PerfilJugador], dims: List[Tuple[str, str]]) -> Optional[bytes]:
    datos = np.array([[np.nan if p.indices.get(d) is None else p.indices[d] for d, _ in dims] for p in perfiles], float)
    if np.isnan(datos).all():
        return None
    fig, ax = plt.subplots(figsize=(9, max(3, 0.45 * len(perfiles) + 1.5)))
    im = ax.imshow(datos, cmap="RdYlGn", vmin=20, vmax=80, aspect="auto")
    ax.set_xticks(range(len(dims))); ax.set_xticklabels([n for _, n in dims], rotation=35, ha="right", fontsize=8)
    ax.set_yticks(range(len(perfiles))); ax.set_yticklabels([p.nombre for p in perfiles], fontsize=8)
    for i in range(datos.shape[0]):
        for j in range(datos.shape[1]):
            if not np.isnan(datos[i, j]):
                ax.text(j, i, f"{datos[i, j]:.0f}", ha="center", va="center", fontsize=7)
    fig.colorbar(im, ax=ax, label="Índice (50 = media del grupo)")
    ax.set_title("Fortalezas y debilidades relativas al grupo")
    return _png(fig)


def g_radar(p: PerfilJugador, dims: List[Tuple[str, str]]) -> Optional[bytes]:
    vals = [(n, p.indices.get(d)) for d, n in dims if p.indices.get(d) is not None]
    if len(vals) < 3:
        return None
    ang = np.linspace(0, 2 * np.pi, len(vals), endpoint=False).tolist()
    v = [x for _, x in vals]
    fig = plt.figure(figsize=(4.6, 4.2))
    ax = fig.add_subplot(111, polar=True)
    ax.plot(ang + ang[:1], v + v[:1], color="#2a6f97"); ax.fill(ang + ang[:1], v + v[:1], color="#2a6f97", alpha=0.25)
    ax.plot(ang + ang[:1], [50] * (len(v) + 1), color="#999", linestyle="--", linewidth=0.8)
    ax.set_xticks(ang); ax.set_xticklabels([n for n, _ in vals], fontsize=7)
    ax.set_ylim(0, 100); ax.set_yticks([25, 50, 75]); ax.tick_params(axis="y", labelsize=6)
    ax.set_title(p.nombre, fontsize=9)
    return _png(fig)


def g_posiciones(mc: ResultadoMonteCarlo, nombres: List[str]) -> bytes:
    orden = sorted(range(len(nombres)), key=lambda i: mc.tabla[i]["posicion_media"])
    m = 100 * mc.matriz_posiciones[orden]
    fig, ax = plt.subplots(figsize=(8, max(3, 0.45 * len(nombres) + 1.5)))
    im = ax.imshow(m, cmap="Blues", aspect="auto")
    ax.set_xticks(range(len(nombres))); ax.set_xticklabels(range(1, len(nombres) + 1), fontsize=8)
    ax.set_yticks(range(len(nombres))); ax.set_yticklabels([nombres[i] for i in orden], fontsize=8)
    ax.set_xlabel("Posición final")
    for i in range(m.shape[0]):
        for j in range(m.shape[1]):
            if m[i, j] >= 3:
                ax.text(j, i, f"{m[i, j]:.0f}", ha="center", va="center", fontsize=7,
                        color="white" if m[i, j] > 45 else "black")
    fig.colorbar(im, ax=ax, label="% de simulaciones")
    ax.set_title("Distribución de la posición final")
    return _png(fig)


def g_resultados(nombres: List[str], pred_por_jugador: Dict[int, Tuple[float, float, float]]) -> bytes:
    idx = sorted(pred_por_jugador, key=lambda i: -pred_por_jugador[i][0])
    fig, ax = plt.subplots(figsize=(8, max(3, 0.45 * len(nombres) + 1)))
    v = np.array([pred_por_jugador[i][0] for i in idx]); t = np.array([pred_por_jugador[i][1] for i in idx])
    d = np.array([pred_por_jugador[i][2] for i in idx])
    y = [nombres[i] for i in idx]
    ax.barh(y, v, color="#3a9d5d", label="Victorias"); ax.barh(y, t, left=v, color="#c0c0c0", label="Tablas")
    ax.barh(y, d, left=v + t, color="#b23a48", label="Derrotas")
    ax.invert_yaxis(); ax.set_xlabel("Partidas esperadas (suma de probabilidades)")
    ax.set_title("Distribución esperada de resultados por jugador"); ax.legend(loc="lower right", fontsize=8)
    return _png(fig)


def g_evolucion(mc: ResultadoMonteCarlo, nombres: List[str]) -> bytes:
    fig, ax = plt.subplots(figsize=(8, 4.8))
    rondas = np.arange(1, mc.evolucion_rank.shape[0] + 1)
    for i, n in enumerate(nombres):
        ax.plot(rondas, mc.evolucion_rank[:, i], marker="o", markersize=3, label=n, color=PALETA[i % len(PALETA)],
                linestyle="-" if i < len(PALETA) else "--")
    ax.invert_yaxis(); ax.set_xlabel("Ronda"); ax.set_ylabel("Posición media (por puntos)")
    ax.set_title("Evolución esperada de la clasificación"); ax.legend(fontsize=7, ncol=2, loc="center left", bbox_to_anchor=(1, 0.5))
    ax.set_xticks(rondas)
    return _png(fig)


# ----------------------------------------------------------------------------
# Contenido
# ----------------------------------------------------------------------------
@dataclass
class ContextoInforme:
    cfg: Config
    perfiles: List[PerfilJugador]
    escala: EscalaRatings
    cal: Calibracion
    calendario: Calendario
    predicciones: Dict[Tuple[int, int], Any]
    resumenes: Dict[Tuple[int, int], Dict[str, Any]]
    mc: ResultadoMonteCarlo
    totales: Dict[str, Any]
    avisos: List[str] = field(default_factory=list)
    dims: List[Tuple[str, str]] = field(default_factory=list)
    fecha: str = field(default_factory=lambda: datetime.now().strftime("%d/%m/%Y %H:%M"))


def nivel_calidad(p: PerfilJugador, cfg: Config) -> str:
    ex = sum(1 for pg in p.juegos if pg.categoria == CAT_EXACTA)
    if ex >= cfg.min_exactas_recomendadas and p.n_analizadas >= 15:
        return "Alta"
    if p.n_eff >= 10:
        return "Media"
    return "Baja"


def _resultado_texto(pred, nb: str, nn: str) -> str:
    return {"blancas": f"Gana {nb}", "tablas": "Tablas", "negras": f"Gana {nn}"}[pred.resultado_probable]


def _seccion_jugador(doc: Documento, p: PerfilJugador, cfg: Config, dims) -> None:
    r, ap, fs, ti, es = p.rendimiento, p.aperturas, p.fases, p.tiempo, p.estilo
    doc.h2(p.nombre)
    cuentas = ", ".join(f"{'Lichess' if k == 'lichess' else 'Chess.com'}: {v}" for k, v in p.participante.cuentas().items()) or "sin cuentas online"
    doc.p(f"Cuentas: {cuentas}. Rating compuesto: {num(p.ratings.rating, 0)} ± {p.ratings.sd:.0f} "
          f"(fuente: {p.ratings.fuente}; {p.ratings.detalle}). Calidad de datos: {nivel_calidad(p, cfg)}.")
    if p.advertencias:
        doc.ul([f"Aviso: {a}" for a in p.advertencias])
    cat = p.conteo["por_categoria"]
    doc.tabla(["Categoría de control", "Lichess", "Chess.com", "Total"],
              [[NOMBRES_CATEGORIA[c], cat[c].get("lichess", 0), cat[c].get("chesscom", 0), cat[c].get("total", 0)]
               for c in CATEGORIAS],
              f"Partidas utilizadas: {p.conteo['utiles']}; analizadas con motor: {p.n_analizadas}.")

    doc.h3("Fuerza y rendimiento")
    g = r["global"]
    filas = [["Global (todas las utilizadas)", g["n"], pct(g["pct_v"]), pct(g["pct_t"]), pct(g["pct_d"]), pct(g["puntuacion"])]]
    for nombre, clave in (("Con blancas", "blancas"), ("Con negras", "negras")):
        x = r[clave]; filas.append([nombre, x["n"], pct(x["pct_v"]), pct(x["pct_t"]), pct(x["pct_d"]), pct(x["puntuacion"])])
    for c in (CAT_EXACTA, CAT_SIMILAR, CAT_REFERENCIA, CAT_COMPLEMENTARIA):
        x = r["por_categoria"][c]
        if x["n"]:
            filas.append([f"Control {c}", x["n"], pct(x["pct_v"]), pct(x["pct_t"]), pct(x["pct_d"]), pct(x["puntuacion"])])
    for plat, x in r["por_plataforma"].items():
        filas.append([f"{'Lichess' if plat == 'lichess' else 'Chess.com'} (resid. {x['residuo_elo']:+.0f} Elo)", x["n"],
                      pct(x["pct_v"]), pct(x["pct_t"]), pct(x["pct_d"]), pct(x["puntuacion"])])
    for nombre, clave in (("Rivales más débiles (>100)", "rival_mas_debil"), ("Rivales similares (±100)", "rival_similar"),
                          ("Rivales más fuertes (>100)", "rival_mas_fuerte")):
        x = r["rivales"][clave]
        if x["n"]:
            filas.append([nombre, x["n"], pct(x["pct_v"]), pct(x["pct_t"]), pct(x["pct_d"]), pct(x["puntuacion"])])
    doc.tabla(["Segmento", "Partidas", "Victorias", "Tablas", "Derrotas", "Puntuación"], filas)
    extra = []
    ra = r["residuo_elo"]
    if ra["n_total"] > 0:
        extra.append(f"Rendimiento frente a lo esperado por rating: {ra['total']:+.0f} Elo (blancas {ra['blancas']:+.0f}, negras {ra['negras']:+.0f}).")
    if "dif_plataformas_elo" in r:
        extra.append(f"Diferencia de rendimiento Lichess - Chess.com respecto a lo esperado: {r['dif_plataformas_elo']:+.0f} Elo.")
    c = r["consistencia"]
    if c["sd"] is not None:
        extra.append(f"Consistencia: desviación típica de {c['sd']:.2f} en la puntuación por bloques de {c['tamano_bloque']} partidas ({c['n_bloques']} bloques).")
    for plat, d in r["evolucion_rating"].items():
        extra.append(f"Evolución en {'Lichess' if plat == 'lichess' else 'Chess.com'} ({d['modalidad']}): "
                     f"mediana trimestral de {num(d['primero'], 0)} a {num(d['ultimo'], 0)} (máx. {num(d['maximo'], 0)}).")
    doc.ul(extra)

    doc.h3("Repertorio de aperturas")
    if ap.get("n_blancas") or ap.get("n_negras"):
        pm = ap["primer_movimiento_blancas"]
        doc.p("Primer movimiento con blancas: " + ", ".join(
            f"1.{k} {pct(v['p'], 0)}" for k, v in pm.items() if v["n"]) + ".")
        def tabla_ap(titulo: str, filas_ap: List[dict]) -> None:
            if filas_ap:
                doc.p(titulo)
                doc.tabla(["Apertura", "ECO", "Partidas", "Frecuencia", "Puntuación", "Eval. media (cp, 20 sj.)", "Errores apertura/partida"],
                          [[f["nombre"], f["eco"], f["n"], pct(f["p"], 0), pct(f["puntuacion"], 0),
                            "n/d" if f["eval20"] is None else f"{f['eval20']:+.0f}", num(f["errores_por_partida"], 2)]
                           for f in filas_ap[:5]])
        tabla_ap("Con blancas:", ap["blancas"])
        tabla_ap("Con negras contra 1.e4:", ap["negras_vs"]["e4"])
        tabla_ap("Con negras contra 1.d4:", ap["negras_vs"]["d4"])
        items = []
        for inf in ap["inferiores"][:4]:
            items.append(f"Suele quedar inferior en {inf['nombre']} con {inf['lado']} ({inf['n']} partidas; criterio: {inf['criterio']}).")
        for er in ap["errores_apertura"][:3]:
            items.append(f"Errores frecuentes en {er['nombre']} ({er['lado']}): {er['errores_apertura']} errores graves en {er['n']} partidas.")
        pf = ap["profundidad"]
        for lado in ("blancas", "negras"):
            if pf[lado]["media_plies"] is not None:
                items.append(f"Repetición de líneas con {lado}: hasta la semijugada {pf[lado]['media_plies']:.0f} de media "
                             f"(indicador indirecto de repertorio estable, no de preparación demostrada); diversidad {num(ap['diversidad'][lado], 2)}.")
        doc.ul(items)
    else:
        doc.p("Sin partidas utilizables para analizar el repertorio.")

    doc.h3("Medio juego, finales y conversión")
    if fs.get("n_analizadas"):
        pf = fs["por_fase"]
        doc.tabla(["Fase", "Jugadas", "CPL medio", "Precisión estimada", "Imprec./100", "Errores/100", "Blunders/100", "Fallos tácticos/100"],
                  [[NOMBRES_FASE.get(k, "Global"), v["n_jugadas"], num(v["cpl_medio"], 0), num(v["precision"], 1),
                    num(v["imprecisiones_100"], 1), num(v["errores_100"], 1), num(v["blunders_100"], 1), num(v["tacticos_100"], 1)]
                   for k, v in pf.items()],
                  "CPL = pérdida media de centipeones por jugada. La precisión es una estimación propia, no la oficial de Chess.com/Lichess.")
        co, sa = fs["conversion"], fs["salvadas"]
        est = fs["estructura"]
        doc.ul([
            f"Conversión: {co['ganadas']} victorias en {co['n']} partidas con ventaja sostenida (>= +1.5 durante 4 semijugadas) = {pct(co['tasa'], 0)}.",
            f"Defensa: salvó (tablas o victoria) {sa['salvadas']} de {sa['n']} partidas con desventaja sostenida = {pct(sa['tasa'], 0)}.",
            f"CPL con ventaja: {num(fs['con_ventaja']['cpl_medio'], 0)}; en desventaja: {num(fs['en_desventaja']['cpl_medio'], 0)}.",
            "Estructuras: " + ", ".join(f"{k} {pct(v['puntuacion'], 0)} ({v['n']})" for k, v in est.items() if v["n"]) + ".",
        ])
        fi = fs["finales"]
        doc.p(f"Finales: llega a final en {pct(fi['tasa_final'], 0)} de sus partidas; CPL con pocas piezas {num(fi['cpl_pocas_piezas'], 0)}; "
              f"{fi['errores_finales']} errores graves en finales ({num(fi['errores_finales_100'], 1)} por 100 jugadas).")
        filas_f = [[NOMBRES_FINAL[k], v["n"], pct(v["puntuacion"], 0), num(v["cpl_medio"], 0)] for k, v in fi["por_tipo"].items() if v["n"]]
        if filas_f:
            doc.tabla(["Tipo de final", "Partidas", "Puntuación", "CPL medio"], filas_f)
        if p.errores_criticos:
            doc.p("Errores graves más costosos (ejemplos reales de su historial):")
            doc.ul([f"{e['fecha']} vs {e['rival']}: jugada {e['jugada']} {e['san']} (mejor: {e['mejor'] or 'n/d'}), "
                    f"-{e['perdida_cp']:.0f} cp, fase {e['fase']}. {e['url']}" for e in p.errores_criticos[:4]])
    else:
        doc.p("Sin partidas analizadas con motor: no hay métricas de medio juego ni finales.")

    doc.h3("Gestión del tiempo")
    if ti.get("disponible"):
        doc.ul([
            f"Partidas con reloj: {ti['partidas_con_reloj']}. Tiempo medio por jugada: {num(ti['tiempo_medio_jugada'], 1)} s "
            f"(mediana {num(ti['tiempo_mediano_jugada'], 1)} s); tendencia {ti.get('tendencia') or 'n/d'} respecto a un reparto uniforme.",
            "Tiempo medio por fase: " + ", ".join(f"{NOMBRES_FASE[k]} {num(v, 1)} s" for k, v in ti["tiempo_por_fase"].items() if v is not None) + ".",
            f"Apuros de tiempo (< {ti['umbral_apuro']} s): {pct(ti['tasa_apuros'], 0)} de las partidas; reloj mínimo medio {num(ti['reloj_minimo_medio'], 0)} s.",
            f"Errores graves por 100 jugadas: {num(ti['errores_100_con_poco_tiempo'], 1)} con poco tiempo vs {num(ti['errores_100_con_tiempo'], 1)} con tiempo suficiente.",
            f"Puntuación con apuros {pct(ti['rendimiento_con_apuros']['puntuacion'], 0)} ({ti['rendimiento_con_apuros']['n']}) vs sin apuros "
            f"{pct(ti['rendimiento_sin_apuros']['puntuacion'], 0)} ({ti['rendimiento_sin_apuros']['n']}). Incremento: {ti['incremento']} s por jugada.",
        ])
    else:
        doc.p(ti.get("nota", "Sin datos de reloj."))

    doc.h3("Estilo de juego")
    et = es.get("etiquetas", [])
    if et:
        doc.ul([f"{e['etiqueta']}: {e['evidencia']}" for e in et])
    else:
        doc.p("Sin etiquetas: no hay evidencia estadística suficiente o no destaca respecto al grupo.")
    m = es.get("metricas", {})
    if m.get("n_partidas"):
        doc.p(f"Métricas medidas en {m['n_partidas']} partidas: capturas {num(m['capturas_100'], 1)}/100 jug., jaques {num(m['jaques_100'], 1)}/100, "
              f"sacrificios probables {m['sacrificios_total']}, longitud media {num(m['longitud_media_jugadas'], 0)} jugadas, tablas {pct(m['tasa_tablas'], 0)}.")

    doc.h3("Fortalezas, debilidades y recomendaciones")
    doc.ul([f"Fortaleza: {x}" for x in p.fortalezas] + [f"Debilidad: {x}" for x in p.debilidades])
    doc.ul(p.recomendaciones)
    doc.img(g_radar(p, dims), f"Perfil relativo de {p.nombre} (50 = media del grupo)")


def construir_documento(ctx: ContextoInforme) -> Documento:
    cfg, perfiles, mc, cal = ctx.cfg, ctx.perfiles, ctx.mc, ctx.cal
    nombres = [p.nombre for p in perfiles]
    N = len(perfiles)
    doc = Documento(f"Simulación predictiva: {cfg.nombre_torneo} (Round Robin, control {cfg.control})")

    # ---------------- Resumen ejecutivo ----------------
    doc.h1("1. Resumen ejecutivo")
    doc.p(f"Informe generado el {ctx.fecha}. Se trata de una ESTIMACIÓN ESTADÍSTICA basada en partidas públicas históricas; "
          "no es una certeza ni describe partidas reales jugadas.")
    t = ctx.totales
    doc.ul([
        f"Participantes: {N}. Partidas por jugador: {N - 1}. Partidas del torneo: {N * (N - 1) // 2} en {len(ctx.calendario.rondas)} rondas.",
        f"Partidas históricas únicas recopiladas: {t['unicas']} (duplicados eliminados: {t['duplicadas']}); "
        f"utilizadas en los perfiles (partidas-jugador): {t['utiles']}; analizadas con Stockfish: {t['analizadas']} partidas únicas.",
        f"Calidad de datos: " + ", ".join(f"{k}: {sum(1 for p in perfiles if nivel_calidad(p, cfg) == k)}" for k in ("Alta", "Media", "Baja")) + " jugadores.",
    ])
    orden_top = sorted(range(N), key=lambda i: -mc.tabla[i]["p_top4"])
    fav = sorted(range(N), key=lambda i: -mc.tabla[i]["p_primero"])[:3]
    doc.h3("Favoritos al primer puesto")
    doc.ul([f"{nombres[i]}: {pct(mc.tabla[i]['p_primero'], 1)} de ganar el torneo, {num(mc.tabla[i]['puntos_esperados'], 1)} puntos esperados." for i in fav])
    doc.h3(f"Predicción del Top {mc.top_k}")
    doc.ul([f"{k + 1}. {nombres[i]} ({pct(mc.tabla[i]['p_top4'], 0)})" for k, i in enumerate(orden_top[:mc.top_k])])
    doc.h3("Principales incertidumbres")
    inc = list(ctx.avisos)
    bajos = [p.nombre for p in perfiles if nivel_calidad(p, cfg) == "Baja"]
    if bajos:
        inc.append("Datos insuficientes para: " + ", ".join(bajos) + ".")
    inc.append("La probabilidad de cada partida incorpora incertidumbre de rating; los resultados individuales son muy aleatorios.")
    doc.ul(inc)
    doc.img(g_top4(mc, nombres), f"Probabilidad de Top {mc.top_k} (azul) y de primer puesto (naranja).")

    # ---------------- Calidad de datos ----------------
    doc.h2("Calidad de los datos por jugador")
    doc.tabla(["Jugador", "Exactas", "Similares", "Referencia", "Blitz compl.", "No aptas", "Utilizadas", "Analizadas", "Calidad"],
              [[p.nombre] + [p.conteo["por_categoria"][c].get("total", 0) for c in CATEGORIAS]
               + [p.conteo["utiles"], p.n_analizadas, nivel_calidad(p, cfg)] for p in perfiles],
              f"Exactas = control {cfg.control}; similares = duración estimada +-{cfg.tolerancia_similar:.0%} (con incremento); "
              "referencia = rapid/classical; blitz compl. = blitz (solo con --incluir-blitz, peso bajo); no aptas = bullet, correspondencia, etc.")

    # ---------------- Informe individual ----------------
    doc.h1("2. Informe individual")
    doc.img(g_ratings(perfiles), "Rating compuesto frente a los ratings declarados/obtenidos por plataforma.")
    doc.img(g_heatmap_fortalezas(perfiles, ctx.dims), "Índices relativos al grupo (solo con >= 4 jugadores con datos).")
    for p in perfiles:
        _seccion_jugador(doc, p, cfg, ctx.dims)

    # ---------------- Tabla del torneo ----------------
    doc.h1("3. Tabla del torneo")
    col = resumen_colores(ctx.calendario)
    doc.h2("Calendario y predicción por partida")
    for r, partidos in enumerate(ctx.calendario.rondas, start=1):
        libre = ctx.calendario.descansos.get(r)
        doc.h3(f"Ronda {r}" + (f" (descansa: {nombres[libre]})" if libre is not None else ""))
        filas = []
        for k, m in enumerate(partidos, start=1):
            pr = ctx.predicciones[(m.blancas, m.negras)]
            filas.append([k, nombres[m.blancas], nombres[m.negras], pct(pr.p_blancas, 0), pct(pr.p_tablas, 0), pct(pr.p_negras, 0),
                          _resultado_texto(pr, nombres[m.blancas], nombres[m.negras]), pr.confianza])
        doc.tabla(["Tablero", "Blancas", "Negras", "Victoria B", "Tablas", "Victoria N", "Resultado más probable", "Confianza"], filas)
    doc.h2("Equilibrio de colores")
    doc.tabla(["Jugador", "Blancas", "Negras", "Racha máx.", "Secuencia"],
              [[nombres[i], c["blancas"], c["negras"], c["racha_max"], c["secuencia"]] for i, c in col.items()])
    doc.h2("Clasificación esperada y probabilidades")
    orden_pts = sorted(range(N), key=lambda i: mc.tabla[i]["posicion_media"])
    doc.tabla(["Pos.", "Jugador", "Puntos esp.", "Mín-Máx", "Pos. media", "Mediana", "1.º", "Top 2", f"Top {mc.top_k}", "Último"],
              [[k + 1, nombres[i], num(mc.tabla[i]["puntos_esperados"], 2),
                f"{mc.tabla[i]['puntos_min']:.1f}-{mc.tabla[i]['puntos_max']:.1f}", num(mc.tabla[i]["posicion_media"], 2),
                num(mc.tabla[i]["posicion_mediana"], 1), pct(mc.tabla[i]["p_primero"], 1), pct(mc.tabla[i]["p_top2"], 1),
                pct(mc.tabla[i]["p_top4"], 1), pct(mc.tabla[i]["p_ultimo"], 1)] for k, i in enumerate(orden_pts)],
              f"{mc.n_sim:,} simulaciones. Puntos mínimo y máximo observados en las simulaciones. Desempates: {', '.join(mc.desempates)}.".replace(",", "."))
    doc.h2(f"Tabla ordenada por probabilidad de Top {mc.top_k}")
    doc.tabla(["Jugador", f"Top {mc.top_k}", "Top 2", "1.º", "Puntos esperados"],
              [[nombres[i], pct(mc.tabla[i]["p_top4"], 1), pct(mc.tabla[i]["p_top2"], 1), pct(mc.tabla[i]["p_primero"], 1),
                num(mc.tabla[i]["puntos_esperados"], 2)] for i in orden_top],
              "Estimación estadística, no una clasificación segura.")

    # ---------------- Análisis de enfrentamientos ----------------
    doc.h1("4. Análisis de enfrentamientos")
    doc.p("Cada resumen es una predicción estratégica construida a partir de datos históricos; no describe una partida jugada.")
    for r, partidos in enumerate(ctx.calendario.rondas, start=1):
        for m in partidos:
            s = ctx.resumenes[(m.blancas, m.negras)]
            doc.h3(f"Ronda {r}: {s['blancas']} (blancas) vs {s['negras']} (negras)")
            pr = s["probabilidades"]
            doc.ul([
                f"Probabilidades: victoria de {s['blancas']} {pct(pr['blancas'], 0)}, tablas {pct(pr['tablas'], 0)}, victoria de {s['negras']} {pct(pr['negras'], 0)}. "
                f"Resultado más probable: {s['resultado_probable']}.",
                s["ventaja_color_texto"],
                "Aperturas probables: " + " ".join(s["aperturas"]),
                "Choque de estilos: " + s["choque_estilos"],
                f"Fortalezas de {s['blancas']} frente al rival: " + ("; ".join(s["fortalezas_blancas"]) or "sin ventaja clara en los índices"),
                f"Fortalezas de {s['negras']} frente al rival: " + ("; ".join(s["fortalezas_negras"]) or "sin ventaja clara en los índices"),
                f"Debilidades que podría explotar {s['negras']}: " + ("; ".join(s["explotables_blancas"]) or "ninguna destacada con los datos"),
                f"Debilidades que podría explotar {s['blancas']}: " + ("; ".join(s["explotables_negras"]) or "ninguna destacada con los datos"),
                "Posibles escenarios: " + " ".join(s["escenarios"]),
                f"Recomendación para {s['blancas']}: " + " ".join(s["recomendacion_blancas"]),
                f"Recomendación para {s['negras']}: " + " ".join(s["recomendacion_negras"]),
                s["texto_confianza"],
                "Contribuciones al modelo (Elo, perspectiva de blancas): " + "; ".join(f"{k} {v:+.0f}" for k, v in s["factores"].items() if abs(v) >= 0.5),
            ])

    # ---------------- Gráficos ----------------
    doc.h1("5. Gráficos")
    doc.img(g_top4(mc, nombres), f"Probabilidad de Top {mc.top_k}.")
    doc.img(g_puntos(mc, nombres), "Puntos esperados con rango de percentiles 10-90.")
    doc.img(g_ratings(perfiles), "Comparación de ratings.")
    doc.img(g_heatmap_fortalezas(perfiles, ctx.dims), "Fortalezas y debilidades relativas.")
    por_jug: Dict[int, List[float]] = {i: [0.0, 0.0, 0.0] for i in range(N)}
    for (b, n), pr in ctx.predicciones.items():
        por_jug[b][0] += pr.p_blancas; por_jug[b][1] += pr.p_tablas; por_jug[b][2] += pr.p_negras
        por_jug[n][0] += pr.p_negras; por_jug[n][1] += pr.p_tablas; por_jug[n][2] += pr.p_blancas
    doc.img(g_resultados(nombres, {i: tuple(v) for i, v in por_jug.items()}), "Distribución esperada de resultados.")
    doc.img(g_posiciones(mc, nombres), "Probabilidad de cada posición final.")
    doc.img(g_evolucion(mc, nombres), "Posición media por puntos tras cada ronda.")

    # ---------------- Metodología ----------------
    doc.h1("6. Metodología y limitaciones")
    esc = ctx.escala
    doc.h2("Datos")
    doc.ul([
        "Lichess: API oficial de exportación de partidas de usuario (PGN con relojes y apertura), con pausas y reintentos. "
        "Chess.com: API oficial de datos públicos (archivos mensuales con PGN y relojes). No se usó scraping.",
        f"Rango de fechas: {cfg.desde or 'sin límite'} a {cfg.hasta or 'hoy'}. Plataformas: {', '.join(cfg.plataformas)}. "
        f"Ritmos aceptados como referencia: {', '.join(cfg.ritmos)}. Rating mínimo del oponente: {cfg.rating_min_oponente or 'sin filtro'}. "
        f"Partidas clasificatorias: {cfg.clasificatorias}.",
        f"Control del torneo: {cfg.control} ({cfg.base_objetivo} s + {cfg.inc_objetivo} s). Clasificación por TimeControl del PGN (no por la etiqueta de la plataforma): "
        f"exacta (mismo control), similar (duración estimada base+40*inc dentro de ±{cfg.tolerancia_similar:.0%} de {cfg.duracion_estimada_objetivo} s, "
        f"incremento >= {min(cfg.inc_min_similar, cfg.inc_objetivo)} s, base >= {cfg.base_min_similar} s), referencia (rapid/classical) y no apta. "
        f"Pesos estadísticos: " + ", ".join(f"{k} {v}" for k, v in cfg.pesos_categoria.items() if v) + " (supuesto del modelo). "
        f"Prioridad para el tope por jugador y el análisis con motor: peso de la categoría x cercanía del ritmo x recencia (vida media {cfg.vida_media_dias} días).",
        "Deduplicación por identificador SHA-1 de posición inicial + jugadores + fecha/hora UTC + jugadas; se conservan copias de PGN originales y procesados.",
        f"Análisis con Stockfish: profundidad {cfg.profundidad or '-'}, tiempo {cfg.tiempo_analisis or '-'} s, hilos {cfg.nucleos}, hash {cfg.hash_mb} MB; "
        f"hasta {cfg.max_partidas_analisis} partidas por jugador (las de control más cercano primero).",
    ])
    doc.h2("Métricas")
    doc.ul([
        "Precisión: estimación propia por jugada a partir de la caída de probabilidad de ganar (curva logística pública de Lichess); NO es la precisión oficial de ninguna plataforma.",
        f"Imprecisión/error/blunder: caída de probabilidad de ganar >= {cfg.umbral_imprecision:.0f}/{cfg.umbral_error:.0f}/{cfg.umbral_blunder:.0f} puntos porcentuales.",
        f"Fases: final cuando el material de piezas total <= {cfg.umbral_final_npm}; apertura hasta la jugada {cfg.fin_apertura_jugada}; el resto, medio juego.",
        "Tiempos por jugada: reloj previo + incremento - reloj actual; solo con relojes presentes; las dos primeras semijugadas no se estiman.",
        "Estilo: etiquetas relativas al grupo (z-score), con mínimo de partidas y evidencia citada. Sacrificios, ataque al rey y simplificación son heurísticas medibles, no clasificaciones absolutas.",
        "Repetición de líneas: indicador indirecto de repertorio, no prueba de preparación.",
    ])
    doc.h2("Modelo de probabilidades")
    ref = esc.referencia
    off = ", ".join(f"{k}: {('%+.0f' % v) if v is not None else 'no estimable'} (n={esc.n_offsets.get(k, 0)})" for k, v in esc.offsets.items())
    doc.ul([
        f"Escala de ratings: referencia {ref}. Desplazamientos hacia la referencia: {off}. Los ratings de Lichess, Chess.com y FIDE no son escalas idénticas; "
        "solo se convierten con >= 3 participantes que tengan ambos ratings.",
        f"Calibración ({cal.origen}): {cal.resumen} Puntuación esperada E = 1/(1+10^(-(d+c)/s)); c = ventaja de blancas, s = escala. "
        f"Tablas: logística con coeficientes {tuple(round(x, 2) for x in cal.tablas)} en |d+c|/100 y rating medio, más una desviación por jugador.",
        "Ajustes sobre el rating (acotados y encogidos por tamaño de muestra): forma en controles similares, color, aperturas (primer movimiento), "
        "estructura de peones, gestión del tiempo, calidad con motor y enfrentamientos directos. "
        f"Topes (Elo): forma {cfg.tope_ajuste_forma:.0f}, color {cfg.tope_ajuste_color:.0f}, aperturas {cfg.tope_ajuste_aperturas:.0f}, "
        f"estructura {cfg.tope_ajuste_estructura:.0f}, tiempo {cfg.tope_ajuste_tiempo:.0f}, calidad {cfg.tope_ajuste_calidad:.0f}, directos {cfg.tope_ajuste_h2h:.0f}.",
        "Sin datos suficientes, los ajustes tienden a cero (modelo de respaldo basado en rating) y aumenta la incertidumbre. "
        f"Incertidumbre del rating (supuestos): FIDE ±{cfg.sd_rating_fide:.0f}, online calibrado ±{cfg.sd_rating_calibrado:.0f}, sin calibrar ±{cfg.sd_rating_sin_calibrar:.0f}, más un término decreciente con los datos.",
    ])
    if cal.tabla_fiabilidad:
        doc.tabla(["Intervalo de E predicha", "Partidas", "Predicho", "Observado"],
                  [[f["intervalo"], f["n"], pct(f["predicho"], 1), pct(f["observado"], 1)] for f in cal.tabla_fiabilidad],
                  "Fiabilidad del modelo base (rating + color) sobre las propias partidas de calibración (en muestra).")
    doc.h2("Simulación")
    doc.ul([
        f"{mc.n_sim:,} simulaciones Monte Carlo".replace(",", ".") + f" (semilla {cfg.semilla}). En cada una, cada jugador recibe un ruido de rating compartido por todas sus partidas; "
        "se sortea cada resultado según P(V/T/D), se suman 1/0.5/0 puntos y se aplican los desempates.",
        f"Desempates utilizados (reglamento oficial desconocido): {', '.join(mc.desempates)}; si persiste el empate, sorteo.",
        "Calendario por método del círculo con colores optimizados (rachas máximas y equilibrio mostrados en la sección 3).",
    ])
    doc.h2("Limitaciones")
    doc.ul([
        "Las partidas online no equivalen a partidas presenciales: ritmo, entorno, uso de preajustes y motivación pueden diferir.",
        "El historial público puede estar incompleto (cuentas privadas, partidas no clasificatorias, cuentas secundarias) y pueden existir jugadores con varias cuentas no declaradas.",
        "La fuerza actual puede haber cambiado desde las partidas más antiguas; se pondera por categoría de control pero no por antigüedad.",
        "La calibración del modelo se evalúa sobre los mismos datos con que se ajusta (en muestra); con pocas partidas se apoya en parámetros prior declarados.",
        "El análisis con motor depende de la profundidad elegida; las evaluaciones y clasificaciones de errores son aproximadas.",
        "Los textos de estilo, aperturas y escenarios resumen tendencias históricas; no predicen jugadas concretas.",
        "Si se incluyó blitz, esas partidas pesan poco y se analizan en último lugar; su precisión por jugada tiende a ser menor que en controles largos, y no se usan para medir apuros de tiempo.",
        "Una distribución de probabilidades no es una certeza: incluso el favorito puede no entrar en el Top 4.",
    ])
    return doc


def generar_informes(ctx: ContextoInforme, directorio: Path) -> Tuple[Path, Optional[Path]]:
    directorio.mkdir(parents=True, exist_ok=True)
    doc = construir_documento(ctx)
    ruta_html = directorio / "informe.html"
    ruta_html.write_text(a_html(doc), encoding="utf-8")
    ruta_pdf: Optional[Path] = directorio / "informe.pdf"
    try:
        a_pdf(doc, ruta_pdf)  # type: ignore[arg-type]
    except Exception as exc:
        log.error("No se pudo generar el PDF: %s", exc)
        ruta_pdf = None
    return ruta_html, ruta_pdf
