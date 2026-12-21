"""Base de las páginas de la aplicación (área con desplazamiento y márgenes homogéneos)."""
from __future__ import annotations

from typing import Optional

from PySide6.QtWidgets import QFrame, QScrollArea, QVBoxLayout, QWidget


class PaginaBase(QScrollArea):
    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.interior = QWidget()
        self.interior.setObjectName("Pagina")
        self.lay = QVBoxLayout(self.interior)
        self.lay.setContentsMargins(30, 26, 30, 26)
        self.lay.setSpacing(16)
        self.setWidget(self.interior)

    def al_mostrar(self) -> None:
        """Se invoca cada vez que la página pasa a primer plano."""

    def aplicar_tema(self, paleta: dict) -> None:
        """Las páginas con elementos dibujados a mano reimplementan este método."""
