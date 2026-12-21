"""Carga y validación de la lista de participantes (CSV o Excel)."""
from __future__ import annotations

import re
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import pandas as pd

from models import Participante, Problema
from utils import ErrorValidacion, iterar, log, normalizar_texto, slug

# Alias aceptados para cada columna (ya normalizados: minúsculas, sin acentos)
ALIAS_COLUMNAS: Dict[str, List[str]] = {
    "nombre_real": ["nombre_real", "nombre", "name", "jugador", "player", "nombre real"],
    "usuario_lichess": ["usuario_lichess", "lichess", "lichess_usuario", "lichess_user", "usuario lichess"],
    "usuario_chesscom": ["usuario_chesscom", "chesscom", "chess.com", "usuario_chess.com",
                         "chesscom_usuario", "chesscom_user", "usuario chesscom", "usuario chess.com"],
    "elo_fide": ["elo_fide", "fide", "rating_fide"],
    "elo_lichess": ["elo_lichess", "rating_lichess"],
    "elo_chesscom": ["elo_chesscom", "elo_chess.com", "rating_chesscom"],
}

RE_USUARIO_LICHESS = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{1,29}$")
RE_USUARIO_CHESSCOM = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{2,24}$")
ELO_MIN, ELO_MAX = 100, 3500


def _leer_tabla(ruta: Path) -> pd.DataFrame:
    if not ruta.exists():
        raise ErrorValidacion(f"No existe el archivo de participantes: {ruta}")
    sufijo = ruta.suffix.lower()
    if sufijo in (".xlsx", ".xlsm"):
        return pd.read_excel(ruta, dtype=str, engine="openpyxl")
    if sufijo in (".csv", ".txt"):
        # sep=None detecta ',' ';' o tabulador automáticamente
        for codificacion in ("utf-8-sig", "latin-1"):
            try:
                return pd.read_csv(ruta, dtype=str, sep=None, engine="python", encoding=codificacion)
            except UnicodeDecodeError:
                continue
        raise ErrorValidacion("No se pudo decodificar el CSV (pruebe UTF-8).")
    raise ErrorValidacion(f"Formato no soportado '{sufijo}'. Use .csv o .xlsx")


def _normalizar_encabezados(df: pd.DataFrame) -> pd.DataFrame:
    renombres = {}
    for col in df.columns:
        clave = normalizar_texto(col).replace(" ", "_")
        clave_sin = normalizar_texto(col)
        for canonico, alias in ALIAS_COLUMNAS.items():
            if clave in alias or clave_sin in alias:
                renombres[col] = canonico
                break
    return df.rename(columns=renombres)


def _limpiar_usuario(valor, plataforma: str) -> Optional[str]:
    """Devuelve el usuario limpio; acepta URLs de perfil pegadas por error."""
    if valor is None or (isinstance(valor, float) and pd.isna(valor)):
        return None
    texto = str(valor).strip()
    if not texto or texto.lower() in ("nan", "none", "-", "n/a", "na"):
        return None
    m = re.search(r"(?:lichess\.org/@/|chess\.com/member/)([A-Za-z0-9_-]+)", texto)
    if m:
        texto = m.group(1)
    return texto.lstrip("@")


def _parsear_elo(valor, etiqueta: str, nombre: str, problemas: List[Problema]) -> Optional[int]:
    if valor is None or (isinstance(valor, float) and pd.isna(valor)):
        return None
    texto = str(valor).strip().replace(",", ".")
    if not texto or texto.lower() in ("nan", "none", "-"):
        return None
    try:
        v = int(round(float(texto)))
    except ValueError:
        problemas.append(Problema("advertencia", f"{nombre}: {etiqueta} '{valor}' no es numérico; se ignora."))
        return None
    if not ELO_MIN <= v <= ELO_MAX:
        problemas.append(Problema("advertencia", f"{nombre}: {etiqueta} {v} fuera de rango [{ELO_MIN}-{ELO_MAX}]; se ignora."))
        return None
    return v


