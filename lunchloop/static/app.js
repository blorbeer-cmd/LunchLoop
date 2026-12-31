/* LunchLoop: Rahmen der App (Status, Navigation, Einstellungen, Automatik, Meldungen). Die Bestelloberfläche liegt in bestellung/ und ist gemeinsam mit
   homebase. Alle Inhalte aus der API werden als Text eingesetzt (nie als HTML). Kennwörter kommen nie zurück. */
import {
  $, ansicht as bestellansicht, ansichtAbgleichen, ansichtAufgebaut, auswahlVerwerfen, datumKurz, einrichten, el, ergebnisListe, ergebnisZeigen, euro,
  fensterFuss, fensterMeldung, fensterOeffnen, kinderzeichen, kinderzeichenFelder, meldungenOffen, schliessenKnopf, statusUebernehmen, WOCHENTAGE_ALLE, zeit, zustand,
} from "./bestellung/index.js";
import {montagVon} from "./bestellung/grund.js";
import {heuteIso} from "./bestellung/zustand.js";
import {WOCHEN_MAX} from "./bestellung/zeitraum.js";
import {pruefzugang} from "./pruefzugang.js";

/* Zustand außerhalb der Bestelloberfläche (deren Zustand ist zustand aus bestellung/). */
const seite = {
  hinweise: 0,                     // offene Hinweise laut Status (Zahl an „Meldungen“)
  statusNr: 0, statusLauf: null,   // jüngste Statusabfrage
  statusAntwort: null,             // ihre Antwort {ok, daten}, auch eine gescheiterte
  beendet: false,                  // LunchLoop wurde über „Beenden“ ganz beendet
  meldungStelle: null,             // Platz des Eintrags unter „Meldungen“, dessen Ergebnis gerade offen ist
  automatikSpeichert: false,       // ein Speichervorgang der Automatik läuft
  erststartGezeigt: false,         // Hinweis beim ersten Start, einmal je Seitenaufruf
  menues: null,                    // Menüs für das Kinderformular
  kinder: [],                      // Kinder in ihrer Reihenfolge (Farbe und Foto im Kinderformular)
};

async function api(methode, pfad, inhalt) {
  let antwort;
  try {
    antwort = await fetch("/api/" + pfad, {method: methode, headers: inhalt ? {"Content-Type": "application/json"} : {}, body: inhalt ? JSON.stringify(inhalt) : undefined});
  } catch (_) {
    return {ok: false, status: 0, daten: {fehler: "Keine Verbindung zu LunchLoop."}};
  }
  let daten = {};
  try { daten = await antwort.json(); } catch (_) {
    // Der Abbruch kann erst beim Lesen des Inhalts auffallen: Eine unlesbare Antwort gilt nie als Erfolg (bei Bestellungen: Ausgang unklar).
    if (antwort.ok) return {ok: false, status: 0, daten: {fehler: "Die Antwort von LunchLoop kam unvollständig an."}};
  }
  if (!antwort.ok && !daten.fehler) daten.fehler = "Das hat nicht geklappt. Bitte erneut versuchen.";
  return {ok: antwort.ok, status: antwort.status, daten};
}

/* --- Darstellung: System, hell oder dunkel ------------------------------------------------------------------------ */
function darstellungSetzen(wert) {
  if (wert === "hell" || wert === "dunkel") document.documentElement.dataset.theme = wert === "hell" ? "light" : "dark";
  else delete document.documentElement.dataset.theme;
}
function darstellungWaehler() {
  // Gespeichert wird im Dienst (nicht im Browser): Der Port wechselt bei jedem Start, und damit der Speicher des Browsers.
  const gespeichert = (zustand.status && zustand.status.darstellung) || "system";
  darstellungSetzen(gespeichert);
  let bestaetigt = gespeichert;  // zuletzt erfolgreich gespeicherter Wert
  const fehler = el("span", {klasse: "small meldung schlecht", role: "alert", hidden: true});
  const auswahl = el("select", {id: "darstellung", onchange: async (e) => {
    const wert = e.target.value;
    darstellungSetzen(wert);
    auswahl.disabled = true;  // ein Speichervorgang nach dem anderen: eine verspätete ältere Antwort darf die neuere Wahl nie überholen
    let r;
    try { r = await api("PUT", "darstellung", {wert}); } finally { auswahl.disabled = false; }
    if (r.ok) { bestaetigt = wert; fehler.hidden = true; return; }
    // Nicht gespeichert: Auswahl und Anzeige gehen auf den gespeicherten Wert zurück, der Fehler bleibt sichtbar.
    auswahl.value = bestaetigt;
    darstellungSetzen(bestaetigt);
    fehler.textContent = "Die Darstellung konnte nicht gespeichert werden. Bitte noch einmal versuchen.";
    fehler.hidden = false;
  }}, [["system", "System"], ["hell", "Hell"], ["dunkel", "Dunkel"]].map(([w, t]) => el("option", {value: w, selected: w === gespeichert}, t)));
  $(".leiste-fuss").prepend(el("label", {klasse: "zeile small darstellung"}, el("span", {}, "Darstellung"), auswahl), fehler);
}

