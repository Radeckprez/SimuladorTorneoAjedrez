"""Estructuras de datos compartidas por todos los módulos."""
from __future__ import annotations

from dataclasses import dataclass, field, asdict
from typing import Any, Dict, List, Optional


@dataclass
class Participante:
    """Un jugador del torneo, tal como se declara en el archivo de entrada."""
    nombre_real: str
    usuario_lichess: Optional[str] = None
    usuario_chesscom: Optional[str] = None
    elo_fide: Optional[int] = None
    elo_lichess: Optional[int] = None
    elo_chesscom: Optional[int] = None
    id: str = ""
    # Se rellenan tras consultar las API
    ratings_api: Dict[str, Dict[str, Any]] = field(default_factory=dict)
    cuentas_invalidas: List[str] = field(default_factory=list)

    def cuentas(self) -> Dict[str, str]:
        out: Dict[str, str] = {}
        if self.usuario_lichess:
            out["lichess"] = self.usuario_lichess
        if self.usuario_chesscom:
            out["chesscom"] = self.usuario_chesscom
        return out


@dataclass
class Problema:
    """Incidencia detectada al validar la entrada."""
    nivel: str      # 'error' | 'advertencia' | 'info'
    mensaje: str

    def __str__(self) -> str:
        return f"[{self.nivel.upper()}] {self.mensaje}"


@dataclass
class RegistroPartida:
    """Partida normalizada (independiente de la plataforma)."""
    game_id: str
    plataforma: str                 # 'lichess' | 'chesscom'
    url: str
    fecha: str                      # 'YYYY-MM-DD' (UTC)
    timestamp: float                # segundos desde epoch (UTC)
    blancas: str
    negras: str
    elo_blancas: Optional[int]
    elo_negras: Optional[int]
    resultado: str                  # '1-0' | '0-1' | '1/2-1/2'
    control: str                    # cadena original, p. ej. '1800+30'
    base: Optional[int]
    inc: Optional[int]
    velocidad: str                  # bullet/blitz/rapid/classical/correspondencia
    clasificada: Optional[bool]
    apertura: str
    eco: str
    terminacion: str
    movimientos_uci: List[str]
    relojes: List[Optional[float]]
    tiempos_usados: List[Optional[float]]
    tiene_reloj: bool
    pgn: str
    categoria: str = ""
    fuentes: List[str] = field(default_factory=list)

    def a_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @staticmethod
    def desde_dict(d: Dict[str, Any]) -> "RegistroPartida":
        return RegistroPartida(**d)


@dataclass
class PartidaJugador:
    """Una partida vista desde la perspectiva de un participante."""
    registro: RegistroPartida
    color: str                      # 'w' | 'b'
    peso: float = 0.0
    rival_id: Optional[str] = None  # id del participante rival, si también participa

    @property
    def puntos(self) -> float:
        r = self.registro.resultado
        if r == "1/2-1/2":
            return 0.5
        if r == "1-0":
            return 1.0 if self.color == "w" else 0.0
        return 1.0 if self.color == "b" else 0.0

    @property
    def elo_propio(self) -> Optional[int]:
        return self.registro.elo_blancas if self.color == "w" else self.registro.elo_negras

    @property
    def elo_rival(self) -> Optional[int]:
        return self.registro.elo_negras if self.color == "w" else self.registro.elo_blancas

    @property
    def categoria(self) -> str:
        return self.registro.categoria


@dataclass
class RatingResuelto:
    """Rating compuesto de un participante en una escala común."""
    rating: Optional[float]
    sd: float
    fuente: str                     # 'FIDE' | 'online_calibrado' | 'online_sin_calibrar' | 'sin_datos'
    detalle: str = ""
    advertencia: Optional[str] = None


@dataclass
class PerfilJugador:
    participante: Participante
    ratings: RatingResuelto
    conteo: Dict[str, Any] = field(default_factory=dict)
    rendimiento: Dict[str, Any] = field(default_factory=dict)
    aperturas: Dict[str, Any] = field(default_factory=dict)
    fases: Dict[str, Any] = field(default_factory=dict)
    finales: Dict[str, Any] = field(default_factory=dict)
    tiempo: Dict[str, Any] = field(default_factory=dict)
    estilo: Dict[str, Any] = field(default_factory=dict)
    indices: Dict[str, Optional[float]] = field(default_factory=dict)
    fortalezas: List[str] = field(default_factory=list)
    debilidades: List[str] = field(default_factory=list)
    recomendaciones: List[str] = field(default_factory=list)
    errores_criticos: List[Dict[str, Any]] = field(default_factory=list)
    advertencias: List[str] = field(default_factory=list)
    juegos: List[PartidaJugador] = field(default_factory=list)
    n_eff: float = 0.0
    n_analizadas: int = 0
    z_calidad: Optional[float] = None

    @property
    def id(self) -> str:
        return self.participante.id

    @property
    def nombre(self) -> str:
        return self.participante.nombre_real
