/* Das Dialogfenster #fenster, das Bestelloberfläche und App gemeinsam nutzen. */
import {$, el} from "./grund.js";
import {zustand} from "./zustand.js";

/* Eine neue Nummer je Fenster: Eine späte Antwort erkennt so, dass inzwischen ein anderes offen ist. */
export function fensterOeffnen(titel, ...inhalt) {
  const f = $("#fenster");
  zustand.dialogNr += 1;
  f.oncancel = null;
  f.replaceChildren(el("div", {klasse: "kopf"}, el("h2", {id: "fenster-titel"}, titel),
    el("button", {klasse: "schliessen", type: "button", "aria-label": "Fenster schließen", onclick: () => f.requestClose()}, "×")), ...inhalt.flat().filter((t) => t != null && t !== false));  // leere Teile (z. B. eine leere Ergebnisliste) nie als Text „null“
  if (!f.open) {
    const ausloeser = document.activeElement.id;
    f.showModal();
    f.addEventListener("close", () => fokusZurueck(ausloeser), {once: true});  // der Browser findet den Auslöser nicht mehr, wenn die Tafel inzwischen neu aufgebaut ist
  }
  return f;
}

/* Den Tastaturfokus auf das Element mit dieser Kennung setzen, falls er verloren ging (es wurde beim Neuaufbau ersetzt). Ein anderer Fokus bleibt. */
export function fokusZurueck(kennung) {
  const e = document.activeElement;
  const verloren = e === document.body || !!e.closest("dialog:not([open])");  // direkt nach dem Schließen steht der Fokus noch kurz im geschlossenen Fenster
  if (kennung && verloren) document.getElementById(kennung)?.focus({preventScroll: true});
}
