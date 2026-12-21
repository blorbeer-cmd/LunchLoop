"use strict";
/* LunchLoop Oberfläche. Alle Inhalte aus der API werden als Text eingesetzt (nie als HTML). Kennwörter kommen nie zurück. */

const STATUS_TEXT = {bestellt: "Bestellt", nicht_bestellt: "Nicht bestellt", kein_angebot: "Kein Angebot", unbekannt: "Stand unbekannt", abbestellt: "Abbestellt", nicht_bestellbar: "Noch nicht bestellbar"};
const WOCHENTAGE = [["mo", "Mo"], ["di", "Di"], ["mi", "Mi"], ["do", "Do"], ["fr", "Fr"]];
const WOCHENTAGE_ALLE = [...WOCHENTAGE, ["sa", "Sa"], ["so", "So"]];  // Kinderformular: ein gespeicherter Sa/So bleibt sichtbar und änderbar
const zustand = {status: null, uebersicht: null, von: null, auswahl: new Set(), menueTag: {}, menueVerfallen: {}, auswahlKonto: {}, wochen: 12, spanne: 1, eigen: null, kinderAus: new Set(), wochentageAus: new Set(), dialogNr: 0, zeilenNr: 0, statusNr: 0, statusLauf: null, beendet: false, automatikSpeichert: false, erststartGezeigt: false, wartet: new Set()};  // wartet: Kennungen, auf deren Antwort diese Seite noch wartet
const $ = (sel) => document.querySelector(sel);

function el(tag, eigenschaften = {}, ...kinder) {
  const knoten = document.createElement(tag);
  for (const [name, wert] of Object.entries(eigenschaften)) {
    if (wert === false || wert == null) continue;
    if (name === "klasse") knoten.className = wert;
    else if (name.startsWith("auf")) knoten.addEventListener(name.slice(3).toLowerCase(), wert);
    else if (name in knoten && name !== "list") knoten[name] = wert;
    else knoten.setAttribute(name, wert === true ? "" : wert);
  }
  for (const kind of kinder.flat()) if (kind != null && kind !== false) knoten.append(kind.nodeType ? kind : document.createTextNode(String(kind)));
  return knoten;
}

function euro(cent) { return cent == null ? "–" : (cent / 100).toFixed(2).replace(".", ",") + " €"; }
function datumKurz(iso) {
  const d = new Date(iso + "T12:00:00");
  return d.toLocaleDateString("de-DE", {weekday: "short", day: "2-digit", month: "2-digit"});
}
function kalendertage(von, bis) {
  // Ganze Kalendertage zwischen zwei Datumsangaben, unabhängig von der Länge der lokalen Tage (Sommerzeitwechsel).
  return Math.round((Date.UTC(bis.getFullYear(), bis.getMonth(), bis.getDate()) - Date.UTC(von.getFullYear(), von.getMonth(), von.getDate())) / 86400000);
}
function zeit(iso) { return iso ? new Date(iso).toLocaleString("de-DE", {dateStyle: "short", timeStyle: "short", timeZone: "Europe/Berlin"}) : "–"; }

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

function kennung() { return "auftrag-" + Date.now().toString(36) + Math.random().toString(36).slice(2, 8); }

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
  const offen = (status.hinweise || []).length;
  const plakette = $("#meldungszahl");
  plakette.hidden = offen === 0;
  plakette.textContent = offen;
}

/* Der sichtbare Abrufstand folgt dem Dienst, auch wenn ein anderes Fenster den Abruf gestartet hat (das startende Fenster schreibt ihn selbst). */
function abrufstandZeigen(abruf) {
  if (!zustand.abrufLokal) {
    const e = $("#abrufstand");
    if (e) e.textContent = abrufstandText(abruf);
  }
  abrufSperreAnwenden();
}
/* Text der Abrufzeile. Der Grund eines abgelehnten Starts bleibt stehen, bis ein neuer Abruf startet (hier oder in einem anderen Fenster);
   eine Statusabfrage ersetzt ihn nie durch den bisherigen Stand (Review PR #39). */
function abrufstandText(abruf) {
  if (abruf && abruf.zustand === "laeuft") { zustand.abrufAbgelehnt = null; return abrufText(abruf); }
  return zustand.abrufAbgelehnt || abrufText(abruf) + (zustand.abrufTeil || "");
}
/* Läuft ein Abruf (in diesem oder einem anderen Fenster, auch vom gekoppelten Handy), sind alle Wege zum Abruf gesperrt: der Knopf oben, „12 Wochen abrufen“
   und „Jetzt nachsehen“. Der Dienst lehnt einen zweiten Abruf sonst mit HTTP 409 ab. Gilt auch nach dem Neuaufbau der Ansicht. */
function abrufLaeuft() { return !!zustand.abrufLokal || !!(zustand.status && zustand.status.abruf && zustand.status.abruf.zustand === "laeuft"); }
/* Gesperrt sind die Abrufknöpfe auch, solange der gewählte Zeitraum noch lädt: Ansicht und Knopf zeigen sonst verschiedene Wochen. */
function abrufGesperrt() { return abrufLaeuft() || !!zustand.laedt; }
function abrufSperreAnwenden() {
  const an = abrufGesperrt();
  for (const k of document.querySelectorAll("#abrufen, #abrufen-alle, [data-abrufen]")) k.disabled = an;
}

async function statusLaden() {
  // Nur die jüngste Statusabfrage zählt: eine verspätete Antwort darf einen neueren Fehler nie wieder überschreiben.
  const nr = ++zustand.statusNr;
  const lauf = statusAnwenden(nr);
  zustand.statusLauf = lauf;
  let ergebnis = await lauf;
  while (ergebnis === null) ergebnis = await zustand.statusLauf;  // überholt: das Ergebnis der jüngsten Abfrage gilt
  return ergebnis;
}

async function statusAnwenden(nr) {
  const r = await api("GET", "status");
  if (nr !== zustand.statusNr) return null;
  if (r.ok) {
    zustand.status = r.daten; bannerZeigen(r.daten); abrufstandZeigen(r.daten.abruf); updateZeigen(r.daten.update); erststartZeigen(r.daten); abschluesseZeigen(r.daten.abschluesse);
    document.body.classList.remove("ohneverbindung");
  }
  else {
    // Keine Verbindung oder Fehler: sichtbare Essenszeilen gelten nicht mehr als aktuell.
    const b = $("#banner");
    b.hidden = false; b.className = "banner fehler";
    b.textContent = (r.status === 0 ? "Keine Verbindung zu LunchLoop." : "LunchLoop kann den Stand gerade nicht laden.")
      + " Der angezeigte Stand kann veraltet sein; bitte nichts bestellen, bis es wieder klappt.";
    document.body.classList.add("ohneverbindung");
  }
  return r.ok;
}

/* Ausgänge von Aufträgen ohne Eintrag unter „Meldungen“ (nichts gesendet), deren Antwort keine Seite mehr empfangen hat, etwa weil das App-Fenster während
   des Lesens geschlossen wurde. Der Dienst hält sie vor, bis eine Seite sie gezeigt hat (Review PR #38). */
function abschluesseZeigen(liste) {
  for (const a of liste || []) {
    if (zustand.wartet.has(a.id)) continue;  // die Antwort kommt hier gleich selbst an
    // Schon als Hinweis da (etwa mit „Ansehen“ zur neuen Vorschau): nie durch den allgemeinen Text ersetzen (Review PR #38, Runde 7)
    if (document.querySelector(`#ergebnis-hinweis [data-auftrag="${CSS.escape(a.id)}"]`)) continue;
    ergebnisAnzeigen({marke: -1, id: a.id}, () => fensterOeffnen("Nichts gesendet", el("p", {klasse: "meldung schlecht", id: "abschluss-text"}, a.text),
      el("p", {klasse: "muted small"}, "Die Tage bitte bei Bedarf neu auswählen und bestätigen."),
      el("button", {klasse: "knopf", type: "button", onclick: () => $("#fenster").close()}, "Schließen")), "Eine Bestellung wurde nicht gesendet. ");
  }
}
function quittieren(id) {
  document.querySelector(`#ergebnis-hinweis [data-auftrag="${CSS.escape(id)}"]`)?.remove();
  return api("POST", "abschluesse/quittieren", {anfrage_id: id}).catch(() => {});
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
  p.replaceChildren(`Neue Version ${u.version} verfügbar. `, el("a", {href: u.adresse, target: "_blank", rel: "noopener noreferrer"}, "Zur Download-Seite"));
}

function erststartZeigen(status) {
  if (!status.erststart || zustand.erststartGezeigt) return;
  zustand.erststartGezeigt = true;  // einmal je Seitenaufruf; bis „Verstanden“ gedrückt ist, erscheint er beim nächsten Start wieder
  const f = fensterOeffnen("Bevor es losgeht",
    el("p", {}, "LunchLoop ist ein kostenloses, privates Hilfsmittel von einer Familie für andere Familien. Es gehört nicht zu Mensahaus oder MensaMax."),
    el("ul", {}, [
      "LunchLoop bestellt und bestellt ab nur in dem Umfang, den du bestätigst, und bei eingeschalteter Automatik jede Woche selbst – im Namen deines MensaMax-Kontos.",
      "Es gibt keine Gewähr. Bitte prüfe wichtige Bestellungen in MensaMax. Für Fehlbuchungen übernimmt der Entwickler keine Verantwortung.",
      "Kennwörter liegen nur im Windows-Anmeldespeicher dieses PCs. LunchLoop spricht nur mit Mensahaus und fragt einmal am Tag bei GitHub nach einer neuen Version; sonst gehen keine Daten weg.",
      "Frage bitte vorher bei deiner Kita oder deinem Träger nach, ob automatisches Bestellen in Ordnung ist.",
    ].map((t) => el("li", {}, t))),
    el("div", {klasse: "zeile"}, el("button", {klasse: "knopf haupt", type: "button", id: "erststart-ok", onclick: async () => {
      const r = await api("POST", "erststart", {});
      if (r.ok) { zustand.status.erststart = false; f.close(); }
    }}, "Verstanden")));
}

/* --- Fenster ------------------------------------------------------------------------------------------------------ */
function fensterOeffnen(titel, ...inhalt) {
  const f = $("#fenster");
  zustand.dialogNr += 1;
  f.oncancel = null;
  f.replaceChildren(el("div", {klasse: "kopf"}, el("h2", {id: "fenster-titel"}, titel),
    el("button", {klasse: "schliessen", type: "button", "aria-label": "Fenster schließen", onclick: () => f.requestClose()}, "×")), ...inhalt.flat().filter((t) => t != null && t !== false));  // leere Teile (z. B. eine leere Ergebnisliste) nie als Text „null“
  if (!f.open) f.showModal();
  return f;
}

/* --- Essen: Woche, Übersicht und Bestellen ------------------------------------------------------------------------ */
/* Oben eine Woche als Tafel (Tage als Zeilen, Kinder als Spalten), darunter die Übersicht der nächsten Wochen und der Weg zum Bestellen
   im Voraus. Die Leiste unten bestellt oder bestellt ab und führt immer zuerst zur Vorschau. */
const SYMBOLE = {
  schloss: "M5 11h14v9H5zM8 11V8a4 4 0 0 1 8 0v3", schliessen: "M6 6l12 12M18 6L6 18", ausserhalb: "M14 4h6v6M20 4l-8 8M10 6H5v13h13v-5",
  zurueck: "M15 6l-6 6 6 6", weiter: "M9 6l6 6-6 6", abrufen: "M20 11a8 8 0 1 0-2.3 5.7M20 5v6h-6",
  kalender: "M4 6h16v14H4zM4 10h16M8 3v4M16 3v4", haken: "M5 12.5l4.5 4.5L19 7.5", frage: "M9.5 9a2.5 2.5 0 1 1 3.5 2.3c-.7.3-1 .9-1 1.7M12 17h.01",
  kreis: "M12 5a7 7 0 1 0 0 14a7 7 0 1 0 0-14", strich: "M7 12h10", essen: "M4 3v7a3 3 0 0 0 6 0V3M7 3v18M17 3c-2 2-3 4-3 7s1 3 3 3v8",
  runter: "M6 9l6 6 6-6", uhr: "M12 4a8 8 0 1 0 0 16a8 8 0 1 0 0-16M12 8v4l3 2", hinweis: "M12 3a9 9 0 1 0 0 18a9 9 0 1 0 0-18M12 11v5M12 8h.01",
};
const STATUS_SYMBOL = {bestellt: "haken", nicht_bestellt: "kreis", unbekannt: "frage", kein_angebot: "strich", abbestellt: "kreis", nicht_bestellbar: "schloss"};
function symbol(name) {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("viewBox", "0 0 24 24"); svg.setAttribute("aria-hidden", "true"); svg.setAttribute("class", "symbol");
  const pfad = document.createElementNS("http://www.w3.org/2000/svg", "path");
  pfad.setAttribute("d", SYMBOLE[name]);
  svg.append(pfad);
  return svg;
}
function statusMarke(status) {
  return el("span", {klasse: "status " + status}, symbol(STATUS_SYMBOL[status] || "kreis"), el("span", {klasse: "status-text"}, STATUS_TEXT[status] || status));
}
function statusSetzen(knoten, status) {
  knoten.className = "status " + status;
  knoten.replaceChildren(symbol(STATUS_SYMBOL[status] || "kreis"), el("span", {klasse: "status-text"}, STATUS_TEXT[status] || status));
}
function heuteIso() { return (zustand.status && zustand.status.jetzt || "").slice(0, 10); }
function isoPlus(iso, tage) { const [j, m, t] = iso.split("-").map(Number); return new Date(Date.UTC(j, m - 1, t + tage)).toISOString().slice(0, 10); }
function kalenderwoche(iso) {
  const [j, m, t] = iso.split("-").map(Number);
  const d = new Date(Date.UTC(j, m - 1, t));
  d.setUTCDate(d.getUTCDate() + 4 - (d.getUTCDay() || 7));
  return Math.ceil(((d - Date.UTC(d.getUTCFullYear(), 0, 1)) / 86400000 + 1) / 7);
}
function datumLang(iso) { return new Date(iso + "T12:00:00").toLocaleDateString("de-DE", {day: "numeric", month: "long"}); }
function wochenName(montag) {
  const diff = Math.round(kalendertage(new Date(isoPlus(heuteIso(), -((new Date(heuteIso() + "T12:00:00").getDay() + 6) % 7)) + "T12:00:00"), new Date(montag + "T12:00:00")) / 7);
  return {0: "Diese Woche", 1: "Nächste Woche", 2: "Übernächste Woche", [-1]: "Letzte Woche"}[diff] || "KW " + kalenderwoche(montag);
}
/* Sichtbar und wählbar ist ein Tag ab heute, an einem gewählten Wochentag des Kindes oder schon bestellt (wie bisher). */
function tagSichtbar(t) { return t.datum >= heuteIso() && (t.gewaehlt || t.status === "bestellt"); }
/* Menü je Tag: Die Wahl in der Wochenansicht gilt nur für diesen noch nicht bestellten Tag (Schlüssel „kind|datum“). Anzeige und Preis folgen ihr;
   ohne Wahl gilt das Standardmenü des Kindes. Ein bestellter Tag zeigt das Menü, das MensaMax beim Lesen als bestellt meldet. */
function gewaehltesMenue(kindId, t) {
  const name = zustand.menueTag[kindId + "|" + t.datum];
  return name && (t.status === "nicht_bestellt" || t.status === "kein_angebot") ? (t.angebote || []).find((a) => a.menue === name) || null : null;
}
/* Fehlt das Standardmenü an einem Tag („Kein Angebot“), bietet MensaMax aber andere an, macht die Wahl eines davon den Tag bestellbar. */
function statusEff(kindId, t) { return t.status === "kein_angebot" && gewaehltesMenue(kindId, t) ? "nicht_bestellt" : t.status; }
function tagAnzeige(kindId, t) {
  const a = gewaehltesMenue(kindId, t);
  if (a) return {gericht: a.gericht || "", preis_cent: a.preis_cent, menue: a.menue};
  return {gericht: t.keine_ausgabe || t.gericht || "", preis_cent: t.preis_cent, menue: null};
}
/* Das bestellte Menü nur nennen, wenn es vom Standardmenü des Kindes abweicht (sonst wäre es überall dieselbe Wiederholung). */
function bestelltesMenue(kind, t) {
  return t.status === "bestellt" && t.bestellt_menue && t.bestellt_menue !== menueDe(kind.id) ? t.bestellt_menue : "";
}
function menueHinweisLoeschen(schluessel) {
  delete zustand.menueVerfallen[schluessel];
  document.querySelectorAll("[data-menue-verfallen]").forEach(p => { if (p.dataset.menueVerfallen === schluessel) p.remove(); });
}
function menueWaehlbar(kind, t) {
  if (!tagSichtbar(t) || t.frist_bestellen_vorbei) return false;
  const n = (t.angebote || []).length;
  return t.status === "kein_angebot" ? n > 0 : t.status === "nicht_bestellt" && n > 1;
}
function preiseMerken(kinder) {
  zustand.preise = zustand.preise || {};
  for (const k of kinder) for (const t of k.tage) {
    const s = k.id + "|" + t.datum;
    if (s in zustand.menueTag && !gewaehltesMenue(k.id, t)) {
      // Das gewählte Menü gibt es nicht mehr (anderer Abruf, Tag inzwischen bestellt): Wahl und Häkchen entfallen, und der Grund steht in der Woche –
      // sonst würde eine gesammelte Bestellung still das Standardmenü bestellen.
      zustand.menueVerfallen[s] = `${k.name}, ${datumKurz(t.datum)}: „${zustand.menueTag[s]}“ ist nicht mehr bestellbar (${["nicht_bestellt", "kein_angebot"].includes(t.status) ? "wird nicht mehr angeboten" : "der Tag hat sich geändert"}). Der Tag ist abgewählt.`;
      delete zustand.menueTag[s];
      zustand.auswahl.delete(s);
    }
    zustand.preise[s] = {preis: tagAnzeige(k.id, t).preis_cent, status: statusEff(k.id, t), lesbar: ungelesenBestellbar(t), frist: !!t.frist_bestellen_vorbei, keine_ausgabe: t.keine_ausgabe || null};
  }
}

/* Eine Woche im Detail, darunter die Übersicht der nächsten Wochen und der Weg zum Bestellen im Voraus. Die Leiste unten bestellt oder
   bestellt ab, was angehakt ist; ohne Haken meint sie die offenen bzw. bestellten Tage der angezeigten Woche. Beides öffnet zuerst die Vorschau. */
function montagVon(iso) { const d = new Date(iso + "T12:00:00"); return isoPlus(iso, -((d.getDay() + 6) % 7)); }
function datumKnapp(iso) { return new Date(iso + "T12:00:00").toLocaleDateString("de-DE", {day: "2-digit", month: "2-digit"}); }
/* Zeitraum der Ansicht: 1, 2, 4, 8 oder 12 Wochen ab dem angezeigten Montag, oder ein eigener Zeitraum (zustand.eigen: Kalender, höchstens 12 Wochen;
   Tage außerhalb von Beginn und Ende bleiben ausgeblendet). Die Übersicht liest immer ein Fenster von 12 Wochen, das den ganzen Zeitraum enthält:
   ab dieser Woche, solange der Zeitraum darin liegt, sonst ab dem angezeigten Montag. */
const SPANNEN = [1, 2, 4, 8, 12];
const WOCHEN_MAX = 12;
const UEBERSICHT_WOCHEN = 12;
const KUERZEL_TAG = ["so", "mo", "di", "mi", "do", "fr", "sa"];
function fensterWochen() { return Math.max(UEBERSICHT_WOCHEN, zustand.spanne); }
function bereichBis(montag) { return isoPlus(montag, 7 * zustand.spanne - 1); }
function fensterVon() {
  const heute = montagVon(heuteIso()), von = zustand.von || heute;
  if (zustand.fensterVon) return zustand.fensterVon;  // ein gewählter Zeitraum hält sein Fenster fest, bis man aus ihm herausblättert
  return von >= heute && isoPlus(von, 7 * (zustand.spanne - 1)) <= isoPlus(heute, 7 * (zustand.wochen - 1)) ? heute : von;
}
function uebersichtPfad() { return `uebersicht?wochen=${zustand.wochen}&von=${fensterVon()}`; }
/* Zwischen dem Wechsel von Zeitraum oder Woche und dem Neuaufbau der Tafel zeigen Beschriftung und Zellen noch den alten Stand: Aktionen warten, bis der neue Zeitraum geladen ist. */
function zeitraumLaedt() {
  zustand.laedt = true;
  abrufSperreAnwenden();  // auch die Abrufknöpfe warten: sie würden sonst eine andere Woche lesen, als noch angezeigt wird
  for (const id of ["aktion", "aktion-menue"]) { const k = document.getElementById(id); if (k) k.disabled = true; }
  sammelnSperren(true);  // auch die Gruppenkästchen warten auf den neuen Zeitraum
}
function wocheSetzen(montag) {
  zeitraumLaedt();
  zustand.eigen = null;  // Blättern verlässt einen eigenen Zeitraum, die Länge bleibt
  zustand.von = montag;
  if (zustand.fensterVon && (montag < zustand.fensterVon || isoPlus(montag, 7 * (zustand.spanne - 1)) > isoPlus(zustand.fensterVon, 7 * (zustand.wochen - 1)))) { zustand.fensterVon = null; zustand.wochen = fensterWochen(); }
  neuLaden();
}
async function spanneSetzen(wochen) {
  zeitraumLaedt();
  const imFeld = !!(document.activeElement && document.activeElement.closest && document.activeElement.closest("#zeitraum-wahl"));
  zustand.eigen = null;
  zustand.spanne = wochen;
  zustand.fensterVon = null;
  zustand.wochen = fensterWochen();
  await neuLaden();
  // Die Tafel wird neu aufgebaut: Wer mit den Pfeiltasten in der Zeitraumwahl war, bleibt dort (sonst wäre der Fokus am Seitenkopf verloren).
  const fokus = document.activeElement;
  if (imFeld && (!fokus || fokus === document.body)) document.querySelector(`#zeitraum-wahl input[value="${wochen}"]`)?.focus();
}
function kindAktiv(kindId) { return !zustand.kinderAus.has(kindId); }
/* Ausgeblendet ist ein Tag durch einen abgewählten Wochentag oder durch einen eigenen Zeitraum, der ihn nicht enthält. */
function wochentagAus(datum) {
  return zustand.wochentageAus.has(KUERZEL_TAG[new Date(datum + "T12:00:00").getDay()]) || (!!zustand.eigen && (datum < zustand.eigen.von || datum > zustand.eigen.bis));
}
/* Tage hinter der Grenze von MensaMax (laufende Woche plus zwölf Wochen) und Tage einer Woche, die das Portal heute als „nicht verfügbar“ meldet, sind weder
   unbekannt noch lesbar, sondern „Noch nicht bestellbar“. Die Ansicht rechnet das beim Laden um (der Dienst liefert dafür „unbekannt“). */
function uebersichtNormalisieren(u) {
  const grenze = zustand.status && zustand.status.abrufbar_bis;
  for (const k of u.kinder) for (const t of k.tage) {
    if (t.status === "unbekannt" && (t.portal_fehlt || (grenze && montagVon(t.datum) > grenze))) t.status = "nicht_bestellbar";
  }
  return u;
}
/* Ein Tag ohne gültigen Stand, den MensaMax zeigen kann (noch nicht gelesen, zuletzt nicht lesbar oder zu alt): Er lässt sich direkt bestellen,
   LunchLoop liest ihn dann zuerst. Nicht dazu gehören Tage hinter der Grenze von MensaMax (laufende Woche plus zwölf Wochen), Tage, die das Portal
   nicht anbietet, und Tage nach Ablauf der Bestellfrist: Dort bliebe das Lesen vergeblich. */
function ungelesenBestellbar(t) {
  const grenze = zustand.status && zustand.status.abrufbar_bis;
  return !!t && t.status === "unbekannt" && !t.portal_fehlt && !t.frist_bestellen_vorbei && !!grenze && t.datum >= heuteIso() && montagVon(t.datum) <= grenze;
}
/* Ob ein gewählter Tag beim Bestellen noch gelesen werden kann. Auch für gewählte Tage, die inzwischen außerhalb des geladenen Zwölf-Wochen-Fensters liegen:
   Dann gilt, was beim Laden gemerkt wurde (zustand.preise), sonst fielen sie still aus Leiste und Vorschau. */
function ungelesenLesbar(schluessel) {
  const t = tagZu(schluessel);
  if (t) return ungelesenBestellbar(t);
  const p = (zustand.preise || {})[schluessel];
  return !!p && p.status === "unbekannt" && p.lesbar === true;
}
/* Der Tag zu einem Auswahlschlüssel „kind|datum“ aus dem aktuellen Stand. */
function tagZu(schluessel) {
  const [id, datum] = schluessel.split("|");
  const k = ((zustand.uebersicht || {}).kinder || []).find((x) => x.id === id);
  return k ? k.tage.find((x) => x.datum === datum) || null : null;
}
/* Anhaken lässt sich ein Tag nur, wenn eine Aktion möglich ist: bestellen (noch nicht bestellt, oder noch nicht gelesen) oder abbestellen (bestellt), jeweils vor Ablauf der Frist. */
function waehlbar(t, kind) {
  if (!t || !tagSichtbar(t)) return false;
  const status = kind ? statusEff(kind.id, t) : t.status;
  if (status === "nicht_bestellt") return !t.frist_bestellen_vorbei;
  if (status === "bestellt") return !t.frist_abbestellen_vorbei;
  if (status === "unbekannt" && !!kind && ungelesenBestellbar(t)) return true;
  return status === "unbekannt" && !!kind && zustand.auswahl.has(kind.id + "|" + t.datum);  // noch nicht gelesene Woche (Im Voraus): gewählte Tage lassen sich einzeln abwählen
}
function fristVorbei(t) { return (t.status === "nicht_bestellt" && t.frist_bestellen_vorbei) || (t.status === "bestellt" && t.frist_abbestellen_vorbei); }

