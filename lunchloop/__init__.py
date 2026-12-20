# Neu für LunchLoop (Etappe 5): Versionsnummer für die Update-Prüfung.
__version__ = "0.1.0"

# Angaben für den gemeinsamen Bestellkern (Paket 2): vor jedem anderen Modul des Kerns setzen, seine Meldungen entstehen beim Laden.
from .bestellkern import app as _kern_app  # noqa: E402

_kern_app.setzen(_kern_app.Angaben(
    name="LunchLoop",
    einrichtung="Kita",
    kennwort_fehlt="MensaMax-Kennwort fehlt. Bitte in LunchLoop beim Kind neu eingeben.",
    installieren="Bitte LunchLoop neu installieren (Playwright fehlt).",
    trotz_frist_weg="den Tag wählen → „abbestellen …“ → „Trotzdem abbestellen“",
))
