/* Zugang der Browsertests zu einzelnen Funktionen. Die Oberfläche besteht aus Modulen, deren Namen von außen nicht sichtbar sind; die Tests rufen
   einige Funktionen direkt in der Seite auf und lesen den Zustand der Bestelloberfläche. Die App selbst benutzt nichts davon. */
import {bereichBis, fensterWochen, spanneSetzen, wocheSetzen} from "./bestellung/zeitraum.js";
import {abrufen, abrufstandZeigen} from "./bestellung/abruf.js";
import {statusZeilenAktualisieren, zeilenUnbekannt} from "./bestellung/ansicht.js";
import {beidesFortschritt, tageNachladen} from "./bestellung/auftrag.js";
import {ergebnisAnzeigen} from "./bestellung/ergebnis.js";
import {fensterOeffnen} from "./bestellung/fenster.js";
import {el, isoPlus, zeit} from "./bestellung/grund.js";
import {guthabenHinweise, guthabenStand, guthabenText} from "./bestellung/guthaben.js";
import {bestellungenUebernehmen} from "./bestellung/laufend.js";
import {laufkreisZeigen} from "./bestellung/laufkreis.js";
import {aktionModusWaehlen, aktionStarten, auswahlAktualisieren} from "./bestellung/leiste.js";
import {ergebnisMeldung, meldungenOffen} from "./bestellung/meldung.js";
import {gruppeUmschalten, zellenImBereich} from "./bestellung/tafel.js";
import {tagSichtbar, tagZu} from "./bestellung/tage.js";
import {aufgabenListe} from "./bestellung/uebersicht.js";
import {austauschbar, zustand} from "./bestellung/zustand.js";

export function pruefzugang(ausDerApp) {
  Object.assign(window, ausDerApp, {
    abrufen, abrufstandZeigen, aktionModusWaehlen, aktionStarten, aufgabenListe, auswahlAktualisieren, beidesFortschritt, bereichBis, bestellungenUebernehmen, el, ergebnisAnzeigen, ergebnisMeldung, fensterOeffnen, meldungenOffen,
    fensterWochen, gruppeUmschalten, guthabenHinweise, guthabenStand, guthabenText, isoPlus, spanneSetzen, statusZeilenAktualisieren, tageNachladen, tagSichtbar, tagZu,
    wocheSetzen, zeilenUnbekannt, zeit, zellenImBereich, zustand,
    laufkreisStand: (laufend, abrufLauf) => { Object.assign(zustand, {bestellungen: {laufend, ohneAntwort: false}, abrufLauf}); laufkreisZeigen(); },
  });
  // Ersetzt ein Test eine dieser Funktionen, benutzt auch die Oberfläche den Ersatz.
  for (const name of Object.keys(austauschbar)) {
    Object.defineProperty(window, name, {configurable: true, get: () => austauschbar[name], set: (ersatz) => { austauschbar[name] = ersatz; }});
  }
}
