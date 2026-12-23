/* „Heute“ in der Wochenliste (ohne Detailtafel): Der Knopf schwebt über der Leiste und erscheint nur, wenn die aktuelle Woche nicht zu sehen ist. */
import {ruhig} from "./bewegung.js";
import {$, el, montagVon, symbol} from "./grund.js";
import {aktuellerZeitraum} from "./zeitraum.js";
import {heuteIso, zustand} from "./zustand.js";

function heuteBlock() { return document.querySelector(`.wochenliste .wochenblock:has([data-montag="${montagVon(heuteIso())}"])`); }

export function heuteKnopf() {
  return el("button", {klasse: "knopf heute-sprung", type: "button", id: "heute-sprung", title: "Zur aktuellen Woche", hidden: true, onclick: zuHeute}, symbol("runter"), "Heute");
}

/* Nach jedem Aufbau der Liste. Der Pfeil zeigt, wo die aktuelle Woche liegt: nach oben (früher) oder nach unten (später). */
let beobachter = null;
export function heuteBeobachten() {
  beobachter?.disconnect();
  const block = heuteBlock(), knopf = $("#heute-sprung");
  if (!knopf) return;
  const zeigen = (sichtbar, oben) => { knopf.hidden = sichtbar; knopf.classList.toggle("nach-oben", oben); };
  if (!block) { zeigen(false, zustand.von > heuteIso()); return; }  // geblättert oder gesprungen: Die Woche steht nicht in der Liste
  beobachter = new IntersectionObserver((e) => { const letzter = e[e.length - 1]; zeigen(letzter.isIntersecting, letzter.boundingClientRect.top < 0); });
  beobachter.observe(block);
}

async function zuHeute() {
  if (zustand.laedt) return;
  if (!heuteBlock()) await aktuellerZeitraum();
  const block = heuteBlock();
  if (!block) return;  // nicht geladen: Die Ansicht zeigt den Fehler
  block.querySelector(".block-kopf").focus({preventScroll: true});  // der Knopf selbst verschwindet gleich
  block.scrollIntoView({block: "center", behavior: ruhig() ? "auto" : "smooth"});
}
