"""Prueba de humo de la ventana (solo si PySide6 está instalado). Usa la plataforma 'offscreen'."""
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

try:
    from PySide6.QtWidgets import QApplication
    HAY_QT = True
except ImportError:
    HAY_QT = False


@unittest.skipUnless(HAY_QT, "PySide6 no está instalado")
class TestVentana(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def _ventana(self, tmp):
        from gui.main_window import VentanaPrincipal
        from gui.servicios import Ajustes
        return VentanaPrincipal(Ajustes(Path(tmp) / "gui.json"))

    def test_abre_y_navega_por_todas_las_secciones(self):
        with tempfile.TemporaryDirectory() as tmp:
            w = self._ventana(tmp)
            w.show()
            for clave in ("inicio", "participantes", "torneo", "avanzada", "ejecutar", "resultados", "historial"):
                w.ir_a(clave)
                self.assertIs(w.pila.currentWidget(), w.vistas[clave])
            w.alternar_tema()
            self.assertEqual(w.ajustes.tema, "claro")
            w.alternar_tema()
            self.assertEqual(w.ajustes.tema, "oscuro")
            w.close()

    def test_formularios_reflejan_los_valores_y_generan_los_mismos_argumentos(self):
        from gui import esquema
        with tempfile.TemporaryDirectory() as tmp:
            w = self._ventana(tmp)
            csv_ = Path(tmp) / "p.csv"
            csv_.write_text("nombre_real,usuario_lichess,elo_fide\nAna,anap,2000\nLuis,luis1,2100\n", encoding="utf-8")
            w.vistas["participantes"].cargar_archivo(str(csv_))
            self.assertEqual(len(w.estado.participantes), 2)
            self.assertEqual(w.vistas["participantes"].tabla.rowCount(), 2)
            w.estado.poner("stockfish", sys.executable)
            v, nombre, _ = w.estado.valores_para_ejecucion()
            argv = esquema.construir_argv(v, nombre)
            # Con los controles tal como se crearon, solo difieren del programa las carpetas, el archivo y el motor
            esperado = {"--archivo", "--stockfish", "--salida", "--cache", "--nombre-torneo"}
            usados = {a for a in argv if a.startswith("--")}
            self.assertEqual(usados, esperado, argv)
            w.close()

    def test_eliminar_participante_usa_copia_y_no_toca_el_original(self):
        with tempfile.TemporaryDirectory() as tmp:
            w = self._ventana(tmp)
            csv_ = Path(tmp) / "p.csv"
            texto = "nombre_real,usuario_lichess,elo_fide\nAna,anap,2000\nLuis,luis1,2100\n"
            csv_.write_text(texto, encoding="utf-8")
            w.vistas["participantes"].cargar_archivo(str(csv_))
            w.vistas["participantes"].tabla.selectRow(0)
            del w.estado.participantes[0]
            w.estado.lista_modificada = True
            v, nombre, original = w.estado.valores_para_ejecucion()
            self.assertNotEqual(v["archivo"], str(csv_))
            self.assertEqual(original, str(csv_))
            self.assertEqual(nombre, "p")
            self.assertEqual(csv_.read_text(encoding="utf-8"), texto)
            w.close()


if __name__ == "__main__":
    unittest.main()
