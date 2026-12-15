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
; Die Aufgabenplanung (montags 6:30 Uhr und bei der Anmeldung, ohne Fenster) richtet der Abschnitt [Code] ein und meldet einen Fehler sichtbar.
; Bestellt wird nur, wenn die Automatik in LunchLoop eingeschaltet ist.
Filename: "{app}\python\pythonw.exe"; Parameters: "-m lunchloop"; WorkingDir: "{app}\app"; Description: "LunchLoop jetzt starten"; Flags: postinstall nowait skipifsilent

[UninstallRun]
Filename: "{app}\python\python.exe"; Parameters: "-m lunchloop --aufgabe entfernen"; WorkingDir: "{app}\app"; Flags: runhidden; RunOnceId: "AufgabeEntfernen"

; Die Daten der Familie (%LOCALAPPDATA%\LunchLoop) und die Kennwörter im Windows-Anmeldespeicher bleiben beim Deinstallieren erhalten.

[Code]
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
