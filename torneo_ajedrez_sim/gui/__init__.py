"""Interfaz gráfica de escritorio (PySide6) del simulador de torneos de ajedrez.

La GUI es una capa fina sobre el proyecto existente: construye la misma lista de
argumentos que la terminal, usa main.crear_parser()/construir_config() y ejecuta
main.ejecutar() en un proceso hijo. No contiene algoritmos de análisis.
"""