def cargar_participantes(ruta: Path) -> Tuple[List[Participante], List[Problema]]:
    """Lee y valida el archivo. Lanza ErrorValidacion si hay errores bloqueantes."""
    df = _normalizar_encabezados(_leer_tabla(Path(ruta)))
    problemas: List[Problema] = []
    if "nombre_real" not in df.columns:
        raise ErrorValidacion("Falta la columna obligatoria 'nombre_real'. "
                              f"Columnas encontradas: {', '.join(map(str, df.columns))}")
    for c in ALIAS_COLUMNAS:
        if c not in df.columns:
            df[c] = None
            if c.startswith("usuario_"):
                problemas.append(Problema("info", f"No hay columna '{c}': se tratará como vacía para todos."))

    participantes: List[Participante] = []
    for i, fila in df.iterrows():
        linea = int(i) + 2  # encabezado = fila 1
        nombre = fila["nombre_real"]
        if nombre is None or (isinstance(nombre, float) and pd.isna(nombre)) or not str(nombre).strip():
            if any(pd.notna(fila[c]) for c in ALIAS_COLUMNAS if c != "nombre_real"):
                problemas.append(Problema("error", f"Fila {linea}: tiene datos pero falta 'nombre_real'."))
            continue
        nombre = re.sub(r"\s+", " ", str(nombre)).strip()
        ul = _limpiar_usuario(fila["usuario_lichess"], "lichess")
        uc = _limpiar_usuario(fila["usuario_chesscom"], "chesscom")
        if ul and not RE_USUARIO_LICHESS.match(ul):
            problemas.append(Problema("advertencia", f"{nombre}: usuario de Lichess '{ul}' con formato inválido; se ignora."))
            ul = None
        if uc and not RE_USUARIO_CHESSCOM.match(uc):
            problemas.append(Problema("advertencia", f"{nombre}: usuario de Chess.com '{uc}' con formato inválido; se ignora."))
            uc = None
        p = Participante(
            nombre_real=nombre, usuario_lichess=ul, usuario_chesscom=uc,
            elo_fide=_parsear_elo(fila["elo_fide"], "elo_fide", nombre, problemas),
            elo_lichess=_parsear_elo(fila["elo_lichess"], "elo_lichess", nombre, problemas),
            elo_chesscom=_parsear_elo(fila["elo_chesscom"], "elo_chesscom", nombre, problemas),
        )
        participantes.append(p)

    participantes = _detectar_duplicados(participantes, problemas)
    for p in participantes:
        if not p.cuentas() and not any((p.elo_fide, p.elo_lichess, p.elo_chesscom)):
            problemas.append(Problema("error", f"{p.nombre_real}: no tiene cuentas ni Elo; no se puede predecir."))
        elif not p.cuentas():
            problemas.append(Problema("advertencia", f"{p.nombre_real}: sin cuentas online; se usará solo el Elo declarado "
                                                     "(predicción con mayor incertidumbre)."))
    if len(participantes) < 2:
        problemas.append(Problema("error", "Se necesitan al menos 2 participantes válidos."))

    # Identificadores únicos y estables
    usados: Dict[str, int] = {}
    for p in participantes:
        base = slug(p.nombre_real)
        usados[base] = usados.get(base, 0) + 1
        p.id = base if usados[base] == 1 else f"{base}_{usados[base]}"

    errores = [p for p in problemas if p.nivel == "error"]
    for p in problemas:
        (log.error if p.nivel == "error" else log.warning if p.nivel == "advertencia" else log.info)(p.mensaje)
    if errores:
        exc = ErrorValidacion("El archivo de participantes tiene errores:\n  " + "\n  ".join(e.mensaje for e in errores))
        exc.problemas = problemas          # la interfaz gráfica muestra la lista completa
        raise exc
    return participantes, problemas


def _detectar_duplicados(participantes: List[Participante], problemas: List[Problema]) -> List[Participante]:
    """Elimina duplicados exactos y reporta como error los conflictos."""
    vistos: Dict[str, Participante] = {}
    resultado: List[Participante] = []
    for p in participantes:
        clave = normalizar_texto(p.nombre_real)
        if clave in vistos:
            previo = vistos[clave]
            mismo = ((previo.usuario_lichess or "").lower() == (p.usuario_lichess or "").lower()
                     and (previo.usuario_chesscom or "").lower() == (p.usuario_chesscom or "").lower())
            if mismo:
                problemas.append(Problema("advertencia", f"Participante duplicado '{p.nombre_real}': se conserva una sola fila."))
            else:
                problemas.append(Problema("error", f"El nombre '{p.nombre_real}' aparece dos veces con cuentas distintas."))
            continue
        vistos[clave] = p
        resultado.append(p)

    for plataforma, getter in (("Lichess", lambda x: x.usuario_lichess), ("Chess.com", lambda x: x.usuario_chesscom)):
        dueño: Dict[str, str] = {}
        for p in resultado:
            u = getter(p)
            if not u:
                continue
            if u.lower() in dueño and dueño[u.lower()] != p.nombre_real:
                problemas.append(Problema(
                    "error", f"El usuario de {plataforma} '{u}' está asignado a '{dueño[u.lower()]}' y a '{p.nombre_real}'."))
            dueño[u.lower()] = p.nombre_real
    return resultado


def validar_cuentas_online(participantes: List[Participante], clientes: Dict[str, object]) -> List[Problema]:
    """Comprueba que las cuentas existan y guarda sus ratings de la API.

    'clientes' mapea 'lichess'/'chesscom' a objetos con el método user_info(usuario).
    Las cuentas inexistentes o cerradas se eliminan del participante (con aviso).
    """
    problemas: List[Problema] = []
    trabajos = [(p, plat, u) for p in participantes for plat, u in p.cuentas().items() if plat in clientes]
    for p, plat, usuario in iterar(trabajos, "Validando cuentas"):
        info = clientes[plat].user_info(usuario)  # type: ignore[attr-defined]
        etiqueta = "Lichess" if plat == "lichess" else "Chess.com"
        if not info.get("existe"):
            problemas.append(Problema("advertencia", f"{p.nombre_real}: la cuenta de {etiqueta} '{usuario}' no existe."))
        elif info.get("cerrada"):
            problemas.append(Problema("advertencia", f"{p.nombre_real}: la cuenta de {etiqueta} '{usuario}' está cerrada o restringida."))
        else:
            p.ratings_api[plat] = info.get("ratings", {})
            continue
        p.cuentas_invalidas.append(plat)
        if plat == "lichess":
            p.usuario_lichess = None
        else:
            p.usuario_chesscom = None
    for pr in problemas:
        log.warning(pr.mensaje)
    return problemas