/* --- Banner: Pause, offene Aufträge, Fehler ----------------------------------------------------------------------- */
function bannerZeigen(status) {
  const b = $("#banner");
  const texte = [];
  if (status.seitencheck) texte.push("Mensahaus hat seine Seite geändert. Bestellen und Automatik sind pausiert: " + status.seitencheck.text);
  if (status.offene_buchungen) texte.push(`${status.offene_buchungen} Bestellung(en) sind noch nicht von Mensahaus bestätigt. LunchLoop liest nach.`);
  b.hidden = texte.length === 0;
  b.className = "banner" + (status.seitencheck ? " fehler" : "");
  b.textContent = texte.join(" ");
  seite.hinweise = (status.hinweise || []).length;
  plaketteZeigen();
}
function plaketteZeigen() {
  const offen = seite.hinweise + meldungenOffen().length;
  const plakette = $("#meldungszahl");
  plakette.hidden = offen === 0;
  plakette.textContent = offen;
}
function meldungenSichtbar() { return location.hash.startsWith("#/meldungen"); }
/* Ergebnisse, die noch niemand angesehen hat, stehen oben unter „Meldungen“ und zählen dort mit. */
function meldungenGeaendert() {
  plaketteZeigen();
  if (meldungenSichtbar()) ergebnisseZeigen();
}
function ergebnisseZeigen() {
  const ort = $("#neue-ergebnisse");
  if (ort) {
    // Unveränderte Einträge bleiben stehen: Wer gerade einen bedient, behält den Tastaturfokus (Review PR #75).
    const alt = new Map([...ort.children].map((e) => [e.dataset.stand, e])), fokus = ort.contains(document.activeElement) ? document.activeElement.closest("[data-auftrag]").dataset.auftrag : null;
    const neu = meldungenOffen().map((m) => {
      const stand = JSON.stringify([m.id, m.zeit, m.text, m.problem]);
      return alt.get(stand) || el("div", {klasse: "meldung" + (m.problem ? " schlecht" : " gut"), "data-auftrag": m.id, "data-stand": stand},
        el("p", {}, `${m.text} (${zeit(m.zeit)})`), el("button", {klasse: "knopf", type: "button", onclick: (e) => {
          seite.meldungStelle = [...ort.children].indexOf(e.currentTarget.closest("[data-auftrag]"));
          return m.oeffnen();
        }}, "Ansehen"));
    });
    for (const e of alt.values()) if (!neu.includes(e)) e.remove();
    neu.forEach((e, i) => { if (ort.children[i] !== e) ort.insertBefore(e, ort.children[i] || null); });
    if (fokus !== null && !ort.contains(document.activeElement)) (neu.find((e) => e.dataset.auftrag === fokus)?.querySelector("button") || $("main")).focus({preventScroll: true});  // geklärt oder anderswo angesehen
  }
  const leer = $("#keine-meldungen");
  if (leer) leer.hidden = !!meldungenOffen().length;
}
/* Das Ergebnisfenster ist zu, und sein Eintrag steht als angesehen nicht mehr da: weiter beim nächsten, sonst im Inhalt (Review PR #75). */
function meldungsfokusZurueck() {
  const stelle = seite.meldungStelle;
  seite.meldungStelle = null;
  const e = document.activeElement, verloren = e === document.body || !!e.closest("dialog:not([open])");  // wie fokusZurueck() in bestellung/fenster.js
  if (stelle === null || !meldungenSichtbar() || !verloren) return;  // steht er noch da, gibt ihm der Browser den Fokus zurück
  const eintraege = $("#neue-ergebnisse")?.children || [];
  (eintraege[Math.min(stelle, eintraege.length - 1)]?.querySelector("button") || $("main")).focus({preventScroll: true});
}
async function statusLaden() {
  // Nur die jüngste Statusabfrage zählt: eine verspätete Antwort darf einen neueren Fehler nie wieder überschreiben.
  const nr = ++seite.statusNr;
  const lauf = statusAnwenden(nr);
  seite.statusLauf = lauf;
  let ergebnis = await lauf;
  while (ergebnis === null) ergebnis = await seite.statusLauf;  // überholt: das Ergebnis der jüngsten Abfrage gilt
  return ergebnis;
}
async function statusAnwenden(nr) {
  const r = await api("GET", "status");
  if (nr !== seite.statusNr) return null;
  seite.statusAntwort = r;
  if (r.ok) {
    bannerZeigen(r.daten); updateZeigen(r.daten.update); erststartZeigen(r.daten);
    statusUebernehmen(r.daten);
  }
  else {
    // Keine Verbindung oder Fehler: sichtbare Essenszeilen gelten nicht mehr als aktuell.
    const b = $("#banner");
    b.hidden = false; b.className = "banner fehler";
    b.textContent = (r.status === 0 ? "Keine Verbindung zu LunchLoop." : "LunchLoop kann den Stand gerade nicht laden.")
      + " Der angezeigte Stand kann veraltet sein; bitte nichts bestellen, bis es wieder klappt.";
    statusUebernehmen(null);
  }
  return r.ok;
}

/* --- Update-Hinweis und Hinweis beim ersten Start ------------------------------------------------------------------ */
function updateZeigen(u) {
  const p = $("#update-hinweis");
  p.hidden = !u;
  if (!u) { p.replaceChildren(); delete p.dataset.stand; return; }
  // Unverändert: nichts ersetzen, sonst verliert ein fokussierter Link bei jeder Statusabfrage (alle 30 s) den Tastaturfokus.
  const stand = u.version + " " + u.adresse;
  if (p.dataset.stand === stand) return;
  p.dataset.stand = stand;
  // Nur eine Adresse von github.com/blorbeer-cmd/LunchLoop (der Dienst prüft sie); installiert wird nie von selbst.
  p.replaceChildren(`Neue Version ${u.version} verfügbar. `, el("a", {href: u.adresse, target: "_blank", rel: "noopener noreferrer"}, "Changelog und Download"));
}
function erststartZeigen(status) {
  if (!status.erststart || seite.erststartGezeigt) return;
  seite.erststartGezeigt = true;  // einmal je Seitenaufruf; bis „Verstanden“ gedrückt ist, erscheint er beim nächsten Start wieder
  const f = fensterOeffnen("Bevor es losgeht",
    el("p", {}, "LunchLoop ist ein kostenloses, privates Hilfsmittel von einer Familie für andere Familien. Es gehört nicht zu Mensahaus oder MensaMax."),
    el("ul", {}, [
      "LunchLoop bestellt und bestellt ab nur in dem Umfang, den du bestätigst, und bei eingeschalteter Automatik jede Woche selbst – im Namen deines MensaMax-Kontos.",
      "Es gibt keine Gewähr. Bitte prüfe wichtige Bestellungen in MensaMax. Für Fehlbuchungen übernimmt der Entwickler keine Verantwortung.",
      "Kennwörter liegen nur im Windows-Anmeldespeicher dieses PCs. LunchLoop spricht nur mit Mensahaus und fragt einmal am Tag bei GitHub nach einer neuen Version; sonst gehen keine Daten weg.",
    ].map((t) => el("li", {}, t))),
    fensterFuss(el("button", {klasse: "knopf haupt", type: "button", id: "erststart-ok", onclick: async () => {
      const r = await api("POST", "erststart", {});
      if (r.ok) { zustand.status.erststart = false; f.close(); }
    }}, "Verstanden")));
}