async function ansichtWoche(ziel) {
  const nr = ++zustand.zeilenNr;  // gemeinsame Nummerierung mit statusZeilenAktualisieren: nur die jüngste Antwort zählt
  zustand.von = zustand.von ? montagVon(zustand.von) : montagVon(heuteIso());
  const r = await api("GET", uebersichtPfad());
  if (nr !== zustand.zeilenNr) return ansichtWoche(ziel);  // eine jüngere Abfrage hat begonnen: neu lesen statt Älteres zu zeigen
  zustand.laedt = false;
  if (!r.ok) {
    if (r.status === 400) { zustand.von = null; zustand.fensterVon = null; zustand.spanne = 1; zustand.wochen = UEBERSICHT_WOCHEN; zustand.eigen = null; }  // ein abgelehnter Start bleibt nicht gespeichert
    ziel.replaceChildren(el("p", {klasse: "meldung schlecht"}, r.daten.fehler), el("button", {klasse: "knopf", type: "button", onclick: () => neuLaden()}, "Erneut laden"));
    return;
  }
  const u = uebersichtNormalisieren(r.daten);
  zustand.unbekannt = false;  // gültiger Stand: die Aktionsleiste rechnet wieder
  preiseMerken(u.kinder);
  zustand.uebersicht = u;
  const kopf = el("div", {klasse: "seitenkopf"},
    el("h1", {}, "Essen"),
    el("div", {klasse: "seitenkopf-rechts"},
      el("span", {id: "abrufstand", klasse: "muted small", role: "status"}, abrufstandText(zustand.status && zustand.status.abruf)),
      el("button", {klasse: "knopf symbolknopf", type: "button", id: "abrufen", "aria-label": "MensaMax für den angezeigten Zeitraum abrufen", title: "Jetzt bei MensaMax nachsehen (angezeigter Zeitraum)", onclick: () => abrufen()}, symbol("abrufen"))));
  if (!u.kinder.length) {
    ziel.replaceChildren(kopf, el("p", {klasse: "meldung", id: "wochenleer"}, "Noch kein Kind angelegt. Bitte unter „Kinder“ ein MensaMax-Konto eintragen."));
    return;
  }
  ziel.replaceChildren(kopf, aufgabenListe(u), wochenKarte(u.kinder, zustand.von), uebersichtLeiste(u, zustand.von));
  auswahlAktualisieren();
  if (document.body.classList.contains("ohneverbindung")) zeilenUnbekannt();  // Fehlerbanner aktiv: nie „Nicht bestellt“ aufbauen
}

/* Welche Tage der Zeitraum zeigt: sichtbare Tage der nicht ausgeblendeten Wochentage. */
/* Bedienbar ist eine Zelle nur, wenn das Kind gewählt ist und eine Aktion möglich ist; sonst zeigt die Tafel sie nur an. */
function zelleBedienbar(kind, t) { return kindAktiv(kind.id) && waehlbar(t, kind); }
function tageImBereich(kinder, montag) {
  const alle = Array.from({length: 7 * zustand.spanne}, (_, i) => isoPlus(montag, i));
  return alle.filter((d) => !wochentagAus(d) && kinder.some((k) => { const t = k.tage.find((x) => x.datum === d); return t && tagSichtbar(t); }));
}

/* Kästchen für eine Gruppe von Zellen (alle, ein Kind, eine Woche, ein Tag): angehakt, wenn alle wählbaren Zellen der Gruppe gewählt sind,
   „teils“, wenn nur einige. Ein Klick wählt die ganze Gruppe oder hebt sie auf. Zellen ausgewählter Kinder zählen nur, wenn sie ein Kästchen haben. */
function zellenImBereich(passt) {
  return [...document.querySelectorAll("#wochenkarte [data-zeile]")].filter((z) => {
    if (!z.querySelector("input") || z.dataset.aus) return false;
    const [id, datum] = z.dataset.zeile.split("|");
    const kind = (zustand.kinder || []).find((k) => k.id === id), t = kind && kind.tage.find((x) => x.datum === datum);
    return !!t && passt(id, datum);
  });
}
function gruppenKasten(passt, beschriftung) {
  const kasten = el("input", {type: "checkbox", klasse: "gruppenkasten", "aria-label": beschriftung, onchange: () => gruppeUmschalten(passt)});
  kasten._passt = passt;
  return el("label", {klasse: "gruppenwahl"}, kasten);  // das Label vergrößert die Berührungsfläche auf 44 px, ohne die Zeile höher zu machen
}
function gruppeUmschalten(passt) {
  if (zustand.unbekannt || zustand.laedt) return;  // ohne gültigen Stand oder vor dem Laden des Zeitraums wählt kein Sammelkästchen etwas aus zwischengespeicherten Werten
  const zellen = zellenImBereich(passt);
  const alle = zellen.length > 0 && zellen.every((z) => zustand.auswahl.has(z.dataset.zeile));
  for (const z of zellen) {
    const schluessel = z.dataset.zeile;
    if (alle) { zustand.auswahl.delete(schluessel); continue; }
    zustand.auswahl.add(schluessel);
    const kind = (zustand.kinder || []).find((k) => k.id === schluessel.split("|")[0]);
    if (kind) auswahlMerken(kind);
    menueHinweisLoeschen(schluessel);
  }
  auswahlAktualisieren();
}
function gruppeAnzeigen(kasten) {
  const zellen = zellenImBereich(kasten._passt);
  const gewaehlt = zellen.filter((z) => zustand.auswahl.has(z.dataset.zeile)).length;
  kasten.disabled = zellen.length === 0;
  kasten.closest(".gruppenwahl").classList.toggle("leer", kasten.disabled);  // nichts wählbar (z. B. „Nur offene“ bei einem Kind ohne offene Tage): das Kästchen verschwindet statt tot zu wirken, der Platz bleibt
  kasten.checked = zellen.length > 0 && gewaehlt === zellen.length;
  kasten.indeterminate = gewaehlt > 0 && gewaehlt < zellen.length;
}
function kindUmschalten(kind, aktiv) {
  if (aktiv) zustand.kinderAus.delete(kind.id);
  else {
    if ((zustand.kinder || []).filter((k) => kindAktiv(k.id)).length <= 1) return;  // mindestens ein Kind bleibt gewählt
    zustand.kinderAus.add(kind.id);
    zustand.auswahl = new Set([...zustand.auswahl].filter((s) => s.split("|")[0] !== kind.id));  // ein abgewähltes Kind wird nie mitbestellt
  }
  wocheNeuZeichnen();
  document.querySelector(`[data-kind-chip="${CSS.escape(kind.id)}"]`)?.focus();
}

/* Zahl der Tage je Status in einer Woche (gewählte Kinder und Wochentage) als Text für die Wochenzeile. */
function wochenZaehlung(kinder, m) {
  const zahl = (status) => kinder.filter((k) => kindAktiv(k.id)).flatMap((k) => k.tage.filter((t) => t.datum >= m && t.datum <= isoPlus(m, 6) && tagSichtbar(t) && !wochentagAus(t.datum) && statusEff(k.id, t) === status)).length;
  return [[zahl("nicht_bestellt"), "offen"], [zahl("bestellt"), "bestellt"], [zahl("unbekannt"), "unbekannt"], [zahl("nicht_bestellbar"), "noch nicht bestellbar"]].filter(([n]) => n).map(([n, t]) => `${n} ${t}`).join(" · ");
}

/* Der Zeitraum: Tage als Zeilen, Kinder als Spalten, bei mehreren Wochen mit einer Zeile je Woche. Ein Tag erscheint, wenn er für mindestens
   ein Kind sichtbar ist. Oben im selben Rahmen: blättern, Kinder, Zeitraum, Wochentage, Auswahl und die Knöpfe zum Bestellen. */
function wochenKarte(kinder, montag) {
  zustand.kinder = kinder;
  for (const id of [...zustand.kinderAus]) if (!kinder.some((k) => k.id === id)) zustand.kinderAus.delete(id);  // entfernte Kinder fallen aus der Wahl
  if (kinder.length && kinder.every((k) => zustand.kinderAus.has(k.id))) zustand.kinderAus.clear();  // mindestens ein Kind bleibt gewählt
  const mehrere = zustand.spanne > 1;
  const eintrag = (kind, datum) => kind.tage.find((t) => t.datum === datum);
  const zeilen = tageImBereich(kinder, montag);
  const bis = isoPlus(montag, 7 * zustand.spanne - 3);  // Freitag der letzten Woche
  const schritt = 7 * zustand.spanne;
  const wochenText = zustand.spanne === 1 ? "Woche" : `${zustand.spanne} Wochen`;
  const name = mehrere ? `KW ${kalenderwoche(montag)}–${kalenderwoche(isoPlus(montag, schritt - 7))}` : wochenName(montag);
  const mehrKinder = kinder.length > 1;
  const kopf = el("tr", {}, el("th", {scope: "col", klasse: "tagspalte"}, el("div", {klasse: "spaltenkopf"}, gruppenKasten(() => true, "Alle angezeigten Tage wählen"), "Tag")),
    kinder.map((k, i) => el("th", {scope: "col", klasse: kindAktiv(k.id) ? "" : "aus"},
      el("div", {klasse: "spaltenkopf"}, mehrKinder ? gruppenKasten((id) => id === k.id, `${k.name}: alle Tage wählen`) : null,
        el("span", {klasse: "kuerzel farbe-" + (i % 4), "aria-hidden": "true"}, k.name.slice(0, 1).toUpperCase()), el("span", {klasse: "kindname"}, k.name)),
      el("span", {klasse: "muted small guthaben", "data-guthaben": k.id, title: guthabenStand(k)}, guthabenText(k)),
      new Set(kinder.map((x) => x.menue)).size > 1 ? el("span", {klasse: "muted small menue-kopf", "data-menue-kopf": k.id}, k.menue) : null)));  // nur, wenn die Kinder verschiedene Menüs haben
  const tagZeile = (datum) => {
    const gerichte = kinder.map((k) => { const t = eintrag(k, datum); if (!t || !tagSichtbar(t)) return null; const a = tagAnzeige(k.id, t); return a.gericht + "|" + (a.preis_cent ?? ""); }).filter((g) => g !== null);
    const gleich = new Set(gerichte).size <= 1;
    const erstes = kinder.map((k) => ({kindId: k.id, t: eintrag(k, datum)})).find((x) => x.t && tagSichtbar(x.t));
    return el("tr", {klasse: gleich ? "gleich" : ""},
      el("th", {scope: "row", klasse: "tagkopf"},
        el("div", {klasse: "tagzeile"}, mehrKinder ? gruppenKasten((id, d) => d === datum, `${datumKurz(datum)}: alle Kinder wählen`) : null, el("span", {klasse: "datum"}, datumKurz(datum))),
        gleich && erstes ? el("span", {klasse: "gericht-zeile muted small"}, [tagAnzeige(erstes.kindId, erstes.t).gericht, tagAnzeige(erstes.kindId, erstes.t).preis_cent != null ? " · " + euro(tagAnzeige(erstes.kindId, erstes.t).preis_cent) : ""].join("")) : null),
      kinder.map((kind, i) => {
        const t = eintrag(kind, datum);
        if (!t || !tagSichtbar(t)) return el("td", {klasse: "zelle leer"}, el("span", {klasse: "muted small"}, "–"), el("span", {klasse: "nur-vorlesen"}, "kein Kita-Tag"));
        const schluessel = kind.id + "|" + datum;
        const anzeige = tagAnzeige(kind.id, t);
        const aktiv = kindAktiv(kind.id);
        const gericht = el("span", {klasse: "gericht-zelle small muted"}, el("span", {klasse: "gericht"}, anzeige.gericht), el("span", {klasse: "preis"}, anzeige.preis_cent != null ? " · " + euro(anzeige.preis_cent) : ""));
        const bestellt = bestelltesMenue(kind, t) ? el("span", {klasse: "menue-bestellt small", "data-menue-bestellt": schluessel}, "Menü: " + bestelltesMenue(kind, t)) : null;
        const kuerzel = el("span", {klasse: "kuerzel zellkind farbe-" + (i % 4), "aria-hidden": "true"}, kind.name.slice(0, 1).toUpperCase());
        if (!aktiv || !waehlbar(t, kind)) {  // nicht gewähltes Kind oder keine Aktion möglich: nur ansehen
          const inhalt = el("div", {klasse: "zellinhalt"}, el("div", {klasse: "tag-wahl"}, kuerzel, statusMarke(t.status),
            aktiv && fristVorbei(t) ? el("span", {klasse: "frist small muted", title: "Die Frist der Kita ist vorbei"}, symbol("schloss"), "Frist vorbei") : null), gericht, bestellt);
          const fest = el("td", {klasse: "zelle fest" + (aktiv ? "" : " aus"), "data-zeile": schluessel, "data-aus": aktiv ? null : "1", "data-status": t.status, "data-angebote": JSON.stringify(t.angebote || [])}, inhalt);
          if (aktiv && menueWaehlbar(kind, t)) inhalt.append(menueWahlFeld(kind, t));  // „Kein Angebot“ im Standardmenü, aber andere Menüs: Wahl macht den Tag bestellbar
          return fest;
        }
        const box = el("input", {type: "checkbox", id: "w-" + schluessel, checked: zustand.auswahl.has(schluessel),
          "aria-label": `${kind.name} ${datumKurz(datum)}` + (t.status === "bestellt" ? ", bestellt: zum Abbestellen wählen" : ""), onchange: (e) => {
            if (e.target.checked) { zustand.auswahl.add(schluessel); auswahlMerken(kind); menueHinweisLoeschen(schluessel); } else zustand.auswahl.delete(schluessel);
            auswahlAktualisieren();
          }});
        const inhalt = el("div", {klasse: "zellinhalt"}, el("label", {klasse: "tag-wahl"}, box, kuerzel, statusMarke(statusEff(kind.id, t))), gericht, bestellt);
        const zelle = el("td", {klasse: "zelle", "data-zeile": schluessel, "data-status": statusEff(kind.id, t), "data-angebote": JSON.stringify(t.angebote || [])}, inhalt);
        if (menueWaehlbar(kind, t)) inhalt.append(menueWahlFeld(kind, t));
        return zelle;
      }));
  };
  const koerper = [];
  let woche = null;
  for (const datum of zeilen) {
    const m = montagVon(datum);
    if (mehrere && m !== woche) {
      woche = m;
      const inWoche = (d) => d >= m && d <= isoPlus(m, 6);
      const zaehlung = wochenZaehlung(kinder, m);
      koerper.push(el("tr", {klasse: "wochenzeile", "data-woche": m}, el("th", {scope: "colgroup", colspan: 1 + kinder.length},
        el("div", {klasse: "wochenkopf"}, gruppenKasten((id, d) => inWoche(d), `KW ${kalenderwoche(m)}: alle Tage wählen`), el("strong", {}, "KW " + kalenderwoche(m)),
          el("span", {klasse: "muted small"}, `${datumKnapp(m)} bis ${datumKnapp(isoPlus(m, 4))}`), el("span", {klasse: "muted small", "data-zaehlung": m}, zaehlung ? "· " + zaehlung : "")))));
    }
    koerper.push(tagZeile(datum));
  }
  const kinderWahl = mehrKinder ? el("div", {klasse: "chips filter", role: "group", "aria-label": "Bestellen für"}, el("span", {klasse: "chips-titel", "aria-hidden": "true"}, "Bestellen für"),
    kinder.map((k) => el("label", {klasse: "chip"}, el("input", {type: "checkbox", checked: kindAktiv(k.id), "data-kind-chip": k.id,
      disabled: kindAktiv(k.id) && kinder.filter((x) => kindAktiv(x.id)).length <= 1, onchange: (e) => kindUmschalten(k, e.target.checked)}), k.name))) : null;
  const eigen = zustand.eigen;
  const spannenWahl = el("div", {klasse: "chips filter", id: "zeitraum-wahl", role: "radiogroup", "aria-label": "Zeitraum"}, el("span", {klasse: "chips-titel", "aria-hidden": "true"}, "Zeitraum"),
    (SPANNEN.includes(zustand.spanne) || eigen ? SPANNEN : [...SPANNEN, zustand.spanne].sort((x, y) => x - y)).map((n) => el("label", {klasse: "chip"},
      el("input", {type: "radio", name: "spanne", value: String(n), checked: !eigen && n === zustand.spanne, onchange: () => spanneSetzen(n)}), n === 1 ? "1 Woche" : `${n} Wochen`)),
    el("button", {klasse: "chip kal-knopf" + (eigen ? " aktiv" : ""), type: "button", id: "eigener-zeitraum", "aria-haspopup": "dialog", "aria-pressed": eigen ? "true" : "false",
      onclick: kalenderOeffnen}, symbol("kalender"), eigen ? `Eigener Zeitraum: ${datumKnapp(eigen.von)}–${datumKnapp(eigen.bis)}` : "Eigener Zeitraum …"));
  const tageWahl = el("div", {klasse: "chips filter", role: "group", "aria-label": "Wochentage"}, el("span", {klasse: "chips-titel", "aria-hidden": "true"}, "Wochentage"),
    WOCHENTAGE_ALLE.filter(([kz]) => WOCHENTAGE.some(([w]) => w === kz) || kinder.some((k) => k.tage.some((t) => tagSichtbar(t) && KUERZEL_TAG[new Date(t.datum + "T12:00:00").getDay()] === kz)))
      .map(([kz, text]) => el("label", {klasse: "chip"}, el("input", {type: "checkbox", checked: !zustand.wochentageAus.has(kz), "data-wochentag": kz,
        onchange: (e) => { if (e.target.checked) zustand.wochentageAus.delete(kz); else zustand.wochentageAus.add(kz); wocheNeuZeichnen(); document.querySelector(`[data-wochentag="${kz}"]`)?.focus(); }}), text)));
  return el("section", {klasse: "woche karte", id: "wochenkarte", "aria-label": `${name}, ${datumKurz(montag)} bis ${datumKurz(bis)}`},
    el("div", {klasse: "woche-kopf"},
      el("div", {klasse: "wochenwahl", role: "group", "aria-label": "Angezeigter Zeitraum"},
        el("button", {type: "button", "aria-label": mehrere ? `${wochenText} zurück` : "Eine Woche zurück", title: mehrere ? `${wochenText} zurück` : "Eine Woche zurück", onclick: () => wocheSetzen(isoPlus(montag, -schritt))}, symbol("zurueck")),
        el("div", {klasse: "wochenwahl-mitte"}, el("strong", {}, name), el("span", {}, zustand.eigen ? `${datumKnapp(zustand.eigen.von)} bis ${datumKnapp(zustand.eigen.bis)}` : mehrere ? `${datumKnapp(montag)} bis ${datumKnapp(bis)}` : `KW ${kalenderwoche(montag)} · ${datumKnapp(montag)} bis ${datumKnapp(bis)}`)),
        el("button", {type: "button", "aria-label": mehrere ? `${wochenText} weiter` : "Eine Woche weiter", title: mehrere ? `${wochenText} weiter` : "Eine Woche weiter", onclick: () => wocheSetzen(isoPlus(montag, schritt))}, symbol("weiter"))),
      el("button", {klasse: "knopf leise", type: "button", title: "Zur aktuellen Woche", onclick: () => { zeitraumLaedt(); zustand.eigen = null; zustand.von = null; zustand.fensterVon = null; zustand.wochen = fensterWochen(); neuLaden(); }}, "Heute"),
      kinderWahl),
    el("div", {klasse: "filterzeile"}, spannenWahl, tageWahl),
    el("div", {klasse: "aktionen"}, auswahlLeiste(kinder)),
    Object.entries(zustand.menueVerfallen).filter(([k]) => k.split("|")[1] >= montag && k.split("|")[1] <= bereichBis(montag))
      .map(([k, text]) => el("p", {klasse: "meldung schlecht", role: "status", "data-menue-verfallen": k}, text)),
    zeilen.length ? el("div", {klasse: "tafel-rahmen" + (mehrere ? " lang" : "")}, el("table", {klasse: "tafel"}, el("thead", {}, kopf), el("tbody", {}, koerper)))
      : el("p", {klasse: "muted tafel-leer"}, zustand.spanne === 1 ? "Keine Kita-Tage mehr in dieser Woche." : "Keine Kita-Tage im Zeitraum (mit diesen Einstellungen)."));
}

/* Die Woche aus dem gemerkten Stand neu aufbauen (nach einer Menüwahl): Häkchen, Gerichte, Status und Preise folgen so immer der Wahl. */
function wocheNeuZeichnen(fokus) {
  const alt = $("#wochenkarte");
  if (!alt || !zustand.uebersicht) return;
  preiseMerken(zustand.uebersicht.kinder);
  alt.replaceWith(wochenKarte(zustand.uebersicht.kinder, zustand.von));
  auswahlAktualisieren();
  if (document.body.classList.contains("ohneverbindung") || zustand.unbekannt) zeilenUnbekannt();  // Fehlerbanner oder fehlgeschlagener Abgleich: nie „Nicht bestellt“ aus altem Stand aufbauen
  if (fokus) document.querySelector(`[data-menue-wahl="${CSS.escape(fokus)}"]`)?.focus();
}

/* Menü dieses einen Tages wählen: eine Schaltfläche mit dem Menünamen öffnet das Fenster mit der Liste (Menü, Gericht, Preis). Die Wahl kreuzt den
   Tag an. Das Fenster liest die Angebote beim Öffnen aus dem zuletzt gelesenen Stand, nicht aus dem Stand beim Aufbau der Zelle. */
function menueWahlFeld(kind, t0) {
  const s = kind.id + "|" + t0.datum;
  const aktuell = () => (zustand.uebersicht?.kinder.find((k) => k.id === kind.id)?.tage.find((x) => x.datum === t0.datum)) || t0;
  const name = () => tagAnzeige(kind.id, aktuell()).menue || (aktuell().status === "kein_angebot" ? "Menü wählen" : menueDe(kind.id) || "");
  const beschriftung = () => `Menü für ${kind.name}, ${datumKurz(t0.datum)} wählen, jetzt ${name()}`;
  const waehlen = (menue) => {
    const t = aktuell();
    menueHinweisLoeschen(s);
    if (menue === menueDe(kind.id) && t.status !== "kein_angebot") delete zustand.menueTag[s]; else zustand.menueTag[s] = menue;
    if (menue !== menueDe(kind.id) || t.status === "kein_angebot") { zustand.auswahl.add(s); auswahlMerken(kind); }  // eine Menüwahl meint: genau diesen Tag bestellen
    $("#fenster").close();
    wocheNeuZeichnen(s);
  };
  // Die Auswahl gilt erst nach „Übernehmen“: Mit den Pfeiltasten lässt sich die Liste durchgehen, ohne dass jedes Menü sofort übernommen wird.
  const oeffnen = () => {
    const t = aktuell();
    const vorhanden = tagAnzeige(kind.id, t).menue || (t.status === "kein_angebot" ? null : menueDe(kind.id));
    const uebernehmen = el("button", {klasse: "knopf haupt", type: "button", id: "menue-uebernehmen", disabled: !vorhanden,
      onclick: () => { const gewaehlt = document.querySelector('#fenster input[name="menue-wahl"]:checked'); if (gewaehlt) waehlen(gewaehlt.value); }}, "Übernehmen");
    fensterOeffnen(`Menü für ${kind.name}, ${datumKurz(t.datum)}`,
      el("fieldset", {klasse: "menue-liste"}, el("legend", {klasse: "nur-vorlesen"}, `Menü für ${kind.name}, ${datumKurz(t.datum)}`),
        (t.angebote || []).map((a) => el("label", {klasse: "menue-option"},
          el("input", {type: "radio", name: "menue-wahl", value: a.menue, checked: a.menue === vorhanden, onchange: () => { uebernehmen.disabled = false; }}),
          el("span", {}, el("strong", {}, a.menue), el("span", {klasse: "muted small menue-gericht"}, [a.gericht || "", a.preis_cent != null ? euro(a.preis_cent) : ""].filter(Boolean).join(" · ")))))),
      el("p", {klasse: "muted small"}, "Gilt nur für diesen Tag. Das Standardmenü ändert sich nicht."),
      el("div", {klasse: "zeile"}, uebernehmen, el("button", {klasse: "knopf", type: "button", onclick: () => $("#fenster").close()}, "Abbrechen")));
  };
  const schalter = el("button", {klasse: "menue-chip", type: "button", "aria-haspopup": "dialog", "data-menue-wahl": s,
    "aria-label": beschriftung(), title: "Menü nur für diesen Tag wählen", onclick: oeffnen},
    el("span", {klasse: "menue-name"}, name()), symbol("runter"));
  return el("div", {klasse: "menue-wahl"}, schalter);
}

