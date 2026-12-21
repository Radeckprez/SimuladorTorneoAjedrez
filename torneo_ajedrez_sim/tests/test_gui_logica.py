"""Pruebas de la integración GUI <-> lógica existente (sin necesidad de Qt).

Ejecutar:  python -m unittest discover -s tests -v
"""
import json
import multiprocessing
import os
import stat
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import main as programa
import utils
from gui import esquema
from gui.proceso import Ejecucion, mensaje_comprensible
from gui.servicios import (Ajustes, escribir_participantes_csv, leer_resultados, listar_historial,
                           resumen_configuracion, verificar_stockfish)
from participant_loader import cargar_participantes
from utils import Cancelado, ErrorRed, ErrorValidacion

try:
    import chess  # noqa: F401
    HAY_CHESS = True
except ImportError:
    HAY_CHESS = False


def _valores(tmp, **extra):
    v = esquema.defaults_gui(Path(tmp))
    archivo = Path(tmp) / "p.csv"
    archivo.write_text("nombre_real,usuario_lichess,elo_fide\nAna,anap,2000\nLuis,luis1,2100\n", encoding="utf-8")
    v["archivo"] = str(archivo)
    v["stockfish"] = sys.executable          # cualquier archivo existente: solo se valida su presencia
    v.update(extra)
    return v


