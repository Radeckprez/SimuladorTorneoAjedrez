"""Pruebas unitarias de los módulos independientes de python-chess.

Ejecutar:  python -m unittest discover -s tests -v
"""
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace as NS

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import numpy as np

from config import Config, parsear_control
from models import Participante, PartidaJugador, PerfilJugador, RatingResuelto, RegistroPartida
from monte_carlo import _ordenar_grupo, simular_torneo
from participant_loader import cargar_participantes
from rating_model import Calibracion, calibrar, probabilidades_wdl, resolver_ratings, residuos_elo
from stats_helpers import resumen_resultados, zscores
from tournament_scheduler import generar_calendario, resumen_colores
from utils import ErrorValidacion, elo_desde_puntuacion, encoger, esperado_elo


def registro(res="1-0", eb=2000, en=2000, cat="exacta", gid="x", ts=0.0):
    return RegistroPartida(
        game_id=gid, plataforma="lichess", url="", fecha="2024-01-01", timestamp=ts, blancas="a", negras="b",
        elo_blancas=eb, elo_negras=en, resultado=res, control="1800+30", base=1800, inc=30, velocidad="classical",
        clasificada=True, apertura="", eco="", terminacion="", movimientos_uci=["e2e4"] * 20, relojes=[], tiempos_usados=[],
        tiene_reloj=False, pgn="", categoria=cat)


class TestConfig(unittest.TestCase):
    def test_control(self):
        self.assertEqual(parsear_control("30+30"), (1800, 30))
        self.assertEqual(parsear_control("15+10"), (900, 10))
        self.assertEqual(parsear_control("1800+30"), (1800, 30))
        with self.assertRaises(ValueError):
            parsear_control("rapido")

    def test_config_validaciones(self):
        with self.assertRaises(ValueError):
            Config(simulaciones=10)
        with self.assertRaises(ValueError):
            Config(desempates=("inventado",))
        self.assertEqual(Config().duracion_estimada_objetivo, 3000)

    def test_incluir_blitz_agrega_ritmo(self):
        self.assertNotIn("blitz", Config().ritmos)
        self.assertIn("blitz", Config(incluir_blitz=True).ritmos)
        self.assertEqual(Config().pesos_categoria["complementaria"], 0.1)


