
# Simulación predictiva de un torneo de ajedrez Round Robin

Estima cómo se desarrollaría un torneo a una vuelta entre jugadores reales usando sus partidas
públicas de **Lichess** y **Chess.com**, análisis con **Stockfish**, un modelo de probabilidades
calibrado y 10.000 simulaciones Monte Carlo. Genera un informe en **HTML y PDF** (en español).

Es una **estimación estadística**: no inventa partidas ni resultados y declara sus incertidumbres.

## 1. Instalación en Windows (PowerShell)

```powershell
# 1) Python 3.10+ (si no lo tiene)
winget install Python.Python.3.12
# Cierre y vuelva a abrir PowerShell, y compruebe:
python --version

# 2) Entorno virtual y dependencias (dentro de la carpeta del proyecto)
cd C:\ruta\a\torneo_ajedrez_sim
python -m venv .venv
.\.venv\Scripts\Activate.ps1        # si PowerShell bloquea scripts: Set-ExecutionPolicy -Scope CurrentUser RemoteSigned
pip install -r requirements.txt



**Stockfish:** descargue la versión para Windows desde https://stockfishchess.org/download/ ,
descomprímala en `C:\stockfish\` y use la ruta del `.exe` (por ejemplo
`C:\stockfish\stockfish.exe`; si el archivo tiene un nombre largo como
`stockfish-windows-x86-64-avx2.exe`, úselo tal cual o renómbrelo).

## 2. Archivo de participantes (CSV o XLSX)

Columnas (solo `nombre_real` es obligatoria; ver `participantes_ejemplo.csv`):

`nombre_real, usuario_lichess, usuario_chesscom, elo_fide, elo_lichess, elo_chesscom`

* Los usuarios pueden ser distintos en cada plataforma y pueden dejarse vacíos.
* Se validan duplicados, formatos de usuario, Elo fuera de rango y la existencia de las cuentas en las API.
* Si no hay Elo en el archivo se usa el rating actual que devuelve la API (classical/rapid en Lichess, rapid en Chess.com).

## 3. Ejecución

```powershell
python main.py --archivo participantes.xlsx --control "30+30" --simulaciones 10000 --stockfish "C:\stockfish\stockfish.exe"

```

Resultados en `salida\<nombre_del_torneo>\`: `informe.html`, `informe.pdf`, `pgn_originales\`,
`pgn_procesados\`, `datos\*.json|csv`, `registro.log` y `estado.json`.

Opciones útiles (`python main.py --help` muestra todas):

| Opción | Descripción |
| --- | --- |
| `--nombre-torneo` | Nombre de la carpeta de salida (por defecto, el nombre del archivo) |
| `--desde / --hasta AAAA-MM-DD` | Rango de fechas (por defecto, últimos 24 meses) |
| `--max-partidas-jugador` | Tope por jugador tras clasificar (prioriza 30+30 exactas) |
| `--plataformas lichess chesscom` | Plataformas a usar |
| `--ritmos rapid classical` | Ritmos aceptados como referencia |
| `--incluir-blitz` | Usa también partidas blitz como categoría complementaria (peso bajo) |
| `--peso-blitz 0.1` | Peso estadístico del blitz frente a 1.0 de las exactas |
| `--vida-media-dias 365` | Días en que una partida pierde la mitad de su prioridad por antigüedad |
| `--rating-min-oponente`, `--clasificatorias` | Filtros de calidad de partidas |
| `--profundidad`, `--tiempo-analisis`, `--nucleos`, `--hash`, `--procesos` | Ajustes de Stockfish |
| `--max-partidas-analisis` | Partidas analizadas por jugador (por defecto 60) |
| `--sin-motor` | Omite Stockfish (solo rating, resultados y color) |
| `--desempates` | Por defecto `resultado_particular,victorias,sonneborn_berger` |
| `--lichess-token` o variable `LICHESS_TOKEN` | Opcional; aumenta el límite de peticiones |
| `--contacto correo@dominio` | Se añade al User-Agent (lo recomienda Chess.com) |
| `--solo-validar` | Solo valida archivo y cuentas |

**Tiempo estimado y recursos:** la descarga depende de los límites de las API (Lichess pide ~1 petición a la vez).
El análisis con Stockfish es lo más lento y exigente en CPU, RAM y disco: con profundidad 12 y 60 partidas por jugador, calcule
del orden de 5-15 s por partida y núcleo. Reduzca `--max-partidas-analisis`, `--profundidad` o use `--sin-motor` para acelerar.

## 4. Reanudar y caché

* La caché (`cache\`) es compartida entre torneos: PGN originales de Lichess (descarga reanudable),
meses de Chess.com, partidas parseadas y análisis de Stockfish por partida.
* Si se interrumpe (Ctrl+C, corte de red), **vuelva a ejecutar el mismo comando**: continúa desde la caché.
* Para forzar una descarga nueva, borre la carpeta `cache\` (o la subcarpeta del usuario).

## 5. Estructura

`main.py` (orquestación) · `config.py` · `models.py` · `utils.py` · `data_cache.py` · `participant_loader.py` ·
`lichess_api.py` · `chesscom_api.py` · `pgn_manager.py` · `chess_utils.py` · `engine_analyzer.py` ·
`opening_analyzer.py` · `phase_analyzer.py` · `time_analyzer.py` · `style_analyzer.py` · `player_profile.py` ·
`rating_model.py` · `matchup_predictor.py` · `matchup_summary.py` · `tournament_scheduler.py` ·
`monte_carlo.py` · `report_generator.py` · `tests\` · `docs\` (opcional) · GUI: `torneo_gui.py` · `gui\`

## 6. Pruebas

```powershell
python -m unittest discover -s tests -v

