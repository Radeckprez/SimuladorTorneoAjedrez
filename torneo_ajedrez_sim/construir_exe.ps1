<#
 Genera el ejecutable de Windows de la interfaz gráfica con PyInstaller.

 Uso (PowerShell, dentro de la carpeta del proyecto, con el entorno virtual activado):
     .\construir_exe.ps1                 # carpeta + portable
     .\construir_exe.ps1 -Modo carpeta   # solo versión en carpeta (recomendada)
     .\construir_exe.ps1 -Modo portable  # solo un único .exe

 Resultado:
     dist\TorneoAjedrezSim\TorneoAjedrezSim.exe      (carpeta: arranque rápido, la mejor opción)
     dist\TorneoAjedrezSim_portable.exe              (un solo archivo: arranque más lento)

 Stockfish NO se incluye (licencia GPLv3): el usuario indica su propia instalación en la aplicación.
 IMPORTANTE: pruebe el ejecutable resultante antes de distribuirlo (ver README, sección "Pruebas del ejecutable").
#>
param([ValidateSet("carpeta", "portable", "ambos")][string]$Modo = "ambos")

$ErrorActionPreference = "Stop"
python -m pip install -r requirements-build.txt

$comunes = @(
    "--noconfirm", "--clean", "--windowed",
    "--collect-submodules", "gui",
    "--add-data", "participantes_ejemplo.csv;.",
    "--exclude-module", "tkinter",
    "torneo_gui.py"
)

if ($Modo -in @("carpeta", "ambos")) {
    python -m PyInstaller --name TorneoAjedrezSim --onedir @comunes
}
if ($Modo -in @("portable", "ambos")) {
    python -m PyInstaller --name TorneoAjedrezSim_portable --onefile @comunes
}
Write-Host "`nListo. Revise la carpeta dist\ y pruebe el ejecutable."
