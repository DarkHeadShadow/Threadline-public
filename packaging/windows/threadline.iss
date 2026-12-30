; Inno Setup script: Windows installer for Threadline (per-user, no administrator rights needed).
; Build after PyInstaller (packaging/dist/Threadline exists), from the repository root:
;   iscc /DAppVersion=0.2.1 packaging\windows\threadline.iss
; Output: packaging\dist\Threadline-<version>-telepito.exe
; The program needs Microsoft Edge WebView2, which is part of Windows 10 (current builds) and Windows 11.

#ifndef AppVersion
  #define AppVersion "0.2.1"
#endif

[Setup]
AppId={{6F1D8C2A-4B7E-4E8B-9C35-2A7D5E1B9F40}
AppName=Threadline
AppVersion={#AppVersion}
AppVerName=Threadline {#AppVersion}
AppPublisher=DarkHeadShadow
AppPublisherURL=https://github.com/DarkHeadShadow
DefaultDirName={localappdata}\Programs\Threadline
DefaultGroupName=Threadline
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
OutputDir=..\dist
OutputBaseFilename=Threadline-{#AppVersion}-telepito
SetupIconFile=..\..\assets\brand\threadline.ico
UninstallDisplayIcon={app}\Threadline.exe
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible

[Languages]
Name: "hungarian"; MessagesFile: "compiler:Languages\Hungarian.isl"

[Tasks]
Name: "desktopicon"; Description: "Ikon az asztalon"; GroupDescription: "További ikonok:"

[Files]
Source: "..\..\LICENSE"; DestDir: "{app}"
Source: "..\..\NOTICE"; DestDir: "{app}"
Source: "..\..\THIRD-PARTY-NOTICES.md"; DestDir: "{app}"
Source: "..\..\THIRD-PARTY-LICENSES.txt"; DestDir: "{app}"
Source: "..\..\licenses\*"; DestDir: "{app}\licenses"
Source: "..\dist\Threadline\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\Threadline"; Filename: "{app}\Threadline.exe"
Name: "{group}\Threadline eltávolítása"; Filename: "{uninstallexe}"
Name: "{userdesktop}\Threadline"; Filename: "{app}\Threadline.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\Threadline.exe"; Description: "A Threadline indítása"; Flags: nowait postinstall skipifsilent

; The cases (Documents\Threadline) and the settings (%LOCALAPPDATA%\Threadline) are the user's data:
; the uninstaller deliberately leaves them in place.