/* Ein Quadrat je Tag und Kind in der Übersicht: Status als Symbol und Text (Tooltip), nie nur als Farbe. */
function quadratStatus(t) {
  const status = !t || (!t.gewaehlt && t.status !== "bestellt") || t.status === "kein_angebot" ? "kein" : t.status;
  return [status, status === "kein" ? (t && t.status === "kein_angebot" ? "Kein Angebot" : "Kein Kita-Tag") : STATUS_TEXT[status]];
}

/* Zugänglicher Name eines Wochenblocks: Woche und je Kind die Zahl der Tage je Status als Text (die Quadrate selbst sind nur Zeichen).
   Bestellte Tage nennen ihr Menü mit dem Wochentag („Bestellt 2 (Montag Allergikeressen, Dienstag Tagesessen Kita)“): Kind, Tag und Menü gehören zusammen. */
function wochenblockName(m, kinder) {
  const kopf = `${wochenName(m)}, ${datumKnapp(m)} bis ${datumKnapp(isoPlus(m, 4))}`;
  if (!kinder) return `${kopf}: Stand unbekannt. Anzeigen`;  // ohne gültigen Stand keine Zahlen
  const je = kinder.map((k) => {
    const zahlen = {}, menues = [];
    for (let d = 0; d < 5; d += 1) {
      const datum = isoPlus(m, d), t = k.tage.find((x) => x.datum === datum), [status, text] = quadratStatus(t);
      if (status === "kein") continue;
      zahlen[text] = (zahlen[text] || 0) + 1;
      const menue = status === "bestellt" ? bestellteMenueName(k, t) : "";
      if (menue) menues.push(`${new Date(datum + "T12:00:00").toLocaleDateString("de-DE", {weekday: "long"})} ${menue}`);
    }
    const teile = Object.entries(zahlen).map(([text, n]) => `${text} ${n}` + (text === STATUS_TEXT.bestellt && menues.length ? ` (${menues.join(", ")})` : ""));
    return `${k.name}: ${teile.length ? teile.join(", ") : "kein Kita-Tag"}`;
  });
  return `${kopf}: ${je.join("; ")}. Anzeigen`;
}

/* Kürzel der Menüs in den Quadraten der Übersicht; ein unbekanntes Menü zeigt seine ersten zwei Buchstaben (die Legende nennt den ganzen Namen). */
const MENUE_KUERZEL = {"Tagesessen Kita": "K", "Tagesessen Krippe": "Kr", "Vegetarische Alternative": "V", "Allergikeressen": "Al", "Glutenfreies Menü": "G"};
function menueKuerzel(name) { return MENUE_KUERZEL[name] || (name ? name.trim().slice(0, 2) : "?"); }
/* Das bestellte Menü eines Tages: was MensaMax als bestellt meldet, sonst das Standardmenü des Kindes. */
function bestellteMenueName(kind, t) { return (t && t.bestellt_menue) || (kind && kind.menue) || ""; }

/* Ein abgewählter Wochentag (Chip „Mo“ … „Fr“) gilt auch in der Übersicht: Seine Tage lassen sich dort nicht wählen, weder einzeln noch über den Buchstaben des Kindes.
   Der eigene Zeitraum zählt hier nicht, die Übersicht zeigt gerade die Wochen außerhalb davon. */
function wochentagChipAus(datum) { return zustand.wochentageAus.has(KUERZEL_TAG[new Date(datum + "T12:00:00").getDay()]); }
function quadratWaehlbar(kind, t) { return !!t && !!kind.id && kindAktiv(kind.id) && !wochentagChipAus(t.datum) && waehlbar(t, kind); }
/* Klick auf ein Quadrat der Übersicht: Tag dieses Kindes an- oder abwählen. Dieselben Regeln wie beim Kästchen in der Tafel: nicht ohne gültigen Stand, nur wählbare Tage. */
function quadratUmschalten(kindId, datum) {
  if (zustand.unbekannt || zustand.laedt) return;
  const kind = ((zustand.uebersicht || {}).kinder || []).find((k) => k.id === kindId), t = kind && kind.tage.find((x) => x.datum === datum);
  if (!kind || !quadratWaehlbar(kind, t)) return;
  const schluessel = kindId + "|" + datum;
  if (zustand.auswahl.has(schluessel)) zustand.auswahl.delete(schluessel);
  else { zustand.auswahl.add(schluessel); auswahlMerken(kind); menueHinweisLoeschen(schluessel); }
  auswahlAktualisieren();
}
/* Klick auf den Buchstaben eines Kindes in einem Wochenblock: alle wählbaren Tage dieser Woche für das Kind; sind alle schon gewählt, werden sie abgewählt. */
function kindWocheUmschalten(kindId, montag) {
  if (zustand.unbekannt || zustand.laedt) return;
  const kind = ((zustand.uebersicht || {}).kinder || []).find((k) => k.id === kindId);
  if (!kind) return;
  const tage = [0, 1, 2, 3, 4].map((d) => isoPlus(montag, d)).filter((d) => quadratWaehlbar(kind, kind.tage.find((x) => x.datum === d)));
  if (!tage.length) return;
  const alle = tage.every((d) => zustand.auswahl.has(kindId + "|" + d));
  for (const d of tage) {
    const schluessel = kindId + "|" + d;
    if (alle) { zustand.auswahl.delete(schluessel); continue; }
    zustand.auswahl.add(schluessel); auswahlMerken(kind); menueHinweisLoeschen(schluessel);
  }
  auswahlAktualisieren();
}
/* Zustand der Wochenwahl eines Kindes (Buchstabe im Kopf des Blocks): gedrückt, wenn alle wählbaren Tage gewählt sind, „mixed“ bei Teilauswahl,
   gesperrt ohne wählbaren Tag (wie die Gruppenkästchen in der Tafel). */
function wochenwahlSetzen(knopf, kinder) {
  const kind = kinder.find((k) => k.id === knopf.dataset.kind);
  const tage = kind && !zustand.unbekannt ? [0, 1, 2, 3, 4].map((d) => isoPlus(knopf.dataset.woche, d)).filter((d) => quadratWaehlbar(kind, kind.tage.find((x) => x.datum === d))) : [];
  const gewaehlt = tage.filter((d) => zustand.auswahl.has(kind.id + "|" + d)).length;
  knopf.setAttribute("aria-pressed", !tage.length || !gewaehlt ? "false" : gewaehlt === tage.length ? "true" : "mixed");
  knopf.setAttribute("aria-disabled", tage.length ? "false" : "true");
  knopf.tabIndex = tage.length ? 0 : -1;  // gesperrte Knöpfe bleiben aus der Tab-Reihenfolge (Name und Zustand bleiben für den Vorleser)
  knopf.classList.toggle("starr", !tage.length);
}
function quadratSetzen(knoten, kind, t, datum) {
  const [status, text] = quadratStatus(t);
  const menue = status === "bestellt" ? bestellteMenueName(kind, t) : "";
  knoten.className = "sq " + status + (datum < heuteIso() ? " vorbei" : "") + (datum === heuteIso() ? " heute" : "") + (zustand.auswahl.has(kind.id + "|" + datum) ? " gewaehlt" : "");
  knoten.title = `${kind.name}, ${datumKurz(datum)}: ${text}` + (menue ? " – " + menue : "");
  if (knoten.tagName === "BUTTON") {  // Quadrat der Übersicht: wählt den Tag an oder ab, wenn das möglich ist (wie das Kästchen in der Tafel)
    const waehlbarJetzt = quadratWaehlbar(kind, t);
    knoten.classList.toggle("starr", !waehlbarJetzt);
    knoten.setAttribute("aria-disabled", waehlbarJetzt ? "false" : "true");
    knoten.tabIndex = waehlbarJetzt ? 0 : -1;  // nicht wählbare Quadrate verlängern die Tastaturnavigation nicht
    knoten.setAttribute("aria-pressed", zustand.auswahl.has(kind.id + "|" + datum) ? "true" : "false");
    knoten.setAttribute("aria-label", knoten.title + (waehlbarJetzt ? "" : " (nicht wählbar)"));
  }
  knoten.replaceChildren(...(status === "bestellt" ? [menue ? el("span", {klasse: "menue-kuerzel"}, menueKuerzel(menue)) : symbol("haken")] : status === "unbekannt" ? [symbol("frage")] : status === "nicht_bestellbar" ? [symbol("schloss")] : status === "kein" ? [symbol("strich")] : []));
}

/* Die Menüs, die in der Übersicht als bestellt vorkommen (für die Legende), in fester Reihenfolge: genau die Quadrate, die die Wochenblöcke zeichnen
   (Montag bis Freitag der angezeigten Wochen, auch bestellte Tage vor heute). */
function uebersichtMenues(u) {
  const namen = new Set();
  for (const k of u.kinder) {
    const nachDatum = new Map(k.tage.map((t) => [t.datum, t]));
    for (let w = 0; w < u.wochen; w += 1) for (let d = 0; d < 5; d += 1) {
      const t = nachDatum.get(isoPlus(u.von, 7 * w + d));
      if (quadratStatus(t)[0] === "bestellt") { const m = bestellteMenueName(k, t); if (m) namen.add(m); }
    }
  }
  return [...namen].sort();
}

/* Überblick über zwölf Wochen: je Woche ein Block mit einem Quadrat je Kind und Tag. Bestellte Tage zeigen das Kürzel des Menüs, ein Klick auf einen Block
   zeigt die Woche (der angezeigte Zeitraum ist hervorgehoben). */
function uebersichtLeiste(u, aktiv) {
  const bloecke = [];
  for (let w = 0; w < u.wochen; w += 1) {
    const m = isoPlus(u.von, 7 * w);
    // Zeilen: ein Kürzel nur zur Orientierung, dahinter die Quadrate (Knöpfe: Tag dieses Kindes an- oder abwählen).
    const wochenwahl = [];
    const zeilen = u.kinder.map((k, i) => el("div", {klasse: "quadrate"}, (() => {
      // Der Buchstabe vor den Kästchen wählt oder löscht die ganze Woche dieses Kindes.
      const w = el("button", {klasse: "wochenwahl", type: "button", "data-kind": k.id, "data-woche": m, "aria-label": `${k.name}: Tage der KW ${kalenderwoche(m)} wählen oder abwählen`, title: `${k.name}: ganze Woche wählen`,
        onclick: () => kindWocheUmschalten(k.id, m)}, el("span", {klasse: "kuerzel klein farbe-" + (i % 4), "aria-hidden": "true"}, k.name.slice(0, 1).toUpperCase()));
      wochenwahl.push(w); return w; })(),
      [0, 1, 2, 3, 4].map((d) => { const datum = isoPlus(m, d); const q = el("button", {type: "button", "data-quadrat": k.id + "|" + datum, onclick: () => quadratUmschalten(k.id, datum)});
        quadratSetzen(q, k, k.tage.find((t) => t.datum === datum), datum); return q; })));
    for (const knopf of wochenwahl) wochenwahlSetzen(knopf, u.kinder);
    const imZeitraum = m >= aktiv && m <= bereichBis(aktiv);  // alle Wochen des angezeigten Zeitraums sind hervorgehoben
    // Der Kopf (KW und Datum) wechselt zur Woche, die Quadrate wählen Tage an oder ab, der Buchstabe vor den Quadraten die ganze Woche eines Kindes.
    bloecke.push(el("div", {klasse: "wochenblock" + (imZeitraum ? " zeigt" : ""), role: "group", "aria-label": `${wochenName(m)}, ${datumKnapp(m)} bis ${datumKnapp(isoPlus(m, 4))}`},
      el("div", {klasse: "block-kopfzeile"},
        el("button", {klasse: "block-kopf" + (imZeitraum ? " zeigt" : ""), type: "button", "data-montag": m, "aria-current": imZeitraum ? "true" : null,
          "aria-label": wochenblockName(m, zustand.unbekannt ? null : u.kinder), onclick: () => wocheSetzen(m)},
          el("strong", {}, "KW " + kalenderwoche(m)), el("span", {klasse: "muted small"}, `${datumKnapp(m)}–${datumKnapp(isoPlus(m, 4))}`))),
      el("div", {klasse: "block-zeilen"}, zeilen)));
  }
  const menues = uebersichtMenues(u);
  const legendenQuadrat = (kind, t) => { const q = el("span", {"aria-hidden": "true"}); quadratSetzen(q, kind, t, "2100-01-01"); q.removeAttribute("title"); return q; };
  const legende = [
    ...menues.map((name) => el("span", {klasse: "legenden-punkt", "data-menue-legende": name}, legendenQuadrat({id: "", name: "", menue: name}, {status: "bestellt", gewaehlt: true, bestellt_menue: name}), "Bestellt: " + name)),
    ...(menues.length ? [] : [el("span", {klasse: "legenden-punkt"}, legendenQuadrat({id: "", name: ""}, {status: "bestellt", gewaehlt: true}), "Bestellt")]),
    ...[["nicht_bestellt", "Nicht bestellt"], ["unbekannt", "Stand unbekannt"], ...(u.kinder.some((k) => k.tage.some((t) => t.status === "nicht_bestellbar")) ? [["nicht_bestellbar", "Noch nicht bestellbar"]] : []), ["kein", "Kein Kita-Tag"]].map(([status, text]) =>
      el("span", {klasse: "legenden-punkt"}, legendenQuadrat({id: "", name: ""}, status === "kein" ? null : {status, gewaehlt: true}), text))];
  return el("section", {klasse: "ueberblick", "aria-labelledby": "ueberblick-titel"},
    el("div", {klasse: "ueberblick-kopf"}, el("h2", {id: "ueberblick-titel"}, `Nächste ${u.wochen} Wochen`),
      el("button", {klasse: "knopf", type: "button", id: "abrufen-alle", title: `MensaMax für alle ${u.wochen} Wochen abrufen (dauert länger)`, onclick: () => abrufen(true)}, `${u.wochen} Wochen abrufen`)),
    el("div", {klasse: "karte"}, el("div", {klasse: "wochenbloecke", "data-menues": menues.join("|")}, bloecke), el("div", {klasse: "legende small muted"}, legende)));
}

/* „Zu erledigen“: nur, was Aufmerksamkeit braucht (unklarer Stand, zu wenig Guthaben). Das Bestellen selbst geht über die Leiste unten. */
function aufgabenListe(u) {
  const unbekannt = [], nichtLesbar = [];
  // Nur der angezeigte Zeitraum: Tage, die MensaMax noch nicht zeigt (hinter der Grenze oder vom Portal nicht angeboten), bleiben „Stand unbekannt“,
  // bekommen aber nur einen Hinweis ohne „Jetzt nachsehen“ (der Abruf bliebe vergeblich).
  const grenze = zustand.status && zustand.status.abrufbar_bis, sichtbarBis = zustand.von ? bereichBis(zustand.von) : null;
  for (const k of u.kinder) for (const t of k.tage) {
    if (!(tagSichtbar(t) && !wochentagAus(t.datum) && (t.status === "unbekannt" || t.status === "nicht_bestellbar") && (!zustand.von || (t.datum >= zustand.von && t.datum <= sichtbarBis)))) continue;
    if (ungelesenBestellbar(t)) continue;  // wird beim Bestellen gelesen: keine Aufgabe, die Zahlen der Leiste nennen ihn mit „?“
    (t.status === "nicht_bestellbar" ? nichtLesbar : unbekannt).push({kind: k, t});
  }
  const zeilen = [];
  const zeile = (art, titel, text, ...knoepfe) => el("div", {klasse: "aufgabe"}, el("span", {klasse: "aufgabe-symbol " + art}, symbol(art === "frage" ? "frage" : "hinweis")),
    el("div", {klasse: "aufgabe-text"}, el("strong", {}, titel), text ? el("span", {klasse: "muted small"}, text) : null), el("div", {klasse: "aufgabe-knoepfe"}, knoepfe));
  if (unbekannt.length) {
    zeilen.push(zeile("frage", `${unbekannt.length} ${unbekannt.length === 1 ? "Tag" : "Tage"} mit Stand unbekannt`,
      unbekannt.slice(0, 3).map((o) => `${o.kind.name} ${datumKurz(o.t.datum)}`).join(", ") + (unbekannt.length > 3 ? " …" : ""),
      el("button", {klasse: "knopf", type: "button", "data-abrufen": "1", disabled: abrufGesperrt(), onclick: () => abrufen()}, "Jetzt nachsehen")));
  }
  if (nichtLesbar.length) {
    // Ab wann MensaMax die früheste dieser Wochen zeigt: Die Grenze rückt mit jeder Woche um eine Woche vor.
    const spaeter = nichtLesbar.filter((o) => grenze && montagVon(o.t.datum) > grenze).map((o) => montagVon(o.t.datum)).sort()[0];
    const ab = spaeter ? isoPlus(spaeter, -kalendertage(new Date(montagVon(heuteIso()) + "T12:00:00"), new Date(grenze + "T12:00:00"))) : null;
    zeilen.push(zeile("hinweis", `${nichtLesbar.length} ${nichtLesbar.length === 1 ? "Tag" : "Tage"} noch nicht bestellbar`,
      "MensaMax zeigt " + (nichtLesbar.length === 1 ? "diesen Tag" : "diese Tage") + " noch nicht" + (ab ? ` · bestellbar ab ${datumKurz(ab)}` : "")));
  }
  for (const k of u.kinder) {
    // Nur die Tage zählen, die jetzt zum Bestellen gewählt sind: das Guthaben muss erst reichen, wenn wirklich bestellt wird.
    if (zustand.aktionEff === "abbestellen") continue;
    const auswahl = kontoAuswahl([...zustand.auswahl].filter(s => s.startsWith(k.id + "|")), zustand.aktionEff);
    if (k.guthaben_cent == null || !auswahl.bestellungen || auswahl.erstattung == null) continue;
    const verfuegbar = k.guthaben_cent + auswahl.erstattung;
    if (verfuegbar < auswahl.kosten) {
      const zusatz = auswahl.erstattung ? "Nach Abbestellung voraussichtlich " : "";
      zeilen.push(zeile("hinweis", `Guthaben von ${k.name} reicht nicht für die Auswahl`, `${zusatz}${euro(verfuegbar)} für ${auswahl.cent == null ? "mindestens " : ""}${euro(auswahl.kosten)} · Aufladen geht nur in MensaMax`));
    }
  }
  if (!zeilen.length) return el("section", {klasse: "aufgaben leer", "aria-label": "Zu erledigen", hidden: true});
  return el("section", {klasse: "aufgaben", "aria-labelledby": "aufgaben-titel"}, el("h2", {id: "aufgaben-titel", klasse: "nur-vorlesen"}, "Zu erledigen"), zeilen);
}

/* Die Aktionsleiste oben im Rahmen. Mit Auswahl: nur die angehakten Tage (Bestellen für die noch nicht bestellten, Abbestellen für die bestellten).
   Ohne Auswahl: die offenen bzw. bestellten Tage des angezeigten Zeitraums der gewählten Kinder; ein Klick schlägt sie nur in der Vorschau vor. */
function auswahlLeiste(kinder) {
  zustand.kinder = kinder;
  const knopfText = () => [el("span", {klasse: "lang"}), el("span", {klasse: "kurz"})];
  const eintrag = (modus, titel) => el("button", {klasse: "menue-eintrag", type: "button", role: "menuitemradio", "aria-checked": "false", id: "modus-" + modus, "data-modus": modus, tabindex: "-1", onclick: () => aktionModusWaehlen(modus)},
    el("strong", {}, titel), el("span", {klasse: "muted small"}));
  return el("section", {klasse: "auswahlleiste", "aria-label": "Bestellen und abbestellen"},
    el("div", {klasse: "auswahl-text"}, el("strong", {id: "auswahlzahl", role: "status"}, ""), el("span", {klasse: "muted small", id: "auswahlsumme"}, ""), el("span", {id: "auswahlliste-platz"})),
    el("button", {klasse: "knopf symbolknopf kreuz", type: "button", id: "auswahl-leeren", "aria-label": "Auswahl aufheben", title: "Auswahl aufheben", "aria-haspopup": "dialog", onclick: auswahlAufhebenFragen}, symbol("schliessen")),
    el("div", {klasse: "auswahl-knoepfe"},
      el("div", {klasse: "teilknopf"},
        el("button", {klasse: "knopf haupt", type: "button", id: "aktion", onclick: () => aktionStarten(zustand.aktionEff || "bestellen")}, ...knopfText()),
        el("button", {klasse: "knopf haupt pfeil", type: "button", id: "aktion-menue", "aria-haspopup": "menu", "aria-expanded": "false", "aria-controls": "aktionsmenue", "aria-label": "Andere Aktion wählen", title: "Andere Aktion wählen",
          onclick: (e) => aktionsMenueUmschalten(e.detail === 0), onkeydown: (e) => {
            if (e.key === "ArrowDown" || e.key === "ArrowUp") { e.preventDefault(); aktionsMenueUmschalten(true, true); }
            else if ($("#aktionsmenue").hidden) return;
            else if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); aktionsMenueSchliessen(true); }  // auch das per Maus geöffnete Menü: der Fokus bleibt am Pfeil
            else if (e.key === "Tab") aktionsMenueSchliessen();
          }}, symbol("runter")),
        el("div", {klasse: "aktionsmenue", id: "aktionsmenue", role: "menu", "aria-label": "Aktion wählen", hidden: true, onkeydown: aktionsMenueTaste},
          eintrag("bestellen", "Bestellen"), eintrag("abbestellen", "Abbestellen"), eintrag("beides", "Bestellen und abbestellen")))));
}

/* Der Knopf mit Pfeil: der Hauptknopf führt die gewählte Aktion aus (Standard: Bestellen), das Menü wählt Abbestellen oder beides. Die Wahl gilt für
   die nächste Aktion; danach und beim Aufheben der Auswahl springt sie zurück. Nie wird etwas ohne Vorschau gesendet. */
function aktionModusWaehlen(modus) {
  zustand.aktionModus = modus;
  aktionsMenueSchliessen(true);
  auswahlAktualisieren();
}
function aktionsMenueSchliessen(fokus = false) {
  const menue = $("#aktionsmenue"), pfeil = $("#aktion-menue");
  if (!menue || menue.hidden) return;
  menue.hidden = true;
  pfeil.setAttribute("aria-expanded", "false");
  if (fokus) pfeil.focus();
}
function aktionsMenueUmschalten(ausTastatur = false, nurOeffnen = false) {  // ein Klick ohne Maus (Enter, Leertaste: detail 0) setzt den Fokus ins Menü
  const menue = $("#aktionsmenue"), pfeil = $("#aktion-menue");
  if (!menue.hidden && !nurOeffnen) { aktionsMenueSchliessen(); return; }
  menue.hidden = false;
  pfeil.setAttribute("aria-expanded", "true");
  if (ausTastatur) {
    const erster = menue.querySelector('[aria-checked="true"]:not(:disabled)') || menue.querySelector("button:not(:disabled)");
    if (erster) erster.focus();
  }
}
function aktionsMenueTaste(e) {
  const eintraege = [...e.currentTarget.querySelectorAll("button:not(:disabled)")];
  const i = eintraege.indexOf(document.activeElement);
  if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); aktionsMenueSchliessen(true); }
  else if (e.key === "ArrowDown" && eintraege.length) { e.preventDefault(); eintraege[(i + 1) % eintraege.length].focus(); }
  else if (e.key === "ArrowUp" && eintraege.length) { e.preventDefault(); eintraege[(i - 1 + eintraege.length) % eintraege.length].focus(); }
  else if (e.key === "Home" && eintraege.length) { e.preventDefault(); eintraege[0].focus(); }
  else if (e.key === "End" && eintraege.length) { e.preventDefault(); eintraege[eintraege.length - 1].focus(); }
  else if (e.key === "Tab") aktionsMenueSchliessen();
}
document.addEventListener("click", (e) => { if (!e.target.closest?.(".teilknopf")) aktionsMenueSchliessen(); });

/* Das rote Kreuz hebt die Auswahl erst nach einer Rückfrage auf (versehentliches Antippen verwirft sonst eine lange Auswahl). */
function auswahlAufhebenFragen() {
  const n = zustand.auswahl.size;
  if (!n) return;
  const abbrechen = el("button", {klasse: "knopf", type: "button", id: "aufheben-abbrechen", onclick: () => $("#fenster").close()}, "Abbrechen");
  const f = fensterOeffnen("Auswahl aufheben?",
    el("p", {}, `${n} gewählte ${n === 1 ? "Tag wird" : "Tage werden"} abgewählt. Es wird nichts bestellt oder abbestellt.`),
    el("div", {klasse: "zeile"}, el("button", {klasse: "knopf gefahr", type: "button", id: "aufheben-bestaetigen", onclick: () => { $("#fenster").close(); zustand.auswahl.clear(); zustand.aktionModus = null; neuLaden(); }}, "Aufheben"), abbrechen));
  abbrechen.focus();  // die sichere Wahl liegt unter dem Finger, nicht die zerstörende
  return f;
}

