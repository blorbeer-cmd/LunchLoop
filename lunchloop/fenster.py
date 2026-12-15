# Neu für LunchLoop (Etappe 5): Oberfläche in einem Edge-Fenster ohne Adressleiste öffnen.
"""Öffnet die lokale Oberfläche als App-Fenster (`msedge --app`). Ohne Edge: Standardbrowser."""

import os
import subprocess
import webbrowser
from pathlib import Path


def edge_pfad() -> Path | None:
    """Pfad zu msedge.exe (Windows), sonst None. LUNCHLOOP_EDGE überschreibt die Suche (Tests, ungewöhnliche Installationen)."""
    festgelegt = os.environ.get("LUNCHLOOP_EDGE")
    if festgelegt:
        return Path(festgelegt) if Path(festgelegt).is_file() else None
    for variable in ("PROGRAMFILES(X86)", "PROGRAMFILES", "LOCALAPPDATA"):
        basis = os.environ.get(variable)
        if basis:
            kandidat = Path(basis) / "Microsoft" / "Edge" / "Application" / "msedge.exe"
            if kandidat.is_file():
                return kandidat
    return None


def befehl(adresse: str, edge: Path) -> list[str]:
    """Kommandozeile für das App-Fenster. Die Adresse enthält das Sitzungstoken: nur als Argument, nie in einer Shell-Zeile."""
    return [str(edge), f"--app={adresse}", "--window-size=1100,820"]


def oeffnen(adresse: str) -> str:
    """Öffnet die Oberfläche und nennt, wie ("edge" oder "browser")."""
    edge = edge_pfad()
    if edge is not None:
        try:
            subprocess.Popen(befehl(adresse, edge), close_fds=True)  # noqa: S603 - fester Pfad, kein Shell-Aufruf
            return "edge"
        except OSError:
            pass
    webbrowser.open(adresse)
    return "browser"
