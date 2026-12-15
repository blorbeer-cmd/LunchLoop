; Inno Setup: LunchLoop für den eigenen Windows-Benutzer, ohne Administratorrechte, mit eigenem Python.
; Gebaut von scripts/windows_bauen.ps1 (Eingabe: build\paket, Ausgabe: build\LunchLoop-Setup.exe). Version per /DVersion=0.1.0.
#ifndef Version
  #define Version "0.0.0"
#endif

[Setup]
AppId={{7B1E4C0A-5D3E-4F7B-9C2A-5A1E00C0FFEE}
AppName=LunchLoop
AppVersion={#Version}
AppPublisher=LunchLoop (privates Projekt)
AppPublisherURL=https://github.com/blorbeer-cmd/LunchLoop
DefaultDirName={localappdata}\Programs\LunchLoop
DefaultGroupName=LunchLoop
PrivilegesRequired=lowest
DisableProgramGroupPage=yes
OutputDir=..\build
OutputBaseFilename=LunchLoop-Setup
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
UninstallDisplayName=LunchLoop
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
LicenseFile=..\LICENSE

[Languages]
Name: "german"; MessagesFile: "compiler:Languages\German.isl"

[Files]
Source: "..\build\paket\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion

[Icons]
Name: "{autoprograms}\LunchLoop"; Filename: "{app}\python\pythonw.exe"; Parameters: "-m lunchloop"; WorkingDir: "{app}\app"
Name: "{autodesktop}\LunchLoop"; Filename: "{app}\python\pythonw.exe"; Parameters: "-m lunchloop"; WorkingDir: "{app}\app"; Tasks: desktopicon

[Tasks]
Name: "desktopicon"; Description: "Symbol auf dem Desktop anlegen"; Flags: unchecked

[Run]
; Aufgabenplanung: montags 6:30 Uhr und bei der Anmeldung, ohne Fenster (nur wenn die Automatik in LunchLoop eingeschaltet ist, bestellt sie wirklich)
Filename: "{app}\python\python.exe"; Parameters: "-m lunchloop --aufgabe einrichten"; WorkingDir: "{app}\app"; Flags: runhidden; StatusMsg: "Aufgabenplanung wird eingerichtet ..."
Filename: "{app}\python\pythonw.exe"; Parameters: "-m lunchloop"; WorkingDir: "{app}\app"; Description: "LunchLoop jetzt starten"; Flags: postinstall nowait skipifsilent

[UninstallRun]
Filename: "{app}\python\python.exe"; Parameters: "-m lunchloop --aufgabe entfernen"; WorkingDir: "{app}\app"; Flags: runhidden; RunOnceId: "AufgabeEntfernen"

; Die Daten der Familie (%LOCALAPPDATA%\LunchLoop) und die Kennwörter im Windows-Anmeldespeicher bleiben beim Deinstallieren erhalten.