/* Wählbare Tage des angezeigten Zeitraums mit dem gewünschten Status, nur für die gewählten Kinder und Wochentage: [{kind, schluessel}]. */
function wochenTage(status) {
  const u = zustand.uebersicht;
  if (!u || !zustand.von) return [];
  const bis = bereichBis(zustand.von);
  return u.kinder.filter((k) => kindAktiv(k.id)).flatMap((k) => k.tage.filter((t) => t.datum >= zustand.von && t.datum <= bis && !wochentagAus(t.datum) && waehlbar(t, k) && statusEff(k.id, t) === status)  // statusEff: ein Tag ohne Standardangebot mit gewähltem Menü gilt als offen
    .map((t) => ({kind: k, schluessel: k.id + "|" + t.datum})));
}

/* Ein Auftrag umfasst höchstens 200 Tage (Dienst). Zu viele Tage werden nie gekürzt, sondern mit einer klaren Meldung abgelehnt. */
const MAX_TAGE_AUFTRAG = 200;
function aktionStarten(aktion) {
  if (zustand.laedt) return;  // der gewählte Zeitraum ist noch nicht geladen: nichts aus dem alten Stand wählen oder bestellen
  let zeitraum = null;
  if (!zustand.auswahl.size) {
    const stati = aktion === "bestellen" ? ["nicht_bestellt", "unbekannt"] : aktion === "abbestellen" ? ["bestellt"] : ["nicht_bestellt", "bestellt"];  // „unbekannt“: nur lesbare, ungelesene Tage (waehlbar)
    // Die Wochenansicht bleibt bis zur ausdrücklichen Übernahme unberührt, auch bei Abbruch oder Ladefehler.
    const tage = stati.flatMap(wochenTage);
    zeitraum = {stati, auswahl: new Set(tage.map((t) => t.schluessel)), menue: {...zustand.menueTag},
      konten: Object.fromEntries(tage.map(({kind}) => [kind.id, kind.konto]))};
  }
  if (aktion === "beides") vorschauBeides(zeitraum); else vorschau(aktion, zeitraum);
}

/* Lässt sich der Stand nicht laden, gilt jede angezeigte Zeile als „Stand unbekannt“ (Eingaben und Fokus bleiben erhalten). */
function zeilenUnbekannt() {
  zustand.zeilenNr += 1;  // ausstehende Übersichtsantworten sind überholt und dürfen „Stand unbekannt“ nie überschreiben
  zustand.unbekannt = true;  // auch die Aktionsleiste und die Namen der Wochenblöcke sagen dann „Stand unbekannt“, ohne Zahlen
  for (const block of document.querySelectorAll("[data-montag]")) block.setAttribute("aria-label", wochenblockName(block.dataset.montag, null));
  if ($("#auswahlzahl")) auswahlAktualisieren();
  for (const zeile of document.querySelectorAll("[data-zeile]")) statusSetzen(zeile.querySelector(".status"), "unbekannt");
  for (const z of document.querySelectorAll("[data-zaehlung]")) z.textContent = "· Stand unbekannt";  // keine Zahlen ohne gültigen Stand
  for (const knopf of document.querySelectorAll("button.wochenwahl")) wochenwahlSetzen(knopf, []);  // ohne gültigen Stand sind auch die Wochenknöpfe der Kinder gesperrt
  for (const q of document.querySelectorAll("[data-quadrat]")) {
    if (q.classList.contains("kein")) continue;
    q.className = "sq unbekannt starr"; q.title = "Stand unbekannt"; q.replaceChildren(symbol("frage"));
    if (q.tagName === "BUTTON") {  // der Knopf sagt es auch dem Vorleser: kein alter Status, nicht bedienbar
      q.setAttribute("aria-disabled", "true"); q.tabIndex = -1; q.setAttribute("aria-label", "Stand unbekannt (nicht wählbar)");
    }
  }
  const aufgaben = document.querySelector(".aufgaben");
  if (aufgaben) aufgaben.hidden = true;  // ohne gültigen Stand keine Aussage wie „noch nicht bestellt“
}

/* Statuszeilen an Ort und Stelle aktualisieren (Eingaben, Fokus und offene Formulare bleiben unberührt). */
async function statusZeilenAktualisieren() {
  const nr = ++zustand.zeilenNr;
  const r = await api("GET", uebersichtPfad());
  if (nr !== zustand.zeilenNr) return true;  // eine neuere Abfrage läuft oder ist fertig: diese späte Antwort wird verworfen
  if (!r.ok) { zeilenUnbekannt(); return false; }
  uebersichtNormalisieren(r.daten);
  let abweichung = auswahlPruefen(r.daten.kinder).length > 0;  // geändertes oder entferntes Konto: Ansicht neu aufbauen
  const bekannt = new Set(r.daten.kinder.map((k) => k.id));
  if ([...document.querySelectorAll("[data-guthaben]")].some((e) => !bekannt.has(e.dataset.guthaben)) || (zustand.kinder || []).some((k) => !bekannt.has(k.id))) abweichung = true;
  if (r.daten.kinder.length && !document.querySelector("#wochenkarte")) abweichung = true;  // erstes Kind in der leeren Ansicht
  if (document.querySelector("#wochenkarte") && r.daten.kinder.some((k) => !(zustand.kinder || []).some((x) => x.id === k.id))) abweichung = true;  // neues Kind (Vergleich mit den gezeigten Kindern, nicht mit der Tabelle: ein leerer Filter hat keinen Kopf)
  if (document.querySelectorAll("[data-montag]").length !== r.daten.wochen) abweichung = true;  // anderes Fenster
  { const leiste = document.querySelector(".wochenbloecke"); if (leiste && leiste.dataset.menues !== uebersichtMenues(r.daten).join("|")) abweichung = true; }  // ein neues bestelltes Menü braucht einen Eintrag in der Legende
  preiseMerken(r.daten.kinder);
  const wocheBis = zustand.von ? bereichBis(zustand.von) : null;
  const erwartet = zustand.von ? new Set(tageImBereich(r.daten.kinder, zustand.von)) : new Set();  // Tage, die die Tafel mit den gewählten Wochentagen zeigt
  for (const kind of r.daten.kinder) {
    for (const t of kind.tage) {
      const q = document.querySelector(`[data-quadrat="${CSS.escape(kind.id + "|" + t.datum)}"]`);
      if (q) quadratSetzen(q, kind, t, t.datum);
      if (!wocheBis || t.datum < zustand.von || t.datum > wocheBis) continue;  // Zeilen gibt es nur für den angezeigten Zeitraum
      const zeile = document.querySelector(`[data-zeile="${CSS.escape(kind.id + "|" + t.datum)}"]`);
      const sichtbar = tagSichtbar(t) && erwartet.has(t.datum);  // dieselbe Regel wie in wochenKarte
      if (!!zeile !== sichtbar) abweichung = true;  // fehlende oder nicht mehr erwartete Zeile: Ansicht neu aufbauen
      if (!tagSichtbar(t) || !waehlbar(t, kind)) zustand.auswahl.delete(kind.id + "|" + t.datum);  // ein nicht mehr wählbarer Tag (auch ausgeblendet, Frist vorbei) bleibt nicht in der Auswahl
      if (!zeile) continue;
      if (!!zeile.querySelector("input") !== zelleBedienbar(kind, t)) { abweichung = true; zustand.auswahl.delete(kind.id + "|" + t.datum); }  // Frist vorbei oder neuer Status: Zelle neu aufbauen
      if ((zeile.dataset.angebote || "[]") !== JSON.stringify(t.angebote || [])) abweichung = true;  // andere Menüs oder Preise: Zelle samt Menüwahl neu aufbauen
      statusSetzen(zeile.querySelector(".status"), statusEff(kind.id, t));
      zeile.dataset.status = statusEff(kind.id, t);
      if (!!zeile.querySelector(".menue-chip") !== (menueWaehlbar(kind, t) && kindAktiv(kind.id)) || (zeile.querySelector("[data-menue-bestellt]")?.textContent ?? "") !== (bestelltesMenue(kind, t) ? "Menü: " + bestelltesMenue(kind, t) : "")) abweichung = true;  // Menüangebot oder bestelltes Menü hat sich geändert: Zelle neu aufbauen
      const anzeige = tagAnzeige(kind.id, t);
      const gericht = anzeige.gericht, preis = anzeige.preis_cent != null ? " · " + euro(anzeige.preis_cent) : "";
      const g = zeile.querySelector(".gericht"), p = zeile.querySelector(".preis");
      if (g.textContent !== gericht || p.textContent !== preis) {
        g.textContent = gericht; p.textContent = preis;
        const tr = zeile.closest("tr");
        if (tr.classList.contains("gleich")) { tr.classList.remove("gleich"); tr.querySelector(".gericht-zeile")?.remove(); }  // nur ein Kind hat jetzt ein anderes Gericht: Angaben je Kind einblenden, nie die gemeinsame Angabe überschreiben
      }
    }
    const stand = document.querySelector(`[data-guthaben="${CSS.escape(kind.id)}"]`);
    if (stand) { stand.textContent = guthabenText(kind); stand.title = guthabenStand(kind); }
  }
  zustand.unbekannt = false;  // gültiger Stand
  for (const z of document.querySelectorAll("[data-zaehlung]")) { const text = wochenZaehlung(r.daten.kinder, z.dataset.zaehlung); z.textContent = text ? "· " + text : ""; }
  for (const block of document.querySelectorAll("[data-montag]")) block.setAttribute("aria-label", wochenblockName(block.dataset.montag, r.daten.kinder));
  zustand.uebersicht = r.daten;
  zustand.kinder = r.daten.kinder;  // Gruppenkästchen und Sammelknöpfe prüfen denselben, aktuellen Stand wie die Zeilen
  if ($("#auswahlzahl")) auswahlAktualisieren();
  const aufgaben = document.querySelector(".aufgaben");
  if (aufgaben && !aufgaben.contains(document.activeElement)) aufgaben.replaceWith(aufgabenListe(r.daten));  // Aufgaben folgen dem Stand
  return !abweichung;
}

/* Die Gruppenkästchen sind ohne gültigen Stand gesperrt (sichtbar und im Handler). */
function sammelnSperren(sperren) {
  for (const k of document.querySelectorAll("#wochenkarte input.gruppenkasten")) k.disabled = sperren;
}
function kontoAuswahl(schluessel, modus = "bestellen") {
  let kosten = 0, erstattung = 0, bestellungen = 0, anzahl = 0, offen = false;
  for (const s of schluessel) {
    const t = zustand.preise?.[s];
    const ab = t?.status === "bestellt" && modus !== "bestellen";
    const be = t?.status === "nicht_bestellt" && modus !== "abbestellen";
    const lesen = t?.status === "unbekannt" && modus === "bestellen";
    if (!ab && !be && !lesen) continue;
    anzahl++;
    if (ab) {
      if (t.preis == null) erstattung = null;
      else if (erstattung != null) erstattung += t.preis;
    } else if (lesen || t.preis == null) {
      offen = true;
    } else {
      bestellungen++;
      kosten += t.preis;
    }
  }
  // Bekannte Kosten bleiben für die Warnung relevant, auch wenn der Gesamtbetrag noch offen ist.
  const cent = offen || erstattung == null ? null : erstattung - kosten;
  return {cent, anzahl, bestellungen, kosten, erstattung};
}

// Flexbox bricht die Aktionen um, sobald der tatsächliche Text samt Abständen zu breit ist.
// Zuerst nur den Knopf kürzen, erst danach die Zahlen je Kind unter die Anzahl setzen.
function auswahlAnpassen() {
  const leiste = document.querySelector(".auswahlleiste");
  if (!leiste) return;
  leiste.classList.remove("platz-knapp", "zweizeilig");
  if (matchMedia("(max-width: 560px)").matches) return;  // eigene Knopfzeile am Handy
  const text = leiste.querySelector(".auswahl-text");
  const knoepfe = leiste.querySelector(".auswahl-knoepfe");
  const umgebrochen = () => knoepfe.getBoundingClientRect().top >= text.getBoundingClientRect().bottom;
  if (umgebrochen()) {
    leiste.classList.add("platz-knapp");
    // Bei gemischter Auswahl auch Platz für „abbestellen“ prüfen, damit ein Wechsel die Tabelle nicht verschiebt.
    const kurz = knoepfe.querySelector(".kurz");
    const beschriftung = kurz.textContent;
    if (kurz.dataset.reserve) kurz.textContent = kurz.dataset.reserve;
    const zweiteZeile = umgebrochen();
    kurz.textContent = beschriftung;
    if (zweiteZeile) leiste.classList.add("zweizeilig");
  }
}
window.addEventListener("resize", auswahlAnpassen);

function auswahlAktualisieren() {
  const z = $("#auswahlzahl");
  if (!z) return;
  if (zustand.unbekannt) {  // kein gültiger Stand: keine Zahlen, keine Summe, nichts zu bestellen oder abzubestellen
    z.textContent = "Stand unbekannt";
    $("#auswahlsumme").textContent = "Bitte MensaMax neu abrufen.";
    const haupt = $("#aktion");
    haupt.querySelector(".lang").textContent = "Bestellen"; haupt.querySelector(".kurz").textContent = "Bestellen";
    haupt.disabled = true; haupt.setAttribute("aria-label", "Bestellen: Stand unbekannt");
    $("#aktion-menue").disabled = true;
    aktionsMenueSchliessen();
    const offen = $("#fenster");
    if (offen.open && offen.querySelector(".v-liste")) fensterOeffnen("Stand unbekannt", el("p", {klasse: "meldung schlecht"}, "Die Vorschau ist nicht mehr aktuell. Bitte erneut laden."));
    sammelnSperren(true);
    auswahlAnpassen();
    return;
  }
  sammelnSperren(false);
  const preise = zustand.preise || {};
  const gewaehlt = [...zustand.auswahl];
  const zahl = gewaehlt.length;
  const mitStatus = (schluessel, status) => schluessel.filter((s) => (preise[s] || {}).status === status);
  const bestellen = zahl ? mitStatus(gewaehlt, "nicht_bestellt") : wochenTage("nicht_bestellt").map((x) => x.schluessel);
  const abbestellen = zahl ? mitStatus(gewaehlt, "bestellt") : wochenTage("bestellt").map((x) => x.schluessel);
  // Noch nicht gelesene Tage: Sie werden beim Bestellen erst gelesen und nur bestellt, wenn MensaMax sie dann als offen zeigt.
  const lesen = (zahl ? mitStatus(gewaehlt, "unbekannt") : wochenTage("unbekannt").map((x) => x.schluessel)).filter((st) => ungelesenLesbar(st));
  const namen = Object.fromEntries((zustand.kinder || []).map((k) => [k.id, k.name]));
  const alle = [...bestellen, ...abbestellen, ...lesen];
  // Je Kind: wie viele Tage bestellt, abbestellt und (mit „?“) erst nach dem Lesen bestellt werden („Anna 25 / 12 / 5 ?“). Mit Auswahl zählt die Auswahl,
  // ohne Auswahl der angezeigte Zeitraum: dieselben Tage, die der Hauptknopf bei einem Klick nehmen würde.
  const jeKind = Object.create(null);  // ohne geerbte Schlüssel: ein Kinderkürzel wie „constructor“ ist gültig
  for (const s of bestellen) (jeKind[s.split("|")[0]] ||= [0, 0, 0])[0] += 1;
  for (const s of abbestellen) (jeKind[s.split("|")[0]] ||= [0, 0, 0])[1] += 1;
  for (const s of lesen) (jeKind[s.split("|")[0]] ||= [0, 0, 0])[2] += 1;
  const ids = [...(zustand.kinder || []).map((k) => k.id).filter((id) => jeKind[id]), ...Object.keys(jeKind).filter((id) => !(zustand.kinder || []).some((k) => k.id === id))];
  const kindZahlen = () => ids.flatMap((id, i) => {
    const [b, a, l] = jeKind[id];
    const name = namen[id] || id;
    const text = `${name}: ${b} zu bestellen, ${a} abzubestellen` + (lesen.length ? `, ${l} nach dem Lesen zu bestellen` : "");
    return [i ? " · " : "", el("span", {klasse: "je-kind", title: text},
      el("span", {"aria-hidden": "true"}, `${name} `, el("span", {klasse: "zahl-bestellen"}, String(b)), " / ", el("span", {klasse: "zahl-abbestellen"}, String(a)),
        lesen.length ? [" / ", el("span", {klasse: "zahl-lesen"}, `${l} ?`)] : null),
      el("span", {klasse: "nur-vorleser"}, text))];
  });
  if (zahl) {
    z.textContent = `${zahl} gewählt`;
    $("#auswahlsumme").replaceChildren(...kindZahlen());
  } else {
    const tage = (zustand.uebersicht ? zustand.uebersicht.kinder : []).filter((k) => kindAktiv(k.id)).flatMap((k) => k.tage.filter((t) => zustand.von && t.datum >= zustand.von && t.datum <= bereichBis(zustand.von) && !wochentagAus(t.datum) && tagSichtbar(t)).map((t) => (ungelesenBestellbar(t) ? "gelesen-wird" : fristVorbei(t) ? "frist" : statusEff(k.id, t))));  // Tage, die beim Bestellen gelesen werden, stehen als „?“ in den Zahlen
    const unbekannt = tage.filter((st) => st === "unbekannt").length, gesperrt = tage.filter((st) => st === "nicht_bestellbar").length, frist = tage.filter((st) => st === "frist").length;  // frist: das Essen wird angeboten, ist aber nicht mehr änderbar
    z.textContent = zustand.von ? (zustand.spanne === 1 ? wochenName(zustand.von) : `${zustand.spanne} Wochen, KW ${kalenderwoche(zustand.von)}–${kalenderwoche(isoPlus(zustand.von, 7 * zustand.spanne - 7))}`) : "";
    // Die zweite Zeile ist nie leer, sonst springt die Höhe der Leiste in Wochen ohne Kita-Tage (Ferien, Schließzeit).
    if (ids.length) $("#auswahlsumme").replaceChildren(...kindZahlen(), unbekannt ? ` · ${unbekannt} unbekannt` : "", gesperrt ? ` · ${gesperrt} noch nicht bestellbar` : "");
    else $("#auswahlsumme").textContent = unbekannt ? `${unbekannt} unbekannt` : gesperrt ? "Noch nicht bestellbar" : frist ? "Frist vorbei" : (tage.length ? "Kein Angebot" : "Kein Kita-Tag");
  }
  // Der Knopf mit Pfeil: die gewählte Aktion, sonst Bestellen. Eine Wahl, die keine Tage mehr hat, gilt nicht mehr; mit Auswahl nur bestellter Tage steht
  // von selbst Abbestellen da. Ohne Auswahl wird nie von selbst abbestellt.
  // „Bestellen“ umfasst auch die noch nicht gelesenen Tage (nl); „Beides“ nur die sicheren: Das Abbestellen geht nie auf einen ungelesenen Stand.
  const nb = bestellen.length, na = abbestellen.length, nl = lesen.length;
  if (!zahl && zustand.hatteAuswahl) zustand.aktionModus = null;  // die Wahl im Menü gilt für diese Auswahl: ist sie leer (Kästchen, Fenster „außerhalb“), gilt wieder Bestellen
  zustand.hatteAuswahl = zahl > 0;
  let modus = zustand.aktionModus;
  if (modus === "bestellen" && !(nb + nl) || modus === "abbestellen" && !na || modus === "beides" && !(nb && na)) modus = null;
  if (!modus) modus = zahl && !(nb + nl) && na ? "abbestellen" : "bestellen";
  zustand.aktionEff = modus;
  const kosten = kontoAuswahl(bestellen, "bestellen").cent;
  const preisText = kosten != null && nb && !nl ? " · " + euro(-kosten) : "";
  const erstattung = saldoText(kontoAuswahl(abbestellen, "abbestellen").cent);
  const netto = saldoText(kontoAuswahl(alle, "beides").cent);
  const zahlBestellen = nl ? (nb ? `${nb} + ${nl}` : `${nl}`) : `${nb}`;
  const tageText = (n) => `${n} ${n === 1 ? "Tag" : "Tage"}`;
  const haupt = $("#aktion");
  const [lang, kurz, anzahl] = {
    bestellen: [`${zahlBestellen} ${zahl ? "bestellen" : "offene bestellen"}${preisText} …`, `${zahlBestellen} bestellen …`, nb + nl],
    abbestellen: [`${na} ${zahl ? "abbestellen" : "bestellte abbestellen"} · ${erstattung} …`, `${na} abbestellen\n${erstattung} …`, na],
    beides: [`${nb} bestellen · ${na} abbestellen · ${netto} …`, `${nb} + ${na}\n${netto} …`, nb && na],
  }[modus];
  haupt.querySelector(".lang").textContent = lang; haupt.querySelector(".kurz").textContent = kurz;
  haupt.querySelector(".kurz").dataset.reserve = na && (nb + nl) ? `${na} abbestellen\n${erstattung} …` : "";
  haupt.disabled = !anzahl;
  const lesenText = nl ? (nb ? `${nb} bestellen und ${nl} nach dem Lesen bestellen` : `${nl} nach dem Lesen bestellen`) : "";  // für den Vorleser: die Zahlen „9 + 10“ allein sagen das nicht
  haupt.setAttribute("aria-label", modus === "bestellen" && nl ? `${lesenText} …` : lang);
  $("#aktion-menue").disabled = false;
  const eintraege = {
    bestellen: [nl ? (nb ? `${nb} sicher, ${nl} nach dem Lesen` : `${nl} nach dem Lesen`) : `${tageText(nb)}${preisText}`, nb + nl], abbestellen: [tageText(na) + " · " + erstattung, na],
    beides: [`${nb} + ${na} Tage · ${netto}${nl ? ` · ohne ${nl} ungelesene` : ""}`, nb && na],
  };
  for (const [m, [detail, anz]] of Object.entries(eintraege)) {
    const knopf = $("#modus-" + m);
    const konten = anz ? ids.flatMap(id => {
      const konto = kontoAuswahl(alle.filter(s => s.startsWith(id + "|")), m);
      return konto.anzahl ? [`${namen[id] || id} ${saldoText(konto.cent)}`] : [];
    }) : [];
    const beschreibung = anz ? [detail, "Änderung: " + konten.join(" · ")].join("\n") : (m === "beides" ? "nur wenn beides ansteht" : "keine Tage");
    knopf.querySelector(".muted").textContent = beschreibung;
    knopf.disabled = !anz;
    knopf.setAttribute("aria-checked", String(m === modus));
    knopf.setAttribute("aria-label", `${knopf.querySelector("strong").textContent}: ${anz ? beschreibung : "nicht möglich"}`);
  }
  document.querySelector(".auswahlleiste").classList.toggle("aktiv", zahl > 0);
  $("#auswahl-leeren").hidden = zahl === 0;
  for (const box of document.querySelectorAll("[data-zeile]")) {
    const gewaehlt = zustand.auswahl.has(box.dataset.zeile);
    box.classList.toggle("gewaehlt", gewaehlt);
    const eingabe = box.querySelector("input");
    if (eingabe) eingabe.checked = gewaehlt;  // Kästchen und Auswahl bleiben gleich, auch wenn die Leiste die Woche automatisch wählt
  }
  for (const q of document.querySelectorAll("[data-quadrat]")) {
    const [kindId, datum] = q.dataset.quadrat.split("|");
    const kind = ((zustand.uebersicht || {}).kinder || []).find((k) => k.id === kindId);
    if (kind) quadratSetzen(q, kind, kind.tage.find((t) => t.datum === datum), datum);  // Auswahl, Wählbarkeit und Beschriftung folgen dem Stand
  }
  for (const kasten of document.querySelectorAll("#wochenkarte input.gruppenkasten")) gruppeAnzeigen(kasten);
  for (const knopf of document.querySelectorAll("button.wochenwahl")) wochenwahlSetzen(knopf, ((zustand.uebersicht || {}).kinder || []));
  const aufgaben = document.querySelector(".aufgaben");
  if (aufgaben && zustand.uebersicht && !aufgaben.contains(document.activeElement)) aufgaben.replaceWith(aufgabenListe(zustand.uebersicht));
  abrufSperreAnwenden();  // auch nach dem Neuaufbau der Ansicht
  const platz = $("#auswahlliste-platz");
  const neu = auswahlHinweis(zustand.kinder || []);
  const alt = $("#auswahlliste");
  if (neu && alt) {  // derselbe Knopf bleibt stehen (Fokus, Rückkehr nach dem Schließen), nur Text und zugänglicher Name ändern sich
    alt.replaceChildren(...neu.childNodes);
    alt.setAttribute("aria-label", neu.getAttribute("aria-label"));
  }
  else platz.replaceChildren(...(neu ? [neu] : []));
  auswahlAnpassen();
}