/* --- Kinder und Einrichtung --------------------------------------------------------------------------------------- */
function einstellungenKopf(aktiv) {
  function reiter(name, text) {
    return el("a", {href: "#/" + name, "aria-current": aktiv === name ? "page" : null}, text);
  }
  return [el("h1", {}, "Einstellungen"),
    el("nav", {klasse: "einstellungsmenue", "aria-label": "Einstellungen"},
      reiter("info", "Fristen"), reiter("kinder", "Kinder"), reiter("mensamax", "MensaMax Infos"), reiter("changelog", "Changelog"))];
}
async function ansichtKinder(ziel) {
  const r = await api("GET", "kinder");
  const kinder = r.ok ? r.daten.kinder : [];
  seite.menues = r.ok ? {auswahl: r.daten.menue_auswahl, standard: r.daten.menue_standard} : {auswahl: [], standard: ""};
  seite.kinder = kinder;
  const hinweis = r.ok
    ? [el("p", {klasse: "meldung"}, "Hier trägst du für jedes Kind das MensaMax-Konto ein. Das Kennwort bleibt auf diesem PC im Windows-Anmeldespeicher.")]
    : [el("p", {klasse: "meldung schlecht", role: "alert"}, "Die Kinder konnten nicht geladen werden: " + r.daten.fehler + " Die Konten sind nicht gelöscht."),
       el("button", {klasse: "knopf", type: "button", id: "kinder-neu-laden", onclick: () => neuLaden()}, "Erneut laden")];
  const liste = kinder.map((k, i) => el("div", {klasse: "karte"},
    el("div", {klasse: "zeile getrennt"}, el("div", {klasse: "zeile"}, kinderzeichen(kinder, i), el("h3", {}, k.name)),
      el("span", {klasse: "muted small"}, k.kennwort_vorhanden ? "Kennwort gespeichert" : "Kein Kennwort gespeichert")),
    el("p", {klasse: "muted small"}, `Konto ${k.benutzer} · Projekt ${k.projekt} · Einrichtung ${k.einrichtung}`),
    el("p", {klasse: "small", "data-menue": k.id}, el("span", {klasse: "muted"}, "Standardmenü: "), k.menue_wirksam, k.menue ? "" : el("span", {klasse: "muted"}, " (wie in den Einstellungen)")),
    el("div", {klasse: "zeile"},
      el("button", {klasse: "knopf", type: "button", onclick: () => kindFormular(k)}, "Ändern"),
      el("button", {klasse: "knopf gefahr", type: "button", onclick: () => kindEntfernen(k)}, "Entfernen"))));
  ziel.replaceChildren(...einstellungenKopf("kinder"), el("div", {klasse: "zeile getrennt"}, el("h2", {}, "Kinder und MensaMax-Konten"),
    el("button", {klasse: "knopf haupt", type: "button", id: "kind-neu", onclick: () => kindFormular(null)}, "Kind hinzufügen")),
    ...(liste.length ? liste : hinweis));
}

// Kürzel eines Kindes (Kennung in der Datenbank): nur a-z, 0-9 und Bindestrich, höchstens 30 Zeichen, wie konto.py prüft.
function kuerzelAus(text) {
  return String(text).toLowerCase()
    .replace(/ä/g, "ae").replace(/ö/g, "oe").replace(/ü/g, "ue").replace(/ß/g, "ss")
    .normalize("NFKD").replace(/[\u0300-\u036f]/g, "")  // é → e
    .replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "").slice(0, 30).replace(/-+$/, "");
}

