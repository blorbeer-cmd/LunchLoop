"use strict";
/* LunchLoop Oberfläche. Alle Inhalte aus der API werden als Text eingesetzt (nie als HTML). Kennwörter kommen nie zurück. */

const STATUS_TEXT = {bestellt: "Bestellt", nicht_bestellt: "Nicht bestellt", kein_angebot: "Kein Angebot", unbekannt: "Stand unbekannt", abbestellt: "Abbestellt"};
const WOCHENTAGE = [["mo", "Mo"], ["di", "Di"], ["mi", "Mi"], ["do", "Do"], ["fr", "Fr"]];
const WOCHENTAGE_ALLE = [...WOCHENTAGE, ["sa", "Sa"], ["so", "So"]];  // Kinderformular: ein gespeicherter Sa/So bleibt sichtbar und änderbar
const zustand = {status: null, uebersicht: null, von: null, auswahl: new Set(), auswahlKonto: {}, wochen: 2, dialogNr: 0, zeilenNr: 0, statusNr: 0, statusLauf: null, beendet: false, automatikSpeichert: false, zrTage: null, erststartGezeigt: false};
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
  $(".leiste").append(el("label", {klasse: "zeile small darstellung"}, "Darstellung", auswahl), fehler);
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
  if (zustand.abrufLokal) return;
  const e = $("#abrufstand");
  if (e) e.textContent = abrufText(abruf) + (abruf && abruf.zustand === "laeuft" ? "" : (zustand.abrufTeil || ""));
  const k = $("#abrufen");
  if (k) k.disabled = !!abruf && abruf.zustand === "laeuft";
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
    zustand.status = r.daten; bannerZeigen(r.daten); abrufstandZeigen(r.daten.abruf); updateZeigen(r.daten.update); erststartZeigen(r.daten);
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
  f.replaceChildren(el("div", {klasse: "kopf"}, el("h2", {id: "fenster-titel"}, titel),
    el("button", {klasse: "schliessen", type: "button", "aria-label": "Fenster schließen", onclick: () => f.close()}, "×")), ...inhalt.flat().filter((t) => t != null && t !== false));  // leere Teile (z. B. eine leere Ergebnisliste) nie als Text „null“
  if (!f.open) f.showModal();
  return f;
}

/* --- Essen: Wochenübersicht und Bestellen ------------------------------------------------------------------------- */
async function ansichtWoche(ziel) {
  const nr = ++zustand.zeilenNr;  // gemeinsame Nummerierung mit statusZeilenAktualisieren: nur die jüngste Antwort zählt
  const r = await api("GET", `uebersicht?wochen=${zustand.wochen}` + (zustand.von ? `&von=${zustand.von}` : ""));
  if (nr !== zustand.zeilenNr) return ansichtWoche(ziel);  // eine jüngere Abfrage hat begonnen: neu lesen statt Älteres zu zeigen
  if (!r.ok) {
    if (r.status === 400) { zustand.von = null; zustand.zrBis = null; }  // ein abgelehnter Start bleibt nicht gespeichert
    ziel.replaceChildren(el("p", {klasse: "meldung schlecht"}, r.daten.fehler), el("button", {klasse: "knopf", type: "button", onclick: () => neuLaden()}, "Erneut laden"));
    return;
  }
  const u = r.daten;
  zustand.von = u.von;
  const kopf = el("section", {klasse: "karte"},
    el("div", {klasse: "zeile getrennt"}, el("h2", {}, "Essen"),
      el("div", {klasse: "zeile"},
        el("label", {klasse: "zeile small"}, "Wochen", el("select", {id: "wochenzahl", onchange: (e) => { zustand.wochen = Number(e.target.value); neuLaden(); }},
          [1, 2, 3, 4, 5, 6, 7, 8].map((n) => el("option", {value: n, selected: n === zustand.wochen}, n)))),
        el("button", {klasse: "knopf", type: "button", "aria-label": "Eine Woche zurück", onclick: () => woche(-7)}, "‹"),
        el("button", {klasse: "knopf", type: "button", onclick: () => { zustand.von = null; neuLaden(); }}, "Heute"),
        el("button", {klasse: "knopf", type: "button", "aria-label": "Eine Woche weiter", onclick: () => woche(7)}, "›"))),
    el("div", {klasse: "zeile"},
      el("button", {klasse: "knopf", type: "button", id: "abrufen", onclick: abrufen}, "MensaMax abrufen"),
      el("span", {id: "abrufstand", klasse: "muted small", role: "status"}, abrufText(zustand.status && zustand.status.abruf) + (zustand.abrufTeil || ""))));
  zeitraumAnwenden(u);
  const karten = u.kinder.map((kind) => kindKarte(kind));
  const zeitraum = zeitraumKarte(u.kinder);
  const aktionen = el("section", {klasse: "karte"}, el("div", {klasse: "zeile"},
    el("button", {klasse: "knopf haupt", type: "button", id: "bestellen", onclick: () => vorschau("bestellen")}, "Auswahl bestellen …"),
    el("button", {klasse: "knopf", type: "button", id: "abbestellen", onclick: () => vorschau("abbestellen")}, "Auswahl abbestellen …"),
    el("span", {klasse: "muted small", id: "auswahlzahl"}, `${zustand.auswahl.size} Tag(e) gewählt`)),
    auswahlListe(u.kinder));
  ziel.replaceChildren(kopf, ...(u.kinder.length ? [zeitraum] : []), ...(u.kinder.length ? karten : [el("p", {klasse: "meldung"}, "Noch kein Kind angelegt. Bitte unter „Kinder“ ein MensaMax-Konto eintragen.")]), aktionen);
  zustand.zrMeldung = null;
  if (document.body.classList.contains("ohneverbindung")) zeilenUnbekannt();  // Fehlerbanner aktiv: nie „Nicht bestellt“ aufbauen
}

