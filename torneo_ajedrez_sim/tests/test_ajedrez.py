"""Pruebas de los módulos que dependen de python-chess (se omiten si no está instalado).

Ejecutar:  python -m unittest discover -s tests -v
"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

try:
    import chess
    import chess.engine
    HAY_CHESS = True
except ImportError:  # pragma: no cover
    HAY_CHESS = False

if HAY_CHESS:
    from chess_utils import (estructura, etiqueta_primer_movimiento, fase, material, precision_jugada,
                             tipo_final, winpct)
    from config import CAT_COMPLEMENTARIA, CAT_EXACTA, CAT_NO_APTA, CAT_REFERENCIA, CAT_SIMILAR, Config
    from engine_analyzer import analizar_partida
    from models import Participante, PartidaJugador, RegistroPartida
    from opening_analyzer import familia_apertura
    from pgn_manager import (AlmacenPartidas, _apertura_desde_url, asignar_partidas, calcular_tiempos_usados,
                             clasificar_control, contar_categorias, parsear_control_tiempo, parsear_pgn,
                             puntaje_prioridad, seleccionar_utiles)

PGN = """[Event "Rated Classical game"]
[Site "https://lichess.org/abcd1234"]
[Date "2024.05.01"]
[UTCDate "2024.05.01"]
[UTCTime "10:00:00"]
[White "alice"]
[Black "bob"]
[Result "1-0"]
[WhiteElo "2100"]
[BlackElo "2050"]
[TimeControl "1800+30"]
[ECO "C20"]
[Opening "King's Pawn Game"]
[Termination "Normal"]

1. e4 { [%clk 0:30:00] } 1... e5 { [%clk 0:30:00] } 2. Nf3 { [%clk 0:30:18] } 2... Nc6 { [%clk 0:30:20] } 3. Bb5 { [%clk 0:30:25] } 3... a6 { [%clk 0:30:25] } 4. Ba4 { [%clk 0:30:30] } 1-0