```

## 7. Decisiones metodológicas importantes

* **Control de tiempo:** se clasifica por `TimeControl` (base+incremento), no por la etiqueta de la plataforma.
Exacta = igual al objetivo; similar = duración estimada (base + 40·inc) a ±25 % con incremento ≥ 10 s;
referencia = rapid/classical; el resto no se usa. Pesos 1.0 / 0.6 / 0.25 (configurables en `config.py`).
* **Prioridad de partidas:** para el tope por jugador y el análisis con motor se ordena por peso de la categoría × cercanía del ritmo × recencia. Una 30+30 antigua sigue pasando antes que un blitz reciente; entre blitz, primero el ritmo más parecido y las más actuales. El blitz no se usa para medir apuros de tiempo.
* **Ratings:** Lichess, Chess.com y FIDE no son la misma escala. Solo se convierten si ≥ 3 participantes tienen ambos
ratings; si no, se marca "sin calibrar" y sube la incertidumbre.
* **Precisión:** estimación propia (win% de Lichess aplicado por jugada); no es la oficial de ninguna plataforma.
* **Estilo:** etiquetas relativas al grupo (z-score), con mínimo de 15 partidas analizadas y al menos 4 jugadores comparables.
* **Tiempos:** derivados de los relojes del PGN; nunca se inventan. Las dos primeras semijugadas no se estiman.
* **Supuestos del modelo** (priors, topes de ajuste, incertidumbres) están en `config.py` y se listan en el informe.

---

# Interfaz gráfica (GUI)

Aplicación de escritorio para Windows 10/11 (PySide6) que ejecuta **exactamente el mismo programa** que `main.py`,
sin abrir PowerShell. La terminal sigue funcionando igual.

Para una guía visual pantalla por pantalla y recomendaciones de parámetros según objetivo y hardware, consulte el **Manual de Usuario** adjunto en el Release.

## Instalar y abrir

```powershell
pip install -r requirements-gui.txt
python torneo_gui.py

