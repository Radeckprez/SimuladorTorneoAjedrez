"""Punto de entrada de la aplicación gráfica."""
from __future__ import annotations

import os
import sys


def main() -> int:
    os.environ["TORNEO_GUI"] = "1"
    try:
        from PySide6.QtWidgets import QApplication, QMessageBox
    except ImportError:
        mensaje = ("Falta PySide6. Instálelo con:  pip install PySide6\n"
                   "(o use el ejecutable completo, que ya lo incluye).")
        print(mensaje, file=sys.stderr)
        if sys.platform == "win32":
            try:
                import ctypes
                ctypes.windll.user32.MessageBoxW(0, mensaje, "Torneo Ajedrez Sim", 0x10)
            except Exception:
                pass
        return 1
    if sys.platform == "win32":
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("TorneoAjedrezSim.GUI")
        except Exception:
            pass
    from gui.main_window import VentanaPrincipal
    from gui.servicios import Ajustes

    app = QApplication(sys.argv)
    app.setApplicationName("Torneo Ajedrez Sim")
    app.setOrganizationName("TorneoAjedrezSim")
    ventana = VentanaPrincipal(Ajustes())
    ventana.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