function ausserhalbEintraege() {
  const sichtbar = new Set([...document.querySelectorAll("#wochenkarte [data-zeile]")].map((z) => z.dataset.zeile));
  return [...zustand.auswahl].filter((s) => !sichtbar.has(s)).sort((a, b) => a.split("|")[1].localeCompare(b.split("|")[1]) || a.localeCompare(b));
}
function auswahlHinweis(kinder) {
  const n = ausserhalbEintraege().length;
  if (!n) return null;
  return el("button", {klasse: "chip-knopf", type: "button", id: "auswahlliste", "aria-haspopup": "dialog", title: "Vorschau mit allen gewählten Tagen öffnen",
    "aria-label": `${n} gewählte ${n === 1 ? "Tag" : "Tage"} nicht in der Ansicht, anzeigen`, onclick: () => aktionStarten(zustand.aktionEff)}, symbol("ausserhalb"), `${n} außerhalb`);
}
/* Die Häkchen gelten nur in diesem Fenster. Erst die Bestätigung entfernt Tage aus der Auswahl der Wochenansicht. */
function abwahlFragen(f, anzahl, uebernehmen) {
  const frage = el("dialog", {closedBy: "any", "aria-labelledby": "abwahl-titel", id: "abwahl-frage"});
  const zurueck = el("button", {klasse: "knopf", type: "button", onclick: () => frage.close()}, "Zurück zur Vorschau");
  const schliessen = (speichern) => {
    frage.close();
    if (speichern) uebernehmen();
    f.close();
  };
  frage.append(el("h2", {id: "abwahl-titel"}, `${anzahl} ${anzahl === 1 ? "Tag" : "Tage"} wirklich abwählen?`),
    el("p", {}, "Das ändert nur deine Auswahl. Es wird nichts bestellt oder abbestellt."),
    el("div", {klasse: "zeile"},
      el("button", {klasse: "knopf haupt", type: "button", onclick: () => schliessen(true)}, "Abwahl übernehmen"),
      el("button", {klasse: "knopf", type: "button", onclick: () => schliessen(false)}, "Bisherige Auswahl behalten"), zurueck));
  f.append(frage);
  frage.addEventListener("close", () => frage.remove(), {once: true});
  frage.showModal();
  zurueck.focus();
}

function vorschauFenster(ab, be, hinweis = null, {kuerzen = null, zeitraum = null} = {}) {
  const abwahl = new Set(), kaesten = new Map(), aussen = new Set(ausserhalbEintraege());
  const hinweise = el("div", {}), status = el("p", {klasse: "meldung", id: "lesen-status", role: "status", hidden: true});
  const liste = el("div", {klasse: "v-liste"}, status, hinweis, hinweise);
  const ok = el("button", {klasse: "knopf haupt", type: "button", id: "bestaetigen"});
  const abbrechen = el("button", {klasse: "knopf", type: "button",
    onclick: () => f.requestClose()}, kuerzen ? "Schließen" : "Abbrechen");
  const titel = ab && be ? "abbestellen und bestellen" : ab ? "abbestellen" : "bestellen";
  const f = fensterOeffnen(kuerzen ? "Auswahl verkleinern" : "Vorschau: " + titel, liste, el("div", {klasse: "zeile v-aktionen"}, kuerzen ? null : ok, abbrechen));
  const konten = zeitraum?.konten || {...zustand.auswahlKonto};
  let version = 0;
  function uebernehmen() {
    if (!zeitraum && !abwahl.size) return;
    if (zeitraum) {
      // Beim Verkleinern zeigt die Tabelle nur den zu großen Teil. Die Gegenaktion bleibt gewählt.
      for (const tag of kuerzen ? zeitraum.auswahl : aktiv) {
        if (abwahl.has(tag)) continue;
        const id = tag.split("|")[0];
        zustand.auswahl.add(tag);
        zustand.auswahlKonto[id] = konten[id];
      }
    } else {
      for (const tag of abwahl) zustand.auswahl.delete(tag);
    }
    abwahl.clear();
    auswahlAktualisieren();
  }
  f.oncancel = (e) => {
    if (!abwahl.size) return;
    e.preventDefault();
    abwahlFragen(f, abwahl.size, uebernehmen);
  };

  function kasten(tage, name, text, einzeln = false) {
    const feld = el("input", {type: "checkbox", klasse: einzeln ? "gruppenkasten v-abwahl" : "gruppenkasten", checked: true,
      "aria-label": name, onchange: () => {
        for (const tag of tage) {
          if (feld.checked) abwahl.delete(tag); else abwahl.add(tag);
        }
        for (const [k, gruppe] of kaesten) {
          const n = gruppe.filter((tag) => abwahl.has(tag)).length;
          k.checked = !n;
          k.indeterminate = n > 0 && n < gruppe.length;
        }
        if (kuerzen) grenzeAnzeigen(); else aktualisieren();
      }});
    kaesten.set(feld, tage);
    return el("label", {klasse: "v-wahl"}, text, feld);
  }
  if (aussen.size) liste.append(kasten([...aussen], "Alle außerhalb", `Alle außerhalb (${aussen.size})`));
  const aktiv = new Set();
  function tabelle(t, aktion) {
    const tbody = t.tBodies[0], wochen = new Map();
    for (const z of [...tbody.rows]) {
      const s = z.dataset.tag, datum = s.split("|")[1], m = montagVon(datum);
      aktiv.add(s);
      if (!wochen.has(m)) wochen.set(m, []);
      wochen.get(m).push(z);
      const name = z.querySelector("strong").textContent;
      if (aussen.has(s)) z.querySelector(".v-tag").append(el("div", {klasse: "muted small"}, "außerhalb"));
      z.querySelector(".v-preis").append(kasten([s], `${name} ${datumKurz(datum)} · ${aktion}`, null, true));
      const wirkung = z.querySelector(".v-aktion");
      wirkung.replaceChildren(el("span", {klasse: "v-ein"}, ...wirkung.childNodes), el("span", {klasse: "v-aus"}, "Abgewählt"));
    }
    for (const m of [...wochen.keys()].sort()) {
      const zeilen = wochen.get(m).sort((a, b) => a.dataset.tag.split("|")[1].localeCompare(b.dataset.tag.split("|")[1]));
      const kw = "KW " + kalenderwoche(m);
      const woche = kasten(zeilen.map((z) => z.dataset.tag), `${kw} · ${aktion}`, `Woche (${zeilen.length})`);
      tbody.append(el("tr", {klasse: "v-woche"}, el("th", {colSpan: 4}, el("div", {klasse: "v-gruppe"}, kw, woche))), ...zeilen);
    }
    liste.append(t);
  }
  const abschnitt = (id, klasse = "") => {
    const h = el("h3", {klasse: "vorschau-teil " + klasse, id: "vorschau-" + id});
    liste.append(h);
    return h;
  };
  // Oberhalb des Auftragslimits gibt es noch keine geprüften Preise und keinen Sendeknopf.
  function grenzeAnzeigen() {
    const n = [...aktiv].filter((tag) => !abwahl.has(tag)).length;
    const grenze = kuerzen.maxEssen;
    const weitere = zeitraum ? zeitraum.auswahl.size - aktiv.size : 0;
    const andereAktion = kuerzen.aktion === "bestellen" ? "Abbestellen" : "Bestellen";
    hinweise.replaceChildren(el("p", {klasse: "meldung", role: "status"},
      `${n} zum ${kuerzen.aktion === "bestellen" ? "Bestellen" : "Abbestellen"} gewählt. ` +
      (weitere ? `Zum ${andereAktion} ${weitere === 1 ? "bleibt 1 Tag" : `bleiben ${weitere} Tage`} ausgewählt. ` : "") +
      `Die Vorschau prüft höchstens ${MAX_TAGE_AUFTRAG} je Auftrag. ` +
      `Pro Auftrag sind bis zu ${grenze} Essen möglich. ` +
      (n > grenze ? `Verkleinere die Auswahl auf ${grenze} Tage, damit alle in einen Auftrag passen.` : "Übernimm die Abwahl beim Schließen und öffne die Vorschau erneut.")));
  }
  if (kuerzen) {
    const {tage, aktion, kinder} = kuerzen;
    const namen = new Map(kinder.map((k) => [k.id, k.name]));
    tabelle(el("table", {klasse: "vorschau-tabelle"}, el("tbody", {}, tage.map(({kind, datum}) =>
      el("tr", {"data-tag": kind + "|" + datum},
        el("td", {klasse: "v-kind"}, el("strong", {}, namen.get(kind))),
        el("td", {klasse: "v-tag"}, datumKurz(datum)),
        el("td", {klasse: "v-aktion"}, "Noch nicht geprüft"),
        el("td", {klasse: "v-preis"}))))), aktion);
  }
  const abTitel = ab && be && abschnitt("abbestellen", "abbestellen");
  if (ab) tabelle(vorschauTabelle(ab.v, "abbestellen", ab.trotz), "abbestellen");
  const beTitel = be?.v && (ab || be.lesen.length) && abschnitt(ab ? "bestellen" : "sicher");
  if (be?.v) tabelle(vorschauTabelle(be.v, "bestellen", []), "bestellen");
  const lesenTitel = be?.v && be.lesen.length && abschnitt("lesen");
  if (be?.lesen.length) tabelle(lesenTabelle(be.lesen), "lesen und bestellen");
  const weitere = [...aussen].filter((s) => !aktiv.has(s));
  if (weitere.length) {
    const namen = Object.fromEntries(zustand.kinder.map((k) => [k.id, k.name]));
    liste.append(el("h3", {klasse: "vorschau-teil"}, "Außerhalb · bei dieser Aktion unverändert"));
    for (const s of weitere) {
      const [id, datum] = s.split("|");
      const stand = ({bestellt: "bestellt", nicht_bestellt: "nicht bestellt"})[zustand.preise[s]?.status] || "Stand unbekannt";
      liste.append(kasten([s], null, `${namen[id]} ${datumKurz(datum)} · ${stand}`));
    }
  }

  // Der Dienst bindet die Bestätigung an genau die verbleibenden Kinder, Menüs und Preise.
  async function aktualisieren() {
    const nr = ++version;
    ok.disabled = true;
    ok.textContent = "Vorschau wird aktualisiert …";
    status.hidden = true;
    const behalten = (t) => !abwahl.has(t.kind + "|" + t.datum);
    async function teil(alt) {
      if (!alt) return null;
      const tage = alt.tage.filter(behalten), lesen = alt.lesen.filter(behalten);
      if (!tage.length) return lesen.length ? {...alt, v: null, tage, lesen, gewaehlt: []} : null;
      const aktion = alt.v.aktion;
      const r = await api("POST", "vorschau", {aktion, tage, konten: Object.fromEntries(tage.map((t) => [t.kind, konten[t.kind]]))});
      if (!r.ok) throw new Error(r.daten.fehler);
      const v = r.daten;
      // Eine Änderung seit dem Öffnen darf nicht unter einer unveränderten Tabellenzeile bestätigt werden.
      const vorher = new Map(alt.v.kinder.flatMap((k) => k.tage.map((t) => [k.kind + "|" + t.datum, t])));
      const erwartet = new Set(tage.map((t) => t.kind + "|" + t.datum));
      const gleich = v.aktion === aktion && v.kinder.every((k) => k.tage.every((t) => {
        const tag = k.kind + "|" + t.datum;
        if (!erwartet.delete(tag)) return false;
        const a = vorher.get(tag);
        return a && ["art", "preis_cent", "menue", "gericht", "bestellfrist_vorbei"].every((feld) => a[feld] === t[feld]);
      }));
      if (!gleich || erwartet.size) throw new Error("Der Stand hat sich geändert. Bitte öffne die Vorschau erneut.");
      return {...alt, v, tage, lesen, gewaehlt: alt.gewaehlt.filter(behalten), trotz: fristTrotz(v)};
    }
    try {
      const [a, b] = await Promise.all([teil(ab), teil(be)]);
      if (version === nr && liste.isConnected && f.open) anzeigen(a, b);
    } catch (fehler) {
      if (version !== nr || !liste.isConnected || !f.open) return;
      ok.textContent = "Vorschau nicht möglich";
      hinweise.replaceChildren(el("p", {klasse: "meldung schlecht"}, fehler.message));
      liste.scrollTop = 0;
    }
  }

  function anzeigen(a, b) {
    const na = a?.v.anzahl || 0, nb = b?.v?.anzahl || 0, nl = b?.lesen.length || 0;
    const tage = (n) => `${n} ${n === 1 ? "Tag" : "Tage"}`;
    if (abTitel) abTitel.textContent = `Abbestellen (${tage(na)})`;
    if (beTitel) beTitel.textContent = `${ab ? "Bestellen" : "Sicher"} (${tage(nb)})`;
    if (lesenTitel) lesenTitel.textContent = `Lesen und gleich bestellen (${tage(nl)})`;
    hinweise.replaceChildren();
    if (nl) hinweise.append(el("p", {klasse: "meldung", id: "lesen-hinweis"},
      (nb ? `${nb} Essen zuletzt gelesen zu ${euro(b.v.summe_cent)}. ` : "") + `${tage(nl)} ${nl === 1 ? "wird" : "werden"} beim Bestellen gelesen und gleich bestellt, wenn MensaMax ${nl === 1 ? "ihn" : "sie"} anbietet. `
      + `Bei dieser Auswahl gilt für ${nb ? "alle Tage" : nl === 1 ? "ihn" : "sie"} der Preis, den MensaMax beim Klick zeigt, auch wenn er höher oder unbekannt ist. Abweichungen stehen danach im Ergebnis.`));
    if (!nl && (a || b)) hinweise.append(guthabenVorschau((b || a).kinder, a?.v, b?.v));
    if (a) hinweise.append(...vorschauHinweise(a.v, a.trotz, "abbestellen", a.kinder));
    if (b?.v) hinweise.append(...vorschauHinweise(b.v, [], "bestellen", b.kinder, a?.v));
    $("#fenster-titel").textContent = "Vorschau: " + (a && !b ? "abbestellen" : b && !a ? "bestellen" : titel);
    const verb = a?.trotz.length ? "trotzdem abbestellen" : "abbestellen";
    ok.disabled = Boolean(a?.v.pause || b?.v?.pause || (a && !na) || (b && !nb && !nl) || (!a && !b));
    if (nl) ok.textContent = (nb ? `${nb} bestellen + ` : "") + `${nl} lesen und bestellen`;
    else if (a && b) ok.textContent = `${nb} Essen bestellen und ${na} ${verb} (${saldoText(saldo(a.v, b.v))})`;
    else if (a) ok.textContent = `${na} Essen ${verb} (${saldoText(saldo(a.v))})`;
    else if (b) ok.textContent = `${nb} Essen bestellen (${b.v.ohne_preis ? "Betrag offen" : euro(b.v.summe_cent)})`;
    else ok.textContent = "Keine Tage gewählt";
    ok.title = nl ? "LunchLoop liest jede Woche bei MensaMax und bestellt gleich alles, was angeboten wird." : a && b
      ? "Zuerst abbestellen, danach bestellen. LunchLoop prüft das Ergebnis bei MensaMax."
      : "LunchLoop sendet nur die angehakten Aktionen und prüft das Ergebnis bei MensaMax.";
    ok.onclick = () => {
      if (ok.disabled) return;
      if (nl && abrufLaeuft()) {
        status.hidden = false;
        status.textContent = "Es läuft gerade ein MensaMax-Abruf. Bitte kurz warten und erneut bestätigen. Es wurde nichts gesendet.";
        liste.scrollTop = 0;
        return;
      }
      uebernehmen();
      if (nl) return lesenDannBestellen(b, ok, status);
      if (a && b) return sendenBeides(a, b, ok);
      const teil = a || b;
      return senden(teil.v, teil.v.aktion, teil.tage, teil.gewaehlt, ok, teil.trotz);
    };
  }
  if (kuerzen) grenzeAnzeigen(); else anzeigen(ab, be);
  f.scrollTop = 0;
}

/* „Eigener Zeitraum“: Kalender mit zwei Monaten. Der erste Klick wählt den Beginn, der zweite das Ende. Das Ende liegt nie vor dem Beginn (ein früherer Tag
   wird zum neuen Beginn) und höchstens 12 Wochen danach; Tage vor heute sind gesperrt. Übernommen wird erst mit „Übernehmen“. */
const MONATE = ["Januar", "Februar", "März", "April", "Mai", "Juni", "Juli", "August", "September", "Oktober", "November", "Dezember"];
function letzterTagImZeitraum(von) { return isoPlus(montagVon(von), 7 * WOCHEN_MAX - 1); }
function kalenderOeffnen() {
  const fenster = $("#kalender");
  const heute = heuteIso();
  let von = zustand.eigen ? zustand.eigen.von : null, bis = zustand.eigen ? zustand.eigen.bis : null;
  let monat = (von || heute).slice(0, 8) + "01";  // erster Tag des linken Monats
  const titel = el("h2", {id: "kalender-titel"}, "Eigener Zeitraum");
  const status = el("p", {klasse: "kal-status", role: "status", "aria-live": "polite"});
  const uebernehmen = el("button", {klasse: "knopf haupt", type: "button", id: "kal-uebernehmen"}, "Übernehmen");
  const monate = el("div", {klasse: "kal-monate"});
  const naechsterMonat = (iso, n) => { const d = new Date(iso + "T12:00:00"); d.setDate(1); d.setMonth(d.getMonth() + n); return isoPlus(`${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-01`, 0); };
  const gesperrt = (d) => d < heute || (!!von && !bis && d > letzterTagImZeitraum(von));
  const waehlen = (d) => {
    if (!von || bis) { von = d; bis = null; }  // neuer Beginn
    else if (d < von) von = d;  // ein früherer Tag wird zum Beginn, das Ende liegt nie davor
    else bis = d;
    zeichnen();
    fenster.querySelector(`[data-kal="${d}"]`)?.focus();
  };
  const monatBlock = (erster) => {
    const d = new Date(erster + "T12:00:00");
    const tage = [];
    const versatz = (d.getDay() + 6) % 7;
    for (let i = 0; i < versatz; i += 1) tage.push(el("span", {"aria-hidden": "true"}));
    const monatEnde = new Date(d.getFullYear(), d.getMonth() + 1, 0).getDate();
    for (let n = 1; n <= monatEnde; n += 1) {
      const iso = `${erster.slice(0, 8)}${String(n).padStart(2, "0")}`;
      const imBereich = !!von && iso >= von && iso <= (bis || von);
      const name = new Date(iso + "T12:00:00").toLocaleDateString("de-DE", {weekday: "long", day: "numeric", month: "long", year: "numeric"});
      tage.push(el("button", {type: "button", klasse: "kal-tag" + (imBereich ? " im-bereich" : "") + (iso === von || iso === (bis || von) ? " rand" : "") + (iso === heute ? " heute" : ""),
        "data-kal": iso, disabled: gesperrt(iso), "aria-pressed": imBereich ? "true" : "false",
        "aria-label": name + (iso === von ? ", Beginn" : "") + (bis && iso === bis ? ", Ende" : ""), onclick: () => waehlen(iso)}, String(n)));
    }
    return el("div", {klasse: "kal-monat"}, el("strong", {klasse: "kal-name"}, `${MONATE[d.getMonth()]} ${d.getFullYear()}`),
      el("div", {klasse: "kal-raster", role: "group", "aria-label": `${MONATE[d.getMonth()]} ${d.getFullYear()}`},
        WOCHENTAGE_ALLE.map(([, text]) => el("span", {klasse: "kal-kopf small muted", "aria-hidden": "true"}, text)), tage));
  };
  const zeichnen = () => {
    monate.replaceChildren(monatBlock(monat), monatBlock(naechsterMonat(monat, 1)));
    const wochen = von && bis ? zeitraumWochen(von, bis) : 0;
    status.textContent = von && bis ? `${datumKurz(von)} bis ${datumKurz(bis)} · ${wochen === 1 ? "1 Woche" : wochen + " Wochen"} (KW ${kalenderwoche(montagVon(von))}${wochen > 1 ? "–" + kalenderwoche(montagVon(bis)) : ""})`
      : von ? `Beginn ${datumKurz(von)}. Jetzt das Ende wählen (höchstens ${WOCHEN_MAX} Wochen).` : "Beginn wählen.";
    uebernehmen.disabled = !(von && bis);
  };
  const blaettern = (n) => { monat = naechsterMonat(monat, n); zeichnen(); };
  uebernehmen.onclick = async () => {
    if (!von || !bis || bis < von || zeitraumWochen(von, bis) > WOCHEN_MAX) return;  // Beginn und Ende müssen gültig sein
    zeitraumLaedt();
    zustand.eigen = {von, bis};
    zustand.spanne = zeitraumWochen(von, bis);
    zustand.von = montagVon(von);
    zustand.fensterVon = null;
    zustand.wochen = fensterWochen();
    fenster.close();
    await neuLaden();
    document.getElementById("eigener-zeitraum")?.focus();
  };
  fenster.onkeydown = (e) => {  // Pfeiltasten bewegen sich durch die Tage
    const tag = e.target.closest && e.target.closest("[data-kal]");
    const schritt = {ArrowLeft: -1, ArrowRight: 1, ArrowUp: -7, ArrowDown: 7}[e.key];
    if (!tag || !schritt) return;
    e.preventDefault();
    const ziel = isoPlus(tag.dataset.kal, schritt);
    if (gesperrt(ziel)) return;  // ein gesperrter Tag ist kein Ziel: der Fokus bleibt, nichts wird neu gezeichnet
    if (ziel < monat) blaettern(-1); else if (ziel >= naechsterMonat(monat, 2)) blaettern(1);
    fenster.querySelector(`[data-kal="${ziel}"]`)?.focus();  // nach dem Neuzeichnen: der neu erzeugte Knopf des Zieltags
  };
  fenster.replaceChildren(el("div", {klasse: "kopf"}, titel, el("button", {klasse: "schliessen", type: "button", "aria-label": "Kalender schließen", onclick: () => fenster.close()}, "×")),
    el("div", {klasse: "kal-wrap"},
      el("div", {klasse: "kal-leiste"}, el("button", {klasse: "knopf", type: "button", "aria-label": "Früherer Monat", onclick: () => blaettern(-1)}, symbol("zurueck")),
        el("button", {klasse: "knopf", type: "button", "aria-label": "Späterer Monat", onclick: () => blaettern(1)}, symbol("weiter"))),
      monate),
    el("div", {klasse: "kal-unten"}, status,
      el("div", {klasse: "kal-fuss"}, el("button", {klasse: "knopf", type: "button", onclick: () => fenster.close()}, "Abbrechen"), uebernehmen)));
  fenster.setAttribute("aria-labelledby", "kalender-titel");
  zeichnen();
  if (!fenster.open) fenster.showModal();
}

function zeitraumWochen(von, bis) {
  const montag = (iso) => { const d = new Date(iso + "T12:00:00"); d.setDate(d.getDate() - ((d.getDay() + 6) % 7)); return d; };
  return Math.round(kalendertage(montag(von), montag(bis)) / 7) + 1;
}

// Positive Beträge erhöhen das Guthaben. Ein fehlender Preis lässt den Saldo offen.
function saldoText(cent) {
  return cent == null ? "Betrag offen" : (cent > 0 ? "+" : "") + euro(cent);
}
function saldo(ab, be) {
  return ab?.ohne_preis || be?.ohne_preis ? null : (ab?.summe_cent || 0) - (be?.summe_cent || 0);
}
function guthabenText(kind) { return "Guthaben " + euro(kind.guthaben_cent); }
function guthabenStand(kind) {
  const stand = kind.guthaben_abgerufen;  // Abrufzeit des Guthabens selbst, nicht der sichtbaren Essenszeilen
  return stand ? "Stand " + zeit(stand) : "noch nicht abgerufen";
}

function abrufText(a) {
  if (!a || a.zustand === "leer") return "Noch nicht abgerufen.";
  if (a.zustand === "laeuft") return "MensaMax wird gelesen …";
  return a.text || a.meldung || (a.zustand === "fertig" ? "Abruf fertig." : "Abruf nicht erfolgreich.");
}