/* Standardmenü eines Kindes: wird vorbelegt bestellt und von der Automatik genutzt. Leer = das Menü aus den Einstellungen. */
function menueWahl(aktuell) {
  const m = seite.menues || {auswahl: [], standard: ""};
  const namen = m.auswahl.includes(aktuell) || !aktuell ? m.auswahl : [aktuell, ...m.auswahl];  // ein eigener Name bleibt wählbar
  return el("label", {klasse: "feld", title: "Dieses Menü wird für das Kind bestellt und von der Automatik verwendet. Nach einer Änderung MensaMax neu abrufen."}, "Standardmenü",
    el("select", {name: "menue"}, el("option", {value: ""}, "Wie in den Einstellungen" + (m.standard ? " (" + m.standard + ")" : "")),
      namen.map((n) => el("option", {value: n, selected: n === aktuell}, n))));
}
function kindFormular(kind) {
  const neu = kind === null;
  const feld = (name, beschriftung, wert = "", typ = "text", extra = {}) => el("label", {klasse: "feld"}, beschriftung, el("input", {name, type: typ, value: wert, ...extra}));
  const tage = new Set(kind ? kind.wochentage : ["mo", "di", "mi", "do", "fr"]);
  const meldung = el("p", {klasse: "meldung schlecht", role: "alert", hidden: true});
  const stelle = neu ? seite.kinder.length : seite.kinder.findIndex((k) => k.id === kind.id);
  const zeichen = kinderzeichenFelder(neu ? [...seite.kinder, {name: "", farbe: null, foto: null}] : seite.kinder, stelle);
  const formular = el("form", {klasse: "karte", novalidate: true},
    feld("name", "Name des Kindes", kind ? kind.name : "", "text", {required: true, autocomplete: "off"}),
    feld("kind", neu ? "Kürzel (wird aus dem Namen gebildet, änderbar)" : "Kürzel", kind ? kind.id : "", "text",
      {required: true, readOnly: !neu, autocomplete: "off", spellcheck: "false"}),
    feld("projekt", "MensaMax-Projekt", kind ? kind.projekt : "", "text", {required: true, autocomplete: "off"}),
    feld("einrichtung", "Einrichtung", kind ? kind.einrichtung : "", "text", {required: true, autocomplete: "off"}),
    feld("benutzer", "Benutzername", kind ? kind.benutzer : "", "text", {required: true, autocomplete: "off"}),
    feld("kennwort", neu ? "Kennwort" : "Kennwort (leer lassen = unverändert)", "", "password", {autocomplete: "new-password"}),
    menueWahl(kind ? kind.menue : null),
    el("fieldset", {klasse: "feld"}, el("legend", {}, "Bestellen an diesen Wochentagen"),
      el("div", {klasse: "zeile"}, WOCHENTAGE_ALLE.map(([k, name]) => el("label", {klasse: "haken"}, el("input", {type: "checkbox", name: "tag-" + k, checked: tage.has(k)}), name)))),
    zeichen.feld,
    meldung,
    fensterFuss(schliessenKnopf("Abbrechen"), el("button", {klasse: "knopf haupt", type: "submit"}, "Speichern")));
  if (neu) {
    // Das Kürzel folgt dem Namen, bis es von Hand geändert wird; ein von Hand gelöschtes Kürzel folgt wieder dem Namen.
    const kuerzelFeld = formular.querySelector('[name="kind"]');
    let vonHand = false;
    kuerzelFeld.addEventListener("input", () => { vonHand = kuerzelFeld.value.trim() !== ""; });
    formular.querySelector('[name="name"]').addEventListener("input", (e) => { if (!vonHand) kuerzelFeld.value = kuerzelAus(e.target.value); });
  }
  zeichen.zeigen();
  formular.querySelector('[name="name"]').addEventListener("input", zeichen.zeigen);  // der Buchstabe im Zeichen folgt dem Namen
  formular.addEventListener("submit", async (e) => {
    e.preventDefault();
    const f = new FormData(formular);
    // Neue Kürzel werden vereinheitlicht (z. B. „Lena Müller“ → lena-mueller); ein bestehendes bleibt, wie es gespeichert ist.
    const eingabe = {kind: neu ? kuerzelAus(f.get("kind") || f.get("name")) : f.get("kind"), name: f.get("name").trim(), projekt: f.get("projekt").trim(), einrichtung: f.get("einrichtung").trim(),
      benutzer: f.get("benutzer").trim()};
    const gewaehlt = WOCHENTAGE_ALLE.map(([k]) => k).filter((k) => f.get("tag-" + k));
    if (neu) eingabe.neu = true;  // ein schon vergebenes Kürzel wird nicht überschrieben
    else eingabe.zuordnung = kind.zuordnung;  // das Konto darf sich seit dem Öffnen nicht geändert haben
    if (!gewaehlt.length) { fensterMeldung(meldung, "Bitte mindestens einen Wochentag wählen."); return; }
    // Nur die hier geänderten Wochentage senden: Der Dienst wendet sie auf den aktuellen Stand an, Änderungen aus einem anderen Fenster bleiben.
    if (neu) eingabe.wochentage = gewaehlt;
    else {
      const an = gewaehlt.filter((k) => !kind.wochentage.includes(k));
      const aus = kind.wochentage.filter((k) => !gewaehlt.includes(k));
      if (an.length) eingabe.wochentage_an = an;
      if (aus.length) eingabe.wochentage_aus = aus;
    }
    if (f.get("kennwort")) eingabe.kennwort = f.get("kennwort");
    if ((f.get("menue") || null) !== (kind ? kind.menue : null) || neu) eingabe.menue = f.get("menue") || null;  // nur senden, was sich geändert hat
    const marke = zustand.dialogNr;  // dieser Dialog: eine späte Antwort darf keinen später geöffneten schließen
    const farbeUndFoto = await zeichen.werte();  // ein gewähltes Foto wird vielleicht noch geöffnet
    if (!farbeUndFoto || zustand.dialogNr !== marke || !$("#fenster").open) return;  // nicht lesbar (Meldung am Feld) oder inzwischen abgebrochen
    for (const [name, wert] of Object.entries(farbeUndFoto)) if (wert !== (kind ? kind[name] : null)) eingabe[name] = wert;
    const r = await api("PUT", "kinder", eingabe);
    formular.querySelector('[name="kennwort"]').value = "";
    if (!r.ok) { if (zustand.dialogNr === marke) { fensterMeldung(meldung, r.daten.fehler); } return; }
    // Eine Auswahl gehört zu einem bestimmten MensaMax-Konto: wird es neu angelegt oder geändert, verfällt sie.
    if (neu || ["projekt", "einrichtung", "benutzer"].some((n) => eingabe[n] !== kind[n]) || eingabe.kennwort || "menue" in eingabe) auswahlVerwerfen(eingabe.kind);
    if (zustand.dialogNr === marke) {
      $("#fenster").close();
      location.hash = "#/kinder";  // nach dem Speichern bei den Kindern bleiben
    }
    await statusLaden();
    neuLaden();
  });
  fensterOeffnen(neu ? "Kind hinzufügen" : "Kind ändern", formular);
}
function kindEntfernen(kind) {
  const meldung = el("p", {klasse: "meldung schlecht", role: "alert", hidden: true});
  fensterOeffnen(`${kind.name} entfernen?`, el("p", {}, "Das Konto und das gespeicherte Kennwort werden von diesem PC gelöscht. Bestellungen bei MensaMax bleiben bestehen."), meldung,
    fensterFuss(schliessenKnopf("Abbrechen"),
      el("button", {klasse: "knopf gefahr", type: "button", onclick: async () => {
        const marke = zustand.dialogNr;  // dieser Dialog: eine späte Antwort darf keinen später geöffneten schließen
        const r = await api("DELETE", "kinder/" + encodeURIComponent(kind.id) + "?zuordnung=" + encodeURIComponent(kind.zuordnung));  // genau die bestätigte Zuordnung
        if (!r.ok) { if (zustand.dialogNr === marke) { fensterMeldung(meldung, r.daten.fehler); } return; }
        auswahlVerwerfen(kind.id);
        if (zustand.dialogNr === marke) $("#fenster").close();
        await statusLaden(); neuLaden();
      }}, "Entfernen")));
}

/* --- Beenden ----------------------------------------------------------------------------------------------------- */
// Das Schließen des Fensters beendet LunchLoop nicht (die Verknüpfung öffnet es wieder). Hier endet der Prozess ganz, z. B. vor einem Update.
function beendenFragen() {
  const meldung = el("p", {klasse: "meldung schlecht", role: "alert", hidden: true});
  fensterOeffnen("LunchLoop beenden?",
    el("p", {}, "LunchLoop wird auf diesem PC ganz beendet. Das Fenster zeigt danach keinen aktuellen Stand mehr."),
    el("p", {}, "Die Automatik bleibt eingerichtet: Die Windows-Aufgabenplanung startet LunchLoop montags und bei der Anmeldung von selbst. Öffnen kannst du es jederzeit wieder über das LunchLoop-Symbol."),
    meldung,
    fensterFuss(schliessenKnopf("Abbrechen"),
      el("button", {klasse: "knopf haupt", type: "button", id: "beenden-ok", onclick: async (e) => {
        const marke = zustand.dialogNr, knopf = e.currentTarget;  // currentTarget gilt nur bis zum ersten await
        knopf.disabled = true;
        const r = await api("POST", "beenden", {});
        if (!r.ok) {
          knopf.disabled = false;
          if (zustand.dialogNr === marke) { fensterMeldung(meldung, r.daten.fehler); }
          return;
        }
        seite.beendet = true;  // keine Statusabfragen mehr: „Keine Verbindung“ wäre hier die falsche Meldung
        $("#fenster").close();
        $("#banner").hidden = true;
        $("#update-hinweis").hidden = true;
        $("#beenden").hidden = true;
        $(".navigation").hidden = true;
        for (const knoten of document.querySelectorAll(".darstellung, .darstellung + .meldung")) knoten.hidden = true;  // kein Speichern mehr möglich
        $("#inhalt").replaceChildren(el("p", {klasse: "meldung gut", role: "status"},
          "LunchLoop ist beendet. Du kannst dieses Fenster schließen. Zum Öffnen wieder auf das LunchLoop-Symbol klicken."));
        window.close();  // klappt nur, wenn Edge es erlaubt; sonst bleibt der Hinweis stehen
      }}, "Beenden")));
}

