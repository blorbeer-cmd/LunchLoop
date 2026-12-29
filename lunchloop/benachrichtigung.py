# Neu für LunchLoop (Etappe 5): Windows-Benachrichtigung ohne Zusatzpaket (PowerShell).
"""Zeigt eine kurze Windows-Benachrichtigung. Auf anderen Systemen und bei Fehlern passiert nichts (die Meldung steht auch in der App)."""

import base64
import os
import subprocess

SKRIPT = r"""
$ErrorActionPreference = 'Stop'
[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] | Out-Null
[Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom.XmlDocument, ContentType = WindowsRuntime] | Out-Null
$xml = New-Object Windows.Data.Xml.Dom.XmlDocument
$toast = $xml.CreateElement('toast'); $xml.AppendChild($toast) | Out-Null
$visual = $xml.CreateElement('visual'); $toast.AppendChild($visual) | Out-Null
$binding = $xml.CreateElement('binding'); $binding.SetAttribute('template', 'ToastGeneric'); $visual.AppendChild($binding) | Out-Null
foreach ($wert in @($env:LUNCHLOOP_TITEL, $env:LUNCHLOOP_TEXT)) {
  $t = $xml.CreateElement('text'); $t.InnerText = $wert; $binding.AppendChild($t) | Out-Null
}
$appId = '{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\WindowsPowerShell\v1.0\powershell.exe'
[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($appId).Show([Windows.UI.Notifications.ToastNotification]::new($xml))
"""


TEXTE = {
    "fertig": "Die Automatik hat die Wochenbestellung abgearbeitet. Das Ergebnis steht in LunchLoop unter „Automatik“.",
    "aufgegeben": "Die Automatik konnte nichts bestellen (MensaMax nicht erreichbar oder Anmeldung fehlgeschlagen). Bitte in LunchLoop selbst bestellen.",
    "pause": "Mensahaus hat seine Seite geändert oder die Automatik ist pausiert. Bestellen ist angehalten – bitte LunchLoop öffnen.",
    "spaeter": "Nicht alles konnte bestellt oder bestätigt werden. LunchLoop versucht es später noch einmal; bitte bei Gelegenheit nachsehen.",
}


def text(ergebnis: str, offen: int = 0, nachgeholt: str | None = None) -> str:
    """nachgeholt: Satz zu nachgeholten Wochen (Dienst.nachgeholt_text). Er steht vor dem Text zum wöchentlichen Lauf oder allein.

    Text der Benachrichtigung. Bei „fertig“ nennt er die Zahl der Bestellungen, die MensaMax abgelehnt oder nicht bestätigt hat
    (nie Namen oder Kontodaten)."""
    if ergebnis == "nachgeholt":
        return f"{nachgeholt or 'Verpasste Wochen nachgeholt.'} Einzelheiten stehen in LunchLoop unter „Meldungen“."
    if nachgeholt:
        return f"{nachgeholt} {text(ergebnis, offen)}"
    if ergebnis == "fertig" and offen > 0:
        wort = "Bestellung" if offen == 1 else "Bestellungen"
        return (f"Die Automatik ist fertig, aber {offen} {wort} hat MensaMax nicht bestätigt. Bitte in LunchLoop unter „Automatik“ "
                "nachsehen.")
    return TEXTE[ergebnis]


def befehl() -> list[str]:
    """PowerShell-Aufruf. Titel und Text gehen nur über Umgebungsvariablen, nie in die Skriptzeile (keine Einschleusung)."""
    kodiert = base64.b64encode(SKRIPT.encode("utf-16-le")).decode("ascii")
    return ["powershell.exe", "-NoProfile", "-NonInteractive", "-WindowStyle", "Hidden", "-EncodedCommand", kodiert]


def windows() -> bool:
    return os.name == "nt"


def zeigen(titel: str, text: str) -> bool:
    """True, wenn die Benachrichtigung abgeschickt wurde. Nie ein Fehler nach außen."""
    if not windows():
        return False
    try:
        umgebung = {**os.environ, "LUNCHLOOP_TITEL": titel[:100], "LUNCHLOOP_TEXT": text[:250]}
        return subprocess.run(befehl(), env=umgebung, timeout=20, capture_output=True, check=False).returncode == 0  # noqa: S603
    except (OSError, subprocess.SubprocessError):
        return False