/* alle = false: nur der angezeigte Zeitraum (schnell); alle = true: das ganze Fenster der Übersicht (zwölf Wochen, dauert länger). */
async function abrufen(alle = false) {
  const sperren = (an) => { for (const k of document.querySelectorAll("#abrufen, #abrufen-alle, [data-abrufen]")) k.disabled = an || abrufGesperrt(); };
  if (zustand.laedt) return;  // der Zeitraum wechselt gerade: gelesen wird erst, wenn der angezeigte Zeitraum feststeht
  if (zustand.abrufLokal) return;  // dieses Fenster startet oder liest schon: nie ein zweiter Start
  zustand.abrufLokal = true;  // gilt ab hier, auch vor der Antwort auf den Start: eine Statusabfrage dazwischen gibt die Knöpfe nicht frei
  zustand.abrufAbgelehnt = null;  // ein neuer Start ersetzt den Grund einer früheren Ablehnung
  sperren(true);
  const grenze = zustand.status && zustand.status.abrufbar_bis;  // letzter abrufbarer Montag
  const heute = montagVon(heuteIso());
  const sichtbarVon = zustand.von || fensterVon(), sichtbarBis = bereichBis(sichtbarVon);
  const fenster = alle ? fensterVon() : sichtbarVon;
  const datum = fenster < heute ? heute : fenster;  // vergangene Wochen lassen sich nicht abrufen: ab der laufenden Woche lesen
  const montageBis = (iso) => new Date(montagVon(iso) + "T12:00:00");
  let wochen = alle ? zustand.wochen - Math.round(kalendertage(new Date(fenster + "T12:00:00"), new Date(datum + "T12:00:00")) / 7)
    : Math.floor(kalendertage(new Date(datum + "T12:00:00"), montageBis(sichtbarBis)) / 7) + 1;  // der angezeigte Zeitraum, nur seine Wochen
  if (grenze) {
    const montag = new Date(datum + "T12:00:00"); montag.setDate(montag.getDate() - ((montag.getDay() + 6) % 7));
    wochen = Math.min(wochen, Math.floor(kalendertage(montag, new Date(grenze + "T12:00:00")) / 7) + 1);
  }
  // Der kurze Abruf liest nur den sichtbaren Zeitraum und braucht dort eine abrufbare Woche; der Übersichtsknopf liest das ganze Fenster und hängt nicht an der Tabellenwoche.
  const leer = wochen < 1 || (!alle && (sichtbarBis < heute || (grenze && sichtbarVon > isoPlus(grenze, 6))));
  if (leer) { zustand.abrufLokal = false; sperren(false); zustand.abrufAbgelehnt = "Dieser Zeitraum liegt außerhalb der abrufbaren Wochen."; $("#abrufstand").textContent = zustand.abrufAbgelehnt; return; }  // nie eine Anfrage für null oder negative Wochen, nie für unsichtbare Wochen allein
  const teil = alle && wochen < zustand.wochen;
  zustand.abrufTeil = teil ? ` (nur ${wochen} von ${zustand.wochen} angezeigten Wochen)` : "";  // bleibt nach dem Neuaufbau der Ansicht sichtbar
  const r = await api("POST", "abruf", {datum, wochen});
  const zeigen = (text) => { const e = $("#abrufstand"); if (e) e.textContent = text; };  // die Ansicht kann inzwischen gewechselt haben
  if (!r.ok) {
    zustand.abrufLokal = false;  // abgelehnter Start: die Sperre richtet sich wieder nach dem Stand des Dienstes
    zustand.abrufAbgelehnt = r.daten.fehler;  // bleibt bis zum nächsten Start sichtbar, auch nach Statusabfragen
    zeigen(r.daten.fehler); sperren(false);
    // Ein abgelehnter Start kann den Abrufstand entwertet haben: Zeilen sofort neu lesen.
    if (!await statusLaden()) { zeilenUnbekannt(); return; }  // ohne gültigen Status keine alten Zeilen stehen lassen
    if ($("#wochenkarte")) await statusZeilenAktualisieren();
    return;
  }
  if (teil) zeigen(`Es werden nur ${wochen} von ${zustand.wochen} angezeigten Wochen gelesen (vergangene Wochen und Wochen weiter voraus sind bei MensaMax nicht abrufbar).`);
  zustand.abrufLokal = true;  // dieses Fenster schreibt den Abrufstand selbst, bis der Abruf endet
  const warten = async () => {
    const s = await api("GET", "abruf");
    if (!(teil && s.daten.zustand === "laeuft")) zeigen(abrufText(s.daten) + (teil ? ` (nur ${wochen} von ${zustand.wochen} angezeigten Wochen)` : ""));
    if (s.daten.zustand === "laeuft") { setTimeout(warten, 1500); return; }
    zustand.abrufLokal = false;
    sperren(false);
    await statusLaden();
    if ((location.hash || "#/woche").startsWith("#/woche") && !$("#fenster").open) neuLaden();
  };
  warten();
}

function auswahlTage(fest = null) {  // fest: eine beim Start festgehaltene Auswahl (Kopie), sonst die aktuelle
  return [...(fest ? fest.auswahl : zustand.auswahl)].map((s) => { const [kind, datum] = s.split("|"); return {kind, datum}; });
}

/* Menüzeile, aus der ein Kind bestellt wird (Standardmenü des Kindes oder das aus den Einstellungen). */
function menueDe(kindId) { const k = zustand.uebersicht && zustand.uebersicht.kinder.find((x) => x.id === kindId); return k ? k.menue : null; }

/* Liest den aktuellen Stand, prüft die Auswahl und holt die Vorschau des Dienstes für eine Aktion. Rückgabe: {v, tage, gewaehlt, trotz}, {leer: true}
   (nur mit leerOk: unter den gewählten Tagen ist für diese Aktion keiner) oder null, wenn ein Fenster mit dem Grund gezeigt wurde. */
async function vorschauLaden(aktion, {leerOk = false, lesenOk = false, nur = null, fest = null} = {}) {
  const marke = zustand.dialogNr, adresse = location.hash;
  const offen = $("#fenster").open;
  const zeitraum = fest?.konten ? fest : null;
  const verfallen = () => {
    if (zustand.dialogNr !== marke || location.hash !== adresse || (offen && !$("#fenster").open)) return true;
    if (!zeitraum) return false;
    // Eine zwischenzeitliche manuelle Wahl oder ein anderer Zeitraum hat Vorrang vor dem Vorschlag.
    if (zustand.laedt || zustand.auswahl.size) return true;
    const jetzt = zeitraum.stati.flatMap(wochenTage);
    return jetzt.length !== zeitraum.auswahl.size || jetzt.some(({schluessel: s}) =>
      !zeitraum.auswahl.has(s) || zustand.menueTag[s] !== zeitraum.menue[s]);
  };
  const aktuell = await api("GET", uebersichtPfad());
  if (verfallen()) return null;
  if (!aktuell.ok) { fensterOeffnen("Vorschau nicht möglich", el("p", {klasse: "meldung schlecht"}, "Der aktuelle Stand konnte nicht geladen werden. Es wurde nichts gesendet. " + aktuell.daten.fehler)); return null; }
  const verworfen = auswahlPruefen(aktuell.daten.kinder, zeitraum);
  if (verworfen.length) {
    fensterOeffnen("Auswahl verworfen", el("p", {}, `${verworfen.join(", ")}: Das Kind oder sein MensaMax-Konto wurde geändert oder entfernt. Die Auswahl dafür wurde verworfen. Bitte die Tage neu ankreuzen.`));
    neuLaden();
    return null;
  }
  const wunsch = aktion === "bestellen" ? "nicht_bestellt" : "bestellt";  // je Aktion nur die passenden Tage der Auswahl
  const tage = auswahlTage(fest).filter((t) => ((zustand.preise || {})[t.kind + "|" + t.datum] || {}).status === wunsch && (!nur || nur.has(t.kind + "|" + t.datum)))  // nur: nach dem Lesen gilt nie ein Tag, den die Vorschau vorher nicht zeigte
    .map((t) => { const m = aktion === "bestellen" ? (fest ? fest.menue : zustand.menueTag)[t.kind + "|" + t.datum] : null; return m ? {...t, menue: m} : t; });  // Menü je Tag nur beim Bestellen und nur, wenn gewählt
  // Ungelesene Tage (nur beim Bestellen): Der Dienst kennt ihren Stand nicht, sie gehen nie in die Vorschau des Dienstes, sondern werden erst gelesen.
  const lesen = lesenOk && aktion === "bestellen" ? auswahlTage(fest).filter((t) => ((zustand.preise || {})[t.kind + "|" + t.datum] || {}).status === "unbekannt" && ungelesenLesbar(t.kind + "|" + t.datum))
    .map((t) => { const m = (fest ? fest.menue : zustand.menueTag)[t.kind + "|" + t.datum]; return m ? {...t, menue: m} : t; }) : [];  // das gewählte Menü gilt auch für einen ungelesenen Tag
  const kontenAlle = Object.fromEntries(Object.entries(zeitraum?.konten || zustand.auswahlKonto).filter(([id]) => [...tage, ...lesen].some((t) => t.kind === id)));  // für den Dienst: Zuordnung beim Ankreuzen
  function verkleinern(maxEssen) {
    vorschauFenster(null, null, null, {zeitraum, kuerzen: {tage: [...tage, ...lesen], aktion, kinder: aktuell.daten.kinder, maxEssen}});
    return null;
  }
  if (tage.length + lesen.length > MAX_TAGE_AUFTRAG) return verkleinern(zustand.status.max_essen);
  if (!tage.length && lesen.length) return {v: null, tage, gewaehlt: [], trotz: [], lesen, konten: kontenAlle, kinder: aktuell.daten.kinder};
  if (!tage.length) {
    if (leerOk) return {leer: true};
    fensterOeffnen("Nichts gewählt", el("p", {}, aktion === "bestellen" ? "Unter den gewählten Tagen ist keiner noch nicht bestellt." : "Unter den gewählten Tagen ist keiner bestellt."));
    return null;
  }
  const konten = Object.fromEntries(Object.entries(zeitraum?.konten || zustand.auswahlKonto).filter(([id]) => tage.some((t) => t.kind === id)));
  const r = await api("POST", "vorschau", {aktion, tage, konten});  // der Dienst prüft die beim Ankreuzen gemerkte Zuordnung
  if (r.status === 409 && r.daten.verworfen) {
    for (const id of r.daten.verworfen) auswahlVerwerfen(id);
    if (verfallen()) return null;
    fensterOeffnen("Auswahl verworfen", el("p", {}, r.daten.fehler));
    neuLaden();
    return null;
  }
  if (verfallen()) return null;
  if (r.status === 400 && r.daten.max_essen) return verkleinern(r.daten.max_essen);
  if (!r.ok) { fensterOeffnen("Vorschau nicht möglich", el("p", {klasse: "meldung schlecht"}, r.daten.fehler)); return null; }
  const v = r.daten;
  const gewaehlt = v.kinder.flatMap((k) => k.tage.filter((t) => t.art === aktion).map((t) => ({kind: k.kind, datum: t.datum, preis_cent: t.preis_cent, ...(t.menue ? {menue: t.menue} : {})})));  // menue: das Menü, das die Vorschau gezeigt hat
  return {v, tage, gewaehlt, trotz: fristTrotz(v), lesen, konten: kontenAlle, kinder: aktuell.daten.kinder};  // kinder: der eben gelesene Stand, für die Guthabenwarnung der Vorschau
}

/* --- Ungelesene Tage direkt bestellen ------------------------------------------------------------------------------ */
/* Die Vorschau mit ungelesenen Tagen: Für sie steht noch kein Preis fest. Mit der Bestätigung liest der Dienst je Woche die Seite und bestellt gleich alles, was
   MensaMax anbietet, zum Preis, den MensaMax dabei zeigt (Entscheidung vom 21.12.2026, lesenDannBestellen; gemeinsamer Bestellkern: vorschau.durchgang_vorschau).
   Abweichende oder unbekannte Preise stehen danach im Ergebnis. */
function lesenTabelle(lesen) {
  const namen = Object.fromEntries((zustand.kinder || []).map((k) => [k.id, k.name]));
  return el("table", {klasse: "vorschau-tabelle", id: "lesen-tabelle"}, el("thead", {}, el("tr", {}, el("th", {scope: "col"}, "Kind"), el("th", {scope: "col"}, "Tag"), el("th", {scope: "col"}, "Aktion"), el("th", {scope: "col", klasse: "v-preis"}, "Preis"))),
    el("tbody", {}, lesen.map((t) => el("tr", {"data-tag": t.kind + "|" + t.datum, "data-lesen": t.kind + "|" + t.datum},
      el("td", {klasse: "v-kind"}, el("strong", {}, namen[t.kind] || t.kind)), el("td", {klasse: "v-tag"}, datumKurz(t.datum)),
      el("td", {klasse: "v-aktion"}, "Lesen und bestellen", el("span", {klasse: "muted small"}, "bestellt, wenn MensaMax den Tag anbietet")),
      el("td", {klasse: "v-preis"}, "Preis laut MensaMax")))));
}

/* Der nachgeladene Stand eines Tages außerhalb des geladenen Fensters (zustand.preise) in der Form eines Tages der Übersicht. */
function tagAusMerkung(schluessel) {
  const p = (zustand.preise || {})[schluessel];
  return p && p.status !== "unbekannt" ? {status: p.status, frist_bestellen_vorbei: p.frist, keine_ausgabe: p.keine_ausgabe} : null;
}

/* Warum ein ungelesener Tag nicht bestellt wurde, wenn das Ergebnis keinen Grund nennt: der Stand nach dem Durchgang. */
/* Grund eines nicht gesendeten Tages im Ergebnis des Durchgangs: „schon bestellt“ ausdrücklich ohne Senden. */
function uebersprungenText(grund) {
  return grund === "schon bestellt" ? "Schon bestellt – nichts gesendet" : grund;
}

function lesenGrund(t) {
  const tag = tagZu(t.kind + "|" + t.datum) || tagAusMerkung(t.kind + "|" + t.datum);  // außerhalb des geladenen Fensters gilt der nachgeladene Stand
  if (!tag) return "MensaMax zeigt den Tag nicht";
  if (tag.status === "bestellt") return "schon bestellt";
  if (tag.status === "kein_angebot") return tag.keine_ausgabe || "kein Angebot";
  if (tag.status === "nicht_bestellt") return tag.frist_bestellen_vorbei ? "Bestellfrist vorbei" : "nicht bestellbar";
  return "Stand blieb unbekannt – MensaMax zeigt den Tag nicht oder der Auftrag ist noch offen";
}

/* Holt den frisch gelesenen Stand einzelner Wochen und merkt ihn für die Auswahl (zustand.preise). Scheitert eine Woche, bleibt ihr Stand „unbekannt“. */
async function tageNachladen(montage) {
  for (const montag of [...new Set(montage)].sort()) {
    const r = await api("GET", `uebersicht?wochen=1&von=${montag}`);
    if (r.ok) preiseMerken(r.daten.kinder);
  }
}

/* Die bestätigte Vorschau, wie der Dienst sie beim Senden prüft (Tage, Menü, Einzelpreise, Summe, Konto). */
function bestaetigung(v, gewaehlt) {
  return {aktion: v.aktion, tage: gewaehlt.map(({kind, datum, menue}) => ({kind, datum, ...(menue ? {menue} : {})})), summe_cent: v.summe_cent,
    preise: gewaehlt.map(({kind, datum, preis_cent}) => ({kind, datum, preis_cent})), konto_stand: v.konto_stand};
}

/* Solange ein Auftrag läuft, steht im Fenster „Bestellung abbrechen“ statt „Abbrechen“ (Entscheidung vom 20.12.2026): Schon gesendete Tage bleiben, danach
   wird nichts mehr bestellt oder abbestellt, und das Ergebnis zeigt den Bericht. Schließen des Fensters bricht nichts ab; das Ergebnis kommt dann als Hinweis.
   Rückgabe: Funktion, die den gewohnten Knopf zurückbringt. */
function abbruchAnbieten(knopf, id) {
  const zeile = knopf.closest(".v-aktionen");
  if (!zeile) return () => {};
  const andere = [...zeile.querySelectorAll("button")].filter((b) => b !== knopf && !b.hidden);
  for (const b of andere) b.hidden = true;
  const stopp = el("button", {klasse: "knopf gefahr", type: "button", id: "bestellung-abbrechen", onclick: async () => {
    stopp.disabled = true;
    stopp.textContent = "Wird abgebrochen …";
    const r = await api("POST", "bestellen/abbrechen", {anfrage_id: id});
    if (!stopp.isConnected) return;
    if (!r.ok) { stopp.disabled = false; stopp.textContent = "Bestellung abbrechen"; }
    else if (!r.daten.abgebrochen) stopp.textContent = "Schon fertig";  // das Ergebnis erscheint gleich
  }}, "Bestellung abbrechen");
  zeile.append(stopp);
  return () => { stopp.remove(); for (const b of andere) b.hidden = false; };
}

/* Hinweis über dem Ergebnis, wenn die Familie den Auftrag abgebrochen hat. Er bestätigt nur, dass danach nichts mehr gesendet wurde: Schon gesendete Tage
   mit unklarem Ausgang stehen unter „Unklar“ und müssen in MensaMax geprüft werden (Review PR #38). */
function abbruchHinweis(...teile) {
  const unklar = teile.some((e) => e && e.unklar && e.unklar.length);
  return "Die Bestellung wurde abgebrochen: Danach wurde nichts mehr gesendet. Was MensaMax bestätigt hat, bleibt bestehen."
    + (unklar ? " Tage unter „Unklar“ wurden schon gesendet: bitte in MensaMax prüfen und nicht erneut bestellen." : "");
}

/* Fragt während eines Auftrags den Stand der Tage ab (x von y bearbeitet). Rückgabe: Funktion zum Beenden. */
function lesenFortschritt(id, melden, knopf) {
  let fertig = false, timer;
  async function nachsehen() {
    try {
      const r = await api("GET", "fortschritt/" + encodeURIComponent(id));
      if (fertig || !r.ok) return;
      if (r.daten.gesamt) knopf.textContent = r.daten.bearbeitet === r.daten.gesamt ? "Ergebnis wird geprüft …" : `${r.daten.bearbeitet} von ${r.daten.gesamt} bearbeitet …`;
    } catch { /* Nur die Antwort auf den Auftrag entscheidet über den Ausgang. */ }
    finally { if (!fertig && knopf.isConnected) timer = setTimeout(nachsehen, 1500); }
  }
  timer = setTimeout(nachsehen, 300);
  return () => { fertig = true; clearTimeout(timer); };
}

/* Bestellen mit ungelesenen Tagen in einem Durchgang (Entscheidung vom 21.12.2026: „Bestelle alles, was geht. Preisabweichungen etc. sind akzeptabel, weise nur
   danach darauf hin“): Ein Auftrag an den Dienst. Er liest je Woche die Seite und klickt gleich jeden gewählten Tag, den MensaMax anbietet; das Ergebnis nennt
   abweichende oder unbekannte Preise. „Bestellung abbrechen“ stoppt die weiteren Klicks (vor dem ersten Klick wird nichts gesendet); Schließen des Fensters bricht
   nichts ab, das Ergebnis kommt dann als Hinweis. */
async function lesenDannBestellen(erst, knopf, status) {
  const marke = zustand.dialogNr;
  const verfallen = () => zustand.dialogNr !== marke || !$("#fenster").open;
  const namen = Object.fromEntries((zustand.kinder || []).map((k) => [k.id, k.name]));
  const melden = (text, schlecht = true) => { if (!status.isConnected) return; status.hidden = false; status.className = "meldung" + (schlecht ? " schlecht" : ""); status.textContent = text; status.scrollIntoView({block: "nearest"}); };
  status.closest(".v-liste").querySelectorAll("input").forEach((b) => b.disabled = true);
  knopf.disabled = true; knopf.textContent = "Wird bestellt …";
  melden("MensaMax wird je Woche gelesen und gleich bestellt …", false);
  const id = kennung();  // vor dem Senden festgehalten: bei unklarem Ausgang wird damit nachgelesen, nie neu gesendet
  const ctx = {marke, id};
  const zurueck = abbruchAnbieten(knopf, id);
  zustand.abrufLokal = true;  // solange der Dienst liest, startet dieses Fenster keinen zweiten Abruf
  abrufSperreAnwenden();
  const ende = lesenFortschritt(id, melden, knopf);
  zustand.wartet.add(id);
  const r = await api("POST", "bestellen", {anfrage_id: id, aktion: "bestellen", lesen: erst.lesen, konten: erst.konten,
    ...(erst.gewaehlt.length ? {tage: erst.gewaehlt.map(({kind, datum, menue}) => ({kind, datum, ...(menue ? {menue} : {})})), bestaetigt: bestaetigung(erst.v, erst.gewaehlt)} : {})})
    .finally(() => { ende(); zurueck(); zustand.abrufLokal = false; abrufSperreAnwenden(); });
  // Der Dienst hält den Ausgang vor, bis er hier wirklich gezeigt ist (quittieren beim Zeigen, Review PR #38): Wird das App-Fenster vorher
  // geschlossen, erscheint er beim nächsten Öffnen. Bis zum Ende dieser Funktion zeigt statusLaden ihn nicht zusätzlich als Hinweis.
  try {
    await statusLaden();
    await neuLaden();  // die Ansicht zeigt den gelesenen Stand, auch wenn nichts bestellt wird
    // Gelesene Tage außerhalb des geladenen Fensters: ihren neuen Stand eigens holen, sonst blieben sie „unbekannt“.
    await tageNachladen(erst.lesen.filter((t) => !tagZu(t.kind + "|" + t.datum)).map((t) => montagVon(t.datum)));
    if (r.ok && r.status !== 202) {
      const e = r.daten, lesenSchluessel = new Set(erst.lesen.map((t) => t.kind + "|" + t.datum));
      const bearbeitet = new Set(["gebucht", "nicht_gebucht", "unklar", "stand_unbekannt"].flatMap((l) => (e[l] || []).map((z) => z.kind + "|" + z.datum)));
      const grund = Object.fromEntries((e.uebersprungen || []).map((z) => [z.kind + "|" + z.datum, z.grund]));
      // Jeder gewählte Tag ohne Ausgang steht mit Grund unter „Nicht bestellt“, auch ein sicherer Tag, den MensaMax inzwischen schon
      // bestellt zeigt (Review PR #39): Er verschwindet nie aus dem Ergebnis.
      const ohneAusgang = [...erst.gewaehlt, ...erst.lesen].filter((t, i, alle) => !bearbeitet.has(t.kind + "|" + t.datum)
        && alle.findIndex((u) => u.kind === t.kind && u.datum === t.datum) === i);
      const nichtSchluessel = new Set(ohneAusgang.map((t) => t.kind + "|" + t.datum));
      const nicht = ohneAusgang.map((t) => {
        const schluessel = t.kind + "|" + t.datum;
        return {name: namen[t.kind] || t.kind, datum: t.datum,
                grund: uebersprungenText(grund[schluessel] || (lesenSchluessel.has(schluessel) ? lesenGrund(t) : "Nicht gesendet"))};
      });
      const liste = () => ergebnisListe("Nicht bestellt", nicht, "");
      const ohneGelesene = {...e, uebersprungen: (e.uebersprungen || []).filter((z) => !nichtSchluessel.has(z.kind + "|" + z.datum))};  // stehen unter „Nicht bestellt“
      auswahlAbziehen([...erst.gewaehlt, ...erst.lesen]);
      if (!bearbeitet.size) {
        ergebnisAnzeigen(ctx, () => fensterOeffnen("Nichts bestellt", el("p", {klasse: "meldung", id: "lesen-nichts"}, "Es wurde nichts gesendet. Den Grund je Tag nennt die Liste."), liste(),
          el("button", {klasse: "knopf", type: "button", onclick: () => $("#fenster").close()}, "Schließen")), "Es wurde nichts bestellt. ");
      } else {
        ergebnisAnzeigen(ctx, () => ergebnisZeigen(ohneGelesene, null, e.abgebrochen ? abbruchHinweis(e) : null, [liste()]));
      }
      await statusLaden();
      neuLaden();
      return;
    }
    if (r.status === 409 && r.daten.abgebrochen) {  // vor dem ersten Klick abgebrochen: nichts gesendet, die Auswahl bleibt
      ergebnisAnzeigen(ctx, () => fensterOeffnen("Bestellung abgebrochen", el("p", {klasse: "meldung", id: "abbruch-nichts"}, r.daten.fehler),
        el("button", {klasse: "knopf", type: "button", onclick: () => $("#fenster").close()}, "Schließen")), "Eine Bestellung wurde abgebrochen. ");
      return;
    }
    // Ist das Fenster inzwischen zu (Schließen bricht nichts ab), erscheint jede Antwort als Hinweis: nie ohne Abschlussmeldung (Review PR #38, Codex Runde 4).
    const nichtsGesendet = (text) => fensterOeffnen("Nichts gesendet", el("p", {klasse: "meldung schlecht"}, text),
      el("button", {klasse: "knopf", type: "button", onclick: () => $("#fenster").close()}, "Schließen"));
    if (r.status === 409 && r.daten.verworfen) {
      for (const kind of r.daten.verworfen) auswahlVerwerfen(kind);
      if (!verfallen()) { fensterOeffnen("Auswahl verworfen", el("p", {}, r.daten.fehler)); quittieren(id); }
      else ergebnisAnzeigen(ctx, () => nichtsGesendet(r.daten.fehler), "Eine Bestellung wurde nicht gesendet. ");
      neuLaden();
      return;
    }
    if (r.status >= 400 && r.status < 500) {  // sicher nichts gesendet; die Auswahl bleibt
      if (verfallen()) { ergebnisAnzeigen(ctx, () => nichtsGesendet(r.daten.fehler), "Eine Bestellung wurde nicht gesendet. "); return; }
      vorschauFenster(null, erst, el("p", {klasse: "meldung schlecht"}, r.daten.fehler));  // nichts gesendet (etwa ein Abruf läuft): dieselbe Vorschau erneut anbieten
      quittieren(id);
      return;
    }
    // Keine eindeutige Antwort: nachlesen, nie neu senden.
    const unklar = "Der Ausgang einer Bestellung ist unklar. ";
    ergebnisAnzeigen(ctx, () => fensterOeffnen("Ausgang unklar", el("p", {klasse: "meldung"}, "LunchLoop hat keine Antwort bekommen, die Bestellung kann trotzdem bei MensaMax angekommen sein. Es wird nachgelesen. Bitte nicht erneut bestellen.")), unklar);
    const stand = await auftragNachlesen(id, ctx);
    if (stand === "verworfen") ergebnisAnzeigen(ctx, () => fensterOeffnen("Nichts gesendet", el("p", {klasse: "meldung schlecht"}, "Die Bestellung ist bei LunchLoop nicht angekommen. Es wurde nichts gesendet. Bitte die Vorschau neu anzeigen und erneut bestätigen."),
      el("button", {klasse: "knopf", type: "button", onclick: () => $("#fenster").close()}, "Schließen")), "Eine Bestellung wurde nicht gesendet. ");
    else {
      if (stand === "offen") ergebnisAnzeigen(ctx, () => fensterOeffnen("Ausgang unklar", el("p", {klasse: "meldung"}, "Der Ausgang ist noch nicht geklärt. Bitte in MensaMax prüfen oder LunchLoop später unter „Meldungen“ ansehen. Nicht erneut bestellen."),
        el("button", {klasse: "knopf", type: "button", onclick: () => $("#fenster").close()}, "Schließen")), unklar);
      auswahlAbziehen([...erst.gewaehlt, ...erst.lesen]);
    }
    await statusLaden();
    neuLaden();
  } finally { zustand.wartet.delete(id); }
}