class TestEsquema(unittest.TestCase):
    def test_cobertura_total_de_parametros(self):
        """Todo argumento de main.py tiene un control en la GUI y viceversa."""
        self.assertEqual(set(esquema.dests_parser()), {c.dest for c in esquema.CAMPOS})
        flags_parser = {o for a in esquema.crear_parser()._actions for o in a.option_strings if o.startswith("--") and o != "--help"}
        self.assertEqual(flags_parser, {c.flag for c in esquema.CAMPOS})

    def test_defaults_coinciden_con_el_programa(self):
        with tempfile.TemporaryDirectory() as tmp:
            v = esquema.defaults_gui(Path(tmp))
            base = esquema.defaults_parser()
            for k, x in base.items():
                if k in ("salida", "cache"):
                    continue
                esperado = x.split(",") if k == "desempates" else x
                self.assertEqual(v[k], esperado, k)

    def test_argv_equivale_a_la_terminal(self):
        """La GUI produce exactamente la misma Config que la terminal con los mismos parámetros."""
        with tempfile.TemporaryDirectory() as tmp:
            v = _valores(tmp, simulaciones=20000, plataformas=["lichess"], incluir_blitz=True, peso_blitz=0.15,
                         desde="2025-01-01", hasta="2025-12-31", procesos=2, profundidad=14, nucleos=4,
                         desempates=["sonneborn_berger", "victorias"], rating_min_oponente=1800, nombre_torneo="Mi Torneo")
            argv_gui = esquema.construir_argv(v)
            manual = ["--archivo", v["archivo"], "--simulaciones", "20000", "--plataformas", "lichess", "--incluir-blitz",
                      "--peso-blitz", "0.15", "--desde", "2025-01-01", "--hasta", "2025-12-31", "--procesos", "2",
                      "--profundidad", "14", "--nucleos", "4", "--desempates", "sonneborn_berger,victorias",
                      "--rating-min-oponente", "1800", "--nombre-torneo", "Mi Torneo", "--stockfish", v["stockfish"],
                      "--salida", v["salida"], "--cache", v["cache"]]
            a = programa.construir_config(esquema.parsear(argv_gui))
            b = programa.construir_config(programa.crear_parser().parse_args(manual))
            self.assertEqual(a, b)

    def test_solo_se_envia_lo_que_difiere_del_defecto(self):
        with tempfile.TemporaryDirectory() as tmp:
            v = _valores(tmp)
            argv = esquema.construir_argv(v)
            self.assertNotIn("--simulaciones", argv)
            self.assertNotIn("--control", argv)
            self.assertNotIn("--incluir-blitz", argv)
            self.assertIn("--archivo", argv)

    def test_nombre_por_defecto_cuando_se_usa_copia_de_trabajo(self):
        with tempfile.TemporaryDirectory() as tmp:
            argv = esquema.construir_argv(_valores(tmp), nombre_torneo_defecto="mi_archivo")
            self.assertEqual(argv[argv.index("--nombre-torneo") + 1], "mi_archivo")

    def test_validacion_mensajes(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(esquema.validar(_valores(tmp)), [])
            malo = _valores(tmp, control="rapido", plataformas=[], simulaciones=10, stockfish="/no/existe",
                            desde="2025-05-01", hasta="2025-01-01")
            errores = " | ".join(esquema.validar(malo))
            for frag in ("formato minutos+incremento", "al menos una plataforma", "1.000 simulaciones",
                         "ejecutable de Stockfish", "fecha inicial"):
                self.assertIn(frag, errores)
            # sin motor no se exige Stockfish
            self.assertEqual(esquema.validar(_valores(tmp, stockfish="", sin_motor=True)), [])
            self.assertTrue(any("participantes" in e for e in esquema.validar(_valores(tmp, archivo=""))))

    def test_error_de_parametro_es_excepcion_y_no_sale_del_programa(self):
        with self.assertRaises(ErrorValidacion):
            esquema.parsear(["--archivo", "x", "--simulaciones", "abc"])


class TestAjustes(unittest.TestCase):
    def test_persistencia_y_credenciales(self):
        with tempfile.TemporaryDirectory() as tmp:
            a = Ajustes(Path(tmp) / "gui.json")
            v = a.valores()
            v.update(simulaciones=50000, stockfish="C:/sf/stockfish.exe", lichess_token="SECRETO", archivo="C:/x.xlsx")
            a.guardar_valores(v)
            a.tema = "claro"
            a.ultimo_archivo = "C:/x.xlsx"
            a.guardar_ventana(10, 20, 1000, 700)
            a.guardar()
            texto = (Path(tmp) / "gui.json").read_text(encoding="utf-8")
            self.assertNotIn("SECRETO", texto)               # el token no se guarda
            b = Ajustes(Path(tmp) / "gui.json")
            self.assertEqual(b.tema, "claro")
            self.assertEqual(b.ultimo_archivo, "C:/x.xlsx")
            self.assertEqual(b.valores()["simulaciones"], 50000)
            self.assertEqual(b.valores()["stockfish"], "C:/sf/stockfish.exe")
            self.assertIsNone(b.valores().get("lichess_token"))
            self.assertEqual(b.ventana(), [10, 20, 1000, 700])
            b.restablecer()
            self.assertEqual(Ajustes(Path(tmp) / "gui.json").valores()["simulaciones"], 10000)

    def test_archivo_corrupto_no_rompe(self):
        with tempfile.TemporaryDirectory() as tmp:
            ruta = Path(tmp) / "gui.json"
            ruta.write_text("{esto no es json", encoding="utf-8")
            self.assertEqual(Ajustes(ruta).tema, "oscuro")


class TestStockfish(unittest.TestCase):
    def _falso(self, tmp, cuerpo_unix, cuerpo_win):
        if sys.platform == "win32":
            ruta = Path(tmp) / "falso.bat"
            ruta.write_text(cuerpo_win, encoding="utf-8")
        else:
            ruta = Path(tmp) / "falso.sh"
            ruta.write_text(cuerpo_unix, encoding="utf-8")
            ruta.chmod(ruta.stat().st_mode | stat.S_IEXEC)
        return str(ruta)

    def test_motor_valido(self):
        with tempfile.TemporaryDirectory() as tmp:
            ruta = self._falso(tmp, "#!/bin/sh\necho 'id name Fake 1.0'\necho uciok\nread x\n",
                               "@echo off\r\necho id name Fake 1.0\r\necho uciok\r\n")
            ok, msg = verificar_stockfish(ruta, timeout=5)
            self.assertTrue(ok, msg)
            self.assertIn("Fake 1.0", msg)

    def test_no_es_motor(self):
        with tempfile.TemporaryDirectory() as tmp:
            ruta = self._falso(tmp, "#!/bin/sh\necho hola\n", "@echo off\r\necho hola\r\n")
            ok, _ = verificar_stockfish(ruta, timeout=3)
            self.assertFalse(ok)

    def test_ruta_inexistente_o_vacia(self):
        self.assertFalse(verificar_stockfish("")[0])
        self.assertFalse(verificar_stockfish("/no/existe/stockfish")[0])


class TestHistorialYResultados(unittest.TestCase):
    def _crear(self, base, nombre, completo=True):
        d = Path(base) / nombre
        (d / "datos").mkdir(parents=True)
        (d / "estado.json").write_text(json.dumps({"descarga": {"unicas": 120}, "analisis": {"partidas": 40},
                                                   "simulacion": {"n": 10000}, "informe": completo}), encoding="utf-8")
        (d / "datos" / "validacion.json").write_text(json.dumps({"participantes": [{"nombre_real": "Ana"}, {"nombre_real": "Luis"}]}), encoding="utf-8")
        (d / "datos" / "simulacion.json").write_text(json.dumps({"n_sim": 10000, "desempates": ["victorias"], "tabla": [
            {"jugador": "Ana", "p_primero": 0.4, "p_top2": 0.7, "p_top4": 1.0, "puntos_esperados": 0.6, "posicion_media": 1.5},
            {"jugador": "Luis", "p_primero": 0.6, "p_top2": 1.0, "p_top4": 1.0, "puntos_esperados": 0.4, "posicion_media": 1.4}]}), encoding="utf-8")
        (d / "datos" / "predicciones.json").write_text(json.dumps([{"ronda": 1}]), encoding="utf-8")
        if completo:
            (d / "informe.html").write_text("<html></html>", encoding="utf-8")
        return d

    def test_historial_y_resultados_leen_lo_que_existe(self):
        with tempfile.TemporaryDirectory() as tmp:
            self._crear(tmp, "uno")
            self._crear(tmp, "dos", completo=False)
            (Path(tmp) / "otra_carpeta").mkdir()             # no es un torneo
            h = listar_historial(tmp)
            self.assertEqual({x["nombre"] for x in h}, {"uno", "dos"})
            uno = next(x for x in h if x["nombre"] == "uno")
            self.assertTrue(uno["completo"])
            self.assertEqual(uno["participantes"], ["Ana", "Luis"])
            self.assertIsNone(uno["configuracion"])           # no se inventa lo que no existe
            r = leer_resultados(Path(tmp) / "uno")
            self.assertEqual(r["n_simulaciones"], 10000)
            self.assertEqual(r["partidas_analizadas"], 40)
            self.assertEqual(r["n_enfrentamientos"], 1)
            self.assertEqual(r["favoritos"][0]["jugador"], "Luis")
            self.assertIsNone(r["pdf"])

    def test_carpeta_inexistente(self):
        self.assertEqual(listar_historial("/no/existe"), [])


class TestParticipantesCopia(unittest.TestCase):
    def test_csv_de_trabajo_se_puede_recargar(self):
        with tempfile.TemporaryDirectory() as tmp:
            ruta = Path(tmp) / "p.csv"
            ruta.write_text("nombre_real,usuario_lichess,usuario_chesscom,elo_fide\nAna Pérez,anap,,2100\nLuis,luis1,lg99,\nMarta,marta7,,1900\n", encoding="utf-8")
            ps, _ = cargar_participantes(ruta)
            copia = escribir_participantes_csv([ps[0], ps[2]], Path(tmp) / "trabajo" / "copia.csv")
            ps2, _ = cargar_participantes(copia)
            self.assertEqual([p.nombre_real for p in ps2], ["Ana Pérez", "Marta"])
            self.assertEqual(ps2[0].elo_fide, 2100)
            self.assertEqual(len(cargar_participantes(ruta)[0]), 3)       # el original no cambia


class TestResumen(unittest.TestCase):
    def test_resumen_usa_la_config_real(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = esquema.config_desde_argv(esquema.construir_argv(_valores(tmp, incluir_blitz=True)))
            filas = dict(resumen_configuracion(cfg, 2, "p.csv", False))
            self.assertEqual(filas["Número de jugadores"], "2")
            self.assertIn("30+30", filas["Control de tiempo"])
            self.assertIn("blitz", filas["Ritmos aceptados"])
            self.assertEqual(filas["Simulaciones Monte Carlo"], "10.000")


class TestEventosYCancelacion(unittest.TestCase):
    def setUp(self):
        utils.limpiar_observadores()
        utils.CANCELACION.clear()
        self.eventos = []
        utils.registrar_observador(lambda t, *d: self.eventos.append((t,) + d))

    def tearDown(self):
        utils.limpiar_observadores()
        utils.CANCELACION.clear()
        utils.CONSOLA = True

    def test_progreso_emite_eventos_reales(self):
        utils.CONSOLA = False
        with utils.Progreso(3, "Prueba") as p:
            p.update()
            p.update(2)
        tipos = [e[0] for e in self.eventos]
        self.assertEqual(tipos, ["progreso_inicio", "progreso", "progreso", "progreso_fin"])
        self.assertEqual(self.eventos[2], ("progreso", "Prueba", 3, 3))

    def test_iterar_es_cancelable(self):
        utils.CONSOLA = False
        vistos = []
        with self.assertRaises(Cancelado):
            for x in utils.iterar(range(10), "x"):
                vistos.append(x)
                if x == 2:
                    utils.CANCELACION.set()
        self.assertEqual(vistos, [0, 1, 2])

    def test_dormir_se_interrumpe(self):
        utils.CANCELACION.set()
        t0 = time.monotonic()
        with self.assertRaises(Cancelado):
            utils.dormir(30)
        self.assertLess(time.monotonic() - t0, 2)

    def test_observador_defectuoso_no_rompe_el_proceso(self):
        utils.limpiar_observadores()
        utils.registrar_observador(lambda *a: 1 / 0)
        utils.evento("x")           # no debe lanzar

    def test_logging_conserva_el_handler_de_la_gui(self):
        import logging

        class H(logging.Handler):
            persistente = True

            def emit(self, r):
                pass
        h = H()
        logging.getLogger().addHandler(h)
        try:
            utils.configurar_logging(None, "INFO", consola=False)
            self.assertIn(h, logging.getLogger().handlers)
        finally:
            logging.getLogger().removeHandler(h)

    def test_mensajes_comprensibles(self):
        self.assertIn("conexión", mensaje_comprensible(ErrorRed("x")))
        self.assertIn("Falta una dependencia", mensaje_comprensible(ModuleNotFoundError("no", name="chess")))
        self.assertEqual(mensaje_comprensible(ErrorValidacion("Mal archivo")), "Mal archivo")


# --- objetivos de prueba para el proceso hijo (deben estar a nivel de módulo) -------------
def _objetivo_ok(argv, cola, cancelacion):
    cola.put(("etapa", 1, 9, "Prueba"))
    cola.put(("fin", 0, "/tmp/x"))


def _objetivo_cancelable(argv, cola, cancelacion):
    cola.put(("etapa", 1, 9, "Esperando"))
    for _ in range(200):
        if cancelacion.is_set():
            cola.put(("cancelado", ""))
            return
        time.sleep(0.05)
    cola.put(("fin", 0, ""))


class TestProcesoHijo(unittest.TestCase):
    def _recoger(self, ej, espera=15):
        eventos, fin = [], time.time() + espera
        while time.time() < fin:
            eventos += ej.sondear()
            if eventos and eventos[-1][0] in ("fin", "cancelado", "error"):
                break
            time.sleep(0.05)
        return eventos

    def test_eventos_del_hijo_llegan(self):
        ej = Ejecucion(objetivo=_objetivo_ok)
        ej.iniciar(["--archivo", "x"])
        ev = self._recoger(ej)
        ej.esperar(5)
        self.assertEqual([e[0] for e in ev], ["etapa", "fin"])
        self.assertFalse(ej.activo())

    def test_cancelacion_cooperativa(self):
        ej = Ejecucion(objetivo=_objetivo_cancelable)
        ej.iniciar(["--archivo", "x"])
        time.sleep(0.5)
        self.assertTrue(ej.activo())
        ej.cancelar()
        ev = self._recoger(ej)
        ej.esperar(5)
        self.assertEqual(ev[-1][0], "cancelado")
        self.assertFalse(ej.activo())

    def test_no_se_permite_doble_inicio(self):
        ej = Ejecucion(objetivo=_objetivo_cancelable)
        ej.iniciar([])
        try:
            with self.assertRaises(RuntimeError):
                ej.iniciar([])
        finally:
            ej.cancelar()
            ej.esperar(5)

    @unittest.skipUnless(HAY_CHESS, "requiere python-chess (el hijo importa todo el pipeline)")
    def test_hijo_real_ejecuta_main_con_solo_validar(self):
        """El hijo ejecuta main.ejecutar() de verdad. Con solo Elo (sin cuentas) no necesita red."""
        with tempfile.TemporaryDirectory() as tmp:
            csv_ = Path(tmp) / "p.csv"
            csv_.write_text("nombre_real,elo_fide\nAna,2000\nLuis,2100\n", encoding="utf-8")
            argv = ["--archivo", str(csv_), "--solo-validar", "--salida", str(Path(tmp) / "s"), "--cache", str(Path(tmp) / "c"),
                    "--nombre-torneo", "t"]
            ej = Ejecucion()
            ej.iniciar(argv)
            ev = self._recoger(ej, espera=60)
            ej.esperar(10)
            tipos = [e[0] for e in ev]
            self.assertIn("etapa", tipos)
            self.assertEqual(ev[-1][0], "fin")
            self.assertEqual(ev[-1][1], 0)
            self.assertTrue((Path(tmp) / "s" / "t" / "datos" / "configuracion.json").exists())
            cfg = json.loads((Path(tmp) / "s" / "t" / "datos" / "configuracion.json").read_text(encoding="utf-8"))
            self.assertNotIn("lichess_token", cfg)


if __name__ == "__main__":
    multiprocessing.freeze_support()
    unittest.main()