/* --- Automatik ---------------------------------------------------------------------------------------------------- */
/* Erklärung der Automatik: wann sie läuft, was sie bestellt, was sie nicht tut und was auf dem PC nötig ist (Wunsch von Bastian, 18.12.2026). */
function automatikErklaerung(a) {
  const n = Number(a.wochen_voraus) || 1;
  const punkt = (titel, text) => el("li", {}, el("strong", {}, titel + " "), text);
  return el("details", {klasse: "erklaerung", id: "auto-erklaerung", open: true}, el("summary", {}, "So läuft die Automatik"),
    el("ul", {},
      punkt("Wann:", `Jeden Montag ab 6:30 Uhr bestellt LunchLoop eine Woche, die ${n} ${n === 1 ? "Woche" : "Wochen"} nach der laufenden liegt (bei ${n} also die Woche, die ${n === 1 ? "nächsten Montag" : `in ${n} Wochen am Montag`} beginnt). Jede Woche wird nur einmal automatisch bestellt.`),
      punkt("Muss die App laufen?", "Nein. Beim Einschalten legt LunchLoop eine Windows-Aufgabe an: Sie startet LunchLoop montags um 6:30 Uhr und dann stündlich ohne Fenster, bestellt, was fällig ist, und beendet sich wieder. Dafür muss der PC an, du bei Windows angemeldet und das Internet erreichbar sein. War der PC am Montag aus, wird die Woche nachgeholt, sobald das stimmt (bis Sonntag). War er die ganze Woche aus, hilft nur „Verpasste Wochen nachholen“. Läuft LunchLoop schon, erledigt es die Automatik selbst."),
      punkt("Verpasste Wochen nachholen:", "Eigener Schalter, anfangs aus. War der PC eine ganze Woche oder länger aus, bestellt LunchLoop die ausgelassenen Wochen beim nächsten Start, mit denselben Prüfungen und demselben Höchstpreis. Es zählen nur Wochen, in denen Automatik und Nachholen durchgehend eingeschaltet waren, also frühestens die Woche nach dem Einschalten. Danach steht unter „Meldungen“, was bestellt wurde und was nicht mehr ging. Bist du lange weg, stelle mehr Wochen im Voraus ein: Solange der PC aus ist, kann LunchLoop weder bestellen noch warnen."),
      punkt("Was wird bestellt:", "Für jedes Kind die Tage, die dort als feste Wochentage eingestellt sind, im Standardmenü des Kindes. Vorher liest LunchLoop die Woche bei MensaMax neu. Tage, die schon bestellt sind, vorbei sind oder deren Stand unklar ist, bleiben unberührt."),
      punkt("Abbestellte Tage:", "Tage, die du in LunchLoop abbestellt hast, lässt die Automatik aus, bis du sie dort wieder bestellst. Was du direkt bei MensaMax abbestellst, erkennt sie nicht."),
      punkt("Höchstpreis:", "Ist ein Essen teurer, wird es nicht bestellt und steht mit Grund im Ergebnis unten."),
      punkt("Was nicht passiert:", "Die Automatik bestellt nie ab und ändert keine bestehende Bestellung. Hat Mensahaus seine Seite geändert, pausiert sie, bis das geklärt ist."),
      punkt("Ergebnis:", "Was bestellt wurde und was nicht, steht je Woche unten auf dieser Seite und unter „Meldungen“. Von Hand kannst du jederzeit zusätzlich bestellen oder abbestellen.")));
}
async function ansichtAutomatik(ziel, gespeichert = null, konflikt = null) {
  const r = await api("GET", "automatik");
  if (!(location.hash || "").startsWith("#/automatik")) return;  // die Ansicht wurde inzwischen gewechselt: nichts überschreiben
  if (!r.ok) {
    ziel.replaceChildren(el("h2", {}, "Automatisch bestellen"),
      el("p", {klasse: "meldung schlecht", role: "alert"}, "Die Einstellung konnte nicht geladen werden: " + r.daten.fehler + " Bitte nichts ändern, bis sie geladen ist."),
      el("button", {klasse: "knopf", type: "button", id: "auto-neu", onclick: () => ansichtAutomatik(ziel)}, "Erneut laden"));
    return;
  }
  const a = r.daten;
  const meldung = konflikt ? el("p", {klasse: "meldung schlecht", role: "alert"}, konflikt)
    : el("p", {klasse: "meldung" + (gespeichert ? " gut" : ""), role: "status", hidden: !gespeichert}, gespeichert);
  const ein = el("input", {type: "checkbox", id: "auto-ein", checked: a.ein});
  const wochen = el("input", {type: "number", id: "auto-wochen", min: 1, max: 12, value: a.wochen_voraus});
  const preis = el("input", {type: "number", id: "auto-preis", min: 0.5, max: 20, step: 0.1, value: a.preis_max_cent ? (a.preis_max_cent / 100).toFixed(2) : ""});
  const knopf = el("button", {klasse: "knopf haupt", type: "button", id: "auto-speichern", onclick: () => speichern()}, "Speichern");
  const nachholen = el("input", {type: "checkbox", id: "auto-nachholen", checked: a.nachholen});
  const felder = [ein, wochen, preis, nachholen, knopf];
  // Der laufende Speichervorgang gilt für die ganze Seite, nicht nur für dieses Formular: auch nach einem Ansichtswechsel kann keine
  // zweite Anfrage die ältere überholen (eine verspätete ältere würde die Einstellung sonst wieder umstellen).
  const sperren = (gesperrt) => { for (const f of felder) f.disabled = gesperrt; };
  if (seite.automatikSpeichert) sperren(true);
  const speichern = async () => {
    if (seite.automatikSpeichert) return;
    seite.automatikSpeichert = true;
    sperren(true);
    const eingabe = {revision: a.revision, ein: ein.checked, wochen_voraus: Number(wochen.value),
      preis_max_cent: preis.value ? Math.round(Number(preis.value.replace(",", ".")) * 100) : null, nachholen: nachholen.checked};
    let s;
    try { s = await api("PUT", "automatik", eingabe); } finally { seite.automatikSpeichert = false; sperren(false); }
    if (s.ok) { await statusLaden(); await ansichtAutomatik(ziel, "Gespeichert."); return; }  // gespeicherten Stand neu anzeigen
    if (s.status === 409) { await ansichtAutomatik(ziel, null, s.daten.fehler); return; }  // anderes Fenster war schneller: aktuellen Stand zeigen
    meldung.hidden = false;
    meldung.className = "meldung schlecht";
    meldung.textContent = s.daten.fehler;
    const aktuell = $("#auto-speichern");  // eine inzwischen neu aufgebaute Ansicht wurde während des Speicherns gesperrt: wieder freigeben
    if (aktuell && aktuell.disabled && (location.hash || "").startsWith("#/automatik")) await ansichtAutomatik(ziel);
  };
  const ergebnisse = (a.ergebnisse || []).map((e) => el("div", {klasse: "karte"}, el("h3", {}, "Woche ab " + datumKurz(e.woche) + (e.nachgeholt ? " · nachgeholt" : "")),
    e.vorbei_vor ? el("p", {klasse: "muted small"}, `Tage vor dem ${datumKurz(e.vorbei_vor)} waren schon vorbei.`) : null,
    e.fehler ? el("p", {klasse: "meldung schlecht"}, e.fehler) : null,
    ergebnisListe("Bestellt", e.gebucht, "gut"), ergebnisListe("Nicht bestellt", e.nicht_gebucht, "schlecht"), ergebnisListe("Stand unbekannt", e.unklar, ""),
    ergebnisListe("Übersprungen (nichts gesendet)", e.uebersprungen, ""),
    el("p", {klasse: "muted small"}, "Summe " + euro(e.summe_cent))));
  ziel.replaceChildren(...[el("h1", {}, "Automatisch bestellen"),
    a.pause ? el("p", {klasse: "meldung schlecht"}, a.pause) : null,
    el("section", {klasse: "karte"},
      el("p", {klasse: "muted"}, "Jeden Montag ab 6:30 Uhr. Bestellt nur, nie ab."),
      automatikErklaerung(a),
      el("label", {klasse: "haken"}, ein, "Automatisch bestellen"),
      el("label", {klasse: "feld"}, "Wochen im Voraus (1 bis 12)", wochen),
      el("label", {klasse: "feld"}, "Höchstpreis je Essen in Euro (Pflicht zum Einschalten)", preis),
      el("label", {klasse: "haken"}, nachholen, "Verpasste Wochen nachholen"),
      meldung,
      el("div", {klasse: "zeile"}, knopf),
      a.ein ? el("p", {klasse: "muted small"}, a.naechster_lauf ? `Nächster Lauf: ${zeit(a.naechster_lauf)} für die Woche ab ${datumKurz(a.zielwoche)}.` : "Kein Lauf geplant.") : el("p", {klasse: "muted small"}, "Die Automatik ist aus."),
      a.nachzuholen.length ? el("p", {klasse: "muted small", id: "auto-nachzuholen"}, `Wird nachgeholt: ${a.nachzuholen.map((w) => "Woche ab " + datumKurz(w)).join(", ")}.`) : null),
    ...ergebnisse].filter(Boolean));  // ohne Pause kein Text „null“
}

