"""Lanzador de la interfaz gráfica:  python torneo_gui.py

freeze_support() es imprescindible en el ejecutable de PyInstaller: el análisis se ejecuta
en un proceso hijo (multiprocessing) y Windows relanza el .exe para crearlo.
"""
import multiprocessing
import sys

if __name__ == "__main__":
    multiprocessing.freeze_support()
    from gui.app import main
    sys.exit(main())
