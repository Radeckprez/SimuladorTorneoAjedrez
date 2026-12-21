; Plantilla de instalador para Inno Setup (https://jrsoftware.org/isinfo.php), opcional.
; Requiere haber generado antes dist\TorneoAjedrezSim con construir_exe.ps1 -Modo carpeta.
; No se ha probado en este entorno: compílelo y pruebe el instalador antes de distribuirlo.
[Setup]
AppName=Torneo Ajedrez Sim
AppVersion=1.0
DefaultDirName={autopf}\TorneoAjedrezSim
DefaultGroupName=Torneo Ajedrez Sim
OutputDir=dist_instalador
OutputBaseFilename=TorneoAjedrezSim_Instalador
Compression=lzma
SolidCompression=yes
ArchitecturesInstallIn64BitMode=x64compatible
PrivilegesRequired=lowest

[Languages]
Name: "spanish"; MessagesFile: "compiler:Languages\Spanish.isl"

[Tasks]
Name: "desktopicon"; Description: "Crear un acceso directo en el escritorio"

[Files]
Source: "dist\TorneoAjedrezSim\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion

[Icons]
Name: "{group}\Torneo Ajedrez Sim"; Filename: "{app}\TorneoAjedrezSim.exe"
Name: "{autodesktop}\Torneo Ajedrez Sim"; Filename: "{app}\TorneoAjedrezSim.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\TorneoAjedrezSim.exe"; Description: "Abrir Torneo Ajedrez Sim"; Flags: nowait postinstall skipifsilent