```

Flujo: **Participantes** (cargar CSV/Excel o arrastrarlo a la ventana) → **Configuración del torneo** →
**Configuración avanzada** (ruta de Stockfish y botón «Verificar Stockfish») → **Ejecutar análisis** (revisión,
confirmación e *Iniciar análisis*) → **Resultados** (informes PDF/HTML y Top 4). **Historial** lista los torneos anteriores.

## Cómo está conectada con el programa existente

* La GUI no contiene algoritmos. Convierte el formulario en la **misma lista de argumentos** de `main.py`
(`gui/esquema.py`), la pasa por `main.py` (`crear_parser()` / `construir_config()`) y ejecuta `main.ejecutar(cfg)` en un
**proceso hijo** (`gui/proceso.py`). Por eso la ventana nunca se congela y los resultados son los mismos que en la terminal.
* Hay un control para **cada uno de los 32 parámetros** de `main.py`; una prueba automática comprueba que no falta ninguno.
No hay controles para calendario o colores porque el programa no tiene esos parámetros (se generan automáticamente), ni para
«reanudar»: es automático gracias a la caché.
* El progreso proviene de eventos reales del programa (etapas, partidas analizadas, simulaciones). Si el programa no conoce
el total de una tarea, la barra queda indeterminada: no se inventan porcentajes.
* **Cancelar** es cooperativo: se detiene en un punto seguro (fin de la partida o del mes en curso), cierra Stockfish y deja
todo guardado para reanudar. «Forzar cierre» solo aparece si la cancelación tarda y pide confirmación.
* Los resultados que muestra la GUI se leen de los archivos que genera el programa (`datos/*.json`, `estado.json`).
`datos/configuracion.json` (sin credenciales) se guarda ahora en cada ejecución para poder consultarla en el Historial.
* Si elimina participantes de la tabla, se usa una **copia de trabajo**; el archivo original no se modifica.

## Configuración persistente

`%LOCALAPPDATA%\TorneoAjedrezSim\gui_settings.json`: última ruta de participantes, Stockfish, parámetros, tema y tamaño de ventana.
**No se guarda el token de Lichess** (use la variable `LICHESS_TOKEN` o escríbalo en cada sesión). «Restablecer toda la
configuración de la aplicación» está en Configuración avanzada.

## Generar el ejecutable de Windows

```powershell
.\construir_exe.ps1                 # ambas variantes
.\construir_exe.ps1 -Modo carpeta   # recomendada: dist\TorneoAjedrezSim\TorneoAjedrezSim.exe
.\construir_exe.ps1 -Modo portable  # un solo archivo: dist\TorneoAjedrezSim_portable.exe

```

* **Carpeta**: copie `dist\TorneoAjedrezSim\` completa. Es la variante recomendada (arranque rápido).
* **Portable**: un único `.exe`; se descomprime en una carpeta temporal en cada arranque, por lo que tarda más en abrir.
* **Instalador (opcional)**: instale Inno Setup, genere la variante carpeta y compile `instalador.iss`.
* **Stockfish no se incluye**: es software GPLv3 y redistribuirlo exige cumplir esa licencia. El usuario descarga su copia de
stockfishchess.org y la selecciona en la aplicación.

### Pruebas del ejecutable (haga esto antes de distribuirlo)

1. Abrir el `.exe` en un equipo sin Python instalado (o, al menos, desde una carpeta distinta a la del proyecto).
2. Cargar `participantes_ejemplo.csv`, pulsar *Verificar usuarios* y *Verificar Stockfish*.
3. Ejecutar un torneo pequeño (2-3 jugadores reales, 1000 simulaciones, `--max-partidas-analisis` bajo) y comprobar que se
generan `informe.html` e `informe.pdf`.
4. Probar *Cancelar* a mitad de un análisis y reanudar.
5. Con `--procesos 2` (Configuración avanzada → Rendimiento) comprobar que el análisis en paralelo funciona dentro del `.exe`.

## Pruebas automáticas de la GUI

```powershell
python -m unittest discover -s tests -v

```

`tests\test_gui_logica.py` (sin Qt): cobertura de parámetros, equivalencia GUI↔terminal, ajustes, Stockfish, historial,
eventos, cancelación y proceso hijo. `tests\test_gui_qt.py` abre la ventana en modo `offscreen` si PySide6 está instalado.

```

```
