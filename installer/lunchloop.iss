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
SetupIconFile=..\lunchloop\static\lunchloop.ico
UninstallDisplayIcon={app}\app\lunchloop\static\lunchloop.ico

[Languages]
Name: "german"; MessagesFile: "compiler:Languages\German.isl"

[Files]
Source: "..\build\paket\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion

[Icons]
Name: "{autoprograms}\LunchLoop"; Filename: "{app}\python\pythonw.exe"; Parameters: "-m lunchloop"; WorkingDir: "{app}\app"; IconFilename: "{app}\app\lunchloop\static\lunchloop.ico"
Name: "{autodesktop}\LunchLoop"; Filename: "{app}\python\pythonw.exe"; Parameters: "-m lunchloop"; WorkingDir: "{app}\app"; IconFilename: "{app}\app\lunchloop\static\lunchloop.ico"; Tasks: desktopicon

[Tasks]
Name: "desktopicon"; Description: "Symbol auf dem Desktop anlegen"; Flags: unchecked

[Run]
; Die Aufgabenplanung (montags 6:30 Uhr und bei der Anmeldung, ohne Fenster) richtet der Abschnitt [Code] ein und meldet einen Fehler sichtbar.
; Bestellt wird nur, wenn die Automatik in LunchLoop eingeschaltet ist.
Filename: "{app}\python\pythonw.exe"; Parameters: "-m lunchloop"; WorkingDir: "{app}\app"; Description: "LunchLoop jetzt starten"; Flags: postinstall nowait skipifsilent

[UninstallRun]
Filename: "{app}\python\python.exe"; Parameters: "-m lunchloop --aufgabe entfernen"; WorkingDir: "{app}\app"; Flags: runhidden; RunOnceId: "AufgabeEntfernen"

; Die Daten der Familie (%LOCALAPPDATA%\LunchLoop) und die Kennwörter im Windows-Anmeldespeicher bleiben beim Deinstallieren erhalten.

[Code]
// Ein laufendes LunchLoop (Hintergrundlauf der Aufgabenplanung oder App ohne offenes Fenster) ist ein pythonw.exe ohne Fenster.
// Der Windows-Neustart-Manager kann solche Prozesse nicht schließen; das Update blieb deshalb bei „Anwendungen konnten nicht
// geschlossen werden“ stehen. Darum beendet der Installer vorher selbst alle Prozesse, deren Programmdatei im Python-Ordner dieser
// Installation liegt (pythonw.exe, python.exe, Playwright-Treiber). Nur eigene Prozesse aus diesem Ordner, keine Administratorrechte.
// Eine Bestellung, die dabei abbricht, ist sicher: „gesendet“ steht vor dem Klick im Speicher, der nächste Start liest bei Mensahaus nach.
function LunchLoopBeenden(const Ordner: String): Boolean;
var
  Pfad, Filter, Befehl: String;
  Ergebnis: Integer;
begin
  Pfad := AddBackslash(Ordner) + 'python\';
  StringChangeEx(Pfad, '''', '''''', True);  // Pfad steht in PowerShell in einfachen Anführungszeichen
  Filter := 'Where-Object { $_.Path -and $_.Path.StartsWith($z, [System.StringComparison]::OrdinalIgnoreCase) }';
  Befehl := '-NoProfile -NonInteractive -ExecutionPolicy Bypass -Command "$z = ''' + Pfad + '''; ' +
            '$p = @(Get-Process | ' + Filter + '); ' +
            '$p | Stop-Process -Force -ErrorAction SilentlyContinue; ' +
            '$p | Wait-Process -Timeout 30 -ErrorAction SilentlyContinue; ' +
            'if (@(Get-Process | ' + Filter + ').Count -gt 0) { exit 1 }; exit 0"';
  Result := Exec(ExpandConstant('{sys}\WindowsPowerShell\v1.0\powershell.exe'), Befehl, '', SW_HIDE, ewWaitUntilTerminated, Ergebnis)
            and (Ergebnis = 0);
  if Result then
    Log('Laufendes LunchLoop beendet (falls vorhanden)')
  else
    Log('LunchLoop ließ sich nicht beenden, Ergebnis ' + IntToStr(Ergebnis));
end;

// Vor dem Ersetzen der Dateien, also auch vor der Prüfung des Neustart-Managers. Schlägt es fehl, bleibt dessen Rückfrage als Rückweg.
function PrepareToInstall(var NeedsRestart: Boolean): String;
begin
  Result := '';
  if DirExists(ExpandConstant('{app}\python')) then
  begin
    WizardForm.PreparingLabel.Caption := 'Laufendes LunchLoop wird beendet ...';
    LunchLoopBeenden(ExpandConstant('{app}'));
  end;
end;

// Beim Deinstallieren ebenso, sonst blieben die Dateien des laufenden Python im Ordner liegen.
procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
begin
  if CurUninstallStep = usUninstall then
    LunchLoopBeenden(ExpandConstant('{app}'));
end;

procedure CurStepChanged(CurStep: TSetupStep);
var
  Ergebnis: Integer;
begin
  if CurStep = ssPostInstall then
  begin
    WizardForm.StatusLabel.Caption := 'Aufgabenplanung wird eingerichtet ...';
    if not Exec(ExpandConstant('{app}\python\python.exe'), '-m lunchloop --aufgabe einrichten', ExpandConstant('{app}\app'),
                SW_HIDE, ewWaitUntilTerminated, Ergebnis) or (Ergebnis <> 0) then
    begin
      Log('Aufgabenplanung nicht eingerichtet, Ergebnis ' + IntToStr(Ergebnis));
      SuppressibleMsgBox('Die automatische Wochenbestellung konnte in der Windows-Aufgabenplanung nicht eingerichtet werden.' + #13#10 +
             'LunchLoop läuft trotzdem, bestellt automatisch aber nur, solange die App geöffnet ist.' + #13#10 +
             'Bitte die Installation später noch einmal ausführen oder den Betreuer fragen.', mbError, MB_OK, IDOK);
    end;
  end;
end;