/* Lässt sich der Stand nicht laden, gilt jede angezeigte Zeile als „Stand unbekannt“ (Eingaben und Fokus bleiben erhalten). */
function zeilenUnbekannt() {
  zustand.zeilenNr += 1;  // ausstehende Übersichtsantworten sind überholt und dürfen „Stand unbekannt“ nie überschreiben
  for (const zeile of document.querySelectorAll("[data-zeile]")) {
    const status = zeile.querySelector(".status");
    status.className = "status unbekannt";
    status.textContent = STATUS_TEXT.unbekannt;
  }
}

/* Statuszeilen an Ort und Stelle aktualisieren (Eingaben, Fokus und offene Formulare bleiben unberührt). */
async function statusZeilenAktualisieren() {
  const nr = ++zustand.zeilenNr;
  const r = await api("GET", `uebersicht?wochen=${zustand.wochen}` + (zustand.von ? `&von=${zustand.von}` : ""));
  if (nr !== zustand.zeilenNr) return true;  // eine neuere Abfrage läuft oder ist fertig: diese späte Antwort wird verworfen
  if (!r.ok) { zeilenUnbekannt(); return false; }
  const heute = (zustand.status && zustand.status.jetzt || "").slice(0, 10);
  let abweichung = auswahlPruefen(r.daten.kinder).length > 0;  // geändertes oder entferntes Konto: Ansicht neu aufbauen
  const bekannt = new Set(r.daten.kinder.map((k) => k.id));
  if ([...document.querySelectorAll("[data-guthaben]")].some((e) => !bekannt.has(e.dataset.guthaben))) abweichung = true;
  if (document.querySelector("#wochenzahl") && r.daten.kinder.some((k) => !document.querySelector(`[data-guthaben="${CSS.escape(k.id)}"]`))) abweichung = true;  // neues Kind
  for (const kind of r.daten.kinder) {
    for (const t of kind.tage) {
      const zeile = document.querySelector(`[data-zeile="${CSS.escape(kind.id + "|" + t.datum)}"]`);
      const sichtbar = t.datum >= heute && (t.gewaehlt || t.status === "bestellt");  // dieselbe Regel wie in kindKarte
      if (!!zeile !== sichtbar) abweichung = true;  // fehlende oder nicht mehr erwartete Zeile: Ansicht neu aufbauen
      if (!sichtbar) zustand.auswahl.delete(kind.id + "|" + t.datum);  // ein nicht mehr wählbarer Tag bleibt nicht in der Auswahl
      if (!zeile) continue;
      const status = zeile.querySelector(".status");
      status.className = "status " + t.status;
      status.textContent = STATUS_TEXT[t.status] || t.status;
      zeile.querySelector(".gericht").textContent = t.keine_ausgabe || t.gericht || "";
      zeile.querySelector(".preis").textContent = t.preis_cent != null ? " · " + euro(t.preis_cent) : "";
    }
    const stand = document.querySelector(`[data-guthaben="${CSS.escape(kind.id)}"]`);
    if (stand) stand.textContent = guthabenText(kind);
  }
  return !abweichung;
}

