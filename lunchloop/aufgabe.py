# Neu für LunchLoop (Etappe 5): Windows-Aufgabenplanung für die Automatik.
"""Kein Zeitlimit der Aufgabe (PT0S): Öffnet die Familie die Oberfläche während eines Hintergrundlaufs, bleibt dieser Prozess als normales LunchLoop
bestehen und darf nicht nach einer Stunde beendet werden; ein reiner Hintergrundlauf begrenzt sich selbst (`HINTERGRUND_MAX`).

Aufgabe „LunchLoop Automatik <Benutzer>“: montags 6:30 Uhr Ortszeit des PCs, danach 24 Stunden lang stündlich (so trifft ein Start die Berliner Fälligkeit „Montag 6:30“ in jeder Zeitzone von UTC−12 bis UTC+14, auch bei der Zeitumstellung; ein Start vor der Fälligkeit endet sofort) und bei jeder Anmeldung dieses Benutzers (Anmelde-Auslöser mit eigenem Konto, sonst bräuchte er Administratorrechte). Sie startet LunchLoop ohne Fenster (`--hintergrund`); läuft
LunchLoop schon, tut der Zweitstart nichts. „Sobald wie möglich nach einem verpassten Start“ holt eine ausgeschaltete Woche nach."""

import os
import subprocess
import tempfile
from pathlib import Path, PureWindowsPath
from xml.sax.saxutils import escape

BASISNAME = "LunchLoop Automatik"


def name() -> str:
    """Aufgabenname je Windows-Benutzer: Die Aufgabenplanung kennt Namen rechnerweit, mehrere Konten am selben PC dürfen sich nicht überschreiben."""
    benutzer = "".join(z if z not in '\\/:*?"<>|' else "_" for z in os.environ.get("USERNAME", "").strip())
    return f"{BASISNAME} {benutzer}" if benutzer else BASISNAME


def konto() -> str:
    """Windows-Konto der Anmeldung („DOMÄNE\\Benutzer“). Ein Anmelde-Auslöser ohne Benutzer gilt für jeden Benutzer und verlangt
    Administratorrechte; deshalb nennt die Aufgabe immer das eigene Konto. Leer, wenn Windows den Namen nicht liefert."""
    benutzer = os.environ.get("USERNAME", "").strip()
    domaene = os.environ.get("USERDOMAIN", "").strip()
    if not benutzer:
        return ""
    return f"{domaene}\\{benutzer}" if domaene else benutzer


def windows() -> bool:
    return os.name == "nt"


def xml(programm: str, argumente: str, arbeitsordner: str, benutzer: str | None = None) -> str:
    """Aufgabenbeschreibung (UTF-16-Datei für schtasks /XML). Nur für den angemeldeten Benutzer, ohne Administratorrechte: Anmelde-Auslöser
    und Ausführung nennen das eigene Konto. Ist es unbekannt, entfällt der Anmelde-Auslöser (er bräuchte sonst Administratorrechte; Reihenfolge laut Schema: UserId vor Delay);
    verpasste Montage holt dann „sobald wie möglich“ nach."""
    benutzer = konto() if benutzer is None else benutzer
    nutzer_xml = f"<UserId>{escape(benutzer)}</UserId>" if benutzer else ""
    anmeldung = (f"\n    <LogonTrigger><Enabled>true</Enabled>{nutzer_xml}<Delay>PT2M</Delay></LogonTrigger>" if benutzer else "")
    return f"""<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <RegistrationInfo><Description>Bestellt das Kita-Essen automatisch (LunchLoop). Läuft ohne Fenster.</Description></RegistrationInfo>
  <Triggers>
    <CalendarTrigger>
      <Repetition><Interval>PT1H</Interval><Duration>P1D</Duration><StopAtDurationEnd>false</StopAtDurationEnd></Repetition>
      <StartBoundary>2026-01-05T06:30:00</StartBoundary>
      <Enabled>true</Enabled>
      <ScheduleByWeek><DaysOfWeek><Monday /></DaysOfWeek><WeeksInterval>1</WeeksInterval></ScheduleByWeek>
    </CalendarTrigger>{anmeldung}
  </Triggers>
  <Principals><Principal id="Author">{nutzer_xml}<LogonType>InteractiveToken</LogonType><RunLevel>LeastPrivilege</RunLevel></Principal></Principals>
  <Settings>
    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>
    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>
    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
    <StartWhenAvailable>true</StartWhenAvailable>
    <RunOnlyIfNetworkAvailable>true</RunOnlyIfNetworkAvailable>
    <ExecutionTimeLimit>PT0S</ExecutionTimeLimit>
    <Enabled>true</Enabled>
  </Settings>
  <Actions Context="Author"><Exec><Command>{escape(programm)}</Command><Arguments>{escape(argumente)}</Arguments><WorkingDirectory>{escape(arbeitsordner)}</WorkingDirectory></Exec></Actions>
</Task>
"""


def programm_und_argumente(python_exe: str) -> tuple[str, str]:
    """pythonw.exe (ohne Konsolenfenster) mit `-m lunchloop --hintergrund`. Pfade mit Leerzeichen stehen in Anführungszeichen."""
    pfad = PureWindowsPath(python_exe)
    pythonw = str(pfad.with_name("pythonw.exe")) if pfad.name.lower() == "python.exe" else python_exe
    return pythonw, "-m lunchloop --hintergrund"


def arbeitsordner(python_exe: str) -> str:
    """Ordner mit dem Paket `lunchloop`: im Installer `<Ziel>\\app` neben `<Ziel>\\python`. Ohne diesen Ordner findet `-m lunchloop` das Modul nicht."""
    return str(PureWindowsPath(python_exe).parent.parent / "app")


def _schtasks(*argumente: str) -> bool:
    try:
        return subprocess.run(["schtasks", *argumente], capture_output=True, timeout=30, check=False).returncode == 0  # noqa: S603, S607
    except (OSError, subprocess.SubprocessError):
        return False


def einrichten(python_exe: str) -> bool:
    """Legt die Aufgabe an oder ersetzt sie. False, wenn Windows sie nicht annimmt (dann bleibt die Automatik beim App-Start aktiv)."""
    if not windows():
        return False
    programm, argumente = programm_und_argumente(python_exe)
    with tempfile.TemporaryDirectory() as ordner:
        datei = Path(ordner) / "aufgabe.xml"
        datei.write_text(xml(programm, argumente, arbeitsordner(python_exe)), encoding="utf-16")
        return _schtasks("/Create", "/TN", name(), "/XML", str(datei), "/F")


def entfernen() -> bool:
    return windows() and _schtasks("/Delete", "/TN", name(), "/F")


def vorhanden() -> bool:
    return windows() and _schtasks("/Query", "/TN", name())