/* Steht das Ergebnis noch als neue Meldung da, öffnet es wie dort: Dann gilt es überall als angesehen (Review PR #75). Eine kombinierte Aktion steht hier mit
   zwei Aufträgen (<Kennung>-ab und <Kennung>-be), die Meldung zeigt beide Ergebnisse zusammen. */
function auftragAnsehen(a) {
  const neu = meldungenOffen().find((m) => m.fertig && [m.id, m.id + "-ab", m.id + "-be"].includes(a.id));
  return neu ? neu.oeffnen() : ergebnisZeigen(a.ergebnis);
}
/* --- Meldungen ---------------------------------------------------------------------------------------------------- */
async function ansichtMeldungen(ziel) {
  const [p, au] = await Promise.all([api("GET", "protokoll"), api("GET", "auftraege")]);
  await statusLaden();  // danach: So steht jede hier als fertig gelistete Bestellung auch schon unter den neuen Ergebnissen, und „Ansehen“ bestätigt sie (Review PR #75)
  const s = seite.statusAntwort;
  const wiederholen = el("button", {klasse: "knopf", type: "button", onclick: () => neuLaden()}, "Erneut laden");
  const hinweise = s.ok ? (s.daten.hinweise || []) : [];
  const liste = hinweise.map((h) => el("div", {klasse: "meldung"}, el("p", {}, h.text),
    el("button", {klasse: "knopf", type: "button", onclick: async () => { await api("POST", `hinweise/${h.id}/quittieren`, {}); await statusLaden(); neuLaden(); }}, "Gelesen")));
  const eintraege = (p.ok ? (p.daten.protokoll || []) : []).map((e) => el("tr", {}, el("td", {}, zeit(e.zeit)), el("td", {}, (e.ok ? "OK" : "Problem") + " · " + [e.quelle, e.ziel, e.meldung].filter(Boolean).join(" · "))));
  const auftraege = (au.ok ? au.daten.auftraege : []).map((a) => el("tr", {}, el("td", {}, zeit(a.zeit)),
    el("td", {}, a.status === "fertig" ? (a.ergebnis.aktion === "abbestellen" ? "Abbestellung" : "Bestellung") : a.status === "laeuft" ? "Läuft noch" : "Ergebnis unbekannt"),
    el("td", {}, a.status === "fertig" ? el("button", {klasse: "knopf", type: "button", onclick: () => auftragAnsehen(a)}, "Ansehen") : "")));
  ziel.replaceChildren(...[el("h1", {}, "Meldungen"), el("div", {id: "neue-ergebnisse"}),
    s.ok && s.daten.seitencheck ? el("p", {klasse: "meldung schlecht"}, "Seite geändert: " + s.daten.seitencheck.text) : null,
    ...(!s.ok ? [el("p", {klasse: "meldung schlecht", role: "alert"}, "Die Meldungen konnten nicht geladen werden: " + s.daten.fehler), wiederholen]
      : liste.length ? liste : [el("p", {klasse: "muted", id: "keine-meldungen"}, "Keine offenen Meldungen.")]),
    el("h3", {}, "Letzte Bestellungen"),
    ...(!au.ok ? [el("p", {klasse: "meldung schlecht", role: "alert"}, "Die letzten Bestellungen konnten nicht geladen werden: " + au.daten.fehler)]
      : [auftraege.length ? el("table", {id: "auftraege"}, el("tbody", {}, auftraege)) : el("p", {klasse: "muted"}, "Noch keine Bestellungen.")]),
    el("h3", {}, "Letzte Abrufe"),
    ...(!p.ok ? [el("p", {klasse: "meldung schlecht", role: "alert"}, "Die letzten Abrufe konnten nicht geladen werden: " + p.daten.fehler), s.ok ? wiederholen : null]
      : [eintraege.length ? el("table", {}, el("tbody", {}, eintraege)) : el("p", {klasse: "muted"}, "Noch keine Abrufe.")])].filter(Boolean));  // ohne geänderte Seite kein Text „null“
  ergebnisseZeigen();
}

