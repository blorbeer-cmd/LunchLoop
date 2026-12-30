# Neu für LunchLoop (Auftrag vom 30.12.2026). Gehört zur App, nicht zum Bestellkern: homebase läuft durchgehend auf einem Server.
"""Verpasste Wochen der Automatik nachholen (eigener Schalter, standardmäßig aus).

Die Automatik bestellt je Kalenderwoche eine Zielwoche. Lief LunchLoop eine ganze Woche nicht, fehlt deren Zielwoche. Mit dem Schalter
merkt sich LunchLoop diese Zielwochen und bestellt sie beim nächsten Start. Es zählen nur Kalenderwochen, in denen Automatik und
Nachholen durchgehend eingeschaltet waren (die Woche des Einschaltens also nie), und nur Zielwochen, für die noch kein Lauf stattfand: Von Hand Abbestelltes aus einer schon
bearbeiteten Woche wird nie erneut bestellt. Hier steht nur die Rechnung; den Lauf macht dienst.py auf demselben Weg wie jede Woche."""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import date, timedelta

from .bestellkern import automatik

WOCHE = timedelta(weeks=1)
RUECKBLICK = 52  # Wochen; ältere Zielwochen sind höchstens zwölf Wochen später und damit sicher vorbei
AUTOMATIK_AUS = "Automatisch bestellen wurde inzwischen ausgeschaltet – nichts gesendet."
AUSGESCHALTET = "„Verpasste Wochen nachholen“ wurde inzwischen ausgeschaltet – nichts gesendet."


@dataclass(frozen=True)
class Stand:
    """bis: Montag der letzten Kalenderwoche, die schon geprüft ist oder vor der Freigabe lag; er geht nie zurück. offen: Zielwochen, die noch nachzuholen sind. vorbei und erledigt:
    Zielwochen, die nicht mehr bestellbar waren bzw. einen Lauf hatten und noch gemeldet werden. melden: Zielwochen mit Lauf, bei denen
    danach oder währenddessen ausgeschaltet wurde. Sie werden nur noch gemeldet, nie mehr bestellt."""
    ein: bool = False
    bis: date | None = None
    offen: tuple[date, ...] = ()
    vorbei: tuple[date, ...] = ()
    erledigt: tuple[date, ...] = ()
    melden: tuple[date, ...] = ()


LISTEN = ("offen", "vorbei", "erledigt", "melden")


def als_json(stand: Stand) -> dict:
    return {"ein": stand.ein, "bis": stand.bis.isoformat() if stand.bis else None,
            **{feld: [w.isoformat() for w in getattr(stand, feld)] for feld in LISTEN}}


def laden(wert) -> Stand:
    """Gespeicherter Stand; Beschädigtes schaltet das Nachholen aus, statt etwas Falsches zu bestellen."""
    if not isinstance(wert, dict) or not isinstance(wert.get("ein"), bool):
        return Stand()
    try:
        stand = Stand(wert["ein"], date.fromisoformat(wert["bis"]) if wert.get("bis") else None,
                      *(tuple(date.fromisoformat(w) for w in wert.get(feld) or ()) for feld in LISTEN))
    except (TypeError, ValueError):
        return Stand()
    tage = (*((stand.bis,) if stand.bis else ()), *stand.offen, *stand.vorbei, *stand.erledigt, *stand.melden)
    return stand if all(t.weekday() == 0 for t in tage) else Stand()


def umstellen(stand: Stand, ein: bool, automatik_vorher: bool, automatik_nachher: bool, montag: date) -> Stand:
    """Stand nach dem Speichern der Einstellungen. Eine Zeit, in der eines von beiden aus war, zählt nie als verpasst, auch
    nicht die angebrochene Woche des Einschaltens (montag). Beim Ausschalten bleibt nur, was noch zu melden ist."""
    if not (ein and automatik_nachher):
        return Stand(ein=ein, melden=tuple(sorted({*stand.melden, *stand.erledigt})))
    if stand.ein and automatik_vorher:
        return stand
    return Stand(ein=True, bis=montag, melden=stand.melden)