function zeitraumAnwenden(u) {
  // Kreuzt nach dem Laden der nötigen Wochen genau die sichtbaren, wählbaren Tage an; zu große Auswahlen werden abgelehnt, nie gekürzt.
  const a = zustand.zrAuftrag;
  if (!a) return;
  zustand.zrAuftrag = null;
  const heute = (zustand.status && zustand.status.jetzt || "").slice(0, 10);
  const kuerzel = ["so", "mo", "di", "mi", "do", "fr", "sa"];
  const neu = [];
  for (const kind of u.kinder) {
    for (const t of kind.tage) {
      const wochentag = kuerzel[new Date(t.datum + "T12:00:00").getDay()];
      if (t.datum >= heute && t.datum >= a.von && t.datum <= a.bis && a.tage.includes(wochentag) && (t.gewaehlt || t.status === "bestellt")) neu.push(kind.id + "|" + t.datum);
    }
  }
  for (const kind of u.kinder) if (neu.some((n) => n.startsWith(kind.id + "|"))) auswahlMerken(kind);
  const gesamt = new Set([...zustand.auswahl, ...neu]);
  if (gesamt.size > 200) { zustand.zrMeldung = `Zu viele Tage (${gesamt.size}, höchstens 200 je Auftrag). Bitte den Zeitraum verkleinern.`; return; }
  zustand.auswahl = gesamt;
  zustand.zrMeldung = neu.length ? null : "Im Zeitraum gibt es keine wählbaren Tage (nur gewählte Wochentage ab heute).";
}

function auswahlAktualisieren() {
  $("#auswahlzahl").textContent = `${zustand.auswahl.size} Tag(e) gewählt`;
  const alt = $("#auswahlliste");
  const offen = alt ? alt.open : false;
  const neu = auswahlListe(zustand.kinder || []);
  if (alt && neu) { neu.open = offen; alt.replaceWith(neu); }
  else if (alt) alt.remove();
  else if (neu) $("#auswahlzahl").closest("section").append(neu);
}

function auswahlListe(kinder) {
  // Die vollständige Auswahl, auch Tage außerhalb der gerade angezeigten Wochen; jeder Tag lässt sich einzeln abwählen.
  zustand.kinder = kinder;
  const namen = Object.fromEntries(kinder.map((k) => [k.id, k.name]));
  const eintraege = [...zustand.auswahl].sort((a, b) => a.split("|")[1].localeCompare(b.split("|")[1]) || a.localeCompare(b));
  if (!eintraege.length) return null;
  return el("details", {klasse: "auswahlliste", id: "auswahlliste"}, el("summary", {}, `Gewählte Tage ansehen (${eintraege.length})`),
    el("ul", {}, eintraege.map((schluessel) => {
      const [kind, datum] = schluessel.split("|");
      return el("li", {klasse: "zeile"}, `${namen[kind] || kind}, ${datumKurz(datum)}`,
        el("button", {klasse: "knopf", type: "button", "aria-label": `${namen[kind] || kind} ${datumKurz(datum)} abwählen`,
          onclick: () => { zustand.auswahl.delete(schluessel); neuLaden(); }}, "Abwählen"));
    })));
}

function zeitraumKarte(kinder) {
  const heute = (zustand.status && zustand.status.jetzt || "").slice(0, 10);
  const von = el("input", {type: "date", id: "zr-von", value: zustand.von || heute});
  const bis = el("input", {type: "date", id: "zr-bis", value: zustand.zrBis || ""});
  const tage = zustand.zrTage || (zustand.zrTage = new Set(["mo", "di", "mi", "do", "fr"]));  // die Wahl überlebt den Neuaufbau
  const meldung = el("p", {klasse: "meldung", role: "status", hidden: !zustand.zrMeldung}, zustand.zrMeldung);
  const waehlen = () => {
    zustand.zrMeldung = null;
    const abgelehnt = (text) => { meldung.hidden = false; meldung.textContent = text; };  // Eingaben bleiben zur Korrektur stehen
    meldung.hidden = true;
    if (!von.value || !bis.value || bis.value < von.value) { abgelehnt("Bitte Beginn und Ende angeben (Ende nicht vor Beginn)."); return; }
    if (von.value < "2020-01-01" || bis.value > "2100-12-20") { abgelehnt("Bitte einen Zeitraum zwischen dem 01.01.2020 und dem 20.12.2100 wählen."); return; }
    const montagVon = new Date(von.value + "T12:00:00"); montagVon.setDate(montagVon.getDate() - ((montagVon.getDay() + 6) % 7));
    const montagBis = new Date(bis.value + "T12:00:00"); montagBis.setDate(montagBis.getDate() - ((montagBis.getDay() + 6) % 7));
    const wochen = Math.round(kalendertage(montagVon, montagBis) / 7) + 1;
    if (wochen > 8) { abgelehnt("Der Zeitraum ist zu lang: höchstens 8 Wochen auf einmal."); return; }
    zustand.wochen = Math.max(zustand.wochen, wochen);  // alle gewählten Tage sollen sichtbar sein
    zustand.von = von.value;
    zustand.zrBis = bis.value;
    zustand.zrAuftrag = {von: von.value, bis: bis.value, tage: [...tage]};
    neuLaden();
  };
  return el("details", {klasse: "karte", id: "zeitraum", open: Boolean(zustand.zrMeldung || zustand.zrOffen)}, el("summary", {}, "Zeitraum auswählen"),
    el("div", {klasse: "raster"}, el("label", {klasse: "feld"}, "Von", von), el("label", {klasse: "feld"}, "Bis", bis)),
    el("div", {klasse: "zeile"}, WOCHENTAGE.map(([k, name]) => el("label", {klasse: "haken"},
      el("input", {type: "checkbox", checked: tage.has(k), onchange: (e) => { e.target.checked ? tage.add(k) : tage.delete(k); }}), name))),
    meldung,
    el("div", {klasse: "zeile"}, el("button", {klasse: "knopf", type: "button", id: "zr-waehlen", onclick: waehlen}, "Alle Kinder im Zeitraum ankreuzen"),
      el("button", {klasse: "knopf", type: "button", onclick: () => { zustand.auswahl.clear(); neuLaden(); }}, "Auswahl leeren")),
    el("p", {klasse: "muted small"}, "Angekreuzt werden die Tage aller Kinder an den gewählten Wochentagen ab heute. Die Vorschau zeigt danach, was wirklich gesendet würde."));
}