/* Die Tabelle der Vorschau: je Kind und Tag, was gesendet wird. */
function vorschauTabelle(v, aktion, trotz) {
  const zeilen = v.kinder.flatMap((k) => k.tage.map((t) => {
    const menue = t.menue || menueDe(k.kind);
    return el("tr", {"data-tag": k.kind + "|" + t.datum},
      el("td", {klasse: "v-kind"}, el("strong", {}, k.name),
        menue ? el("span", {klasse: "muted small", "data-vorschau-menue": k.kind}, menue) : null,
        t.gericht ? el("span", {klasse: "muted small", "data-vorschau-gericht": k.kind}, t.gericht) : null),
      el("td", {klasse: "v-tag"}, datumKurz(t.datum)),
      el("td", {klasse: "v-aktion"}, t.art === aktion ? (aktion === "bestellen" ? "Bestellen" : "Abbestellen") : "Nichts tun", el("span", {klasse: "muted small"}, t.text),
        trotz.includes(t.datum) && t.art === "abbestellen" ? el("span", {klasse: "small warnung-frist"}, "Bestellfrist vorbei, danach kein erneutes Bestellen") : null),
      el("td", {klasse: "v-preis"}, t.art === aktion ? euro(t.preis_cent) : ""));
  }));
  return el("table", {klasse: "vorschau-tabelle"}, el("thead", {}, el("tr", {}, el("th", {scope: "col"}, "Kind"), el("th", {scope: "col"}, "Tag"), el("th", {scope: "col"}, "Aktion"), el("th", {scope: "col", klasse: "v-preis"}, "Preis"))), el("tbody", {}, zeilen));
}

function guthabenVorschau(kinder, ab, be) {
  const zeilen = kinder.flatMap(k => {
    const a = ab?.kinder.find(x => x.kind === k.id && x.abbestellen);
    const b = be?.kinder.find(x => x.kind === k.id && x.bestellen);
    if (!a && !b) return [];
    const cent = saldo(a, b);
    const stand = k.guthaben_abgerufen ? k.guthaben_cent : null;
    const rest = stand != null && cent != null ? ` · danach ca. ${euro(stand + cent)}` : "";
    return [el("div", {"data-konto": k.id}, el("strong", {}, k.name), ` · ${stand == null ? "Stand unbekannt" : euro(stand)} · ${saldoText(cent)}${rest}`)];
  });
  return el("div", {klasse: "meldung"}, el("strong", {}, "Guthaben je Kind (geschätzt)"), zeilen,
    ab && be ? el("div", {}, `Erst abbestellen (${saldoText(saldo(ab))}), dann bestellen (${saldoText(saldo(null, be))}). Insgesamt ${saldoText(saldo(ab, be))}.`) : null);
}

function vorschauHinweise(v, trotz, aktion, kinder, ab = null) {
  const hinweise = [];
  if (aktion === "bestellen") hinweise.push(...guthabenHinweise(v, kinder, ab));
  if (v.pause) hinweise.push(el("p", {klasse: "meldung schlecht"}, v.pause));  // der Seitencheck stoppt alle Klicks, auch Abbestellungen
  if (v.ohne_preis) hinweise.push(el("p", {klasse: "meldung"}, `${v.ohne_preis} Essen ohne erkennbaren Preis.`));
  if (trotz.length) hinweise.push(fristWarnung(v, trotz));
  return hinweise;
}

async function vorschau(aktion, zeitraum) {
  const geladen = await vorschauLaden(aktion, {lesenOk: true, fest: zeitraum});
  if (!geladen) return;
  if (aktion === "abbestellen") vorschauFenster(geladen, null, null, {zeitraum});
  else vorschauFenster(null, geladen, null, {zeitraum});
}

/* Bestellen und Abbestellen in einem Zug: eine Vorschau mit beiden Teilen und einer Bestätigung. Gesendet wird danach nacheinander, erst das
   Abbestellen, dann das Bestellen (zwei Aufträge mit eigener Kennung). Ist der erste nicht sicher ausgeführt, bleibt der zweite ungesendet. */
async function vorschauBeides(zeitraum) {
  // Beide Teile entstehen aus derselben beim Start festgehaltenen Auswahl samt Menüwahl: Ein Hin und Zurück während des Ladens (Tag an, Tag aus) kann so
  // keinen Teil aus einem anderen Stand bauen. Weicht die Auswahl am Ende ab, wird die Vorschau verworfen.
  const stand = () => JSON.stringify([[...zustand.auswahl].sort(), zustand.menueTag]);
  const vorher = stand();
  const fest = zeitraum || {auswahl: new Set(zustand.auswahl), menue: {...zustand.menueTag}};
  const ab = await vorschauLaden("abbestellen", {leerOk: true, fest});
  if (!ab) return;
  const be = await vorschauLaden("bestellen", {leerOk: true, fest});
  if (!be) return;
  if (stand() !== vorher) {  // während des Ladens wurde angehakt oder abgewählt: die Teile passen nicht mehr zusammen, nichts davon zeigen
    fensterOeffnen("Auswahl geändert", el("p", {klasse: "meldung", id: "auswahl-geaendert"}, "Die Auswahl hat sich beim Laden der Vorschau geändert. Es wurde nichts gesendet. Bitte die Aktion noch einmal starten."),
      el("button", {klasse: "knopf", type: "button", onclick: () => $("#fenster").close()}, "Schließen"));
    return;
  }
  if (ab.leer && be.leer) { fensterOeffnen("Nichts gewählt", el("p", {}, "Unter den gewählten Tagen ist keiner bestellt oder noch nicht bestellt.")); return; }
  vorschauFenster(ab.leer ? null : ab, be.leer ? null : be, null, {zeitraum});
}

/* Die Vorschau ist eine Schätzung aus dem zuletzt abgerufenen Guthaben, keine Zusage von MensaMax. */
function guthabenHinweise(v, kinder, ab = null) {
  return v.kinder.flatMap((k) => {
    const tage = k.tage.filter((t) => t.art === "bestellen").sort((a, b) => a.datum.localeCompare(b.datum));
    if (!tage.length) return [];
    const konto = kinder.find((x) => x.id === k.kind);
    if (!konto || konto.guthaben_cent == null || !konto.guthaben_abgerufen) {
      return [el("p", {klasse: "meldung", "data-guthaben-warnung": k.kind}, `${k.name}: Das Guthaben ist unbekannt. Bitte vor der Bestellung erneut abrufen.`)];
    }
    const summe = tage.reduce((s, t) => s + t.preis_cent, 0);
    const storno = ab?.kinder.find(x => x.kind === k.kind);
    if (storno?.ohne_preis || tage.some(t => t.preis_cent == null)) return [];
    const frei = storno?.summe_cent || 0;
    let rest = konto.guthaben_cent + frei, letzter = null;
    if (summe <= rest) return [];
    for (const tag of tage) {
      if (tag.preis_cent > rest) break;
      rest -= tag.preis_cent;
      letzter = tag.datum;
    }
    const reichweite = letzter ? `Voraussichtlich reicht es bis einschließlich ${datumKurz(letzter)}.` : "Voraussichtlich reicht es für kein ausgewähltes Essen.";
    return [el("p", {klasse: "meldung schlecht", "data-guthaben-warnung": k.kind},
      `${k.name}: Das zuletzt abgerufene Guthaben (${euro(konto.guthaben_cent)}, Stand ${zeit(konto.guthaben_abgerufen)}) reicht${frei ? " auch mit " + euro(frei) + " aus Abbestellungen" : ""} nicht für alle ausgewählten Essen (${euro(summe)}). ${reichweite} MensaMax entscheidet bei jeder Bestellung; der Kontostand kann sich geändert haben.`)];
  });
}

/* Abbestellen nach Ablauf der Bestellfrist (aus homebase, Entscheidung des Nutzers vom 14.12.2026): MensaMax löscht dann nur nach
   Rückfrage, und danach geht kein erneutes Bestellen. Die Vorschau nennt das vorher; erst die Bestätigung sendet trotz_frist, und nur
   für diese Tage beantwortet LunchLoop die Rückfrage mit „Ja“. */
function fristTrotz(v) {
  if (v?.aktion !== "abbestellen") return [];
  return [...new Set(v.kinder.flatMap((k) => k.tage.filter((t) => t.art === "abbestellen" && t.bestellfrist_vorbei).map((t) => t.datum)))].sort();
}

function fristWarnung(v, tage) {
  const titel = (d) => v.kinder.flatMap((k) => k.tage).find((t) => t.datum === d)?.titel || datumKurz(d);
  return el("p", {klasse: "meldung schlecht warnung-frist", id: "frist-warnung"},
    `Bestellfrist vorbei für ${tage.map(titel).join(", ")}: MensaMax fragt beim Abbestellen nach, und LunchLoop antwortet mit „Ja“. Danach ist kein erneutes Bestellen für ${tage.length > 1 ? "diese Tage" : "diesen Tag"} möglich.`);
}

/* Rückgabe: "fertig" (Ergebnis gezeigt), "verworfen" (der Dienst hat den Auftrag nie angenommen: endgültig nichts gesendet) oder "offen". */
async function auftragNachlesen(id, ctx, versuch = 0, stopp = null) {  // stopp: Hinweis, was nach diesem Auftrag ungesendet blieb (kombinierte Aktion)
  const s = await api("GET", "auftrag/" + encodeURIComponent(id));
  if (s.ok && s.daten.status === "fertig") { ergebnisAnzeigen(ctx, () => ergebnisZeigen(s.daten.ergebnis, null, stopp)); return "fertig"; }
  if (s.ok && s.daten.status === "unbekannt") return "verworfen";
  if (versuch < 10) { await new Promise((fertig) => setTimeout(fertig, 2000)); return auftragNachlesen(id, ctx, versuch + 1, stopp); }
  return "offen";
}

/* Ergebnisfenster nur zeigen, wenn das Fenster der Bestellung noch offen ist; sonst bleibt ein Hinweis (offene Formulare nie überschreiben). */
function ergebnisAnzeigen(ctx, bauenRoh, hinweis = "Eine Bestellung ist fertig. ") {
  // Gezeigt: Der Dienst muss den Ausgang nicht mehr vorhalten. Baut bauenRoh asynchron (etwa die neue Vorschau), erst quittieren, wenn es
  // wirklich angezeigt wurde (Rückgabe true); bricht das Laden ab, bleibt der Ausgang für das nächste Öffnen erhalten (Review PR #38).
  const bauen = () => {
    const r = bauenRoh();
    if (r && typeof r.then === "function") r.then((gezeigt) => { if (gezeigt && ctx.id) quittieren(ctx.id); }, () => {});
    else if (ctx.id) quittieren(ctx.id);
    return r;
  };
  const f = $("#fenster");
  if (f.open && zustand.dialogNr === ctx.marke) { bauen(); ctx.marke = zustand.dialogNr; return; }
  let sammlung = $("#ergebnis-hinweis");
  if (!sammlung) {
    sammlung = el("div", {id: "ergebnis-hinweis", role: "status"});
    $("#banner").after(sammlung);
  }
  // Ein Hinweis je Auftrag: ein später eintreffendes Ergebnis ersetzt nie den Hinweis eines anderen Auftrags.
  const schluessel = ctx.id || "";
  let h = [...sammlung.children].find((k) => k.dataset.auftrag === schluessel);
  if (!h) { h = el("div", {klasse: "banner"}); h.dataset.auftrag = schluessel; sammlung.append(h); }
  h.replaceChildren(el("span", {}, hinweis),
    el("button", {klasse: "knopf", type: "button", onclick: () => {
      h.remove(); if (!sammlung.children.length) sammlung.remove();
      if ($("#fenster").open) $("#fenster").close(); bauen();
    }}, "Ansehen"));
  h.hidden = false;
}

/* Nach einem Auftrag verfallen nur dessen Tage; später hinzugekommene Markierungen bleiben. */
function auswahlAbziehen(gewaehlt) {
  zustand.aktionModus = null;  // die Wahl im Menü gilt nur für eine Aktion
  for (const g of gewaehlt) { zustand.auswahl.delete(g.kind + "|" + g.datum); delete zustand.menueTag[g.kind + "|" + g.datum]; menueHinweisLoeschen(g.kind + "|" + g.datum); }
}

function bestellFortschritt(id, anzahl, knopf) {
  if (!(anzahl > 40)) return () => {};
  let fertig = false, timer;
  knopf.textContent = "0 von " + anzahl + " bearbeitet …";
  async function nachsehen() {
    try {
      const r = await api("GET", "fortschritt/" + encodeURIComponent(id));
      if (!r.ok) return;
      const stand = r.daten;
      if (!fertig && stand.gesamt === anzahl) {
        knopf.textContent = stand.bearbeitet === anzahl ? "Ergebnis wird geprüft …" : stand.bearbeitet + " von " + anzahl + " bearbeitet …";
      }
    } catch { /* Nur die Bestellantwort entscheidet über den Ausgang. */ }
    finally { if (!fertig && knopf.isConnected) timer = setTimeout(nachsehen, 1500); }
  }
  timer = setTimeout(nachsehen, 1000);
  return () => { fertig = true; clearTimeout(timer); };
}

/* Sendet einen Auftrag. Rückgabe {ok: true, daten, ctx} nur bei einer Antwort des Dienstes; in allen anderen Fällen (nichts gesendet, Ausgang unklar)
   wurde der Grund schon gezeigt und die Ansicht aufgefrischt: {ok: false}. Das Ergebnis zeigt der Aufrufer. */
async function sendenKern(v, aktion, tage, gewaehlt, knopf, trotz = [], marke = zustand.dialogNr, stopp = null) {  // stopp: nur bei unklarem Ausgang gezeigt, nennt die dann ungesendete zweite Aktion
  knopf.disabled = true;
  knopf.closest("dialog")?.querySelectorAll(".v-liste input").forEach((b) => b.disabled = true);
  knopf.textContent = "Wird gesendet …";
  const id = kennung();  // vor dem Senden festgehalten: bei unklarem Ausgang wird damit nachgelesen, nie neu gesendet
  const ctx = {marke, id};  // das Fenster, aus dem bestätigt wurde: nur dort darf das Ergebnis sofort erscheinen, sonst als Hinweis
  const ende = bestellFortschritt(id, gewaehlt.length, knopf), zurueck = abbruchAnbieten(knopf, id);
  zustand.wartet.add(id);
  const r = await api("POST", "bestellen", {anfrage_id: id, aktion, tage, bestaetigt: bestaetigung(v, gewaehlt),
    ...(trotz.length ? {trotz_frist: trotz} : {})}).finally(() => { ende(); zurueck(); zustand.wartet.delete(id); });
  const sicherNichtGesendet = !r.ok && r.status >= 400 && r.status < 500 && !r.daten.gebucht;
  if (!r.ok && !sicherNichtGesendet) {
    const unklar = "Der Ausgang einer Bestellung ist unklar. ";
    ergebnisAnzeigen(ctx, () => fensterOeffnen("Ausgang unklar", el("p", {klasse: "meldung"}, "LunchLoop hat keine Antwort bekommen, die Bestellung kann trotzdem bei MensaMax angekommen sein. Es wird nachgelesen. Bitte nicht erneut bestellen.")), unklar);
    const stand = await auftragNachlesen(id, ctx, 0, stopp);
    if (stand === "verworfen") {  // der Dienst hat den Auftrag nie erhalten: nichts gesendet, die Auswahl bleibt, erneut bestellen ist erlaubt
      ergebnisAnzeigen(ctx, () => fensterOeffnen("Nichts gesendet", el("p", {klasse: "meldung schlecht"}, "Die Bestellung ist bei LunchLoop nicht angekommen. Es wurde nichts gesendet. Bitte die Vorschau neu anzeigen und erneut bestätigen."),
        el("button", {klasse: "knopf", type: "button", onclick: () => $("#fenster").close()}, "Schließen")), "Eine Bestellung wurde nicht gesendet. ");
      await statusLaden();
      neuLaden();
      return {ok: false};
    }
    if (stand === "offen") ergebnisAnzeigen(ctx, () => fensterOeffnen("Ausgang unklar", el("p", {klasse: "meldung"}, "Der Ausgang ist noch nicht geklärt. Bitte in MensaMax prüfen oder LunchLoop später unter „Meldungen“ ansehen. Nicht erneut bestellen." + (stopp ? " " + stopp : "")),
      el("button", {klasse: "knopf", type: "button", onclick: () => $("#fenster").close()}, "Schließen")), unklar);
    auswahlAbziehen(gewaehlt);
    await statusLaden();
    neuLaden();
    return {ok: false};
  }
  if (sicherNichtGesendet && r.daten.abgebrochen) {
    ergebnisAnzeigen(ctx, () => fensterOeffnen("Bestellung abgebrochen", el("p", {klasse: "meldung", id: "abbruch-nichts"}, r.daten.fehler),
      el("button", {klasse: "knopf", type: "button", onclick: () => $("#fenster").close()}, "Schließen")), "Eine Bestellung wurde abgebrochen. ");
    return {ok: false, nichtGesendet: true};
  }
  if (sicherNichtGesendet) {
    ergebnisAnzeigen(ctx, () => fensterOeffnen("Nichts gesendet", el("p", {klasse: "meldung schlecht"}, r.daten.fehler)), "Eine Bestellung wurde nicht gesendet. ");
    return {ok: false, nichtGesendet: true};
  }
  return {ok: true, daten: r.daten, ctx};
}


async function senden(v, aktion, tage, gewaehlt, knopf, trotz = []) {
  const e = await sendenKern(v, aktion, tage, gewaehlt, knopf, trotz);
  if (!e.ok) return;
  ergebnisAnzeigen(e.ctx, () => ergebnisZeigen(e.daten, null, e.daten.abgebrochen ? abbruchHinweis(e.daten) : null));
  auswahlAbziehen(gewaehlt);
  await statusLaden();
  neuLaden();
}

/* Bestellen und Abbestellen in einem Zug: ein Auftrag an den Dienst (gemeinsamer Bestellkern, Dienst.beides). Er bestellt erst ab und nur, wenn MensaMax jede
   Abbestellung bestätigt hat, danach (ablauf.beides_weiter). Die beiden Teile haben die Kennungen <Kennung>-ab und <Kennung>-be; bei unklarem Ausgang wird
   beides nachgelesen, nie neu gesendet. */
async function sendenBeides(ab, be, knopf) {
  const marke = zustand.dialogNr;  // beide Teile gehören zum Fenster der Bestätigung, auch wenn dort inzwischen ein anderes Fenster steht
  knopf.disabled = true;
  knopf.closest("dialog")?.querySelectorAll(".v-liste input").forEach((b) => b.disabled = true);
  knopf.textContent = "Wird gesendet …";
  const id = kennung(), ctx = {marke, id};
  const teil = (x, aktion) => ({aktion, tage: x.tage, bestaetigt: bestaetigung(x.v, x.gewaehlt), ...(x.trotz.length ? {trotz_frist: x.trotz} : {})});
  const ende = beidesFortschritt(id, ab.gewaehlt.length, be.gewaehlt.length, knopf), zurueck = abbruchAnbieten(knopf, id);
  zustand.wartet.add(id);
  const r = await api("POST", "bestellen/beides", {anfrage_id: id, abbestellen: teil(ab, "abbestellen"), bestellen: teil(be, "bestellen")})
    .finally(() => { ende(); zurueck(); zustand.wartet.delete(id); });
  if (r.ok && r.status !== 202) {
    const e = r.daten;
    auswahlAbziehen(ab.gewaehlt);
    if (e.bestellen) { ergebnisAnzeigen(ctx, () => ergebnisZeigen(e.abbestellen, e.bestellen, e.abgebrochen ? abbruchHinweis(e.abbestellen, e.bestellen) : null)); auswahlAbziehen(be.gewaehlt); }
    else ergebnisAnzeigen(ctx, () => ergebnisZeigen(e.abbestellen, null, e.stopp + (e.abgebrochen && e.abbestellen.unklar?.length ? " Tage unter „Unklar“ wurden schon gesendet: bitte in MensaMax prüfen und nicht erneut bestellen." : "")));  // das Bestellen blieb ungesendet: der Grund steht oben
    await statusLaden();
    neuLaden();
    return;
  }
  if (r.status >= 400 && r.status < 500) {  // sicher nichts gesendet: die Auswahl bleibt
    if (r.daten.abgebrochen) ergebnisAnzeigen(ctx, () => fensterOeffnen("Bestellung abgebrochen", el("p", {klasse: "meldung", id: "abbruch-nichts"}, r.daten.fehler),
      el("button", {klasse: "knopf", type: "button", onclick: () => $("#fenster").close()}, "Schließen")), "Eine Bestellung wurde abgebrochen. ");
    else ergebnisAnzeigen(ctx, () => fensterOeffnen("Nichts gesendet", el("p", {klasse: "meldung schlecht"}, r.daten.fehler)), "Eine Bestellung wurde nicht gesendet. ");
    return;
  }
  const unklar = "Der Ausgang einer Bestellung ist unklar. ";
  ergebnisAnzeigen(ctx, () => fensterOeffnen("Ausgang unklar", el("p", {klasse: "meldung"}, "LunchLoop hat keine Antwort bekommen, die Aufträge können trotzdem bei MensaMax angekommen sein. Es wird nachgelesen. Bitte nicht erneut bestellen.")), unklar);
  const fertig = await beidesNachlesen(id);
  if (fertig) {
    auswahlAbziehen(ab.gewaehlt);
    if (fertig.bestellen) auswahlAbziehen(be.gewaehlt);
    ergebnisAnzeigen(ctx, () => ergebnisZeigen(fertig.abbestellen, fertig.bestellen, fertig.bestellen ? null : "Das Bestellen wurde nicht gesendet. Bitte zuerst in MensaMax prüfen und die Bestellung danach neu starten."));
  } else if (fertig === null) {
    ergebnisAnzeigen(ctx, () => fensterOeffnen("Nichts gesendet", el("p", {klasse: "meldung schlecht"}, "Der Auftrag ist bei LunchLoop nicht angekommen. Es wurde nichts gesendet. Bitte die Vorschau neu anzeigen und erneut bestätigen."),
      el("button", {klasse: "knopf", type: "button", onclick: () => $("#fenster").close()}, "Schließen")), "Eine Bestellung wurde nicht gesendet. ");
  } else {
    auswahlAbziehen([...ab.gewaehlt, ...be.gewaehlt]);
    ergebnisAnzeigen(ctx, () => fensterOeffnen("Ausgang unklar", el("p", {klasse: "meldung"}, "Der Ausgang ist noch nicht geklärt. Bitte in MensaMax prüfen oder LunchLoop später unter „Meldungen“ ansehen. Nicht erneut bestellen."),
      el("button", {klasse: "knopf", type: "button", onclick: () => $("#fenster").close()}, "Schließen")), unklar);
  }
  await statusLaden();
  neuLaden();
}

/* Fortschritt der kombinierten Aktion auf dem Knopf, wenn ein Teil mehr als 40 Essen hat (DESIGN.md): erst das Abbestellen, dann das Bestellen. */
function beidesFortschritt(id, anzahlAb, anzahlBe, knopf) {
  if (!(anzahlAb > 40 || anzahlBe > 40)) return () => {};
  let fertig = false, timer;
  async function nachsehen() {
    try {
      for (const [endung, anzahl, wort] of [["-be", anzahlBe, "Bestellen"], ["-ab", anzahlAb, "Abbestellen"]]) {
        const r = await api("GET", "fortschritt/" + encodeURIComponent(id + endung));
        if (fertig || !r.ok || !r.daten.gesamt || r.daten.gesamt !== anzahl) continue;
        knopf.textContent = `${wort}: ${r.daten.bearbeitet === anzahl ? "Ergebnis wird geprüft" : r.daten.bearbeitet + " von " + anzahl + " bearbeitet"} …`;
        break;  // der Bestellteil läuft nach dem Abbestellen: sein Stand hat Vorrang
      }
    } catch { /* Nur die Antwort auf den Auftrag entscheidet über den Ausgang. */ }
    finally { if (!fertig && knopf.isConnected) timer = setTimeout(nachsehen, 1500); }
  }
  timer = setTimeout(nachsehen, 1000);
  return () => { fertig = true; clearTimeout(timer); };
}

/* Liest beide Teile einer kombinierten Aktion nach. Rückgabe {abbestellen, bestellen} (bestellen null, wenn es nie gesendet wurde), null (der Auftrag kam nie
   an: nichts gesendet) oder undefined (noch offen). */