def fortschreiben(stand: Stand, montag: date, wochen_voraus: int, gelaufen, erledigt) -> Stand:
    """Prüft alle Kalenderwochen vor der laufenden (montag), die noch nicht geprüft sind. gelaufen(Kalenderwoche): In ihr lief die
    Automatik. erledigt(Zielwoche): Für sie gab es schon einen Lauf. Die laufende Woche gehört bis Sonntag der normalen Automatik.
    Geht die Uhr des PCs falsch, wird lieber zu wenig nachgeholt als etwas Falsches bestellt: Eine zurückgestellte Uhr öffnet keine geprüfte
    Woche erneut. Lief sie vor, zählt das Nachholen erst wieder ab dem damaligen Datum oder nach Aus- und Einschalten."""
    letzte = montag - WOCHE
    offen = {*stand.offen, *(z for z in stand.erledigt if not erledigt(z))}  # ein Lauf, der doch wiederholt wird, ist wieder offen
    if stand.bis is not None:
        woche = max(stand.bis + WOCHE, montag - RUECKBLICK * WOCHE)
        while woche <= letzte:
            ziel = woche + wochen_voraus * WOCHE
            if not gelaufen(woche) and not erledigt(ziel):
                offen.add(ziel)
            woche += WOCHE
    offen = {z for z in offen if z <= montag + automatik.WOCHEN_MAX * WOCHE}
    fertig = {z for z in offen if erledigt(z)}
    vorbei = {z for z in offen - fertig if z < montag}
    return replace(stand, bis=max(stand.bis or letzte, letzte), offen=tuple(sorted(offen - fertig - vorbei)), vorbei=tuple(sorted({*stand.vorbei, *vorbei})),
                   erledigt=tuple(sorted({*(z for z in stand.erledigt if erledigt(z)), *fertig})))


def _anzahl(zahl: int, einzahl: str, mehrzahl: str) -> str:
    return f"{zahl} {einzahl if zahl == 1 else mehrzahl}"


def _tag(tag: date) -> str:
    return f"{tag.day}.{tag.month}."


def bericht(stand: Stand, ergebnisse: dict[date, dict]) -> tuple[str, str]:
    """(Text für „Meldungen“, kurzer Satz für die Windows-Benachrichtigung). Beide ohne Namen; die Tage mit Grund stehen unter „Automatik“.
    ergebnisse: je Zielwoche das Ergebnis aus Dienst.automatik_ergebnisse."""
    saetze, bestellt_summe, fehlt_summe, unklar_summe, gescheitert = [], 0, 0, 0, 0
    for ziel in stand.erledigt:
        e = ergebnisse.get(ziel, {})
        if e.get("fehler"):  # nach dem letzten Versuch aufgegeben: hat keine einzelnen Tage, der Bestellstand ist unbekannt
            gescheitert += 1
            saetze.append(f"Woche ab {_tag(ziel)}: Stand unbekannt, alle Versuche sind gescheitert (Grund unter „Automatik“). Bitte bei MensaMax prüfen und Fehlendes selbst bestellen.")
            continue
        bestellt, fehlt, unklar = (len(e.get(liste, [])) for liste in ("gebucht", "nicht_gebucht", "unklar"))
        bestellt_summe, fehlt_summe, unklar_summe = bestellt_summe + bestellt, fehlt_summe + fehlt, unklar_summe + unklar
        teile = [f"{bestellt} Essen bestellt"]  # nie „nichts bestellt“: Bei unbekanntem Stand kann ein Tag schon bestellt sein
        if fehlt:
            teile.append(f"{fehlt} nicht bestellt")
        if unklar:
            teile.append(f"{unklar} Stand unbekannt")
        if e.get("vorbei_vor"):
            teile.append(f"Tage vor dem {_tag(date.fromisoformat(e['vorbei_vor']))} waren schon vorbei")
        saetze.append(f"Woche ab {_tag(ziel)}: {', '.join(teile)}.")
    if stand.vorbei:
        saetze.append(("Schon vorbei war die Woche ab " if len(stand.vorbei) == 1 else "Schon vorbei waren die Wochen ab ")
                      + ", ".join(_tag(z) for z in stand.vorbei) + " – nicht mehr bestellbar.")
    if stand.erledigt:
        titel = ("Verpasste Wochen nicht nachgeholt" if gescheitert == len(stand.erledigt) else
                 "Verpasste Wochen nachgeholt" if bestellt_summe or not unklar_summe else "Verpasste Wochen bearbeitet")
        kurz = (f"{titel}: {bestellt_summe} Essen bestellt" + (f", {fehlt_summe} nicht bestellt" if fehlt_summe else "")
                + (f", {unklar_summe} Stand unbekannt, bitte prüfen" if unklar_summe else "") + "."
                if gescheitert < len(stand.erledigt) else f"{titel}.")
        if gescheitert:
            kurz += f" Bei {_anzahl(gescheitert, 'Woche', 'Wochen')} ist der Stand unbekannt, bitte bei MensaMax prüfen."
        if stand.vorbei:
            kurz += f" {_anzahl(len(stand.vorbei), 'Woche war', 'Wochen waren')} schon vorbei."
        return f"{titel}. " + " ".join(saetze) + " Die einzelnen Tage stehen unter „Automatik“.", kurz
    return "Verpasste Wochen der Automatik: " + " ".join(saetze), \
        f"{_anzahl(len(stand.vorbei), 'verpasste Woche war', 'verpasste Wochen waren')} schon vorbei und nicht mehr bestellbar."