function guthabenText(kind) {
  const stand = kind.guthaben_abgerufen;  // Abrufzeit des Guthabens selbst, nicht der sichtbaren Essenszeilen
  return "Guthaben " + euro(kind.guthaben_cent) + (stand ? " · Stand " + zeit(stand) : " · noch nicht abgerufen");
}

function kindKarte(kind) {
  const heute = (zustand.status && zustand.status.jetzt || "").slice(0, 10);
  const zeilen = kind.tage.filter((t) => t.datum >= heute && (t.gewaehlt || t.status === "bestellt")).map((t) => {
    const schluessel = kind.id + "|" + t.datum;
    const box = el("input", {type: "checkbox", id: "w-" + schluessel, checked: zustand.auswahl.has(schluessel),
      "aria-label": `${kind.name} ${datumKurz(t.datum)}`, onchange: (e) => {
        if (e.target.checked) { zustand.auswahl.add(schluessel); auswahlMerken(kind); } else zustand.auswahl.delete(schluessel);
        auswahlAktualisieren();
      }});
    return el("div", {klasse: "tag", "data-zeile": schluessel}, el("label", {klasse: "tag-wahl"}, box,
      el("div", {}, el("span", {klasse: "datum"}, datumKurz(t.datum)), " ", el("span", {klasse: "gericht"}, t.keine_ausgabe || t.gericht || ""), el("span", {klasse: "muted small preis"}, t.preis_cent != null ? " · " + euro(t.preis_cent) : ""))),
      el("span", {klasse: "status " + t.status}, STATUS_TEXT[t.status] || t.status));
  });
  return el("section", {klasse: "karte", "aria-label": kind.name},
    el("div", {klasse: "zeile getrennt"}, el("h3", {}, kind.name), el("span", {klasse: "muted small", "data-guthaben": kind.id}, guthabenText(kind))),
    zeilen.length ? el("div", {}, zeilen) : el("p", {klasse: "muted"}, "Keine gewählten Wochentage in diesem Zeitraum."));
}

function woche(tage) {
  const [j, m, t] = zustand.von.split("-").map(Number);  // Kalenderdaten durchgängig in UTC, unabhängig von der Zeitzone des Browsers
  zustand.von = new Date(Date.UTC(j, m - 1, t + tage)).toISOString().slice(0, 10);
  neuLaden();
}

function abrufText(a) {
  if (!a || a.zustand === "leer") return "Noch nicht abgerufen.";
  if (a.zustand === "laeuft") return "MensaMax wird gelesen …";
  return a.text || a.meldung || (a.zustand === "fertig" ? "Abruf fertig." : "Abruf nicht erfolgreich.");
}