"""


@unittest.skipUnless(HAY_CHESS, "python-chess no está instalado")
class TestControlTiempo(unittest.TestCase):
    def setUp(self):
        self.cfg = Config()

    def test_parseo(self):
        self.assertEqual(parsear_control_tiempo("1800+30"), (1800, 30))
        self.assertEqual(parsear_control_tiempo("600"), (600, 0))
        self.assertEqual(parsear_control_tiempo("1/86400"), (None, None))
        self.assertEqual(parsear_control_tiempo("-"), (None, None))

    def test_clasificacion(self):
        c = lambda b, i: clasificar_control(b, i, self.cfg)[1]
        self.assertEqual(c(1800, 30), CAT_EXACTA)
        self.assertEqual(c(1500, 25), CAT_SIMILAR)       # 25+25
        self.assertEqual(c(1200, 30), CAT_SIMILAR)       # 20+30
        self.assertEqual(c(900, 10), CAT_REFERENCIA)     # 15+10 es rapid pero no similar
        self.assertEqual(c(1800, 0), CAT_REFERENCIA)     # 30+0: classical sin incremento
        self.assertEqual(c(600, 0), CAT_REFERENCIA)
        self.assertEqual(c(180, 2), CAT_NO_APTA)         # blitz
        self.assertEqual(c(60, 0), CAT_NO_APTA)          # bullet
        self.assertEqual(c(None, None), CAT_NO_APTA)     # correspondencia
        self.assertEqual(clasificar_control(1800, 30, self.cfg)[0], "classical")

    def test_blitz_complementario(self):
        self.assertEqual(clasificar_control(300, 3, self.cfg)[1], CAT_NO_APTA)          # por defecto no se usa
        cfg = Config(incluir_blitz=True)
        self.assertIn("blitz", cfg.ritmos)                                              # se descarga de Lichess
        self.assertEqual(clasificar_control(300, 3, cfg)[1], CAT_COMPLEMENTARIA)        # 5+3
        self.assertEqual(clasificar_control(180, 2, cfg)[1], CAT_COMPLEMENTARIA)        # 3+2
        self.assertEqual(clasificar_control(60, 0, cfg)[1], CAT_NO_APTA)                # bullet nunca
        self.assertEqual(clasificar_control(1800, 30, cfg)[1], CAT_EXACTA)

    def test_prioridad_ritmo_y_recencia(self):
        cfg = Config(incluir_blitz=True, desde=None, min_jugadas=4)
        ahora = 1.8e9
        dia = 86400.0

        def pg(base, inc, dias):
            reg = RegistroPartida(
                game_id=f"{base}-{inc}-{dias}", plataforma="lichess", url="", fecha="2025-01-01",
                timestamp=ahora - dias * dia, blancas="a", negras="b", elo_blancas=2000, elo_negras=2000,
                resultado="1-0", control=f"{base}+{inc}", base=base, inc=inc, velocidad="x", clasificada=True,
                apertura="", eco="", terminacion="", movimientos_uci=["e2e4"] * 20, relojes=[], tiempos_usados=[],
                tiene_reloj=False, pgn="")
            reg.velocidad, reg.categoria = clasificar_control(base, inc, cfg)
            return PartidaJugador(reg, "w", cfg.pesos_categoria[reg.categoria])

        exacta_vieja = pg(1800, 30, 700)
        exacta_nueva = pg(1800, 30, 5)
        blitz_nuevo = pg(300, 3, 1)
        blitz_parecido = pg(300, 3, 30)     # 5+3 (420 s estimados): blitz más cercano al objetivo que 3+0
        blitz_lejano = pg(180, 0, 30)
        p = lambda x: puntaje_prioridad(x, cfg, ahora)
        self.assertGreater(p(exacta_nueva), p(exacta_vieja))      # a igual ritmo, la más reciente primero
        self.assertGreater(p(exacta_vieja), p(blitz_nuevo))       # una exacta antigua supera a un blitz reciente
        self.assertGreater(p(blitz_parecido), p(blitz_lejano))    # entre blitz, el ritmo más parecido
        self.assertEqual(clasificar_control(300, 3, cfg)[1], CAT_COMPLEMENTARIA)
        # 10+5 dura 800 s estimados: ya es rapid y cuenta como referencia (peso 0.25), mejor que cualquier blitz
        self.assertEqual(clasificar_control(600, 5, cfg)[1], CAT_REFERENCIA)
        self.assertGreater(p(pg(600, 5, 30)), p(blitz_parecido))

    def test_otro_objetivo(self):
        cfg = Config(control="15+10")
        self.assertEqual(clasificar_control(900, 10, cfg)[1], CAT_EXACTA)
        self.assertNotEqual(clasificar_control(1800, 30, cfg)[1], CAT_EXACTA)

    def test_tiempos_usados(self):
        # 30+30: 12 s de reflexión => reloj 1800 + 30 - 12 = 1818
        relojes = [1800.0, 1800.0, 1818.0, 1790.0]
        usados = calcular_tiempos_usados(relojes, 1800, 30)
        self.assertIsNone(usados[0])
        self.assertIsNone(usados[1])
        self.assertAlmostEqual(usados[2], 12.0)
        self.assertAlmostEqual(usados[3], 40.0)   # 1800 + 30 - 1790
        self.assertEqual(calcular_tiempos_usados([None, None, None], 1800, 30), [None] * 3)
        self.assertEqual(calcular_tiempos_usados([1.0, 2.0], None, None), [None, None])


@unittest.skipUnless(HAY_CHESS, "python-chess no está instalado")
class TestParseoYDeduplicacion(unittest.TestCase):
    def test_parseo_basico(self):
        regs = parsear_pgn(PGN, "lichess", "test.pgn")
        self.assertEqual(len(regs), 1)
        r = regs[0]
        self.assertEqual((r.blancas, r.negras, r.resultado), ("alice", "bob", "1-0"))
        self.assertEqual((r.elo_blancas, r.elo_negras, r.base, r.inc), (2100, 2050, 1800, 30))
        self.assertEqual(r.movimientos_uci[:2], ["e2e4", "e7e5"])
        self.assertEqual(len(r.relojes), 7)
        self.assertTrue(r.tiene_reloj)
        self.assertIsNone(r.tiempos_usados[0])
        self.assertAlmostEqual(r.tiempos_usados[2], 12.0)     # 1800 + 30 - 1818
        self.assertTrue(r.clasificada)
        self.assertEqual(r.fecha, "2024-05-01")
        self.assertIn("[Site ", r.pgn)

    def test_varias_partidas_y_variantes(self):
        variante = PGN.replace('[Event "Rated Classical game"]', '[Event "Rated Crazyhouse game"]\n[Variant "Crazyhouse"]')
        regs = parsear_pgn(PGN + "\n" + variante.replace("abcd1234", "zzzz9999"), "lichess", "t")
        self.assertEqual(len(regs), 1)      # la variante se descarta

    def test_deduplicacion(self):
        a = parsear_pgn(PGN, "lichess", "usuario_a.pgn")[0]
        b = parsear_pgn(PGN, "lichess", "usuario_b.pgn")[0]
        almacen = AlmacenPartidas()
        self.assertTrue(almacen.agregar(a))
        self.assertFalse(almacen.agregar(b))
        self.assertEqual(len(almacen), 1)
        self.assertEqual(sorted(a.fuentes), ["usuario_a.pgn", "usuario_b.pgn"])

    def test_mismos_encabezados_partidas_distintas(self):
        # Mismo Site/Event/Date pero jugadas distintas => NO es duplicado
        otra = PGN.replace("1. e4", "1. d4").replace("1... e5", "1... d5").replace("2. Nf3", "2. c4").replace(
            "2... Nc6", "2... e6").replace("3. Bb5", "3. Nc3").replace("3... a6", "3... Nf6").replace("4. Ba4", "4. Bg5")
        almacen = AlmacenPartidas()
        almacen.agregar(parsear_pgn(PGN, "lichess", "x")[0])
        self.assertTrue(almacen.agregar(parsear_pgn(otra, "lichess", "x")[0]))
        self.assertEqual(len(almacen), 2)

    def test_conflicto_de_resultado(self):
        a = parsear_pgn(PGN, "lichess", "x")[0]
        b = parsear_pgn(PGN.replace('[Result "1-0"]', '[Result "0-1"]').replace("1-0\n", "0-1\n"), "lichess", "y")[0]
        almacen = AlmacenPartidas()
        almacen.agregar(a)
        self.assertTrue(almacen.agregar(b))   # se conservan ambas y se avisa
        self.assertEqual(almacen.conflictos, 1)

    def test_asignacion_y_conteo(self):
        reg = parsear_pgn(PGN, "lichess", "x")[0]
        almacen = AlmacenPartidas()
        almacen.agregar(reg)
        ana = Participante("Ana", usuario_lichess="alice")
        ana.id = "ana"
        luis = Participante("Luis", usuario_lichess="BOB")
        luis.id = "luis"
        cfg = Config(desde=None)
        asign = asignar_partidas(almacen, [ana, luis], cfg)
        self.assertEqual(asign["ana"][0].color, "w")
        self.assertEqual(asign["luis"][0].color, "b")
        self.assertEqual(asign["ana"][0].rival_id, "luis")
        self.assertEqual(asign["ana"][0].puntos, 1.0)
        self.assertEqual(asign["luis"][0].puntos, 0.0)
        self.assertEqual(contar_categorias(asign["ana"])[CAT_EXACTA]["lichess"], 1)
        # la partida tiene solo 7 semijugadas: no supera el mínimo de jugadas
        self.assertEqual(seleccionar_utiles(asign["ana"], cfg), [])
        cfg2 = Config(desde=None, min_jugadas=4)
        self.assertEqual(len(seleccionar_utiles(asign["ana"], cfg2)), 1)

    def test_apertura_desde_url(self):
        url = "https://www.chess.com/openings/Sicilian-Defense-Open-Najdorf-Variation-6.Be3"
        self.assertEqual(_apertura_desde_url(url), "Sicilian Defense Open Najdorf Variation")
        self.assertEqual(_apertura_desde_url(""), "")


@unittest.skipUnless(HAY_CHESS, "python-chess no está instalado")
class TestAjedrezUtils(unittest.TestCase):
    def test_fase_y_finales(self):
        self.assertEqual(fase(chess.Board()), "apertura")
        self.assertEqual(fase(chess.Board("r3k3/8/8/8/8/8/8/R3K3 w - - 0 30")), "final")
        self.assertEqual(tipo_final(chess.Board("8/8/8/4k3/8/4K3/4P3/8 w - - 0 1")), "peones")
        self.assertEqual(tipo_final(chess.Board("r3k3/8/8/8/8/8/8/R3K3 w - - 0 1")), "torres")
        self.assertEqual(tipo_final(chess.Board("4k3/8/8/8/8/8/8/2B1K1N1 w - - 0 1")), "piezas_menores")
        self.assertEqual(tipo_final(chess.Board("3qk3/8/8/8/8/8/8/3QK3 w - - 0 1")), "damas")
        self.assertEqual(tipo_final(chess.Board("r3k3/8/8/8/8/8/8/2B1K3 w - - 0 1")), "mixto")

    def test_material_y_estructura(self):
        self.assertEqual(material(chess.Board()), 0)
        # Negras con todo el material (39) frente a blancas con solo peones (8): balance -31
        self.assertEqual(material(chess.Board("rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/4K3 w kq - 0 1")), -31)
        self.assertEqual(estructura(chess.Board("4k3/1p1p1p1p/p1p1p1p1/P1P1P1P1/8/8/1P1P1P1P/4K3 w - - 0 1")), "cerrada")
        self.assertEqual(estructura(chess.Board()), "abierta")

    def test_winpct_y_precision(self):
        self.assertAlmostEqual(winpct(0), 50.0, places=6)
        self.assertGreater(winpct(300), 70)
        self.assertLess(winpct(-300), 30)
        self.assertGreater(precision_jugada(50, 50), 99.9)
        self.assertLess(precision_jugada(50, 10), 30)
        self.assertEqual(etiqueta_primer_movimiento(["e2e4", "e7e5"]), "e4")
        self.assertEqual(etiqueta_primer_movimiento(["b1c3"]), "otros")

    def test_familias_de_apertura(self):
        self.assertEqual(familia_apertura("Sicilian Defense: Najdorf Variation"), "Sicilian Defense")
        self.assertEqual(familia_apertura("Sicilian Defense Open Najdorf Variation"), "Sicilian Defense")
        self.assertEqual(familia_apertura("Queen's Gambit Declined: Orthodox Defense"), "Queens Gambit Declined")
        self.assertEqual(familia_apertura(""), "")


class _Puntuacion:
    def __init__(self, cp):
        self.cp = cp

    def white(self):
        return self

    def score(self, mate_score=None):
        return self.cp


class _MotorFalso:
    """Motor determinista: detecta mates en 1 y, si no, evalúa solo el material."""

    def analyse(self, tablero, limite):
        for mv in list(tablero.legal_moves):
            tablero.push(mv)
            mate = tablero.is_checkmate()
            tablero.pop()
            if mate:
                return {"score": _Puntuacion(10000 if tablero.turn == chess.WHITE else -10000), "pv": [mv]}
        return {"score": _Puntuacion(100 * material(tablero)), "pv": [next(iter(tablero.legal_moves))]}


@unittest.skipUnless(HAY_CHESS, "python-chess no está instalado")
class TestAnalisisMotor(unittest.TestCase):
    AJUSTES = {"profundidad": 1, "tiempo": None, "umbral_final_npm": 26, "fin_apertura_jugada": 12, "clip_cp": 1000,
               "umbral_imprecision": 10.0, "umbral_error": 20.0, "umbral_blunder": 30.0}

    def test_mate_del_pastor_al_reves_detecta_blunder(self):
        # 1.f3 e5 2.g4?? Dh4#
        res = analizar_partida(_MotorFalso(), ["f2f3", "e7e5", "g2g4", "d8h4"], chess.engine.Limit(depth=1),
                               self.AJUSTES)
        self.assertEqual(res["n"], 4)
        self.assertEqual(len(res["evals"]), 5)
        self.assertEqual(res["evals"][-1], -10000)          # blancas están en jaque mate
        m = res["moves"]
        self.assertEqual([x["c"] for x in m], ["w", "b", "w", "b"])
        self.assertEqual(m[2]["san"], "g4")
        self.assertEqual(m[2]["cls"], 3)                      # blunder
        self.assertGreaterEqual(m[2]["cpl"], 900)
        self.assertEqual(m[3]["cpl"], 0)                      # el mate es la mejor jugada
        self.assertEqual(m[0]["ph"], "apertura")
        self.assertTrue(m[3]["chk"])
        self.assertIn(res["estructura"], ("abierta", "semiabierta", "cerrada"))


if __name__ == "__main__":
    unittest.main()