async function beidesNachlesen(id) {
  for (let versuch = 0; versuch <= 10; versuch += 1) {
    if (versuch) await new Promise((fertig) => setTimeout(fertig, 2000));
    const a = await api("GET", "auftrag/" + encodeURIComponent(id + "-ab"));
    if (!a.ok || a.daten.status === "laeuft") continue;
    if (a.daten.status === "unbekannt") return null;
    const b = await api("GET", "auftrag/" + encodeURIComponent(id + "-be"));
    if (!b.ok || b.daten.status === "laeuft") continue;
    return {abbestellen: a.daten.ergebnis, bestellen: b.daten.status === "fertig" ? b.daten.ergebnis : null};
  }
  return undefined;
}

function ergebnisListe(titel, liste, klasse) {
  if (!liste || !liste.length) return null;
  return el("div", {klasse: "meldung " + klasse}, el("strong", {}, titel),
    el("ul", {}, liste.map((z) => el("li", {}, `${z.name || z.kind}, ${z.titel || datumKurz(z.datum)}` + (z.grund ? ": " + z.grund : "")))));
}

function ergebnisInhalt(e) {
  // Bei einer Abbestellung steht hier nur, was LunchLoop belegen kann: nicht bestätigt, nie „weiterhin bestellt“ (der Grund steht je Tag dabei).
  const ab = e.aktion === "abbestellen";
  return [
    ergebnisListe(ab ? "Abbestellung von MensaMax bestätigt" : "Von MensaMax bestätigt", e.gebucht, "gut"),
    ergebnisListe(ab ? "Abbestellung nicht bestätigt – bitte in MensaMax prüfen" : "Nicht gebucht", e.nicht_gebucht, "schlecht"),
    ergebnisListe("Unklar – bitte in MensaMax prüfen", e.unklar, ""),
    ergebnisListe("Übersprungen (nichts gesendet)", e.uebersprungen, ""),
    el("p", {}, "Summe: " + (e.ohne_preis ? summeOffen(e, ab) : ab ? saldoText(e.summe_cent) : euro(e.summe_cent)))];
}

/* Summe mit unbekannten Preisen: der bekannte Teil bleibt sichtbar (Review PR #39), der Rest ist offen. */
function summeOffen(e, ab) {
  if (ab || !e.summe_cent) return "Betrag offen";
  return `${euro(e.summe_cent)} bekannt, ${e.ohne_preis === 1 ? "1 Preis" : e.ohne_preis + " Preise"} offen`;
}

/* Mit zweitem Ergebnis (Abbestellen und Bestellen in einem Zug): je ein Abschnitt, erst das Abbestellen. */
/* Ergebnis eines Durchgangs mit ungelesenen Tagen (Preis laut MensaMax): Jeder bestätigte Tag nennt seinen Preis, ein abweichender
   oder unbekannter steht im Hinweis des Tages, dazu ein Hinweis oben. Gilt für die direkte Antwort, „Meldungen“ → „Ansehen“ und das
   Nachlesen gleichermaßen (Review PR #39). */
function durchgangPreise(e) {
  const abweichend = (e.gebucht || []).filter((g) => g.grund).length;
  const oben = abweichend ? el("p", {klasse: "meldung", id: "preis-hinweis"}, `Hinweis: Bei ${abweichend} Essen weicht der Preis von der Vorschau ab oder war in MensaMax nicht erkennbar. Bestellt ist trotzdem; die Preise stehen unten.`) : null;
  const gebucht = (e.gebucht || []).map((g) => ({...g, grund: g.grund || (g.preis_cent != null ? euro(g.preis_cent) : "Preis unbekannt")}));
  return [{...e, gebucht}, oben];
}

function ergebnisZeigen(e, zweiter = null, hinweis = null, zusatz = [], oben = null) {
  if (!zweiter && e && e.durchgang) {
    const [mitPreisen, preisHinweis] = durchgangPreise(e);
    e = mitPreisen;
    oben = oben || preisHinweis;
  }
  const schliessen = el("button", {klasse: "knopf", type: "button", onclick: () => $("#fenster").close()}, "Schließen");
  if (!zweiter) { fensterOeffnen("Ergebnis", hinweis ? el("p", {klasse: "meldung schlecht", id: "ergebnis-stopp"}, hinweis) : null, oben, ...ergebnisInhalt(e), ...zusatz, schliessen); return; }
  const konten = new Map();
  for (const [teil, faktor] of [[e, 1], [zweiter, -1]]) {
    for (const tag of teil.gebucht) {
      const konto = konten.get(tag.kind) || {name: tag.name || tag.kind, cent: 0};
      if (tag.preis_cent == null) konto.cent = null;
      else if (konto.cent != null) konto.cent += faktor * tag.preis_cent;
      konten.set(tag.kind, konto);
    }
  }
  fensterOeffnen("Ergebnis", hinweis ? el("p", {klasse: "meldung schlecht", id: "ergebnis-stopp"}, hinweis) : null, el("div", {klasse: "meldung"},
    el("strong", {}, "Guthabenänderung aus bestätigten Essen: " + saldoText(saldo(e, zweiter))),
    [...konten.values()].map(k => el("div", {}, k.name + " " + saldoText(k.cent)))),
    el("h3", {}, "Abbestellen"), ...ergebnisInhalt(e), el("h3", {}, "Bestellen"), ...ergebnisInhalt(zweiter), schliessen);
}

/* --- Kinder und Einrichtung --------------------------------------------------------------------------------------- */
function einstellungenKopf(aktiv) {
  function reiter(name, text) {
    return el("a", {href: "#/" + name, "aria-current": aktiv === name ? "page" : null}, text);
  }
  return [el("h1", {}, "Einstellungen"),
    el("nav", {klasse: "einstellungsmenue", "aria-label": "Einstellungen"},
      reiter("info", "Fristen"), reiter("kinder", "Kinder"), reiter("mensamax", "MensaMax Infos"))];
}

async function ansichtKinder(ziel) {
  const r = await api("GET", "kinder");
  const kinder = r.ok ? r.daten.kinder : [];
  zustand.menues = r.ok ? {auswahl: r.daten.menue_auswahl, standard: r.daten.menue_standard} : {auswahl: [], standard: ""};
  const hinweis = r.ok
    ? [el("p", {klasse: "meldung"}, "Hier trägst du für jedes Kind das MensaMax-Konto ein. Das Kennwort bleibt auf diesem PC im Windows-Anmeldespeicher.")]
    : [el("p", {klasse: "meldung schlecht", role: "alert"}, "Die Kinder konnten nicht geladen werden: " + r.daten.fehler + " Die Konten sind nicht gelöscht."),
       el("button", {klasse: "knopf", type: "button", id: "kinder-neu-laden", onclick: () => neuLaden()}, "Erneut laden")];
  const liste = kinder.map((k) => el("div", {klasse: "karte"},
    el("div", {klasse: "zeile getrennt"}, el("h3", {}, k.name),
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
  const m = zustand.menues || {auswahl: [], standard: ""};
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
    meldung,
    el("div", {klasse: "zeile"}, el("button", {klasse: "knopf haupt", type: "submit"}, "Speichern"),
      el("button", {klasse: "knopf", type: "button", onclick: () => $("#fenster").close()}, "Abbrechen")));
  if (neu) {
    // Das Kürzel folgt dem Namen, bis es von Hand geändert wird; ein von Hand gelöschtes Kürzel folgt wieder dem Namen.
    const kuerzelFeld = formular.querySelector('[name="kind"]');
    let vonHand = false;
    kuerzelFeld.addEventListener("input", () => { vonHand = kuerzelFeld.value.trim() !== ""; });
    formular.querySelector('[name="name"]').addEventListener("input", (e) => { if (!vonHand) kuerzelFeld.value = kuerzelAus(e.target.value); });
  }
  formular.addEventListener("submit", async (e) => {
    e.preventDefault();
    const f = new FormData(formular);
    // Neue Kürzel werden vereinheitlicht (z. B. „Lena Müller“ → lena-mueller); ein bestehendes bleibt, wie es gespeichert ist.
    const eingabe = {kind: neu ? kuerzelAus(f.get("kind") || f.get("name")) : f.get("kind"), name: f.get("name").trim(), projekt: f.get("projekt").trim(), einrichtung: f.get("einrichtung").trim(),
      benutzer: f.get("benutzer").trim()};
    const gewaehlt = WOCHENTAGE_ALLE.map(([k]) => k).filter((k) => f.get("tag-" + k));
    if (neu) eingabe.neu = true;  // ein schon vergebenes Kürzel wird nicht überschrieben
    else eingabe.zuordnung = kind.zuordnung;  // das Konto darf sich seit dem Öffnen nicht geändert haben
    if (!gewaehlt.length) { meldung.hidden = false; meldung.textContent = "Bitte mindestens einen Wochentag wählen."; return; }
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
    const r = await api("PUT", "kinder", eingabe);
    formular.querySelector('[name="kennwort"]').value = "";
    if (!r.ok) { if (zustand.dialogNr === marke) { meldung.hidden = false; meldung.textContent = r.daten.fehler; } return; }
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

function auswahlVerwerfen(kindId) {
  zustand.auswahl = new Set([...zustand.auswahl].filter((s) => s.split("|")[0] !== kindId));
  for (const s of [...Object.keys(zustand.menueTag), ...Object.keys(zustand.menueVerfallen)]) if (s.split("|")[0] === kindId) { delete zustand.menueTag[s]; menueHinweisLoeschen(s); }
  delete zustand.auswahlKonto[kindId];
}

/* Eine Auswahl gehört zu dem MensaMax-Konto, das beim Ankreuzen zugeordnet war. Hat sich die Zuordnung geändert (auch in einem anderen
   Fenster), verfällt sie, bevor sie zur Vorschau geht. Zurück: Namen der Kinder, deren Auswahl verworfen wurde. */
function auswahlPruefen(kinder, zeitraum = null) {
  const konten = zeitraum?.konten || zustand.auswahlKonto;
  const verworfen = [];
  const mitAuswahl = new Set([...(zeitraum?.auswahl || zustand.auswahl)].map((s) => s.split("|")[0]));
  const vorhanden = new Set(kinder.map((k) => k.id));
  const frueher = Object.fromEntries((zustand.kinder || []).map((k) => [k.id, k.name]));
  for (const id of mitAuswahl) {  // in einem anderen Fenster entfernte Kinder bleiben nie ausgewählt
    if (!vorhanden.has(id)) { auswahlVerwerfen(id); verworfen.push(frueher[id] || id); mitAuswahl.delete(id); }
  }
  for (const id of Object.keys(konten)) if (!mitAuswahl.has(id)) delete konten[id];
  for (const kind of kinder) {
    if (!mitAuswahl.has(kind.id)) continue;
    if (konten[kind.id] === undefined) konten[kind.id] = kind.konto;
    else if (konten[kind.id] !== kind.konto) { auswahlVerwerfen(kind.id); verworfen.push(kind.name); }
  }
  return verworfen;
}

function auswahlMerken(kind) {
  if (zustand.auswahlKonto[kind.id] === undefined) zustand.auswahlKonto[kind.id] = kind.konto;
}

function kindEntfernen(kind) {
  const meldung = el("p", {klasse: "meldung schlecht", role: "alert", hidden: true});
  fensterOeffnen(`${kind.name} entfernen?`, el("p", {}, "Das Konto und das gespeicherte Kennwort werden von diesem PC gelöscht. Bestellungen bei MensaMax bleiben bestehen."), meldung,
    el("div", {klasse: "zeile"},
      el("button", {klasse: "knopf gefahr", type: "button", onclick: async () => {
        const marke = zustand.dialogNr;  // dieser Dialog: eine späte Antwort darf keinen später geöffneten schließen
        const r = await api("DELETE", "kinder/" + encodeURIComponent(kind.id) + "?zuordnung=" + encodeURIComponent(kind.zuordnung));  // genau die bestätigte Zuordnung
        if (!r.ok) { if (zustand.dialogNr === marke) { meldung.hidden = false; meldung.textContent = r.daten.fehler; } return; }
        auswahlVerwerfen(kind.id);
        if (zustand.dialogNr === marke) $("#fenster").close();
        await statusLaden(); neuLaden();
      }}, "Entfernen"),
      el("button", {klasse: "knopf", type: "button", onclick: () => $("#fenster").close()}, "Abbrechen")));
}

/* --- Beenden ----------------------------------------------------------------------------------------------------- */
// Das Schließen des Fensters beendet LunchLoop nicht (die Verknüpfung öffnet es wieder). Hier endet der Prozess ganz, z. B. vor einem Update.
function beendenFragen() {
  const meldung = el("p", {klasse: "meldung schlecht", role: "alert", hidden: true});
  fensterOeffnen("LunchLoop beenden?",
    el("p", {}, "LunchLoop wird auf diesem PC ganz beendet. Das Fenster zeigt danach keinen aktuellen Stand mehr."),
    el("p", {}, "Die Automatik bleibt eingerichtet: Die Windows-Aufgabenplanung startet LunchLoop montags und bei der Anmeldung von selbst. Öffnen kannst du es jederzeit wieder über das LunchLoop-Symbol."),
    meldung,
    el("div", {klasse: "zeile"},
      el("button", {klasse: "knopf haupt", type: "button", id: "beenden-ok", onclick: async (e) => {
        const marke = zustand.dialogNr, knopf = e.currentTarget;  // currentTarget gilt nur bis zum ersten await
        knopf.disabled = true;
        const r = await api("POST", "beenden", {});
        if (!r.ok) {
          knopf.disabled = false;
          if (zustand.dialogNr === marke) { meldung.hidden = false; meldung.textContent = r.daten.fehler; }
          return;
        }
        zustand.beendet = true;  // keine Statusabfragen mehr: „Keine Verbindung“ wäre hier die falsche Meldung
        $("#fenster").close();
        $("#banner").hidden = true;
        $("#update-hinweis").hidden = true;
        $("#beenden").hidden = true;
        $(".navigation").hidden = true;
        for (const knoten of document.querySelectorAll(".darstellung, .darstellung + .meldung")) knoten.hidden = true;  // kein Speichern mehr möglich
        $("#inhalt").replaceChildren(el("p", {klasse: "meldung gut", role: "status"},
          "LunchLoop ist beendet. Du kannst dieses Fenster schließen. Zum Öffnen wieder auf das LunchLoop-Symbol klicken."));
        window.close();  // klappt nur, wenn Edge es erlaubt; sonst bleibt der Hinweis stehen
      }}, "Beenden"),
      el("button", {klasse: "knopf", type: "button", onclick: () => $("#fenster").close()}, "Abbrechen")));
}

/* --- Automatik ---------------------------------------------------------------------------------------------------- */
/* Erklärung der Automatik: wann sie läuft, was sie bestellt, was sie nicht tut und was auf dem PC nötig ist (Wunsch von Bastian, 18.12.2026). */
function automatikErklaerung(a) {
  const n = Number(a.wochen_voraus) || 1;
  const punkt = (titel, text) => el("li", {}, el("strong", {}, titel + " "), text);
  return el("details", {klasse: "erklaerung", id: "auto-erklaerung", open: true}, el("summary", {}, "So läuft die Automatik"),
    el("ul", {},
      punkt("Wann:", `Jeden Montag ab 6:30 Uhr bestellt LunchLoop eine Woche, die ${n} ${n === 1 ? "Woche" : "Wochen"} nach der laufenden liegt (bei ${n} also die Woche, die ${n === 1 ? "nächsten Montag" : `in ${n} Wochen am Montag`} beginnt). Jede Woche wird nur einmal automatisch bestellt.`),
      punkt("Muss die App laufen?", "Nein. Beim Einschalten legt LunchLoop eine Windows-Aufgabe an: Sie startet LunchLoop montags um 6:30 Uhr und dann stündlich ohne Fenster, bestellt, was fällig ist, und beendet sich wieder. Dafür muss der PC an, du bei Windows angemeldet und das Internet erreichbar sein. War der PC am Montag aus, wird die Woche nachgeholt, sobald das stimmt (bis Sonntag). Läuft LunchLoop schon, erledigt es die Automatik selbst."),
      punkt("Was wird bestellt:", "Für jedes Kind die Tage, die dort als feste Wochentage eingestellt sind, im Standardmenü des Kindes. Vorher liest LunchLoop die Woche bei MensaMax neu. Tage, die schon bestellt sind, vorbei sind oder deren Stand unklar ist, bleiben unberührt."),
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
  const felder = [ein, wochen, preis, knopf];
  // Der laufende Speichervorgang gilt für die ganze Seite, nicht nur für dieses Formular: auch nach einem Ansichtswechsel kann keine
  // zweite Anfrage die ältere überholen (eine verspätete ältere würde die Einstellung sonst wieder umstellen).
  const sperren = (gesperrt) => { for (const f of felder) f.disabled = gesperrt; };
  if (zustand.automatikSpeichert) sperren(true);
  const speichern = async () => {
    if (zustand.automatikSpeichert) return;
    zustand.automatikSpeichert = true;
    sperren(true);
    const eingabe = {revision: a.revision, ein: ein.checked, wochen_voraus: Number(wochen.value),
      preis_max_cent: preis.value ? Math.round(Number(preis.value.replace(",", ".")) * 100) : null};
    let s;
    try { s = await api("PUT", "automatik", eingabe); } finally { zustand.automatikSpeichert = false; sperren(false); }
    if (s.ok) { await statusLaden(); await ansichtAutomatik(ziel, "Gespeichert."); return; }  // gespeicherten Stand neu anzeigen
    if (s.status === 409) { await ansichtAutomatik(ziel, null, s.daten.fehler); return; }  // anderes Fenster war schneller: aktuellen Stand zeigen
    meldung.hidden = false;
    meldung.className = "meldung schlecht";
    meldung.textContent = s.daten.fehler;
    const aktuell = $("#auto-speichern");  // eine inzwischen neu aufgebaute Ansicht wurde während des Speicherns gesperrt: wieder freigeben
    if (aktuell && aktuell.disabled && (location.hash || "").startsWith("#/automatik")) await ansichtAutomatik(ziel);
  };
  const ergebnisse = (a.ergebnisse || []).map((e) => el("div", {klasse: "karte"}, el("h3", {}, "Woche ab " + datumKurz(e.woche)),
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
      meldung,
      el("div", {klasse: "zeile"}, knopf),
      a.ein ? el("p", {klasse: "muted small"}, a.naechster_lauf ? `Nächster Lauf: ${zeit(a.naechster_lauf)} für die Woche ab ${datumKurz(a.zielwoche)}.` : "Kein Lauf geplant.") : el("p", {klasse: "muted small"}, "Die Automatik ist aus.")),
    ...ergebnisse].filter(Boolean));  // ohne Pause kein Text „null“
}

/* --- Meldungen ---------------------------------------------------------------------------------------------------- */
async function ansichtMeldungen(ziel) {
  const [s, p, au] = await Promise.all([api("GET", "status"), api("GET", "protokoll"), api("GET", "auftraege")]);
  const wiederholen = el("button", {klasse: "knopf", type: "button", onclick: () => neuLaden()}, "Erneut laden");
  const hinweise = s.ok ? (s.daten.hinweise || []) : [];
  const liste = hinweise.map((h) => el("div", {klasse: "meldung"}, el("p", {}, h.text),
    el("button", {klasse: "knopf", type: "button", onclick: async () => { await api("POST", `hinweise/${h.id}/quittieren`, {}); await statusLaden(); neuLaden(); }}, "Gelesen")));
  const eintraege = (p.ok ? (p.daten.protokoll || []) : []).map((e) => el("tr", {}, el("td", {}, zeit(e.zeit)), el("td", {}, (e.ok ? "OK" : "Problem") + " · " + [e.quelle, e.ziel, e.meldung].filter(Boolean).join(" · "))));
  const auftraege = (au.ok ? au.daten.auftraege : []).map((a) => el("tr", {}, el("td", {}, zeit(a.zeit)),
    el("td", {}, a.status === "fertig" ? (a.ergebnis.aktion === "abbestellen" ? "Abbestellung" : "Bestellung") : a.status === "laeuft" ? "Läuft noch" : "Ergebnis unbekannt"),
    el("td", {}, a.status === "fertig" ? el("button", {klasse: "knopf", type: "button", onclick: () => ergebnisZeigen(a.ergebnis)}, "Ansehen") : "")));
  ziel.replaceChildren(el("h1", {}, "Meldungen"),
    s.ok && s.daten.seitencheck ? el("p", {klasse: "meldung schlecht"}, "Seite geändert: " + s.daten.seitencheck.text) : null,
    ...(!s.ok ? [el("p", {klasse: "meldung schlecht", role: "alert"}, "Die Meldungen konnten nicht geladen werden: " + s.daten.fehler), wiederholen]
      : liste.length ? liste : [el("p", {klasse: "muted"}, "Keine offenen Meldungen.")]),
    el("h3", {}, "Letzte Bestellungen"),
    ...(!au.ok ? [el("p", {klasse: "meldung schlecht", role: "alert"}, "Die letzten Bestellungen konnten nicht geladen werden: " + au.daten.fehler)]
      : [auftraege.length ? el("table", {id: "auftraege"}, el("tbody", {}, auftraege)) : el("p", {klasse: "muted"}, "Noch keine Bestellungen.")]),
    el("h3", {}, "Letzte Abrufe"),
    ...(!p.ok ? [el("p", {klasse: "meldung schlecht", role: "alert"}, "Die letzten Abrufe konnten nicht geladen werden: " + p.daten.fehler), s.ok ? wiederholen : null]
      : [eintraege.length ? el("table", {}, el("tbody", {}, eintraege)) : el("p", {klasse: "muted"}, "Noch keine Abrufe.")]));
}

/* --- MensaMax und Fristen ---------------------------------------------------------------------------------------- */
async function ansichtFristen(ziel) {
  const r = await api("GET", "einstellungen");
  if (!r.ok) {
    ziel.replaceChildren(...einstellungenKopf("info"), el("p", {klasse: "meldung schlecht", role: "alert"}, r.daten.fehler),
      el("button", {klasse: "knopf", type: "button", onclick: () => ansichtFristen(ziel)}, "Erneut laden"));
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

/* --- Ansichten ---------------------------------------------------------------------------------------------------- */
const ANSICHTEN = {woche: ansichtWoche, kinder: ansichtKinder, automatik: ansichtAutomatik, info: ansichtFristen, mensamax: ansichtMensaMaxInfos, meldungen: ansichtMeldungen};

let ladekette = Promise.resolve();
function neuLaden() {
  // Nacheinander: Ein langsamer früherer Aufruf überschreibt nie die Ansicht eines späteren (die Adresse wird erst beim Ausführen gelesen).
  ladekette = ladekette.then(neuLadenEinmal, neuLadenEinmal);
  return ladekette;
}

async function neuLadenEinmal() {
  if (zustand.beendet) return;  // z. B. „Zurück“ nach dem Beenden: kein Verbindungsfehler, der Hinweis bleibt stehen
  const name = (location.hash.replace("#/", "") || "").split("/")[0];
  const ansicht = ANSICHTEN[name] ? name : (zustand.status && zustand.status.kinder.length ? "woche" : "kinder");
  const bereich = ["kinder", "mensamax"].includes(ansicht) ? "info" : ansicht;
  for (const a of document.querySelectorAll(".navigation a")) {
    a.dataset.ansicht === bereich ? a.setAttribute("aria-current", "page") : a.removeAttribute("aria-current");
  }
  await ANSICHTEN[ansicht]($("#inhalt"));
}

window.addEventListener("hashchange", neuLaden);
// Beim Schließen eines Fensters (Vorschau, Ergebnis …) den Essensstand sofort abgleichen: Der Timer überspringt offene Fenster.
$("#fenster").addEventListener("close", async () => {
  for (const feld of $("#fenster").querySelectorAll('input[type="password"]')) feld.value = "";  // Kennwörter bleiben nie im geschlossenen Fenster
  if (zustand.beendet) return;
  const inWoche = (location.hash || "#/woche").startsWith("#/woche");
  if (!inWoche || !(document.querySelector("#wochenkarte") || document.querySelector("#wochenleer"))) return;
  if (!await statusLaden()) { zeilenUnbekannt(); return; }
  if (!await statusZeilenAktualisieren() && !document.activeElement.closest("details[open]") && !$("#kalender").open) neuLaden();
});
// „Zum Inhalt“ fokussiert nur den Inhalt und ändert die Adresse nicht (sonst deutete der Router „#inhalt“ als Ansicht).
$("#beenden").addEventListener("click", beendenFragen);
document.querySelector(".skip").addEventListener("click", (e) => { e.preventDefault(); $("#inhalt").focus(); });
(async () => {
  const ok = await statusLaden();
  if (!ok) { $("#inhalt").replaceChildren(el("p", {klasse: "meldung schlecht"}, "LunchLoop ist nicht verbunden. Bitte LunchLoop über das Symbol neu öffnen.")); return; }
  await neuLaden();
  darstellungWaehler();
  setInterval(async () => {
    if (zustand.beendet) return;
    const ok = await statusLaden();
    const inWoche = (location.hash || "#/woche").startsWith("#/woche") || (!location.hash && zustand.status && zustand.status.kinder.length);
    if (!ok && inWoche) zeilenUnbekannt();
    if (ok && inWoche && !$("#fenster").open && (document.querySelector("#wochenkarte") || document.querySelector("#wochenleer"))) {
      const unveraendert = await statusZeilenAktualisieren();
      if (!unveraendert && !document.activeElement.closest("details[open]") && !$("#kalender").open) neuLaden();  // neue Zeilen nur laden, wenn kein Formular offen ist
    }
  }, 30000);
})();