class TestCalendario(unittest.TestCase):
    def test_round_robin_completo(self):
        for n in (2, 3, 4, 5, 6, 7, 10, 11, 16):
            cal = generar_calendario(n, 3)
            partidos = cal.partidos()
            self.assertEqual(len(partidos), n * (n - 1) // 2)
            self.assertEqual(len({frozenset((m.blancas, m.negras)) for m in partidos}), len(partidos))
            self.assertEqual(len(cal.rondas), n - 1 if n % 2 == 0 else n)
            for ronda in cal.rondas:
                jugadores = [x for m in ronda for x in (m.blancas, m.negras)]
                self.assertEqual(len(jugadores), len(set(jugadores)))

    def test_descanso_impar(self):
        cal = generar_calendario(5, 1)
        libres = [cal.descansos[r] for r in sorted(cal.descansos)]
        self.assertEqual(sorted(libres), [0, 1, 2, 3, 4])

    def test_colores_equilibrados(self):
        for n in (4, 6, 8, 10, 12):
            res = resumen_colores(generar_calendario(n, 5))
            for v in res.values():
                self.assertLessEqual(abs(v["blancas"] - v["negras"]), 1)
                self.assertLessEqual(v["racha_max"], 2)


class TestParticipantes(unittest.TestCase):
    def _csv(self, texto):
        d = tempfile.mkdtemp()
        ruta = Path(d) / "p.csv"
        ruta.write_text(texto, encoding="utf-8")
        return ruta

    def test_carga_basica_y_vacios(self):
        ruta = self._csv("nombre_real,usuario_lichess,usuario_chesscom,elo_fide\n"
                         "Ana Pérez,anap,,2100\nLuis Gómez,,luisg99,\n")
        ps, _ = cargar_participantes(ruta)
        self.assertEqual(len(ps), 2)
        self.assertEqual(ps[0].usuario_lichess, "anap")
        self.assertIsNone(ps[0].usuario_chesscom)
        self.assertEqual(ps[0].elo_fide, 2100)
        self.assertNotEqual(ps[0].id, ps[1].id)

    def test_duplicado_exacto_se_elimina(self):
        ruta = self._csv("nombre_real;usuario_lichess\nAna;anap\nana;anap\nLuis;luis1\n")
        ps, problemas = cargar_participantes(ruta)
        self.assertEqual(len(ps), 2)
        self.assertTrue(any("duplicado" in p.mensaje.lower() for p in problemas))

    def test_usuario_compartido_es_error(self):
        ruta = self._csv("nombre_real,usuario_lichess\nAna,mismo_user\nLuis,mismo_user\n")
        with self.assertRaises(ErrorValidacion):
            cargar_participantes(ruta)

    def test_falta_columna_nombre(self):
        with self.assertRaises(ErrorValidacion):
            cargar_participantes(self._csv("usuario_lichess\nabc\n"))

    def test_url_y_elo_invalido(self):
        ruta = self._csv("nombre_real,usuario_lichess,elo_fide\nAna,https://lichess.org/@/anap,99999\nLuis,luis1,2000\n")
        ps, problemas = cargar_participantes(ruta)
        self.assertEqual(ps[0].usuario_lichess, "anap")
        self.assertIsNone(ps[0].elo_fide)
        self.assertTrue(any("fuera de rango" in p.mensaje for p in problemas))


class TestModeloProbabilidades(unittest.TestCase):
    def setUp(self):
        self.cal = Calibracion(35.0, 400.0, (-1.1, -0.15, 0.25), 100, "prior")

    def test_suman_uno_y_monotonia(self):
        diffs = np.linspace(-600, 600, 61)
        pw, pt, pl = probabilidades_wdl(diffs, np.full_like(diffs, 2200), np.zeros_like(diffs), self.cal)
        np.testing.assert_allclose(pw + pt + pl, 1.0, atol=1e-9)
        self.assertTrue((pw >= 0).all() and (pt >= 0).all() and (pl >= 0).all())
        self.assertTrue((np.diff(pw) > 0).all())
        self.assertTrue((np.diff(pl) < 0).all())

    def test_simetria_y_ventaja_de_color(self):
        # La diferencia efectiva ya incluye la ventaja de blancas: 0 => simetría exacta
        pw, pt, pl = probabilidades_wdl(np.array([0.0]), np.array([2000.0]), np.array([0.0]), self.cal)
        self.assertAlmostEqual(pw[0], pl[0], places=9)
        # Con jugadores iguales (d=0) la ventaja calibrada favorece a blancas
        self.assertAlmostEqual(self.cal.esperado_blancas(-35.0), 0.5, places=6)
        self.assertGreater(self.cal.esperado_blancas(0.0), 0.5)

    def test_calibracion_prior_con_pocos_datos(self):
        cfg = Config()
        cal = calibrar([registro() for _ in range(5)], cfg)
        self.assertEqual(cal.origen, "prior")
        self.assertEqual(cal.ventaja_blancas, cfg.ventaja_blancas_prior)

    def test_calibracion_ajusta_con_datos(self):
        rng = np.random.default_rng(1)
        regs = []
        for i in range(600):
            d = int(rng.integers(-300, 300))
            e = 1 / (1 + 10 ** (-(d + 50) / 400))
            u = rng.random()
            tabla = rng.random() < 0.25
            res = "1/2-1/2" if tabla else ("1-0" if u < e else "0-1")
            regs.append(registro(res, 2000 + d, 2000, gid=str(i)))
        cal = calibrar(regs, Config())
        self.assertEqual(cal.origen, "ajustado")
        self.assertGreater(cal.ventaja_blancas, 20)
        self.assertTrue(cal.tabla_fiabilidad)

    def test_residuos(self):
        cal = Calibracion(0.0, 400.0, (-1.1, -0.15, 0.25), 10, "prior")
        pgs = [PartidaJugador(registro("1-0", 2000, 2000), "w", 1.0) for _ in range(10)]
        r = residuos_elo(pgs, cal)
        self.assertGreater(r["total"], 100)
        self.assertEqual(r["n_negras"], 0)


class TestRatings(unittest.TestCase):
    def _p(self, i, fide=None, ll=None, lc=None):
        p = Participante(f"J{i}", elo_fide=fide, elo_lichess=ll, elo_chesscom=lc)
        p.id = f"j{i}"
        return p

    def test_con_fide_y_offsets(self):
        ps = [self._p(1, 2000, 2300), self._p(2, 2100, 2420), self._p(3, 2200, 2490), self._p(4, None, 2350)]
        res, esc = resolver_ratings(ps, Config())
        self.assertEqual(esc.referencia, "FIDE")
        self.assertEqual(res["j1"].fuente, "FIDE")
        self.assertEqual(res["j4"].fuente, "online_calibrado")
        self.assertLess(res["j4"].rating, 2350)

    def test_sin_datos_para_offset(self):
        ps = [self._p(1, 2000, None), self._p(2, None, 2400), self._p(3, None, None)]
        res, esc = resolver_ratings(ps, Config())
        self.assertEqual(res["j3"].fuente, "sin_datos")
        # Solo 1 participante con FIDE (< 3): no hay conversión FIDE <-> online
        self.assertEqual(res["j1"].fuente, "online_sin_calibrar")
        self.assertGreater(res["j1"].sd, 100)
        self.assertTrue(esc.advertencias)
        # Lichess es la referencia, así que un jugador solo con Lichess queda en esa escala
        self.assertEqual(res["j2"].fuente, "online_calibrado")

    def test_chesscom_sin_offset_se_marca_sin_calibrar(self):
        ps = [self._p(1, None, 2400, None), self._p(2, None, None, 2100)]
        res, _ = resolver_ratings(ps, Config())
        self.assertEqual(res["j2"].fuente, "online_sin_calibrar")


class TestMonteCarlo(unittest.TestCase):
    def test_desempate_cadena(self):
        # 3 jugadores empatados: resultado particular decide A > B > C
        R = np.zeros((1, 3, 3))
        R[0, 0, 1], R[0, 1, 0] = 1, 0
        R[0, 1, 2], R[0, 2, 1] = 1, 0
        R[0, 0, 2], R[0, 2, 0] = 1, 0
        crit = {"victorias": np.array([[2.0, 1.0, 0.0]])}
        orden = _ordenar_grupo([2, 1, 0], ("resultado_particular", "victorias"), 0, crit, R, np.zeros((1, 3)))
        self.assertEqual(orden, [0, 1, 2])

    def test_desempate_sonneborn_y_sorteo(self):
        R = np.zeros((1, 2, 2))
        crit = {"sonneborn_berger": np.array([[3.0, 5.0]])}
        self.assertEqual(_ordenar_grupo([0, 1], ("sonneborn_berger",), 0, crit, R, np.zeros((1, 2))), [1, 0])
        azar = np.array([[0.1, 0.9]])
        self.assertEqual(_ordenar_grupo([0, 1], (), 0, {}, R, azar), [1, 0])

    def _simular(self, n=6, semilla=3, sims=2000):
        cal = generar_calendario(n, 1)
        rat = np.linspace(2500, 2200, n)
        cb = Calibracion(35.0, 400.0, (-1.1, -0.15, 0.25), 100, "prior")
        pred = {(m.blancas, m.negras): NS(diff_efectiva=rat[m.blancas] - rat[m.negras] + 35,
                                         rating_medio=(rat[m.blancas] + rat[m.negras]) / 2, desv_tablas=0.0)
                for m in cal.partidos()}
        return simular_torneo(cal, pred, np.full(n, 60.0), cb, [f"j{i}" for i in range(n)], sims, semilla,
                              ("resultado_particular", "victorias", "sonneborn_berger"), 4)

    def test_consistencia_global(self):
        n = 6
        mc = self._simular(n)
        self.assertAlmostEqual(sum(f["p_primero"] for f in mc.tabla), 1.0, places=9)
        self.assertAlmostEqual(sum(f["p_top4"] for f in mc.tabla), 4.0, places=9)
        self.assertAlmostEqual(sum(f["p_ultimo"] for f in mc.tabla), 1.0, places=9)
        np.testing.assert_allclose(mc.matriz_posiciones.sum(axis=0), 1.0)
        np.testing.assert_allclose(mc.matriz_posiciones.sum(axis=1), 1.0)
        # los puntos totales del torneo son siempre N(N-1)/2
        self.assertAlmostEqual(sum(f["puntos_esperados"] for f in mc.tabla), n * (n - 1) / 2, places=4)

    def test_favorito_y_reproducibilidad(self):
        a, b = self._simular(semilla=9), self._simular(semilla=9)
        self.assertEqual([f["p_top4"] for f in a.tabla], [f["p_top4"] for f in b.tabla])
        self.assertGreater(a.tabla[0]["p_primero"], a.tabla[-1]["p_primero"])
        self.assertGreater(a.tabla[0]["puntos_esperados"], a.tabla[-1]["puntos_esperados"])


class TestEstadistica(unittest.TestCase):
    def test_utilidades(self):
        self.assertAlmostEqual(esperado_elo(0), 0.5)
        self.assertAlmostEqual(elo_desde_puntuacion(0.5), 0.0)
        self.assertAlmostEqual(encoger(100, 0, 10), 0.0)
        self.assertAlmostEqual(encoger(100, 10, 10), 50.0)

    def test_zscores(self):
        z = zscores({"a": 1.0, "b": 2.0, "c": 3.0, "d": None})
        self.assertAlmostEqual(z["b"], 0.0)
        self.assertIsNone(z["d"])
        self.assertAlmostEqual(z["a"], -z["c"])
        self.assertTrue(all(v == 0.0 for v in zscores({"a": 2.0, "b": 2.0}).values()))

    def test_resumen_resultados(self):
        pgs = [PartidaJugador(registro("1-0"), "w", 1.0), PartidaJugador(registro("1/2-1/2"), "w", 1.0),
               PartidaJugador(registro("1-0"), "b", 1.0)]
        r = resumen_resultados(pgs)
        self.assertEqual((r["v"], r["t"], r["d"]), (1, 1, 1))
        self.assertAlmostEqual(r["puntuacion"], 0.5)


if __name__ == "__main__":
    unittest.main()