async function abrufen() {
  const knopf = $("#abrufen");
  knopf.disabled = true;
  const datum = zustand.von || (zustand.status && zustand.status.jetzt || "").slice(0, 10);
  const grenze = zustand.status && zustand.status.abrufbar_bis;  // letzter abrufbarer Montag
  let wochen = zustand.wochen;
  if (grenze) {
    const montag = new Date(datum + "T12:00:00"); montag.setDate(montag.getDate() - ((montag.getDay() + 6) % 7));
    wochen = Math.min(wochen, Math.floor(kalendertage(montag, new Date(grenze + "T12:00:00")) / 7) + 1);
  }
  if (wochen < 1) { knopf.disabled = false; $("#abrufstand").textContent = "Diese Woche kann noch nicht abgerufen werden."; return; }
  const teil = wochen < zustand.wochen;
  zustand.abrufTeil = teil ? ` (nur ${wochen} von ${zustand.wochen} angezeigten Wochen)` : "";  // bleibt nach dem Neuaufbau der Ansicht sichtbar
  const r = await api("POST", "abruf", {datum, wochen});
  const zeigen = (text) => { const e = $("#abrufstand"); if (e) e.textContent = text; };  // die Ansicht kann inzwischen gewechselt haben
  if (!r.ok) {
    zeigen(r.daten.fehler); knopf.disabled = false;
    // Ein abgelehnter Start kann den Abrufstand entwertet haben: Zeilen sofort neu lesen.
    if (!await statusLaden()) { zeilenUnbekannt(); return; }  // ohne gültigen Status keine alten Zeilen stehen lassen
    if ($("#wochenzahl")) await statusZeilenAktualisieren();
    return;
  }
  if (teil) zeigen(`Es werden nur ${wochen} von ${zustand.wochen} angezeigten Wochen gelesen (weiter voraus ist bei MensaMax noch nichts abrufbar).`);
  zustand.abrufLokal = true;  // dieses Fenster schreibt den Abrufstand selbst, bis der Abruf endet
  const warten = async () => {
    const s = await api("GET", "abruf");
    if (!(teil && s.daten.zustand === "laeuft")) zeigen(abrufText(s.daten) + (teil ? ` (nur ${wochen} von ${zustand.wochen} angezeigten Wochen)` : ""));
    if (s.daten.zustand === "laeuft") { setTimeout(warten, 1500); return; }
    zustand.abrufLokal = false;
    const k = $("#abrufen"); if (k) k.disabled = false;
    await statusLaden();
    if ((location.hash || "#/woche").startsWith("#/woche") && !$("#fenster").open) neuLaden();
  };
  warten();
}

function auswahlTage() {
  return [...zustand.auswahl].map((s) => { const [kind, datum] = s.split("|"); return {kind, datum}; });
}