/* --- MensaMax und Fristen ---------------------------------------------------------------------------------------- */
async function ansichtFristen(ziel) {
  const r = await api("GET", "einstellungen");
  if (!r.ok) {
    ziel.replaceChildren(...einstellungenKopf("info"), el("p", {klasse: "meldung schlecht", role: "alert"}, r.daten.fehler),
      el("button", {klasse: "knopf", type: "button", onclick: () => neuLaden()}, "Erneut laden"));
    return;
  }
  const felder = {};
  const zeilen = [["bestellen", "Bestellen"], ["abbestellen", "Abbestellen"]].map(([key, titel]) => {
    const tage = el("input", {type: "number", min: 0, max: 14, step: 1, value: r.daten[key + "_tage_vorher"] ?? ""});
    const uhr = el("input", {type: "time", value: r.daten[key + "_bis"] ?? ""});
    felder[key] = {tage, uhr};
    return el("div", {}, el("h3", {}, titel), el("label", {klasse: "feld"}, "Kalendertage vor dem Essen (0 bis 14)", tage),
      el("label", {klasse: "feld"}, "Bis Uhrzeit", uhr));
  });
  const meldung = el("p", {klasse: "meldung", role: "status", hidden: true});
  const speichern = el("button", {klasse: "knopf", type: "submit"}, "Fristen speichern");
  const formular = el("form", {klasse: "karte", onsubmit: async (event) => {
    event.preventDefault();
    const eingabe = {};
    for (const [key, f] of Object.entries(felder)) {
      eingabe[key + "_tage_vorher"] = f.tage.value === "" ? null : Number(f.tage.value);
      eingabe[key + "_bis"] = f.uhr.value || null;
    }
    speichern.disabled = true;
    const antwort = await api("PUT", "einstellungen", eingabe);
    speichern.disabled = false;
    meldung.hidden = false;
    meldung.className = antwort.ok ? "meldung gut" : "meldung schlecht";
    meldung.textContent = antwort.ok ? "Fristen gespeichert." : antwort.daten.fehler;
  }}, el("h2", {}, "Bestellfristen"),
    el("p", {}, "Trage die Fristen deiner Einrichtung ein. Sie gelten für alle Kinder und auch für die Automatik. Tage und Uhrzeit jeweils gemeinsam angeben; leer lassen, wenn keine Frist bekannt ist. Maßgeblich sind die Regeln in MensaMax."),
    ...zeilen, meldung, speichern);
  ziel.replaceChildren(...einstellungenKopf("info"), formular);
}
function ansichtMensaMaxInfos(ziel) {
  ziel.replaceChildren(...einstellungenKopf("mensamax"),
    el("section", {klasse: "karte"}, el("h2", {}, "Bestellen in MensaMax"),
      el("p", {}, el("a", {href: "https://mensahaus.de/mensamax/index.aspx", target: "_blank", rel: "noopener noreferrer"}, "MensaMax öffnen")),
      el("p", {}, "Nach der Anmeldung kannst du eine Dauerbestellung in MensaMax unter Meine Daten → Meine Benutzerdaten → Dauerbestellung aufgeben. Dort sind auch Bestellungen mehr als 12 Wochen im Voraus möglich; LunchLoop kann derzeit höchstens 12 Wochen im Voraus buchen."),
      el("p", {}, "Wenn für die Dauerbestellung nicht genug Guthaben vorhanden ist, wird das nächste beziehungsweise früheste Essen automatisch gelöscht. Achte deshalb auf ausreichendes Guthaben.")),
    el("section", {klasse: "karte"}, el("h2", {}, "Kontakt"),
      el("p", {}, el("a", {href: "mailto:infolirumlarum@gmail.com"}, "infolirumlarum@gmail.com")),
      el("p", {}, el("a", {href: "tel:01717201831"}, "0171 7201831"))));
}
/* Was sich je Version geändert hat, aus dem mitgelieferten CHANGELOG.md. */
async function ansichtChangelog(ziel) {
  ziel.replaceChildren(...einstellungenKopf("changelog"), el("p", {klasse: "muted", role: "status"}, "Changelog wird geladen …"));
  const r = await api("GET", "changelog");
  if (!r.ok) {
    ziel.replaceChildren(...einstellungenKopf("changelog"), el("p", {klasse: "meldung schlecht", role: "alert"}, r.daten.fehler),
      el("button", {klasse: "knopf", type: "button", onclick: () => neuLaden()}, "Erneut laden"));
    return;
  }
  // Technisches bleibt aus, bis es jemand einblendet; Versionen ohne spürbare Änderung erscheinen erst dann.
  const technisch = el("input", {type: "checkbox", id: "changelog-technisch", onchange: () => zeigen()});
  const zeigen = () => {
    for (const teil of ziel.querySelectorAll("[data-technisch]")) teil.hidden = !technisch.checked;
  };
  const liste = (punkte) => el("ul", {}, punkte.map((punkt) => el("li", {}, punkt)));
  ziel.replaceChildren(...einstellungenKopf("changelog"), el("p", {klasse: "muted"}, "Installiert ist Version " + r.daten.version + "."),
    el("label", {klasse: "haken"}, technisch, "Technische Änderungen anzeigen"),
    ...r.daten.versionen.map((v) => el("section", {klasse: "karte", "data-version": v.version, "data-technisch": v.punkte.length ? null : "nur"},
      el("div", {klasse: "zeile getrennt"}, el("h2", {}, "Version " + v.version), v.datum ? el("span", {klasse: "muted small"}, v.datum) : null),
      v.punkte.length ? liste(v.punkte) : null,
      v.technisch.length ? el("div", {"data-technisch": "teil"}, el("h3", {}, "Technisch"), liste(v.technisch)) : null)));
  zeigen();
}

/* --- Ansichten ---------------------------------------------------------------------------------------------------- */
const ANSICHTEN = {woche: bestellansicht, kinder: ansichtKinder, automatik: ansichtAutomatik, info: ansichtFristen, mensamax: ansichtMensaMaxInfos, changelog: ansichtChangelog, meldungen: ansichtMeldungen};
/* Ist „Essen“ die gezeigte Seite? Ohne Adresse zeigt der Router „Essen“, sobald ein Kind angelegt ist. */
function essenSichtbar() { return (location.hash || "#/woche").startsWith("#/woche"); }