async function vorschau(aktion) {
  const marke = zustand.dialogNr, adresse = location.hash;
  const verfallen = () => zustand.dialogNr !== marke || location.hash !== adresse;  // inzwischen andere Ansicht oder anderes Fenster: Antwort nicht mehr zeigen
  const aktuell = await api("GET", `uebersicht?wochen=${zustand.wochen}` + (zustand.von ? `&von=${zustand.von}` : ""));
  if (verfallen()) return;
  if (!aktuell.ok) { fensterOeffnen("Vorschau nicht möglich", el("p", {klasse: "meldung schlecht"}, "Der aktuelle Stand konnte nicht geladen werden. Es wurde nichts gesendet. " + aktuell.daten.fehler)); return; }
  const verworfen = auswahlPruefen(aktuell.daten.kinder);
  if (verworfen.length) {
    fensterOeffnen("Auswahl verworfen", el("p", {}, `${verworfen.join(", ")}: Das Kind oder sein MensaMax-Konto wurde geändert oder entfernt. Die Auswahl dafür wurde verworfen. Bitte die Tage neu ankreuzen.`));
    neuLaden();
    return;
  }
  const tage = auswahlTage();
  if (!tage.length) { fensterOeffnen("Nichts gewählt", el("p", {}, "Bitte zuerst Tage ankreuzen.")); return; }
  const konten = Object.fromEntries(Object.entries(zustand.auswahlKonto).filter(([id]) => tage.some((t) => t.kind === id)));
  const r = await api("POST", "vorschau", {aktion, tage, konten});  // der Dienst prüft die beim Ankreuzen gemerkte Zuordnung
  if (r.status === 409 && r.daten.verworfen) {
    for (const id of r.daten.verworfen) auswahlVerwerfen(id);
    if (verfallen()) return;
    fensterOeffnen("Auswahl verworfen", el("p", {}, r.daten.fehler));
    neuLaden();
    return;
  }
  if (verfallen()) return;
  if (!r.ok) { fensterOeffnen("Vorschau nicht möglich", el("p", {klasse: "meldung schlecht"}, r.daten.fehler)); return; }
  const v = r.daten;
  const verb = aktion === "bestellen" ? "bestellen" : "abbestellen";
  const trotz = fristTrotz(v);
  const zeilen = v.kinder.flatMap((k) => k.tage.map((t) => el("tr", {},
    el("td", {}, k.name), el("td", {}, datumKurz(t.datum)),
    el("td", {}, t.art === aktion ? (aktion === "bestellen" ? "Bestellen" : "Abbestellen") : "Nichts tun", el("br"), el("span", {klasse: "muted small"}, t.text),
      trotz.includes(t.datum) && t.art === "abbestellen" ? el("span", {klasse: "small warnung-frist"}, " · Bestellfrist vorbei, danach kein erneutes Bestellen") : null),
    el("td", {}, t.art === aktion ? euro(t.preis_cent) : ""))));
  const gewaehlt = v.kinder.flatMap((k) => k.tage.filter((t) => t.art === aktion).map((t) => ({kind: k.kind, datum: t.datum, preis_cent: t.preis_cent})));
  const hinweise = [];
  if (v.pause) hinweise.push(el("p", {klasse: "meldung schlecht"}, v.pause));  // der Seitencheck stoppt alle Klicks, auch Abbestellungen
  if (v.ohne_preis) hinweise.push(el("p", {klasse: "meldung"}, `${v.ohne_preis} Essen ohne erkennbaren Preis.`));
  if (trotz.length) hinweise.push(fristWarnung(v, trotz));
  const ok = el("button", {klasse: "knopf haupt", type: "button", id: "bestaetigen", disabled: v.anzahl === 0 || Boolean(v.pause),
    onclick: () => senden(v, aktion, tage, gewaehlt, ok, trotz)}, `${v.anzahl} Essen ${trotz.length ? "trotzdem abbestellen" : verb} (${euro(v.summe_cent)})`);
  fensterOeffnen(`Vorschau: ${verb}`, ...hinweise,
    el("table", {}, el("tbody", {}, zeilen)),
    el("p", {klasse: "small muted"}, "Es wird nur gesendet, was hier mit „" + (aktion === "bestellen" ? "Bestellen" : "Abbestellen") + "“ steht. Danach liest LunchLoop MensaMax erneut und meldet je Kind und Tag, ob es angekommen ist."),
    el("div", {klasse: "zeile"}, ok, el("button", {klasse: "knopf", type: "button", onclick: () => $("#fenster").close()}, "Abbrechen")));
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
async function auftragNachlesen(id, ctx, versuch = 0) {
  const s = await api("GET", "auftrag/" + encodeURIComponent(id));
  if (s.ok && s.daten.status === "fertig") { ergebnisAnzeigen(ctx, () => ergebnisZeigen(s.daten.ergebnis)); return "fertig"; }
  if (s.ok && s.daten.status === "unbekannt") return "verworfen";
  if (versuch < 10) { await new Promise((fertig) => setTimeout(fertig, 2000)); return auftragNachlesen(id, ctx, versuch + 1); }
  return "offen";
}

/* Ergebnisfenster nur zeigen, wenn das Fenster der Bestellung noch offen ist; sonst bleibt ein Hinweis (offene Formulare nie überschreiben). */
function ergebnisAnzeigen(ctx, bauen, hinweis = "Eine Bestellung ist fertig. ") {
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
  for (const g of gewaehlt) zustand.auswahl.delete(g.kind + "|" + g.datum);
}

async function senden(v, aktion, tage, gewaehlt, knopf, trotz = []) {
  knopf.disabled = true;
  knopf.textContent = "Wird gesendet …";
  const id = kennung();  // vor dem Senden festgehalten: bei unklarem Ausgang wird damit nachgelesen, nie neu gesendet
  const ctx = {marke: zustand.dialogNr, id};
  const r = await api("POST", "bestellen", {anfrage_id: id, aktion, tage,
    bestaetigt: {aktion: v.aktion, tage: gewaehlt.map(({kind, datum}) => ({kind, datum})), summe_cent: v.summe_cent, preise: gewaehlt, konto_stand: v.konto_stand},
    ...(trotz.length ? {trotz_frist: trotz} : {})});
  const sicherNichtGesendet = !r.ok && r.status >= 400 && r.status < 500 && !r.daten.gebucht;
  if (!r.ok && !sicherNichtGesendet) {
    const unklar = "Der Ausgang einer Bestellung ist unklar. ";
    ergebnisAnzeigen(ctx, () => fensterOeffnen("Ausgang unklar", el("p", {klasse: "meldung"}, "LunchLoop hat keine Antwort bekommen, die Bestellung kann trotzdem bei MensaMax angekommen sein. Es wird nachgelesen. Bitte nicht erneut bestellen.")), unklar);
    const stand = await auftragNachlesen(id, ctx);
    if (stand === "verworfen") {  // der Dienst hat den Auftrag nie erhalten: nichts gesendet, die Auswahl bleibt, erneut bestellen ist erlaubt
      ergebnisAnzeigen(ctx, () => fensterOeffnen("Nichts gesendet", el("p", {klasse: "meldung schlecht"}, "Die Bestellung ist bei LunchLoop nicht angekommen. Es wurde nichts gesendet. Bitte die Vorschau neu anzeigen und erneut bestätigen."),
        el("button", {klasse: "knopf", type: "button", onclick: () => $("#fenster").close()}, "Schließen")), "Eine Bestellung wurde nicht gesendet. ");
      await statusLaden();
      neuLaden();
      return;
    }
    if (stand === "offen") ergebnisAnzeigen(ctx, () => fensterOeffnen("Ausgang unklar", el("p", {klasse: "meldung"}, "Der Ausgang ist noch nicht geklärt. Bitte in MensaMax prüfen oder LunchLoop später unter „Meldungen“ ansehen. Nicht erneut bestellen."),
      el("button", {klasse: "knopf", type: "button", onclick: () => $("#fenster").close()}, "Schließen")), unklar);
    auswahlAbziehen(gewaehlt);
    await statusLaden();
    neuLaden();
    return;
  }
  if (sicherNichtGesendet) {
    ergebnisAnzeigen(ctx, () => fensterOeffnen("Nichts gesendet", el("p", {klasse: "meldung schlecht"}, r.daten.fehler)), "Eine Bestellung wurde nicht gesendet. ");
    return;
  }
  ergebnisAnzeigen(ctx, () => ergebnisZeigen(r.daten));
  auswahlAbziehen(gewaehlt);
  await statusLaden();
  neuLaden();
}

function ergebnisListe(titel, liste, klasse) {
  if (!liste || !liste.length) return null;
  return el("div", {klasse: "meldung " + klasse}, el("strong", {}, titel),
    el("ul", {}, liste.map((z) => el("li", {}, `${z.name || z.kind}, ${z.titel || datumKurz(z.datum)}` + (z.grund ? ": " + z.grund : "")))));
}

function ergebnisZeigen(e) {
  // Bei einer Abbestellung steht hier nur, was LunchLoop belegen kann: nicht bestätigt, nie „weiterhin bestellt“ (der Grund steht je Tag dabei).
  const ab = e.aktion === "abbestellen";
  fensterOeffnen("Ergebnis",
    ergebnisListe(ab ? "Abbestellung von MensaMax bestätigt" : "Von MensaMax bestätigt", e.gebucht, "gut"),
    ergebnisListe(ab ? "Abbestellung nicht bestätigt – bitte in MensaMax prüfen" : "Nicht gebucht", e.nicht_gebucht, "schlecht"),
    ergebnisListe("Unklar – bitte in MensaMax prüfen", e.unklar, ""),
    ergebnisListe("Übersprungen (nichts gesendet)", e.uebersprungen, ""),
    el("p", {}, "Summe: " + euro(e.summe_cent)),
    el("button", {klasse: "knopf", type: "button", onclick: () => $("#fenster").close()}, "Schließen"));
}

/* --- Kinder und Einrichtung --------------------------------------------------------------------------------------- */
async function ansichtKinder(ziel) {
  const r = await api("GET", "kinder");
  const kinder = r.ok ? r.daten.kinder : [];
  const hinweis = r.ok
    ? [el("p", {klasse: "meldung"}, "Hier trägst du für jedes Kind das MensaMax-Konto ein. Das Kennwort bleibt auf diesem PC im Windows-Anmeldespeicher.")]
    : [el("p", {klasse: "meldung schlecht", role: "alert"}, "Die Kinder konnten nicht geladen werden: " + r.daten.fehler + " Die Konten sind nicht gelöscht."),
       el("button", {klasse: "knopf", type: "button", id: "kinder-neu-laden", onclick: () => neuLaden()}, "Erneut laden")];
  const liste = kinder.map((k) => el("div", {klasse: "karte"},
    el("div", {klasse: "zeile getrennt"}, el("h3", {}, k.name),
      el("span", {klasse: "muted small"}, k.kennwort_vorhanden ? "Kennwort gespeichert" : "Kein Kennwort gespeichert")),
    el("p", {klasse: "muted small"}, `Konto ${k.benutzer} · Projekt ${k.projekt} · Einrichtung ${k.einrichtung}`),
    el("div", {klasse: "zeile"},
      el("button", {klasse: "knopf", type: "button", onclick: () => kindFormular(k)}, "Ändern"),
      el("button", {klasse: "knopf gefahr", type: "button", onclick: () => kindEntfernen(k)}, "Entfernen"))));
  ziel.replaceChildren(el("div", {klasse: "zeile getrennt"}, el("h2", {}, "Kinder und MensaMax-Konten"),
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
    const marke = zustand.dialogNr;  // dieser Dialog: eine späte Antwort darf keinen später geöffneten schließen
    const r = await api("PUT", "kinder", eingabe);
    formular.querySelector('[name="kennwort"]').value = "";
    if (!r.ok) { if (zustand.dialogNr === marke) { meldung.hidden = false; meldung.textContent = r.daten.fehler; } return; }
    // Eine Auswahl gehört zu einem bestimmten MensaMax-Konto: wird es neu angelegt oder geändert, verfällt sie.
    if (neu || ["projekt", "einrichtung", "benutzer"].some((n) => eingabe[n] !== kind[n]) || eingabe.kennwort) auswahlVerwerfen(eingabe.kind);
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
  delete zustand.auswahlKonto[kindId];
}

/* Eine Auswahl gehört zu dem MensaMax-Konto, das beim Ankreuzen zugeordnet war. Hat sich die Zuordnung geändert (auch in einem anderen
   Fenster), verfällt sie, bevor sie zur Vorschau geht. Zurück: Namen der Kinder, deren Auswahl verworfen wurde. */
function auswahlPruefen(kinder) {
  const verworfen = [];
  const mitAuswahl = new Set([...zustand.auswahl].map((s) => s.split("|")[0]));
  const vorhanden = new Set(kinder.map((k) => k.id));
  const frueher = Object.fromEntries((zustand.kinder || []).map((k) => [k.id, k.name]));
  for (const id of mitAuswahl) {  // in einem anderen Fenster entfernte Kinder bleiben nie ausgewählt
    if (!vorhanden.has(id)) { auswahlVerwerfen(id); verworfen.push(frueher[id] || id); mitAuswahl.delete(id); }
  }
  for (const id of Object.keys(zustand.auswahlKonto)) if (!mitAuswahl.has(id)) delete zustand.auswahlKonto[id];
  for (const kind of kinder) {
    if (!mitAuswahl.has(kind.id)) continue;
    if (zustand.auswahlKonto[kind.id] === undefined) zustand.auswahlKonto[kind.id] = kind.konto;
    else if (zustand.auswahlKonto[kind.id] !== kind.konto) { auswahlVerwerfen(kind.id); verworfen.push(kind.name); }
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
  const wochen = el("input", {type: "number", id: "auto-wochen", min: 1, max: 8, value: a.wochen_voraus});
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
  ziel.replaceChildren(el("h2", {}, "Automatisch bestellen"),
    a.pause ? el("p", {klasse: "meldung schlecht"}, a.pause) : null,
    el("section", {klasse: "karte"},
      el("p", {klasse: "muted"}, "Einmal pro Woche, ab Montag 6:30 Uhr, bestellt LunchLoop die Woche in einigen Wochen. Es wird nur bestellt, nie abbestellt."),
      el("label", {klasse: "haken"}, ein, "Automatisch bestellen"),
      el("label", {klasse: "feld"}, "Wochen im Voraus (1 bis 8)", wochen),
      el("label", {klasse: "feld"}, "Höchstpreis je Essen in Euro (Pflicht zum Einschalten)", preis),
      meldung,
      el("div", {klasse: "zeile"}, knopf),
      a.ein ? el("p", {klasse: "muted small"}, a.naechster_lauf ? `Nächster Lauf: ${zeit(a.naechster_lauf)} für die Woche ab ${datumKurz(a.zielwoche)}.` : "Kein Lauf geplant.") : el("p", {klasse: "muted small"}, "Die Automatik ist aus.")),
    ...ergebnisse);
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
  ziel.replaceChildren(el("h2", {}, "Meldungen"),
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

/* --- Ansichten ---------------------------------------------------------------------------------------------------- */
const ANSICHTEN = {woche: ansichtWoche, kinder: ansichtKinder, automatik: ansichtAutomatik, meldungen: ansichtMeldungen};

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
  for (const a of document.querySelectorAll(".navigation a")) {
    a.dataset.ansicht === ansicht ? a.setAttribute("aria-current", "page") : a.removeAttribute("aria-current");
  }
  await ANSICHTEN[ansicht]($("#inhalt"));
}

window.addEventListener("hashchange", neuLaden);
// Beim Schließen eines Fensters (Vorschau, Ergebnis …) den Essensstand sofort abgleichen: Der Timer überspringt offene Fenster.
$("#fenster").addEventListener("close", async () => {
  for (const feld of $("#fenster").querySelectorAll('input[type="password"]')) feld.value = "";  // Kennwörter bleiben nie im geschlossenen Fenster
  if (zustand.beendet) return;
  const inWoche = (location.hash || "#/woche").startsWith("#/woche");
  if (!inWoche || !document.querySelector("#wochenzahl")) return;
  if (!await statusLaden()) { zeilenUnbekannt(); return; }
  if (!await statusZeilenAktualisieren() && !document.activeElement.closest("details[open]")) neuLaden();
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
    if (ok && inWoche && !$("#fenster").open && document.querySelector("#wochenzahl")) {
      const unveraendert = await statusZeilenAktualisieren();
      if (!unveraendert && !document.activeElement.closest("details[open]")) neuLaden();  // neue Zeilen nur laden, wenn kein Formular offen ist
    }
  }, 30000);
})();