/* Zeitraum, Kinder und Wochentage überstehen das Neuladen der Seite (Rückmeldung des Nutzers vom 25.12.2026), nur in diesem Fenster. Der Speicher des
   Browsers genügt dafür: Beim Neuladen bleibt der Port gleich, nach einem neuen Start gilt wieder die Vorgabe. Angehakte Tage gehören nicht dazu. */
const WAHL_SCHLUESSEL = "lunchloop-essen-wahl";
let gewaehlt = {von: null, in: null};  // angezeigter Montag und die Woche, in der er gewählt wurde: Sonst sähe eine Woche, die bei offenem Fenster vergeht, wie zurückgeblättert aus
function wahlMerken() { if (zustand.von !== gewaehlt.von) gewaehlt = {von: zustand.von, in: montagVon(heuteIso())}; }
function wahlSpeichern() {
  wahlMerken();  // auch wenn der neue Zeitraum gerade noch lädt
  const {von, spanne, eigen, kinderAus, wochentageAus} = zustand;
  try {
    if (!von) sessionStorage.removeItem(WAHL_SCHLUESSEL);
    else sessionStorage.setItem(WAHL_SCHLUESSEL, JSON.stringify({von, gewaehltIn: gewaehlt.in, spanne, eigen, kinderAus: [...kinderAus], wochentageAus: [...wochentageAus]}));
  } catch (_) { /* ohne Speicher gilt die Wahl bis zum Neuladen */ }
}
function wahlLaden() {
  let wahl = null;
  try { wahl = JSON.parse(sessionStorage.getItem(WAHL_SCHLUESSEL) || "null"); } catch (_) { /* nicht lesbar: Vorgabe */ }
  const tag = (wert) => typeof wert === "string" && /^\d{4}-\d{2}-\d{2}$/.test(wert) && !Number.isNaN(Date.parse(wert));
  if (!wahl || !tag(wahl.von) || !tag(wahl.gewaehltIn) || !Number.isInteger(wahl.spanne) || wahl.spanne < 1 || wahl.spanne > WOCHEN_MAX) return;
  if (!Array.isArray(wahl.kinderAus) || !Array.isArray(wahl.wochentageAus)) return;
  let {von, gewaehltIn, spanne, eigen} = wahl;
  if (eigen && !(tag(eigen.von) && tag(eigen.bis) && eigen.von <= eigen.bis)) return;
  // Lag das Fenster seit der letzten Woche offen, beginnt ein inzwischen vergangener Zeitraum wieder mit der laufenden. Selbst zurückgeblättert bleibt.
  const heute = heuteIso(), woche = montagVon(heute);
  if (eigen ? eigen.bis < heute : von >= gewaehltIn && von < woche) { von = gewaehltIn = woche; eigen = null; }
  gewaehlt = {von, in: gewaehltIn};
  Object.assign(zustand, {von, spanne, eigen: eigen || null, kinderAus: new Set(wahl.kinderAus), wochentageAus: new Set(wahl.wochentageAus)});
}

let ladekette = Promise.resolve();
function neuLaden() {
  // Nacheinander: Ein langsamer früherer Aufruf überschreibt nie die Ansicht eines späteren (die Adresse wird erst beim Ausführen gelesen).
  ladekette = ladekette.then(neuLadenEinmal, neuLadenEinmal);
  return ladekette;
}
async function neuLadenEinmal() {
  if (seite.beendet) return;  // z. B. „Zurück“ nach dem Beenden: kein Verbindungsfehler, der Hinweis bleibt stehen
  const name = (location.hash.replace("#/", "") || "").split("/")[0];
  const ansicht = ANSICHTEN[name] ? name : (zustand.status && zustand.status.kinder.length ? "woche" : "kinder");
  const bereich = ["kinder", "mensamax", "changelog"].includes(ansicht) ? "info" : ansicht;
  for (const a of document.querySelectorAll(".navigation a")) {
    a.dataset.ansicht === bereich ? a.setAttribute("aria-current", "page") : a.removeAttribute("aria-current");
  }
  await ANSICHTEN[ansicht]($("#inhalt"));
  if (ansicht === "woche") wahlMerken();
}
window.addEventListener("hashchange", neuLaden);
// Beim Schließen eines Fensters (Vorschau, Ergebnis …) den Essensstand sofort abgleichen: Der Timer überspringt offene Fenster.
$("#fenster").addEventListener("close", async () => {
  for (const feld of $("#fenster").querySelectorAll('input[type="password"]')) feld.value = "";  // Kennwörter bleiben nie im geschlossenen Fenster
  if (seite.beendet) return;
  meldungsfokusZurueck();
  if (essenSichtbar() && ansichtAufgebaut()) await ansichtAbgleichen(await statusLaden());
});
// „Zum Inhalt“ fokussiert nur den Inhalt und ändert die Adresse nicht (sonst deutete der Router „#inhalt“ als Ansicht).
$("#beenden").addEventListener("click", beendenFragen);
document.querySelector(".skip").addEventListener("click", (e) => { e.preventDefault(); $("#inhalt").focus(); });
/* --- Start -------------------------------------------------------------------------------------------------------- */
einrichten({
  name: "LunchLoop", tag: "Kita-Tag", fristVon: "der Kita", menuewahl: true, detailtafel: true,
  leer: "Noch kein Kind angelegt. Bitte unter „Kinder“ ein MensaMax-Konto eintragen.",
  spaeter: "LunchLoop später unter „Meldungen“ ansehen",
  api, statusLaden, neuLaden, sichtbar: essenSichtbar, abrufknopf: () => null, meldungenGeaendert, meldungenOeffnen: () => { location.hash = "#/meldungen"; }, leistenUnten: ".navigation",
});
pruefzugang({statusLaden, neuLaden, kuerzelAus});
(async () => {
  const ok = await statusLaden();
  if (!ok) { $("#inhalt").replaceChildren(el("p", {klasse: "meldung schlecht"}, "LunchLoop ist nicht verbunden. Bitte LunchLoop über das Symbol neu öffnen.")); return; }
  wahlLaden();
  window.addEventListener("pagehide", wahlSpeichern);
  document.addEventListener("visibilitychange", () => { if (document.hidden) wahlSpeichern(); });  // bevor das Handy die Seite im Hintergrund verwirft
  await neuLaden();
  darstellungWaehler();
  setInterval(async () => {
    if (seite.beendet) return;
    const ok = await statusLaden();
    if (essenSichtbar()) await ansichtAbgleichen(ok);
  }, 30000);
})();
