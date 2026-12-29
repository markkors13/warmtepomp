/*
 * Warmtepomp – zijbalkpaneel voor Home Assistant.
 *
 * Eén bestand zonder build-stap of externe bibliotheken, in dezelfde stijl
 * als de Laadplanner. Live waarden komen uit `hass.states` (welke entiteiten
 * staat in de integratie); legionellaruns en zonnebuffer uit de websocket-API
 * (`warmtepomp/data`); grafieken uit de geschiedenis en statistieken van HA.
 */

const EIGEN = {
  lopend: "binary_sensor.warmtepomp_legionellarun",
  // Zonnebuffer: boiler extra warm op zonnestroom die over is.
  zonnebuffer: "binary_sensor.warmtepomp_zonnebuffer",
  volgende: "sensor.warmtepomp_volgende_legionellarun",
  // Eigen warmtemeting: doorstroming × ΔT.
  warmte: "sensor.warmtepomp_warmtevermogen",
  // Dauwpunt uit binnentemperatuur en luchtvochtigheid.
  dauwpunt: "sensor.warmtepomp_dauwpunt",
};
// Tellers (kWh) voor de COP per periode.
const COP_TELLERS = {
  verwarming: ["sensor.warmtepomp_warmte_verwarming", "sensor.warmtepomp_stroom_verwarming"],
  warm_water: ["sensor.warmtepomp_warmte_warm_water", "sensor.warmtepomp_stroom_warm_water"],
};
// COP per dag, week of maand: [id, naam, periode in de statistieken, aantal].
const COP_PERIODES = [
  ["dag", "Dag", "day", 30],
  ["week", "Week", "week", 26],
  ["maand", "Maand", "month", 24],
];
// Minder stroom dan dit in een periode: geen COP (te onnauwkeurig).
const COP_MIN_KWH = 0.2;
// Instellingen van de legionellaplanning: [veld, label, min, max, stap, eenheid].
const PLANNING_VELDEN = [
  ["interval_dagen", "Uiterlijk elke", 2, 14, 1, "dagen"],
  ["venster_dagen", "Venster begint na", 0, 13, 1, "dagen"],
  ["duur_min", "Duur van een run", 30, 240, 30, "min"],
  ["temperatuur", "Runtemperatuur", 55, 75, 1, "°C"],
];
// Waardoor de boiler voor het laatst op runtemperatuur kwam.
const HEET_BRON = { run: "legionellarun", zonnebuffer: "zonnebuffer", boiler: "boiler" };
const TABS = [
  ["status", "Status"],
  ["grafieken", "Grafieken"],
  ["instellingen", "Instellingen"],
];
const BEREIKEN = [
  ["4", "4 uur"],
  ["6", "6 uur"],
  ["12", "12 uur"],
  ["24", "24 uur"],
];
const VERVERS_MS = 60_000;
const HISTORIE_MS = 5 * 60_000;
// Lijngrafieken: hooguit twee punten (laagste en hoogste) per zoveel pixels.
const DUN_PX = 3;
// Energie-integraal: trend over de laatste minuten (ebusd meet eens per minuut).
const INTEGRAAL_VENSTER_MS = 8 * 60_000;
// Bij 0 °min stopt de compressor weer (de integraal is dan weer bijgetrokken).
const INTEGRAAL_STOP = 0;
// Ruimteregeling: de automatisering met "ruimteregeling" in de naam. De
// integratie geeft haar configuratie door (warmtepomp/regeling); het paneel
// leest daar de grenzen, de logica, de controletijd, de weerentiteit en de
// logboeknaam uit (zie regelsUitAutomatie en regelingMeta).
// Zo vaak worden de regels opnieuw uit de automatisering gelezen.
const REGELS_MS = 5 * 60_000;

// Regels van de ruimteregeling uit de configuratie van de automatisering:
// per choose-tak die de kamermodulatie omzet (select.select_option) de
// gewenste stand en de voorwaarden als boom. Van templates wordt alleen een
// vergelijking met fc_min (het verwachte minimum) begrepen; de rest heet
// "onbekend" en telt als niet vervuld.
function regelsUitAutomatie(config, selectId) {
  const regels = [];
  const lijst = (x) => (x === undefined || x === null ? [] : Array.isArray(x) ? x : [x]);
  const doelVan = (acties) => {
    for (const a of lijst(acties)) {
      if ((a?.action ?? a?.service) !== "select.select_option") continue;
      const ids = [...lijst(a.target?.entity_id), ...lijst(a.data?.entity_id), ...lijst(a.entity_id)];
      if (!selectId || ids.length === 0 || ids.includes(selectId)) return a.data?.option ?? null;
    }
    return null;
  };
  const zoek = (acties) => {
    for (const a of lijst(acties)) {
      if (!a || typeof a !== "object") continue;
      for (const tak of lijst(a.choose)) {
        const doel = doelVan(tak.sequence);
        if (doel) {
          const delen = lijst(tak.conditions).map(knoop);
          const van = delen.find((d) => d.soort === "stand" && (!selectId || d.entity === selectId));
          regels.push({ doel, van: van ? van.waarden : null, voorwaarde: { soort: "en", delen } });
        }
        zoek(tak.sequence);
      }
      for (const sleutel of ["default", "sequence", "then", "else"]) zoek(a[sleutel]);
    }
  };
  const knoop = (c) => {
    if (typeof c === "string") c = { condition: "template", value_template: c };
    switch (c?.condition) {
      case "and":
        return { soort: "en", delen: lijst(c.conditions).map(knoop) };
      case "or":
        return { soort: "of", delen: lijst(c.conditions).map(knoop) };
      case "not":
        return { soort: "niet", delen: lijst(c.conditions).map(knoop) };
      case "state":
        return { soort: "stand", entity: lijst(c.entity_id)[0], waarden: lijst(c.state).map(String) };
      case "numeric_state":
        return { soort: "getal", entity: lijst(c.entity_id)[0], onder: c.below ?? null, boven: c.above ?? null };
      case "template": {
        const t = String(c.value_template ?? "");
        const m = t.match(/fc_min\s*(<=|>=|<|>)\s*(-?\d+(?:[.,]\d+)?)/);
        if (m) {
          return {
            soort: "verwachting",
            op: m[1],
            grens: Number(m[2].replace(",", ".")),
            alsOnbekend: /fc_min\s+is\s+none\s+or\b/.test(t),
          };
        }
        return { soort: "onbekend", tekst: t };
      }
      default:
        return { soort: "onbekend", tekst: String(c?.condition ?? "?") };
    }
  };
  zoek(config?.actions ?? config?.action);
  return regels;
}

// Is de voorwaarde nu vervuld? ctx: stand(id), waarde(id), grens(getal of id), fcMin.
function regelKlopt(n, ctx) {
  switch (n.soort) {
    case "en":
      return n.delen.every((d) => regelKlopt(d, ctx));
    case "of":
      return n.delen.some((d) => regelKlopt(d, ctx));
    case "niet":
      return !n.delen.some((d) => regelKlopt(d, ctx));
    case "stand":
      return n.waarden.includes(String(ctx.stand(n.entity)));
    case "getal": {
      const v = ctx.waarde(n.entity);
      if (v === null) return false;
      if (n.onder !== null && !(ctx.grens(n.onder) !== null && v < ctx.grens(n.onder))) return false;
      if (n.boven !== null && !(ctx.grens(n.boven) !== null && v > ctx.grens(n.boven))) return false;
      return true;
    }
    case "verwachting": {
      if (ctx.fcMin === null) return n.alsOnbekend;
      const f = ctx.fcMin;
      return { "<": f < n.grens, "<=": f <= n.grens, ">": f > n.grens, ">=": f >= n.grens }[n.op];
    }
    default:
      return false;
  }
}

const OP_WOORD = { "<": "onder", "<=": "hoogstens", ">": "boven", ">=": "minstens" };
const OP_TEKEN = { "<": "<", "<=": "≤", ">": ">", ">=": "≥" };

// De voorwaarde in gewone taal; de stand van de kamermodulatie zelf laat hij weg.
// ctx: naam(id), grens(getal of id).
function regelTekst(n, ctx) {
  const grensTekst = (g) => {
    const v = ctx.grens(g);
    return v === null ? `de waarde van ${g}` : `${fmt(v, Number.isInteger(v) ? 0 : 1)} °C`;
  };
  // Teksten van de delen; haakjes alleen om een samengesteld deel naast andere delen.
  const delenTekst = (delen) => {
    const uit = delen.map((d) => [d, regelTekst(d, ctx)]).filter(([, s]) => s);
    const samengesteld = (d) => (d.soort === "en" || d.soort === "of") && d.delen.filter((x) => regelTekst(x, ctx)).length > 1;
    return uit.map(([d, s]) => (uit.length > 1 && samengesteld(d) ? `(${s})` : s));
  };
  switch (n.soort) {
    case "en":
    case "of":
      return delenTekst(n.delen).join(n.soort === "en" ? " én " : " of ");
    case "niet": {
      const s = delenTekst(n.delen).join(" of ");
      return s ? `niet ${s}` : "";
    }
    case "stand":
      return "";
    case "getal": {
      const naam = ctx.naam(n.entity);
      if (n.onder !== null && n.boven !== null) return `${naam} tussen ${grensTekst(n.boven)} en ${grensTekst(n.onder)}`;
      return n.onder !== null ? `${naam} onder ${grensTekst(n.onder)}` : `${naam} boven ${grensTekst(n.boven)}`;
    }
    case "verwachting":
      return `het verwachte minimum ${OP_WOORD[n.op]} ${grensTekst(n.grens)}${n.alsOnbekend ? " (of geen verwachting)" : ""}`;
    default:
      return `een voorwaarde die het paneel niet kent`;
  }
}

// Alle grenzen van één soort in een regel, als korte tekst ("< 10 °C").
function regelGrenzen(n, soort, entity) {
  if (n.soort === "en" || n.soort === "of" || n.soort === "niet") return n.delen.flatMap((d) => regelGrenzen(d, soort, entity));
  if (n.soort !== soort) return [];
  if (soort === "verwachting") return [{ teken: OP_TEKEN[n.op], grens: n.grens }];
  if (entity && n.entity !== entity) return [];
  const uit = [];
  if (n.onder !== null) uit.push({ teken: "<", grens: n.onder });
  if (n.boven !== null) uit.push({ teken: ">", grens: n.boven });
  return uit;
}
// Alle acties van een automatisering, ook die in choose, if, parallel en repeat.
function alleActies(acties, uit = []) {
  const lijst = (x) => (x === undefined || x === null ? [] : Array.isArray(x) ? x : [x]);
  for (const a of lijst(acties)) {
    if (!a || typeof a !== "object") continue;
    uit.push(a);
    for (const tak of lijst(a.choose)) alleActies(tak.sequence, uit);
    for (const sleutel of ["default", "sequence", "then", "else", "parallel"]) alleActies(a[sleutel], uit);
    if (a.repeat) alleActies(a.repeat.sequence, uit);
  }
  return uit;
}

// Overige gegevens uit de automatisering: wanneer ze elk uur controleert, welke
// weerentiteit de verwachting levert en onder welke naam ze in het logboek schrijft.
function regelingMeta(config) {
  const lijst = (x) => (x === undefined || x === null ? [] : Array.isArray(x) ? x : [x]);
  let minuut = null;
  for (const t of lijst(config?.triggers ?? config?.trigger)) {
    if ((t?.trigger ?? t?.platform) !== "time_pattern" || t.hours !== undefined) continue;
    const m = String(t.minutes ?? "").trim();
    if (/^\d{1,2}$/.test(m) && Number(m) < 60) {
      minuut = Number(m);
      break;
    }
  }
  const acties = alleActies(config?.actions ?? config?.action);
  const dienst = (naam) => acties.find((a) => (a.action ?? a.service) === naam);
  const weerActie = dienst("weather.get_forecasts");
  const weer = weerActie
    ? [...lijst(weerActie.target?.entity_id), ...lijst(weerActie.data?.entity_id), ...lijst(weerActie.entity_id)][0] || null
    : null;
  const logNaam = dienst("logbook.log")?.data?.name ?? null;
  return { minuut, weer: typeof weer === "string" && weer.startsWith("weather.") ? weer : null, logNaam };
}
// Einde regels ruimteregeling.
const VERWACHTING_MS = 15 * 60_000;
const STANDEN = {
  modulating: ["Modulerend", "var(--wp-koel)", "de kamertemperatuur stuurt de aanvoertemperatuur bij"],
  thermostat: ["Thermostaat", "var(--wp-groen)", "de verwarming schakelt uit zodra de kamer op temperatuur is"],
  off: ["Uit", "var(--wp-rust)", "de kamertemperatuur heeft geen invloed op de verwarming"],
};

// Hoofdtoestand uit de statuscode van de buitenunit.
const SOORTEN = {
  verwarmen: ["Verwarmen", "var(--wp-warm)"],
  warm_water: ["Warm water", "var(--wp-water)"],
  koelen: ["Koelen", "var(--wp-koel)"],
  ontdooien: ["Ontdooien", "var(--wp-ontdooi)"],
  standby: ["Stand-by", "var(--wp-rust)"],
  vorst: ["Vorstbeveiliging", "var(--wp-vorst)"],
  melding: ["Melding", "var(--warning-color, #e6a100)"],
  onbekend: ["Onbekend", "var(--wp-onbekend)"],
  // Vraag naar warmte, maar de compressor draait niet (voorloop, nadraaien, uit).
  verwarmen_uit: ["Verwarmen, compressor uit", "var(--wp-warm-uit)"],
  warm_water_uit: ["Warm water, compressor uit", "var(--wp-water-uit)"],
  koelen_uit: ["Koelen, compressor uit", "var(--wp-koel-uit)"],
};
const DETAILS = {
  "Compressor active": "compressor draait",
  "Compressor blocked": "compressor geblokkeerd",
  "Compressor shutdown": "compressor uitgeschakeld",
  Prerun: "voorloop",
  Overrun: "nadraaien",
  "Immersion heater active": "elektrisch element aan",
  "Immersion Heater active": "elektrisch element aan",
  "Immersion Heater shutdown": "elektrisch element uitgeschakeld",
  "Immersion Heater blocked": "elektrisch element geblokkeerd",
};

const soortVan = (status) => {
  if (!status) return ["onbekend", ""];
  const [hoofd, detail] = status.split(":").map((s) => s.trim());
  const vertaald = detail ? DETAILS[detail] || detail : "";
  if (hoofd === "Heating") return ["verwarmen", vertaald];
  if (hoofd === "Warm Water") return ["warm_water", vertaald];
  if (hoofd === "Cooling") return ["koelen", vertaald];
  if (status === "Standby") return ["standby", ""];
  if (status === "Frost protection") return ["vorst", ""];
  if (status.startsWith("Deicing active")) return ["ontdooien", ""];
  return ["melding", status];
};

// Soort voor de statusbalk: verwarmen/warm water/koelen alleen vol als de
// compressor (of het elektrisch element) echt draait.
const DRAAIT = new Set(["Compressor active", "Immersion heater active", "Immersion Heater active"]);
const balkSoort = (status) => {
  const [soort] = soortVan(status);
  if (!["verwarmen", "warm_water", "koelen"].includes(soort)) return soort;
  const detail = status.split(":")[1]?.trim();
  return !detail || DRAAIT.has(detail) ? soort : `${soort}_uit`;
};

// Verwarmingsruns per dag: vandaag en de dagen ervoor. De recorder van HA
// bewaart de statusgeschiedenis standaard 10 dagen; verder terug kan niet.
const RUN_DAGEN = 10;
// Een korte onderbreking van de verbinding knipt een run niet in tweeën.
const RUN_GAT_MS = 10 * 60_000;
// Na warm water schakelt de compressor vaak nog een minuut of vier terug naar
// verwarmen en stopt dan. Zo'n staartje is geen run.
const RUN_STAART_MS = 6 * 60_000;

// Verwarmingsruns uit de statusgeschiedenis ({ t, s }, oplopend): stukken
// waarin de compressor aaneengesloten draait voor verwarming. Ontdooien hoort
// bij de run; warm water beëindigt hem. Een run die al liep bij het eerste
// punt valt weg (begin onbekend). `eind` is null als de run nu nog loopt.
function verwarmingsruns(punten, nu) {
  const runs = [];
  let begin = null;
  let vorige = null;
  let naWater = false;
  punten.forEach((p, i) => {
    const eind = punten[i + 1]?.t ?? nu;
    const weg = p.s === "unavailable" || p.s === "unknown";
    if (weg && eind - p.t < RUN_GAT_MS) return;
    const soort = weg ? null : balkSoort(p.s);
    const loopt = soort === "verwarmen" || (soort === "ontdooien" && vorige === "verwarmen");
    if (loopt && vorige !== "verwarmen") {
      begin = vorige === null ? null : p.t;
      naWater = vorige === "warm_water";
    }
    if (!loopt && vorige === "verwarmen" && begin !== null && !(naWater && p.t - begin < RUN_STAART_MS)) {
      runs.push({ begin, eind: p.t });
    }
    // Na een lang gat is het begin van een lopende run ook onbekend.
    vorige = loopt ? "verwarmen" : soort;
  });
  if (vorige === "verwarmen" && begin !== null) runs.push({ begin, eind: null });
  return runs;
}

const duurTekst = (duur) => {
  const min = Math.round(duur / 60_000);
  return min < 60 ? `${min} min` : `${Math.floor(min / 60)} u ${String(min % 60).padStart(2, "0")} min`;
};

const esc = (tekst) =>
  String(tekst ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);

const getal = (waarde) => {
  const n = typeof waarde === "number" ? waarde : parseFloat(waarde);
  return Number.isFinite(n) ? n : null;
};

const fmt = (waarde, decimalen = 0) => {
  const n = getal(waarde);
  if (n === null) return "–";
  const tekst = n.toLocaleString("nl-NL", { minimumFractionDigits: decimalen, maximumFractionDigits: decimalen });
  // Afgerond op nul: geen minteken ("-0,0").
  return /^-[0,]+$/.test(tekst) ? tekst.slice(1) : tekst;
};

// Y-as van een grafiek: ronde stappen vanaf 0, een getal bij elke rasterlijn en
// de eenheid erboven. In elk paneel hetzelfde.
const asStap = (bereik, lijnen = 4) => {
  const macht = 10 ** Math.floor(Math.log10(bereik / lijnen));
  return [1, 2, 5, 10].map((f) => f * macht).find((s) => bereik / s <= lijnen + 1e-9);
};
const asSchaal = (max) => {
  const stap = asStap(max);
  const aantal = Math.max(1, Math.ceil(max / stap - 1e-9));
  return { stap, aantal, boven: aantal * stap };
};
const asTekst = (v, stap) => fmt(v, Math.max(0, -Math.floor(Math.log10(stap) + 1e-9)));
const yAs = ({ stap, aantal }, y, W, m, eenheid) => {
  const delen = [];
  for (let i = 0; i <= aantal; i++) {
    const yy = y(i * stap);
    delen.push(`<line x1="${m.l}" x2="${W - m.r}" y1="${yy}" y2="${yy}" class="${i ? "raster-lijn" : "nul-lijn"}"/>`);
    delen.push(`<text x="${m.l - 5}" y="${yy + 4}" class="as as-l">${asTekst(i * stap, stap)}</text>`);
  }
  delen.push(`<text x="${m.l - 5}" y="${m.t - 10}" class="as as-l">${eenheid}</text>`);
  return delen.join("");
};

// Vermogen in W: onder 1000 W in watt, daarboven in kW.
const vermogenTekst = (w, decimalen = 2) =>
  w === null || w === undefined || !Number.isFinite(Number(w))
    ? "–"
    : Math.round(Math.abs(w)) < 1000
      ? `${fmt(w, 0)} W`
      : `${fmt(w / 1000, decimalen)} kW`;
const graden = (waarde, decimalen = 1) => (getal(waarde) === null ? "–" : `${fmt(waarde, decimalen)} °C`);

// -- installatieschema --------------------------------------------------------
// Vaillant aroTHERM plus 125/6 met driewegklep, warmwaterboiler en
// vloerverwarming. Breed: buitenunit links, liggend; smal: een kwartslag
// gedraaid, buitenunit boven. Leidingen in stroomrichting, zodat de bewegende
// stippen de goede kant op lopen.

// Onder deze breedte van <main> het staande schema.
const SCHEMA_STAAND_PX = 640;

// Kleur van het water: blauw (koud) naar oranje (warm).
const schemaWaterKleur = (t, laag = 20, hoog = 60) => {
  if (t === null) return "var(--wp-rust)";
  const f = Math.max(0, Math.min(1, (t - laag) / (hoog - laag)));
  return `color-mix(in srgb, var(--wp-warm) ${Math.round(f * 100)}%, var(--wp-water))`;
};

// Kaartje met regels [tekst, klasse, hoogte], horizontaal gecentreerd op cx.
const schemaBadge = (cx, y, w, regels) => {
  const h = regels.reduce((s, [, , hoogte]) => s + hoogte, 10);
  let yy = y + 6;
  const teksten = regels.map(([tekst, cls, hoogte]) => {
    yy += hoogte;
    return `<text x="${cx}" y="${yy - 5}" class="${cls} m">${tekst}</text>`;
  }).join("");
  return `<rect class="badge" x="${cx - w / 2}" y="${y}" width="${w}" height="${h}" rx="9"/>${teksten}`;
};

const schemaBuis = (pad, soort, actief, stroomt) =>
  `<path class="buis ${actief ? soort : ""}" d="${pad}"/>` + (actief && stroomt ? `<path class="stroom" d="${pad}"/>` : "");

// Spiraal of slang: grijs als er geen water door gaat, anders warm → koud.
const schemaSlang = (pad, actief, stroomt, verloopId) =>
  `<path class="buis slang" ${actief ? `style="stroke:url(#${verloopId})"` : ""} d="${pad}"/>` +
  (actief && stroomt ? `<path class="stroom dun" d="${pad}"/>` : "");

// Spiraal in de boiler als vloeiende golf tussen xL en xR, van y1 naar y2, in n
// halve slagen. Begint links of rechts (bij x0, de aansluiting); het laatste
// stuk loopt vlak uit naar de uitgang. gekanteld: x en y omgewisseld (voor de
// liggende boiler; dan is xL..xR de hoogte en y1..y2 de breedte).
const schemaSpiraal = (xL, xR, y1, y2, n, startLinks, x0, gekanteld = false) => {
  const s = (y2 - y1) / n;
  const k = (xR - xL) * 0.18;
  const r = (v) => Math.round(v * 10) / 10;
  let links = startLinks;
  let y = y1;
  const pt = (a, b) => (gekanteld ? `${r(b)} ${r(a)}` : `${r(a)} ${r(b)}`);
  let pad = `M${pt(x0 ?? (links ? xL : xR), y1)}`;
  for (let i = 0; i < n; i++) {
    const van = links ? xL : xR;
    const naar = links ? xR : xL;
    const c1x = i === 0 ? van + (naar - van) * 0.4 : links ? xL - k : xR + k;
    const laatste = i === n - 1;
    const c2x = laatste ? naar + (van - naar) * 0.4 : links ? xR + k : xL - k;
    const c2y = laatste ? y + s : y + s / 2;
    pad += ` C${pt(c1x, y + s / 2)} ${pt(c2x, c2y)} ${pt(naar, y + s)}`;
    y += s;
    links = !links;
  }
  return pad;
};

// Vloerverwarming als slakkenhuis: een dubbele rechthoekige spiraal in
// [x1,x2]×[y1,y2] met afstand g tussen de leidingen. De aanvoer draait met de
// klok mee naar binnen, keert in het midden met een S om en loopt tussen de
// aanvoerlussen terug (de spiraal 180° gedraaid). spiegel: begin rechtsboven.
const schemaSlakPunten = (x1, x2, y1, y2, g, spiegel) => {
  const pts = [[x1, y1]];
  let x = x1;
  let y = y1;
  for (let q = 0; ; q++) {
    const inset = ((q + 1) * g) / 2;
    let nx = x;
    let ny = y;
    if (q % 4 === 0) nx = x2 - inset;
    else if (q % 4 === 1) ny = y2 - inset;
    else if (q % 4 === 2) nx = x1 + inset;
    else ny = y1 + inset;
    if (Math.abs(nx - x) + Math.abs(ny - y) < g * 1.5) break;
    pts.push([nx, ny]);
    x = nx;
    y = ny;
  }
  // De binnenste horizontale baan loopt door tot het midden; daar de S.
  if (pts.length % 2 === 1) pts.pop();
  pts[pts.length - 1] = [(x1 + x2) / 2, pts[pts.length - 1][1]];
  const terug = pts.map(([px, py]) => [x1 + x2 - px, y1 + y2 - py]).reverse();
  const alle = [...pts, ...terug];
  return spiegel ? alle.map(([px, py]) => [x1 + x2 - px, py]) : alle;
};

// Lijn door punten met afgeronde hoeken.
const schemaRond = (punten, straal = 5) => {
  const pts = punten.filter((pt, i) => i === 0 || pt[0] !== punten[i - 1][0] || pt[1] !== punten[i - 1][1]);
  const f = (v) => Math.round(v * 10) / 10;
  let pad = `M${f(pts[0][0])} ${f(pts[0][1])}`;
  for (let i = 1; i < pts.length - 1; i++) {
    const [ax, ay] = pts[i - 1];
    const [bx, by] = pts[i];
    const [cx, cy] = pts[i + 1];
    const l1 = Math.hypot(bx - ax, by - ay);
    const l2 = Math.hypot(cx - bx, cy - by);
    const r = Math.min(straal, l1 / 2, l2 / 2);
    pad += ` L${f(bx - ((bx - ax) / l1) * r)} ${f(by - ((by - ay) / l1) * r)}`;
    pad += ` Q${f(bx)} ${f(by)} ${f(bx + ((cx - bx) / l2) * r)} ${f(by + ((cy - by) / l2) * r)}`;
  }
  const z = pts[pts.length - 1];
  return `${pad} L${f(z[0])} ${f(z[1])}`;
};

// Slakkenhuis van begin naar eind: aanvoer oranje, retour blauw (grijs als er
// geen water door gaat), met de stroom over de hele lengte.
const schemaSlak = (begin, eind, rand, actief, stroomt) => {
  const pts = schemaSlakPunten(...rand);
  const m = pts.length / 2;
  const midden = [(pts[m - 1][0] + pts[m][0]) / 2, (pts[m - 1][1] + pts[m][1]) / 2];
  const kleur = (k) => (actief ? ` style="stroke:var(${k})"` : "");
  const heel = schemaRond([begin, ...pts, eind]);
  return `<path class="buis slang"${kleur("--wp-water")} d="${schemaRond([midden, ...pts.slice(m), eind])}"/>` +
    `<path class="buis slang"${kleur("--wp-warm")} d="${schemaRond([begin, ...pts.slice(0, m), midden])}"/>` +
    (actief && stroomt ? `<path class="stroom dun" d="${heel}"/>` : "");
};

const schemaVerloop = (id, x1, y1, x2, y2) =>
  `<linearGradient id="${id}" gradientUnits="userSpaceOnUse" x1="${x1}" y1="${y1}" x2="${x2}" y2="${y2}">` +
  `<stop offset="0" stop-color="var(--wp-warm)"/><stop offset="1" stop-color="var(--wp-water)"/></linearGradient>`;

// Ventilator; draait om zijn eigen middelpunt, sneller bij een hoger toerental.
const schemaVentilator = (cx, cy, r, pct) => {
  const s = r / 54;
  const aan = pct !== null && pct > 0;
  const blad = (hoek) =>
    `<ellipse class="blad" cx="${cx}" cy="${cy - 25 * s}" rx="${11 * s}" ry="${24 * s}" transform="rotate(${hoek} ${cx} ${cy})"/>`;
  const stijl = `transform-origin:${cx}px ${cy}px;${aan ? `animation-duration:${Math.max(0.35, 60 / pct).toFixed(2)}s` : ""}`;
  return `<circle class="waaier" cx="${cx}" cy="${cy}" r="${r}"/>
    <g class="${aan ? "draait" : ""}" style="${stijl}">${blad(0)}${blad(120)}${blad(240)}
      <circle class="naaf" cx="${cx}" cy="${cy}" r="${6 * s}"/></g>`;
};

// Driewegklep: drie driehoeken met de punt in het midden; open poorten gekleurd.
const schemaKlep = (poorten) =>
  poorten.map(([pad, open]) => `<path class="klep ${open ? "open" : ""}" d="${pad}"/>`).join("");

const schemaBuitenGem = (d) => (d.buitenGem === null ? "" : `gem. 24 uur ${graden(d.buitenGem)}`);
const schemaVocht = (d) => (d.vocht === null ? "" : `luchtvochtigheid ${fmt(d.vocht)}%`);
const schemaDauw = (d) => (d.dauw === null ? "" : `dauwpunt ${graden(d.dauw)}`);

const schemaCompressor = (d) => (d.compressor === null ? (d.draait ? "aan" : "–") : d.draait ? fmt(d.compressor) : "uit");

function schemaBreed(d) {
  const { ww, p, draait, leg } = d;
  const cv = !ww;
  return `
  <svg class="schema" viewBox="0 0 960 545" role="img" aria-label="Installatieschema warmtepomp">
    <defs>${schemaVerloop("sch-spiraal", 0, 250, 0, 370)}${schemaVerloop("sch-cond", 0, 240, 0, 380)}</defs>

    <line class="muur" x1="285" y1="18" x2="285" y2="540"/>
    <text x="273" y="30" class="t-muur e">BUITEN</text>
    <text x="297" y="30" class="t-muur">BINNEN</text>

    ${schemaBuis("M177 250 H420", "warm", true, p)}
    ${schemaBuis("M420 250 V40 H780 V170", "warm", cv, p)}
    ${schemaBuis("M920 330 V480 H420 V370", "koud", cv, p)}
    ${schemaBuis("M420 250 H540", "warm", ww, p)}
    ${schemaBuis("M540 370 H420", "koud", ww, p)}
    ${schemaBuis("M420 370 H177", "koud", true, p)}

    <text x="135" y="84" class="t-label m">Buiten</text>
    <text x="135" y="110" class="t-waarde m">${graden(d.buiten)}</text>
    <text x="135" y="129" class="t-sub m">${schemaBuitenGem(d)}</text>
    <rect class="kast" x="30" y="140" width="210" height="270" rx="14"/>
    <text x="40" y="160" class="t-sub">aroTHERM plus 125/6</text>
    ${schemaVentilator(95, 280, 56, d.fan)}
    <rect class="condensor" x="166" y="240" width="14" height="140" rx="4" style="fill:${draait ? "url(#sch-cond)" : "var(--wp-rust)"}"/>
    <text x="173" y="400" class="t-sub m">${draait ? "compressor aan" : "compressor uit"}</text>
    <circle class="pomp" cx="212" cy="250" r="13"/>
    <path class="pomp-pijl ${p ? "aan" : ""}" d="M206 242 L220 250 L206 258 Z"/>
    <text x="212" y="230" class="t-sub m">pomp</text>

    <text x="30" y="436" class="t-label">Opgenomen</text>
    <text x="30" y="460" class="t-waarde">${vermogenTekst(d.vermogen, 1)}</text>
    <text x="145" y="436" class="t-label">Warmte</text>
    <text x="145" y="460" class="t-waarde">${vermogenTekst(d.warmte, 1)}</text>
    <text x="30" y="494" class="t-label">COP nu</text>
    <text x="30" y="518" class="t-waarde">${d.cop === null ? "–" : fmt(d.cop, 1)}</text>
    <text x="145" y="494" class="t-label">Compressor</text>
    <text x="145" y="518" class="t-waarde">${schemaCompressor(d)}</text>

    ${schemaBadge(352, 172, 118, [["Aanvoer", "t-label", 18], [graden(d.aanvoer), "t-waarde", 24], [d.aanvoerWens === null ? "" : `wens ${graden(d.aanvoerWens)}`, "t-sub", 18]])}
    ${schemaBadge(352, 276, 118, [[d.deltaT === null ? "ΔT –" : `ΔT ${fmt(d.deltaT, 1)} °C`, "t-kop", 20], [d.doorstroming === null ? "" : `${fmt(d.doorstroming)} l/h`, "t-sub", 18]])}
    ${schemaBadge(352, 384, 118, [["Retour", "t-label", 18], [graden(d.retour), "t-waarde", 24]])}
    ${schemaBadge(352, 462, 118, [["Druk", "t-label", 18], [d.druk === null ? "–" : `${fmt(d.druk, 1)} bar`, "t-waarde", 24]])}

    ${schemaKlep([["M420 250 L404 241 L404 259 Z", true], ["M420 250 L411 234 L429 234 Z", cv], ["M420 250 L436 241 L436 259 Z", ww]])}
    <text x="434" y="216" class="t-sub">Driewegklep</text>
    <text x="434" y="234" class="t-kop">${ww ? "warm water" : "verwarming"}</text>
    <circle class="knoop" cx="420" cy="370" r="6"/>

    <text x="580" y="72" class="t-kop m">Warmwaterboiler</text>
    <rect class="vat ${leg ? "legionella" : d.zon ? "zon" : ""}" x="520" y="84" width="120" height="316" rx="26"
      style="fill:color-mix(in srgb, ${schemaWaterKleur(d.boiler)} 22%, var(--wp-kaart))"/>
    <text x="580" y="140" class="t-groot m">${fmt(d.boiler, 1)}<tspan class="t-label"> °C</tspan></text>
    <text x="580" y="164" class="t-sub m">${d.boilerDoel === null ? "" : `doel ${graden(d.boilerDoel, 0)}`}</text>
    ${leg ? `<text x="580" y="196" class="t-leg m">legionella</text><text x="580" y="212" class="t-leg m">tot ${leg}</text>`
      : d.zon ? `<text x="580" y="196" class="t-zon m">zonnebuffer</text><text x="580" y="212" class="t-zon m">tot ${graden(d.zon, 0)}</text>` : ""}
    ${schemaSlang(schemaSpiraal(540, 620, 250, 370, 10, true), ww, p, "sch-spiraal")}

    <rect class="vloer" x="760" y="170" width="180" height="160" rx="10"/>
    ${schemaSlak([780, 170], [920, 330], [780, 920, 188, 312, 12, false], cv, p)}
    <text x="835" y="356" class="t-kop m">Vloerverwarming</text>
    <text x="835" y="380" class="t-label m">Woonkamer <tspan class="t-kop">${graden(d.binnen)}</tspan></text>
    <text x="835" y="400" class="t-sub m">${d.binnenWens === null ? "" : `wens ${graden(d.binnenWens, 0)}`}</text>
    <text x="835" y="418" class="t-sub m">${schemaVocht(d)}</text>
    <text x="835" y="436" class="t-sub m">${schemaDauw(d)}</text>
  </svg>`;
}

// Rond x 200: retour links (x 165), aanvoer rechts (x 235). Klep (235,540);
// de retour van de liggende boiler komt bij het knooppunt (95,540) op de
// retourleiding. Tekstkolom rechts vanaf x 264.
// De buitenunit toont één ventilator (in het echt twee); alles onder de
// ventilator staat in een groep die daarvoor SCHEMA_STAAND_INKORTEN omhoog schuift.
const SCHEMA_STAAND_INKORTEN = 102;
// De boiler ligt (breed en laag): alles eronder schuift zoveel omhoog.
const SCHEMA_BOILER_INKORTEN = 120;

function schemaStaand(d) {
  const { ww, p, draait, leg } = d;
  const cv = !ww;
  const omhoog = `transform="translate(0 -${SCHEMA_STAAND_INKORTEN})"`;
  return `
  <svg class="schema" viewBox="-10 0 420 ${1040 - SCHEMA_STAAND_INKORTEN - SCHEMA_BOILER_INKORTEN}" role="img" aria-label="Installatieschema warmtepomp">
    <defs>${schemaVerloop("sch-spiraal-s", 235, 0, 95, 0)}${schemaVerloop("sch-cond-s", 235, 0, 165, 0)}</defs>

    <g ${omhoog}>
    ${schemaBuis("M235 278 V540", "warm", true, p)}
    ${schemaBuis("M235 540 H392 V745 H360", "warm", cv, p)}
    ${schemaBuis("M45 825 H8 V540 H95", "koud", cv, p)}
    ${schemaBuis("M235 540 V625", "warm", ww, p)}
    ${schemaBuis("M95 625 V540", "koud", ww, p)}
    ${schemaBuis("M95 540 H165 V278", "koud", true, p)}
    </g>

    <rect class="kast" x="110" y="20" width="180" height="${300 - SCHEMA_STAAND_INKORTEN}" rx="14"/>
    <text x="200" y="42" class="t-sub m">aroTHERM plus 125/6</text>
    ${schemaVentilator(200, 108, 46, d.fan)}

    <text x="96" y="44" class="t-label e">Buiten</text>
    <text x="96" y="68" class="t-waarde e">${graden(d.buiten)}</text>
    <text x="96" y="86" class="t-sub e">${schemaBuitenGem(d)}</text>
    <text x="96" y="112" class="t-label e">Compressor</text>
    <text x="96" y="136" class="t-waarde e">${schemaCompressor(d)}</text>
    <text x="304" y="44" class="t-label">Opgenomen</text>
    <text x="304" y="68" class="t-waarde">${vermogenTekst(d.vermogen, 1)}</text>
    <text x="304" y="112" class="t-label">Warmte</text>
    <text x="304" y="136" class="t-waarde">${vermogenTekst(d.warmte, 1)}</text>
    <text x="304" y="180" class="t-label">COP nu</text>
    <text x="304" y="204" class="t-waarde">${d.cop === null ? "–" : fmt(d.cop, 1)}</text>

    <g ${omhoog}>
    <rect class="condensor" x="158" y="266" width="84" height="12" rx="4" style="fill:${draait ? "url(#sch-cond-s)" : "var(--wp-rust)"}"/>
    <circle class="pomp" cx="235" cy="300" r="12"/>
    <path class="pomp-pijl ${p ? "aan" : ""}" d="M227 294 L235 308 L243 294 Z"/>
    <text x="253" y="304" class="t-sub">pomp</text>

    <line class="muur" x1="0" y1="345" x2="400" y2="345"/>
    <text x="400" y="337" class="t-muur e">BUITEN</text>
    <text x="400" y="361" class="t-muur e">BINNEN</text>

    ${schemaBadge(78, 372, 116, [["Retour", "t-label", 18], [graden(d.retour), "t-waarde", 24]])}
    ${schemaBadge(78, 436, 116, [["Druk", "t-label", 18], [d.druk === null ? "–" : `${fmt(d.druk, 1)} bar`, "t-waarde", 24]])}
    ${schemaBadge(322, 372, 116, [["Aanvoer", "t-label", 18], [graden(d.aanvoer), "t-waarde", 24], [d.aanvoerWens === null ? "" : `wens ${graden(d.aanvoerWens)}`, "t-sub", 18]])}
    <text x="200" y="420" class="t-sub m">ΔT</text>
    <text x="200" y="440" class="t-kop m">${d.deltaT === null ? "–" : `${fmt(d.deltaT, 1)} °C`}</text>
    <text x="200" y="470" class="t-sub m">${d.doorstroming === null ? "" : fmt(d.doorstroming)}</text>
    <text x="200" y="485" class="t-sub m">${d.doorstroming === null ? "" : "l/h"}</text>

    ${schemaKlep([["M235 540 L226 524 L244 524 Z", true], ["M235 540 L251 531 L251 549 Z", cv], ["M235 540 L226 556 L244 556 Z", ww]])}
    <text x="264" y="572" class="t-sub">Driewegklep</text>
    <text x="264" y="590" class="t-kop">${ww ? "warm water" : "verwarming"}</text>
    <circle class="knoop" cx="95" cy="540" r="6"/>

    <rect class="vat ${leg ? "legionella" : d.zon ? "zon" : ""}" x="60" y="610" width="190" height="90" rx="22"
      style="fill:color-mix(in srgb, ${schemaWaterKleur(d.boiler)} 22%, var(--wp-kaart))"/>
    ${schemaSlang(schemaSpiraal(625, 685, 235, 95, 10, true, undefined, true), ww, p, "sch-spiraal-s")}
    <text x="264" y="630" class="t-kop">Warmwaterboiler</text>
    <text x="264" y="664" class="t-groot">${fmt(d.boiler, 1)}<tspan class="t-label"> °C</tspan></text>
    <text x="264" y="686" class="t-sub">${d.boilerDoel === null ? "" : `doel ${graden(d.boilerDoel, 0)}`}</text>
    ${leg ? `<text x="264" y="710" class="t-leg">legionella tot ${leg}</text>`
      : d.zon ? `<text x="264" y="710" class="t-zon">zonnebuffer tot ${graden(d.zon, 0)}</text>` : ""}

    <rect class="vloer" x="30" y="730" width="340" height="110" rx="10"/>
    ${schemaSlak([360, 745], [45, 825], [45, 355, 745, 825, 10, true], cv, p)}
    <text x="200" y="870" class="t-kop m">Vloerverwarming</text>
    <text x="200" y="892" class="t-label m">Woonkamer <tspan class="t-kop">${graden(d.binnen)}</tspan>${d.binnenWens === null ? "" : ` · wens ${graden(d.binnenWens, 0)}`}</text>
    <text x="200" y="912" class="t-sub m">${[schemaVocht(d), schemaDauw(d)].filter(Boolean).join(" · ")}</text>
    </g>
  </svg>`;
}

// Werk `oud` bij naar `nieuw` zonder bestaande elementen te vervangen: alleen
// teksten, attributen en ontbrekende/overtollige kinderen. Een element dat
// tijdens een scrollgebaar (touchpad) verdwijnt, breekt dat gebaar af.
const morph = (oud, nieuw) => {
  if (oud.nodeType !== nieuw.nodeType || oud.nodeName !== nieuw.nodeName) {
    oud.replaceWith(nieuw);
    return;
  }
  if (oud.nodeType !== Node.ELEMENT_NODE) {
    if (oud.nodeValue !== nieuw.nodeValue) oud.nodeValue = nieuw.nodeValue;
    return;
  }
  for (const { name } of [...oud.attributes]) {
    if (!nieuw.hasAttribute(name)) oud.removeAttribute(name);
  }
  for (const { name, value } of nieuw.attributes) {
    if (oud.getAttribute(name) !== value) oud.setAttribute(name, value);
  }
  if (oud.nodeName === "INPUT" || oud.nodeName === "SELECT" || oud.nodeName === "TEXTAREA") {
    if (oud.value !== nieuw.value) oud.value = nieuw.value;
    if (oud.checked !== nieuw.checked) oud.checked = nieuw.checked;
  }
  morphKinderen(oud, nieuw);
};

const morphKinderen = (oud, nieuw) => {
  const oudeKinderen = [...oud.childNodes];
  const nieuweKinderen = [...nieuw.childNodes];
  nieuweKinderen.forEach((kind, i) => {
    if (i < oudeKinderen.length) morph(oudeKinderen[i], kind);
    else oud.appendChild(kind);
  });
  for (const kind of oudeKinderen.slice(nieuweKinderen.length)) kind.remove();
};

// Zet `html` in `doel`; doet niets als er niets veranderd is.
const vervang = (doel, html) => {
  if (doel._html === html) return;
  doel._html = html;
  const sjabloon = document.createElement("template");
  sjabloon.innerHTML = html;
  morphKinderen(doel, sjabloon.content);
};

// Achtergrond-updates wachten tot zo lang na de laatste scrollbeweging.
const SCROLL_RUST_MS = 400;

// Wat er al geladen is, voor de volgende keer dat het paneel opent: HA maakt
// het paneel bij elk bezoek opnieuw aan. Zo staat alles er meteen en wordt
// alleen ververst wat verouderd is.
const GEHEUGEN = {};
const BEWAARD = ["_data", "_historie", "_verbruik", "_graaddag", "_runs", "_integraal", "_integraalGeladen", "_verwachting", "_regelingLog", "_regelingRegels"];

const foutTekst = (err) =>
  err?.message || err?.error?.message || (typeof err === "object" ? JSON.stringify(err) : String(err));
// ERR_CONNECTION_LOST (3) uit home-assistant-js-websocket.
const verbindingWeg = (err) => err === 3 || err?.code === 3 || err?.error?.code === 3;

// Tijdstempel uit de geschiedenis: seconden (lu/lc) of ISO-tekst.
const ms = (waarde) => (typeof waarde === "number" ? (waarde > 1e11 ? waarde : waarde * 1000) : Date.parse(waarde));

class WarmtepompPanel extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._tab = (location.hash || "").replace("#", "") || "status";
    if (!TABS.some(([id]) => id === this._tab)) this._tab = "status";
    this._data = null;
    this._fout = null;
    this._sleutel = "";
    this._uitgesteld = false;
    this._grafiekBreedte = 340;
    this._bereik = "24";
    this._copPeriode = COP_PERIODES.some(([id]) => id === localStorage.getItem("warmtepomp-copperiode"))
      ? localStorage.getItem("warmtepomp-copperiode")
      : "dag";
    this._historie = null;
    this._historieFout = null;
    this._verbruik = null;
    this._bezig = new Set();
    // Pushmeldingen per telefoon (alleen geladen op Instellingen).
    this._meldingen = null;
    this._integraal = [];
  }

  // -- levenscyclus ---------------------------------------------------------

  set hass(hass) {
    const eerste = !this._hass;
    this._hass = hass;
    if (this._menu) this._menu.hass = hass;
    if (eerste) {
      this._bouw();
      this._laad();
      return;
    }
    if (this._herladen && hass.connected !== false) {
      this._herladen = false;
      this._laad();
    }
    this._volgIntegraal();
    const sleutel = this._stateSleutel();
    if (sleutel !== this._sleutel) {
      this._sleutel = sleutel;
      this._achtergrondRender();
    }
  }

  get hass() {
    return this._hass;
  }

  set narrow(narrow) {
    this._narrow = narrow;
    if (this._menu) {
      this._menu.narrow = narrow;
      this._menu.style.display = narrow ? "" : "none";
    }
  }

  set panel(panel) {
    this._panel = panel;
  }

  connectedCallback() {
    this._timer = setInterval(() => this._laad(), VERVERS_MS);
    this._resize = new ResizeObserver(() => {
      const breedte = this._main?.clientWidth;
      if (breedte && breedte !== this._mainBreedte) {
        this._mainBreedte = breedte;
        this._render();
      }
    });
    if (this._main) this._resize.observe(this._main);
    if (this._hass && this._main) this._laad();
  }

  disconnectedCallback() {
    clearInterval(this._timer);
    clearTimeout(this._scrollWacht);
    this._scrollWacht = null;
    this._resize?.disconnect();
  }

  _bouw() {
    for (const veld of BEWAARD) if (GEHEUGEN[veld] !== undefined) this[veld] = GEHEUGEN[veld];
    const root = this.shadowRoot;
    root.innerHTML = `<style>${CSS}</style>
      <div class="kop">
        <span class="menu"></span>
        <div class="titel">Warmtepomp</div>
      </div>
      <nav class="tabs" role="tablist"></nav>
      <div class="scroll"><main></main></div>`;
    this._main = root.querySelector("main");
    this._scroll = root.querySelector(".scroll");
    this._tabs = root.querySelector(".tabs");
    if (customElements.get("ha-menu-button")) {
      this._menu = document.createElement("ha-menu-button");
      this._menu.hass = this._hass;
      this._menu.narrow = this._narrow;
      this._menu.style.display = this._narrow ? "" : "none";
      root.querySelector(".menu").appendChild(this._menu);
    }
    root.addEventListener("click", (ev) => this._klik(ev));
    // Zonder luisteraar op touchstart toont Safari (iOS) geen :active.
    root.addEventListener("touchstart", () => {}, { passive: true });
    root.addEventListener("change", (ev) => this._wijziging(ev));
    root.addEventListener("input", (ev) => this._invoer(ev));
    this._scroll.addEventListener("scroll", () => (this._gescrold = Date.now()), { passive: true });
    root.addEventListener("focusout", () => {
      if (this._uitgesteld) setTimeout(() => this._render(), 0);
    });
    root.addEventListener("pointermove", (ev) => this._tip(ev));
    root.addEventListener("pointerdown", (ev) => this._tip(ev));
    root.addEventListener("pointerout", (ev) => {
      // Bij aanraken blijft de tooltip staan na het loslaten (anders zit de
      // vinger erop); een tik buiten de grafiek haalt hem weg.
      if (ev.pointerType === "touch") return;
      const vak = ev.target.closest?.(".tipvak");
      if (vak && ev.relatedTarget?.closest?.(".tipvak") !== vak) this._tip(null);
    });
    this._resize?.observe(this._main);
    this._sleutel = this._stateSleutel();
    this._render();
  }

  _laad() {
    this._laadt ??= this._laadNu().finally(() => (this._laadt = null));
    return this._laadt;
  }

  async _laadNu() {
    if (!this._hass) return;
    if (this._hass.connected === false) {
      this._herladen = true;
      return;
    }
    try {
      this._data = await this._hass.callWS({ type: "warmtepomp/data" });
      this._fout = null;
      this._herladen = false;
    } catch (err) {
      if (verbindingWeg(err)) {
        this._herladen = true;
        return;
      }
      this._fout = foutTekst(err);
    }
    if (this._tab === "instellingen") await this._laadMeldingen();
    if (this._tab === "grafieken") this._laadHistorie();
    if (this._tab === "status") this._laadRegeling();
    if (this._data && !this._integraalGeladen) await this._laadIntegraal();
    this._achtergrondRender();
  }

  // Regels uit de automatisering, weersverwachting (uurlijks) en de laatste
  // omschakeling uit het logboek.
  async _laadRegeling() {
    if (this._regelingBezig || !this._data) return;
    this._regelingBezig = true;
    let veranderd = false;
    try {
      const r = this._regelingRegels;
      if (!r || Date.now() - r.geladen > REGELS_MS) {
        try {
          const ruw = await this._hass.callWS({ type: "warmtepomp/regeling" });
          const regels = ruw?.config ? regelsUitAutomatie(ruw.config, this._extern("kamermodulatie")) : [];
          this._regelingRegels = {
            auto: ruw?.entity_id || null,
            geladen: Date.now(),
            regels,
            meta: regelingMeta(ruw?.config),
            fout: !ruw?.entity_id ? null : !ruw.config ? "configuratie niet beschikbaar" : regels.length ? null : "geen omschakeling van de kamermodulatie gevonden",
          };
        } catch (err) {
          if (verbindingWeg(err)) return;
          this._regelingRegels = { auto: r?.auto ?? null, geladen: Date.now(), regels: r?.regels || [], meta: r?.meta || regelingMeta(null), fout: foutTekst(err) };
        }
        veranderd = true;
      }
      const weer = this._weerEntiteit();
      if (weer && (!this._verwachting || Date.now() - this._verwachting.geladen > VERWACHTING_MS)) {
        try {
          const ruw = await this._hass.callWS({
            type: "call_service",
            domain: "weather",
            service: "get_forecasts",
            target: { entity_id: weer },
            service_data: { type: "hourly" },
            return_response: true,
          });
          const lijst = ruw?.response?.[weer]?.forecast || [];
          const punten = lijst
            .map((f) => ({ t: Date.parse(f.datetime), v: getal(f.temperature) }))
            .filter((p) => Number.isFinite(p.t) && p.v !== null);
          this._verwachting = { geladen: Date.now(), punten, fout: null };
        } catch (err) {
          if (verbindingWeg(err)) return;
          this._verwachting = { geladen: Date.now(), punten: this._verwachting?.punten || [], fout: foutTekst(err) };
        }
        veranderd = true;
      }
      const sel = this._st(this._extern("kamermodulatie"));
      const sinds = ms(sel?.last_changed);
      const logNaam = this._regelingRegels?.meta?.logNaam;
      if (sel && Number.isFinite(sinds) && this._regelingLog?.sinds !== sinds) {
        try {
          const ruw = await this._hass.callWS({
            type: "logbook/get_events",
            start_time: new Date(sinds - 30 * 60_000).toISOString(),
            end_time: new Date().toISOString(),
            entity_ids: [sel.entity_id],
          });
          const eigen = (ruw || []).filter((e) => (!logNaam || e.name === logNaam) && e.message && e.message.includes(sel.state));
          const laatste = eigen[eigen.length - 1];
          this._regelingLog = { sinds, bericht: laatste?.message || null, wanneer: laatste ? ms(laatste.when) : null };
        } catch (err) {
          if (verbindingWeg(err)) return;
          this._regelingLog = { sinds, bericht: null, wanneer: null };
        }
        veranderd = true;
      }
    } finally {
      this._regelingBezig = false;
    }
    if (veranderd) this._achtergrondRender();
  }

  // De weerentiteit die de automatisering zelf gebruikt.
  _weerEntiteit() {
    const weer = this._regelingRegels?.meta?.weer;
    return weer && this._hass?.states?.[weer] ? weer : null;
  }

  // De automatisering zoals de integratie haar gevonden heeft (geen zoektocht
  // door alle entiteiten bij elke statuswijziging).
  _regelingAutomatie() {
    const id = this._regelingRegels?.auto;
    return id && this._hass?.states?.[id] ? id : null;
  }

  // Laatste minuten van de energie-integraal, zodat de trend direct bekend is.
  async _laadIntegraal() {
    const id = this._extern("integraal");
    if (!id) return;
    this._integraalGeladen = true;
    const nu = Date.now();
    try {
      const ruw = await this._hass.callWS({
        type: "history/history_during_period",
        start_time: new Date(nu - INTEGRAAL_VENSTER_MS).toISOString(),
        entity_ids: [id],
        minimal_response: true,
        no_attributes: true,
        significant_changes_only: false,
      });
      const punten = (ruw?.[id] || [])
        .map((rij) => ({ t: ms(rij.lu ?? rij.lc ?? rij.last_updated ?? rij.last_changed), v: getal(rij.s ?? rij.state) }))
        .filter((p) => Number.isFinite(p.t) && p.v !== null);
      const eigen = this._integraal.filter((p) => !punten.some((q) => q.t === p.t));
      this._integraal = [...punten, ...eigen].sort((a, b) => a.t - b.t);
    } catch (err) {
      this._integraalGeladen = verbindingWeg(err) ? false : true;
    }
  }

  // Elke nieuwe meting van de integraal bewaren (alleen het venster).
  _volgIntegraal() {
    const st = this._st(this._extern("integraal"));
    const v = getal(st?.state);
    const t = ms(st?.last_updated);
    if (v === null || !Number.isFinite(t)) return;
    const laatste = this._integraal[this._integraal.length - 1];
    if (laatste && laatste.t >= t) return;
    this._integraal.push({ t, v });
    const grens = t - INTEGRAAL_VENSTER_MS;
    while (this._integraal.length > 2 && this._integraal[0].t < grens) this._integraal.shift();
  }

  // Helling (°min per minuut) met kleinste kwadraten over het venster.
  _integraalTrend() {
    const grens = Date.now() - INTEGRAAL_VENSTER_MS;
    const punten = this._integraal.filter((p) => p.t >= grens);
    if (punten.length < 3 || punten[punten.length - 1].t - punten[0].t < 2 * 60_000) return null;
    const n = punten.length;
    const mx = punten.reduce((s, p) => s + p.t, 0) / n;
    const my = punten.reduce((s, p) => s + p.v, 0) / n;
    let teller = 0;
    let noemer = 0;
    for (const p of punten) {
      teller += (p.t - mx) * (p.v - my);
      noemer += (p.t - mx) ** 2;
    }
    return noemer ? (teller / noemer) * 60_000 : null;
  }

  // Regel in de statuskaart: waarde met pijl, en wanneer de compressor naar
  // verwachting start of stopt.
  _integraalRegel() {
    const waarde = this._rolGetal("integraal");
    const start = this._rolGetal("integraal_start");
    const helling = waarde === null ? null : this._integraalTrend();
    if (waarde === null) return "";
    const startTekst = start === null ? "" : `start bij ${fmt(start)}`;
    let pijl = "";
    let sub = startTekst;
    const over = (min) => (min < 1 ? "binnen een minuut" : `over ${Math.ceil(min)} min`);
    if (helling !== null && helling > 0.3) {
      pijl = '<span class="trend op" title="loopt op" aria-label="loopt op">▲</span>';
      sub = waarde >= INTEGRAAL_STOP ? "stopt zo" : `stopt ${over((INTEGRAAL_STOP - waarde) / helling)}`;
    } else if (helling !== null && helling < -0.3) {
      pijl = '<span class="trend af" title="loopt af" aria-label="loopt af">▼</span>';
      sub = start === null ? "" : waarde <= start ? "start zo" : `start ${over((waarde - start) / -helling)} · bij ${fmt(start)}`;
    } else if (helling !== null) {
      pijl = '<span class="trend" title="stabiel" aria-label="stabiel">▶</span>';
    }
    return `<div class="integraal">
          <span class="label">Energie-integraal</span>
          <span class="middel">${this._metEenheid("integraal", 0)}${pijl}</span>
          ${sub ? `<span class="sub">${sub}</span>` : ""}
        </div>`;
  }

  // Geschiedenis voor de grafieken; hooguit eens per vijf minuten opnieuw.
  async _laadHistorie(forceer = false) {
    if (!this._data || this._historieBezig) return;
    const nu = Date.now();
    if (!forceer && this._historie?.bereik === this._bereik && nu - this._historie.geladen < HISTORIE_MS) return;
    const rollen = ["binnen", "buiten", "boiler", "boiler_doel", "aanvoer", "aanvoer_wens", "retour", "vermogen", "opbrengst", "integraal", "integraal_start", "status"];
    const ids = [...new Set([...rollen.map((rol) => this._extern(rol)), EIGEN.warmte].filter(Boolean))];
    if (!ids.length) return;
    this._historieBezig = true;
    const van = nu - Number(this._bereik) * 3_600_000;
    try {
      const ruw = await this._hass.callWS({
        type: "history/history_during_period",
        start_time: new Date(van).toISOString(),
        end_time: new Date(nu).toISOString(),
        entity_ids: ids,
        minimal_response: true,
        no_attributes: true,
        significant_changes_only: false,
      });
      const reeksen = {};
      for (const [id, rijen] of Object.entries(ruw || {})) {
        reeksen[id] = rijen
          .map((rij) => ({ t: ms(rij.lu ?? rij.lc ?? rij.last_updated ?? rij.last_changed), s: rij.s ?? rij.state }))
          .filter((p) => Number.isFinite(p.t));
      }
      this._historie = { bereik: this._bereik, van, tot: nu, geladen: nu, reeksen };
      this._historieFout = null;
    } catch (err) {
      if (!verbindingWeg(err)) this._historieFout = foutTekst(err);
    }
    // Grafieken meteen tonen; de dagstatistieken (onderaan) komen erna, tegelijk.
    this._statistiekBezig = true;
    this._achtergrondRender();
    const begin = new Date();
    begin.setHours(0, 0, 0, 0);
    begin.setDate(begin.getDate() - 13);
    await Promise.all([this._laadVerbruik(begin), this._laadGraaddag(begin), this._laadCop(), this._laadRuns()]);
    this._statistiekBezig = false;
    this._historieBezig = false;
    this._achtergrondRender();
  }

  // Verbruik per dag (14 dagen) uit de langetermijnstatistieken.
  async _laadVerbruik(begin) {
    const ids = ["energie_verwarming", "energie_warm_water", "energie_koelen"].map((rol) => this._extern(rol)).filter(Boolean);
    if (!ids.length) return;
    try {
      const ruw = await this._hass.callWS({
        type: "recorder/statistics_during_period",
        start_time: begin.toISOString(),
        statistic_ids: ids,
        period: "day",
        types: ["change"],
      });
      this._verbruik = { begin: begin.getTime(), reeksen: ruw || {} };
    } catch (err) {
      if (!verbindingWeg(err)) this._historieFout = foutTekst(err);
    }
  }

  // Verwarmingsruns (statusgeschiedenis) en de gemiddelde buitentemperatuur per
  // dag (langetermijnstatistieken; vandaag tot en met het laatste hele uur).
  async _laadRuns() {
    const status = this._extern("status");
    const buiten = this._extern("buiten");
    if (!status) return;
    const nu = Date.now();
    const begin = new Date(nu);
    begin.setHours(0, 0, 0, 0);
    begin.setDate(begin.getDate() - (RUN_DAGEN - 1));
    // Een dag eerder, zodat van een run rond middernacht het begin bekend is.
    const van = new Date(begin);
    van.setDate(van.getDate() - 1);
    try {
      const [historie, statistiek] = await Promise.all([
        this._hass.callWS({
          type: "history/history_during_period",
          start_time: van.toISOString(),
          end_time: new Date(nu).toISOString(),
          entity_ids: [status],
          minimal_response: true,
          no_attributes: true,
          significant_changes_only: false,
        }),
        buiten
          ? this._hass.callWS({
              type: "recorder/statistics_during_period",
              start_time: begin.toISOString(),
              statistic_ids: [buiten],
              period: "day",
              types: ["mean"],
            })
          : {},
      ]);
      const punten = (historie?.[status] || [])
        .map((rij) => ({ t: ms(rij.lu ?? rij.lc ?? rij.last_updated ?? rij.last_changed), s: rij.s ?? rij.state }))
        .filter((p) => Number.isFinite(p.t));
      this._runs = {
        begin: begin.getTime(),
        nu,
        runs: verwarmingsruns(punten, nu),
        buiten: (statistiek?.[buiten] || [])
          .map((rij) => ({ start: ms(rij.start), v: getal(rij.mean) }))
          .filter((p) => Number.isFinite(p.start) && p.v !== null),
      };
    } catch (err) {
      if (!verbindingWeg(err)) this._historieFout = foutTekst(err);
    }
  }

  // COP per dag, week of maand: Σ warmte ÷ Σ stroom uit de langetermijnstatistieken.
  async _laadCop() {
    const [id, , periode, aantal] = COP_PERIODES.find(([p]) => p === this._copPeriode) || COP_PERIODES[0];
    const begin = new Date();
    begin.setHours(0, 0, 0, 0);
    if (id === "dag") begin.setDate(begin.getDate() - (aantal - 1));
    if (id === "week") begin.setDate(begin.getDate() - ((begin.getDay() + 6) % 7) - 7 * (aantal - 1));
    if (id === "maand") begin.setMonth(begin.getMonth() - (aantal - 1), 1);
    try {
      const ruw = await this._hass.callWS({
        type: "recorder/statistics_during_period",
        start_time: begin.toISOString(),
        statistic_ids: Object.values(COP_TELLERS).flat(),
        period: periode,
        types: ["change"],
      });
      this._cop = { periode: id, reeksen: ruw || {} };
    } catch (err) {
      if (!verbindingWeg(err)) this._historieFout = foutTekst(err);
    }
  }

  // Per periode: warmte en stroom per soort, en de COP daarvan.
  _copLijst() {
    const c = this._cop;
    if (!c) return [];
    const perStart = new Map();
    for (const [soort, [warmteId, stroomId]] of Object.entries(COP_TELLERS)) {
      for (const [id, veld] of [[warmteId, "warmte"], [stroomId, "stroom"]]) {
        for (const rij of c.reeksen[id] || []) {
          const start = ms(rij.start);
          const v = getal(rij.change);
          if (!Number.isFinite(start) || v === null) continue;
          const item = perStart.get(start) || { start, warmte: {}, stroom: {} };
          item[veld][soort] = v;
          perStart.set(start, item);
        }
      }
    }
    const cop = (w, e) => (e >= COP_MIN_KWH && w !== undefined ? w / e : null);
    return [...perStart.values()]
      .sort((a, b) => a.start - b.start)
      .map((p) => {
        const warmte = Object.values(p.warmte).reduce((a, b) => a + b, 0);
        const stroom = Object.values(p.stroom).reduce((a, b) => a + b, 0);
        return {
          ...p,
          cop: {
            verwarming: cop(p.warmte.verwarming, p.stroom.verwarming ?? 0),
            warm_water: cop(p.warmte.warm_water, p.stroom.warm_water ?? 0),
            totaal: cop(warmte, stroom),
          },
          totaal: { warmte, stroom },
        };
      })
      .filter((p) => p.totaal.stroom > 0);
  }

  // kWh per graaddag: daggemiddelde uit de langetermijnstatistieken.
  async _laadGraaddag(begin) {
    const id = this._extern("graaddag");
    if (!id) {
      this._graaddag = null;
      return;
    }
    try {
      const ruw = await this._hass.callWS({
        type: "recorder/statistics_during_period",
        start_time: begin.toISOString(),
        statistic_ids: [id],
        period: "day",
        types: ["mean"],
      });
      this._graaddag = (ruw?.[id] || [])
        .map((rij) => ({ start: ms(rij.start), v: getal(rij.mean) }))
        .filter((p) => Number.isFinite(p.start) && p.v !== null);
    } catch (err) {
      if (!verbindingWeg(err)) this._historieFout = foutTekst(err);
    }
  }

  _achtergrondRender() {
    const rust = SCROLL_RUST_MS - (Date.now() - (this._gescrold || 0));
    if (rust <= 0) {
      this._render();
      return;
    }
    if (!this._scrollWacht) {
      this._scrollWacht = setTimeout(() => {
        this._scrollWacht = null;
        this._achtergrondRender();
      }, rust);
    }
  }

  _stateSleutel() {
    const states = this._hass?.states || {};
    if (!this._ids || this._idsVoor !== this._data) {
      this._ids = [...Object.values(EIGEN), ...Object.values(this._data?.entiteiten || {})];
      this._idsVoor = this._data;
    }
    const auto = this._regelingAutomatie();
    return [...this._ids, auto].map((id) => (id ? states[id]?.last_updated || "" : "")).join("|");
  }

  // -- hulpjes --------------------------------------------------------------

  _st(id) {
    return id ? this._hass?.states?.[id] : undefined;
  }

  _waarde(id) {
    const s = this._st(id);
    if (!s || s.state === "unavailable" || s.state === "unknown") return null;
    return s.state;
  }

  _extern(rol) {
    return this._data?.entiteiten?.[rol];
  }

  _rol(rol) {
    return this._waarde(this._extern(rol));
  }

  _rolGetal(rol) {
    return getal(this._rol(rol));
  }

  // Vermogen in W, ook als de sensor in kW rapporteert.
  _watt(rol) {
    const n = this._rolGetal(rol);
    if (n === null) return null;
    return this._st(this._extern(rol))?.attributes?.unit_of_measurement === "kW" ? n * 1000 : n;
  }

  get _tz() {
    return this._hass?.config?.time_zone;
  }

  _tijd(iso, opties = { hour: "2-digit", minute: "2-digit" }) {
    if (iso === null || iso === undefined) return "–";
    const d = new Date(iso);
    if (Number.isNaN(d.getTime())) return "–";
    return d.toLocaleString("nl-NL", { timeZone: this._tz, ...opties });
  }

  _dagTijd(iso) {
    return this._tijd(iso, { weekday: "short", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
  }

  _dag(iso) {
    return this._tijd(iso, { weekday: "short", day: "numeric", month: "short" });
  }

  _melding(tekst) {
    this.dispatchEvent(
      new CustomEvent("hass-notification", { detail: { message: tekst }, bubbles: true, composed: true }),
    );
  }

  _navigeer(pad) {
    history.pushState(null, "", pad);
    window.dispatchEvent(new CustomEvent("location-changed", { detail: { replace: false } }));
  }

  // -- events ---------------------------------------------------------------

  _klik(ev) {
    const doel = ev.target.closest("[data-actie]");
    if (!doel) return;
    const actie = doel.dataset.actie;
    const waarde = doel.dataset.waarde;
    switch (actie) {
      case "tab":
        this._tab = waarde;
        history.replaceState(null, "", `#${waarde}`);
        if (waarde === "instellingen") this._laadMeldingen().then(() => this._render());
        if (waarde === "grafieken") this._laadHistorie();
        if (waarde === "status") this._laadRegeling();
        this._render();
        this._scroll.scrollTop = 0;
        break;
      case "copperiode":
        this._copPeriode = waarde;
        localStorage.setItem("warmtepomp-copperiode", waarde);
        this._render();
        this._laadCop().then(() => this._render());
        break;
      case "bereik":
        this._bereik = waarde;
        this._render();
        this._laadHistorie(true);
        break;
      case "planning-actief":
        this._planningBewaren({ actief: waarde !== "aan" });
        break;
      case "run-stoppen":
        if (confirm("De lopende legionellarun nu stoppen? De boiler gaat terug naar de vorige temperatuur; vandaag volgt geen nieuwe run.")) this._runStoppen();
        break;
      case "opties":
        this._navigeer("/config/integrations/integration/warmtepomp");
        break;
      case "vernieuw":
        this._laad();
        break;
      case "melding-aan":
        this._meldingWijzigen(doel.dataset.dienst, (t) => ({ aan: !t.aan }));
        break;
      case "melding-soort":
        this._meldingWijzigen(doel.dataset.dienst, (t) => ({
          soorten: t.soorten.includes(waarde) ? t.soorten.filter((s) => s !== waarde) : [...t.soorten, waarde],
        }));
        break;
    }
  }

  _wijziging(ev) {
    const el = ev.target;
    if (el.dataset.planning) this._planningBewaren({ [el.dataset.planning]: Number(el.value) });
  }

  _invoer(ev) {
    const el = ev.target;
    if (el.type === "range" && el.dataset.toon) {
      const uit = this.shadowRoot.getElementById(el.dataset.toon);
      if (uit) uit.textContent = `${el.value} ${el.dataset.eenheid || "°C"}`;
    }
  }

  // -- legionellaplanning ---------------------------------------------------

  async _planningBewaren(wijziging) {
    const p = this._data?.planning;
    if (!p) return;
    const nieuw = { ...p, ...wijziging };
    // Het venster begint altijd vóór de laatste dag.
    if (nieuw.venster_dagen >= nieuw.interval_dagen) nieuw.venster_dagen = nieuw.interval_dagen - 1;
    // Direct tonen; de server bevestigt.
    Object.assign(p, nieuw);
    this._bezig.add("planning");
    this._render();
    try {
      this._data = await this._hass.callWS({
        type: "warmtepomp/planning_bewaren",
        actief: nieuw.actief,
        interval_dagen: nieuw.interval_dagen,
        venster_dagen: nieuw.venster_dagen,
        duur_min: nieuw.duur_min,
        temperatuur: nieuw.temperatuur,
      });
    } catch (err) {
      this._melding(foutTekst(err));
      this._laad();
    } finally {
      this._bezig.delete("planning");
    }
    this._render();
  }

  async _runStoppen() {
    this._bezig.add("stoppen");
    this._render();
    try {
      await this._hass.callWS({ type: "warmtepomp/run_stoppen" });
    } catch (err) {
      this._melding(foutTekst(err));
    } finally {
      this._bezig.delete("stoppen");
    }
    this._laad();
  }

  // -- render ---------------------------------------------------------------

  _bewaar() {
    for (const veld of BEWAARD) GEHEUGEN[veld] = this[veld];
  }

  _render() {
    this._bewaar();
    if (!this._main || !this._hass) return;
    const actief = this.shadowRoot.activeElement;
    if (actief && ["INPUT", "SELECT", "TEXTAREA"].includes(actief.tagName)) {
      this._uitgesteld = true;
      return;
    }
    this._uitgesteld = false;
    vervang(this._tabs, TABS.map(
      ([id, naam]) =>
        `<button role="tab" aria-selected="${id === this._tab}" class="${id === this._tab ? "actief" : ""}" data-actie="tab" data-waarde="${id}">${naam}</button>`,
    ).join(""));
    if (!this._data && !this._fout) {
      vervang(this._main, '<div class="kaart">Laden…</div>');
      return;
    }
    if (!this._data) {
      vervang(this._main, `<div class="kaart waarschuwing">De Warmtepomp-integratie is niet geladen: ${esc(this._fout)} <button class="link" data-actie="vernieuw">Opnieuw</button></div>`);
      return;
    }
    const inhoud = {
      status: () => this._status(),
      grafieken: () => this._grafieken(),
      instellingen: () => this._instellingen(),
    }[this._tab]();
    const fout = this._fout
      ? `<div class="kaart waarschuwing">Gegevens laden mislukt: ${esc(this._fout)} <button class="link" data-actie="vernieuw">Opnieuw</button></div>`
      : "";
    vervang(this._main, fout + inhoud);
    const grafiek = this._main.querySelector(".grafiek");
    if (grafiek?.clientWidth && Math.abs(grafiek.clientWidth - this._grafiekBreedte) > 1) {
      this._grafiekBreedte = grafiek.clientWidth;
      this._render();
    }
  }

  // -- Status ---------------------------------------------------------------

  // Installatieschema; zie schemaBreed en schemaStaand.
  _installatie(w) {
    // De status (elke minuut) gaat voor: ebusd werkt de klepsensor niet bij
    // en houdt hem op de stand van het opstarten. Alleen zonder verwarmen,
    // warm water of koelen in de status telt de klepsensor.
    const klep = this._rol("driewegklep");
    const ww = ["verwarmen", "warm_water", "koelen"].includes(w.soort)
      ? w.soort === "warm_water"
      : klep !== null && /warm|wasser|hwc|dhw|boiler|cylinder/i.test(klep);
    const doorstroming = this._rolGetal("doorstroming");
    // ebusd leest de ventilatoren maar eens per ~2 uur uit; de compressor elke
    // minuut. Draaien dus alleen met de compressor; de sensor geeft de snelheid.
    const ventilator = (rol) => (w.draait ? this._rolGetal(rol) || 50 : 0);
    const d = {
      ...w,
      ww,
      p: doorstroming === null ? w.draait : doorstroming > 0,
      doorstroming,
      druk: this._rolGetal("druk"),
      // Het schema tekent één ventilator; die draait zo snel als de snelste.
      fan: Math.max(ventilator("ventilator_1"), ventilator("ventilator_2")),
      leg: w.lopend ? this._tijd(w.lopend.einde) : null,
      zon: w.zon,
    };
    const staand = (this._main?.clientWidth || 0) < SCHEMA_STAAND_PX;
    return `
      <section class="kaart">
        <h2>Installatie</h2>
        ${staand ? schemaStaand(d) : schemaBreed(d)}
      </section>`;
  }

  _status() {
    const boiler = this._rolGetal("boiler");
    const boilerDoel = this._rolGetal("boiler_doel");
    const binnen = this._rolGetal("binnen");
    const wens = this._rolGetal("binnen_wens");
    const buiten = this._rolGetal("buiten");
    const buitenGem = this._rolGetal("buiten_gem");
    const vocht = this._rolGetal("luchtvochtigheid");
    const dauw = getal(this._waarde(EIGEN.dauwpunt));
    const status = this._rol("status");
    const [soort, detail] = soortVan(status);
    const [soortNaam, soortKleur] = SOORTEN[soort];
    const vermogen = this._watt("vermogen");
    const opbrengstKw = this._rolGetal("opbrengst");
    // Eigen meting (doorstroming × ΔT); anders Vaillants omgevingswarmte + stroom.
    const warmteEigen = getal(this._waarde(EIGEN.warmte));
    const compressor = this._rolGetal("compressor");
    const aanvoer = this._rolGetal("aanvoer");
    const aanvoerWens = this._rolGetal("aanvoer_wens");
    const retour = this._rolGetal("retour");
    const deltaT = this._rolGetal("delta_t") ?? (aanvoer !== null && retour !== null ? aanvoer - retour : null);
    const draait = compressor !== null ? compressor > 0 : vermogen !== null && vermogen > 100;
    const warmteW = warmteEigen ?? (opbrengstKw !== null && vermogen !== null ? opbrengstKw * 1000 + vermogen : null);
    const copNu = draait && warmteW !== null && vermogen > 0 ? warmteW / vermogen : null;
    const lopend = this._data.lopend;
    const zon = this._zonnebufferTemp();

    const reden = [
      detail ? detail.charAt(0).toUpperCase() + detail.slice(1) : "",
      draait ? `${vermogenTekst(vermogen, 1)} opgenomen` : "",
      draait && warmteW !== null ? `${vermogenTekst(warmteW, 1)} warmte` : "",
    ].filter(Boolean).join(" · ");

    return `
      <section class="kaart">
        <div class="rij">
          <span class="pil" style="--kleur:${soortKleur}">${esc(soortNaam)}</span>
          ${lopend ? `<span class="chip legionella">legionellarun tot ${this._tijd(lopend.einde)}</span>` : ""}
          ${!lopend && zon !== null ? `<span class="chip zon">zonnebuffer tot ${graden(zon, 0)}</span>` : ""}
        </div>
        <p class="reden">${esc(reden || (soort === "standby" ? "De warmtepomp staat stil." : ""))}</p>
        ${this._integraalRegel()}
      </section>

      ${this._installatie({
        soort, draait, compressor, buiten, aanvoer, aanvoerWens, retour, deltaT,
        vermogen, warmte: draait ? warmteW : warmteW === null ? null : 0, cop: copNu,
        boiler, boilerDoel, binnen, binnenWens: wens, lopend, buitenGem, vocht, dauw, zon,
      })}

      ${this._regelingKaart()}

      ${this._legionellaKaart(true)}

      ${this._gegevensKaart()}`;
  }

  // Ruimteregeling: stand van de kamermodulatie en waarom, volgens de regels
  // die het paneel uit de automatisering zelf leest.
  _regelingKaart() {
    const stand = this._rol("kamermodulatie");
    if (stand === null) return "";
    const [standNaam, standKleur, standUitleg] = STANDEN[stand] || [stand, "var(--wp-onbekend)", ""];
    const gem = this._rolGetal("buiten_gem");
    const nu = Date.now();
    const v = this._verwachting;
    const komend = (v?.punten || []).filter((p) => p.t > nu - 3_600_000).slice(0, 24);
    let min = null;
    if (komend.length >= 12) for (const p of komend) if (!min || p.v < min.v) min = p;
    const fcMin = min ? min.v : null;
    const autoId = this._regelingAutomatie();
    const autoAan = autoId ? this._waarde(autoId) === "on" : false;
    const minuut = this._regelingRegels?.meta?.minuut ?? null;
    const volgende = new Date(nu);
    if (minuut !== null) {
      volgende.setMinutes(minuut, 0, 0);
      if (volgende.getTime() <= nu) volgende.setHours(volgende.getHours() + 1);
    }
    const controle = minuut === null ? "bij de volgende controle" : `bij de volgende controle (${this._tijd(volgende.getTime())})`;
    const c = (x) => graden(x, 1);

    // Regels uit de automatisering; toepas: de omschakelingen vanuit deze stand.
    const gemId = this._extern("buiten_gem");
    const regelsInfo = this._regelingRegels || null;
    const regels = regelsInfo ? regelsInfo.regels : null;
    const toepas = (regels || []).filter((r) => r.doel !== stand && (!r.van || r.van.includes(stand)));
    const doelNaam = (doel) => (STANDEN[doel]?.[0] || doel).toLowerCase();
    const ctx = {
      fcMin,
      stand: (id) => this._waarde(id),
      waarde: (id) => (id === gemId ? gem : getal(this._waarde(id))),
      grens: (g) => (typeof g === "number" ? g : getal(g) ?? getal(this._waarde(g))),
      naam: (id) => (id === gemId ? "het 24-uursgemiddelde" : this._st(id)?.attributes?.friendly_name || id),
    };
    // Grenzen per soort, voor onder de cijfers: "naar modulerend < 10 °C · terug > 12 °C".
    const grenzenTekst = (soort, entity) =>
      (regels || [])
        .map((r) => {
          const g = regelGrenzen(r.voorwaarde, soort, entity)
            .map((x) => `${x.teken} ${fmt(ctx.grens(x.grens), Number.isInteger(ctx.grens(x.grens)) ? 0 : 1)} °C`);
          return g.length ? `${r.doel === "thermostat" ? "terug" : `naar ${doelNaam(r.doel)}`} ${g.join(" / ")}` : "";
        })
        .filter(Boolean)
        .join(" · ");
    // De grens van het verwachte minimum voor de eerstvolgende omschakeling.
    const verwGrens = toepas.flatMap((r) => regelGrenzen(r.voorwaarde, "verwachting"))[0] || null;

    // Waarom deze stand, en wat er nodig is om om te schakelen.
    let waarom = "";
    let omslag = false;
    if (!regelsInfo) {
      waarom = "De regels van de automatisering worden geladen…";
    } else if (!regelsInfo.auto && regelsInfo.fout) {
      waarom = `De regels van de automatisering konden niet geladen worden (${regelsInfo.fout}).`;
    } else if (!autoId) {
      waarom = `Geen automatisering met "ruimteregeling" in de naam gevonden; zonder die automatisering zijn er geen regels om te tonen.`;
    } else if (gem === null) {
      waarom = "Het 24-uursgemiddelde is niet bekend; de automatisering schakelt dan niet.";
    } else if (!regels.length) {
      waarom = `De regels van de automatisering zijn niet te lezen${regelsInfo?.fout ? ` (${regelsInfo.fout})` : ""}.`;
    } else if (!toepas.length) {
      waarom = `De automatisering schakelt niet vanuit de stand ${standNaam.toLowerCase()}; in deze stand doet ze niets.`;
    } else {
      const nuTekst = `Nu: 24-uursgemiddelde ${c(gem)}, verwacht minimum ${fcMin === null ? "onbekend" : `${c(fcMin)}${min ? ` (${this._tijd(min.t)})` : ""}`}.`;
      const raak = toepas.find((r) => regelKlopt(r.voorwaarde, ctx));
      if (raak) {
        omslag = true;
        waarom = `Naar ${doelNaam(raak.doel)} als ${regelTekst(raak.voorwaarde, ctx)}. Dat klopt nu, dus gaat hij ${controle} naar ${doelNaam(raak.doel)}. ${nuTekst}`;
      } else {
        waarom = `Blijft ${standNaam.toLowerCase()}: ${toepas.map((r) => `naar ${doelNaam(r.doel)} pas als ${regelTekst(r.voorwaarde, ctx)}`).join("; ")}. ${nuTekst}`;
      }
    }
    if (autoId && !autoAan) {
      waarom = `De automatisering staat uit; de stand wordt niet automatisch aangepast. ${waarom.replace(controle, "bij de volgende controle")}`;
      omslag = false;
    }

    const sel = this._st(this._extern("kamermodulatie"));
    const sinds = ms(sel?.last_changed);
    const log = this._regelingLog;
    const laatsteRegel = log?.sinds === sinds && log.bericht
      ? `<p class="sub">Laatste omschakeling ${this._moment(log.wanneer)}: ${esc(log.bericht)}</p>`
      : "";

    const B = this._grafiekBreedte;
    const verwGrensWaarde = verwGrens ? ctx.grens(verwGrens.grens) : null;
    const grafiek = komend.length >= 2
      ? this._lijnGrafiek(B, [
          ...(verwGrensWaarde === null ? [] : [
            { data: [{ t: komend[0].t, v: verwGrensWaarde }], kleur: "var(--secondary-text-color)", as: "l", trap: true, streep: true, naam: "grens", dec: 1 },
          ]),
          { data: komend, kleur: "var(--wp-koel)", as: "l", naam: "verwacht", dec: 1 },
        ], {
          van: komend[0].t,
          tot: komend[komend.length - 1].t,
          eenheidL: "°",
          tipEenheid: " °C",
          label: "Verwachte buitentemperatuur komende 24 uur",
          tip: "verwachting",
        })
      : `<p class="sub">${v?.fout ? `Weersverwachting ophalen mislukt: ${esc(v.fout)}` : v ? "Geen weersverwachting beschikbaar." : "Weersverwachting laden…"}</p>`;
    const verwRegel = toepas.find((r) => regelGrenzen(r.voorwaarde, "verwachting").length);
    const grensTekst = verwGrensWaarde === null
      ? ""
      : `${verwRegel.doel === "thermostat" ? "terug naar thermostaat" : `naar ${doelNaam(verwRegel.doel)}`}: verwacht minimum ${verwGrens.teken} ${fmt(verwGrensWaarde, Number.isInteger(verwGrensWaarde) ? 0 : 1)} °C`;
    const gemGrenzen = grenzenTekst("getal", gemId);
    const verwGrenzen = grenzenTekst("verwachting");

    return `<h2 class="tussenkop">Ruimteregeling</h2>
      <section class="kaart">
        <div class="rij">
          <span class="pil" style="--kleur:${standKleur}">${esc(standNaam)}</span>
          <span>
            ${omslag ? '<span class="chip waarschuwing">schakelt om</span>' : ""}
            ${autoId && !autoAan ? '<span class="chip waarschuwing">automatisering uit</span>' : ""}
            ${Number.isFinite(sinds) ? `<span class="chip">sinds ${esc(this._moment(sinds))}</span>` : ""}
          </span>
        </div>
        ${standUitleg ? `<p class="sub">${esc(standNaam)}: ${esc(standUitleg)}.</p>` : ""}
        <p class="reden">${esc(waarom)}</p>
        <dl class="cijfers">
          <div><dt>24-uursgemiddelde</dt><dd>${graden(gem)}</dd>${gemGrenzen ? `<dd class="sub">${esc(gemGrenzen)}</dd>` : ""}</div>
          <div><dt>Verwacht minimum 24 uur</dt><dd>${fcMin === null ? "–" : graden(fcMin)}</dd><dd class="sub">${min ? esc(this._moment(min.t)) : "geen bruikbare verwachting"}</dd>${verwGrenzen ? `<dd class="sub">${esc(verwGrenzen)}</dd>` : ""}</div>
          <div><dt>Volgende controle</dt><dd>${autoAan && minuut !== null ? this._tijd(volgende.getTime()) : "–"}</dd><dd class="sub">${!autoAan ? "automatisering uit" : minuut === null ? "geen vaste controle per uur" : minuut === 0 ? "elk heel uur" : `elk uur om :${String(minuut).padStart(2, "0")}`}</dd></div>
        </dl>
        <div class="grafiek">${grafiek}</div>
        ${komend.length >= 2 ? `<div class="legenda">
          <span><i style="background:var(--wp-koel)"></i>verwachte buitentemperatuur</span>
          ${grensTekst ? `<span><i class="lijn streep" style="border-color:var(--secondary-text-color)"></i>${esc(grensTekst)}</span>` : ""}
        </div>` : ""}
        ${laatsteRegel}
      </section>`;
  }

  _moment(t) {
    return this._tijd(t, { weekday: "short", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
  }

  // Instellingen van de warmtepomp zelf (alleen-lezen).
  _gegevensKaart() {
    const rij = (label, waarde) => (waarde === null || waarde === undefined ? "" : `<dt>${label}</dt><dd>${waarde}</dd>`);
    const modulatie = { off: "uit", modulating: "modulerend", thermostat: "thermostaat" }[this._rol("kamermodulatie")] ?? this._rol("kamermodulatie");
    return `<h2 class="tussenkop">Warmtepomp</h2>
      <section class="kaart">
        <dl class="gegevens">
          ${rij("Wenstemperatuur binnen", this._rol("binnen_wens") === null ? null : graden(this._rol("binnen_wens"), 0))}
          ${rij("Kamermodulatie", modulatie === null ? null : esc(modulatie))}
          ${rij("Stooklijn", this._rol("stooklijn") === null ? null : fmt(this._rol("stooklijn"), 2))}
          ${rij("Min. aanvoer", this._rol("min_aanvoer") === null ? null : graden(this._rol("min_aanvoer"), 0))}
          ${rij("Energie-integraal start", this._rol("integraal_start") === null ? null : fmt(this._rol("integraal_start")))}
          ${rij("Boiler gewenst", this._rol("boiler_doel") === null ? null : graden(this._rol("boiler_doel"), 0))}
          ${rij("Normale boilertemperatuur", graden(this._data.normale_temperatuur, 0))}
        </dl>
      </section>`;
  }

  _metEenheid(rol, decimalen) {
    const st = this._st(this._extern(rol));
    const waarde = this._rolGetal(rol);
    if (waarde === null) return "–";
    const eenheid = st?.attributes?.unit_of_measurement;
    return `${fmt(waarde, decimalen)}${eenheid ? ` <small>${esc(eenheid)}</small>` : ""}`;
  }

  // Doeltemperatuur van de lopende zonnebuffer (live uit de binaire sensor), of null.
  _zonnebufferTemp() {
    const st = this._st(EIGEN.zonnebuffer);
    if (st?.state !== "on") return null;
    return getal(st.attributes?.temperatuur) ?? this._data?.zonnebuffer?.temperatuur ?? null;
  }

  // Zonnebuffer: loopt hij, en zo niet, waarom niet.
  _zonnebufferKaart() {
    const z = this._data?.zonnebuffer;
    if (!z) return "";
    const temp = this._zonnebufferTemp();
    const grens = graden(z.temperatuur - 8, 0);
    const kw = (w) => `${fmt(w / 1000, 1)} kW`;
    // Overschot nu: teruglevering plus wat de auto op zon laadt.
    const net = this._watt("netvermogen");
    const overschot = net === null ? null : Math.max(0, -net + Math.max(0, this._watt("auto_zon") ?? 0));
    const nu = overschot === null ? "" : ` Nu ${kw(overschot)}.`;
    const WACHT = {
      geen_overschot: `Wacht op minstens ${kw(z.overschot_w)} overschot${z.wacht_min ? `, ${z.wacht_min} minuten lang` : ""}.${nu}`,
      auto: "De auto gaat voor: hij heeft nog energie nodig voor zijn vertrekdoel.",
      auto_laadt: `Overschot ${overschot === null ? "" : `${kw(overschot)} `}is te weinig voor de boiler (vanaf ${kw(z.overschot_w)}); de auto laadt ermee.`,
      boiler_warm: `De boiler is nog warm genoeg (boven ${grens}).`,
      vandaag_al: "Vandaag heeft de buffer al gedraaid.",
      legionellarun: "Er loopt een legionellarun.",
      zon_stopt: "Volgens de zonvoorspelling is het overschot weg voordat de boiler warm is.",
    };
    const KLAAR = {
      op_temperatuur: "op temperatuur",
      geen_overschot: "overschot weg",
      auto: "auto ging voor (vertrekdoel)",
      max_duur: "maximale duur",
      legionellarun: "legionellarun nam over",
      uitgezet: "uitgezet",
    };
    let kop;
    let tekst;
    if (!z.aan) {
      kop = "Uit";
      tekst = "Zet de zonnebuffer aan en koppel de slimme meter in de opties van de integratie.";
    } else if (temp !== null) {
      kop = `Loopt · boiler naar ${graden(temp, 0)}`;
      tekst = "Daarna terug naar de normale temperatuur. Stopt als het overschot een kwartier weg is of de auto energie nodig heeft voor zijn vertrekdoel.";
    } else {
      kop = `Wacht · volgende buffer naar ${graden(z.temperatuur, 0)}`;
      tekst = WACHT[z.reden] || WACHT.geen_overschot;
      if (z.eigen_temperatuur !== undefined && z.temperatuur > z.eigen_temperatuur) {
        tekst += " In het legionellavenster gaat hij naar de runtemperatuur, zodat hij de run kan vervangen.";
      }
    }
    const l = z.laatste;
    const vorige = l
      ? `<p class="sub">Vorige buffer ${this._dag(l.start)} ${this._tijd(l.start)}–${this._tijd(l.einde)}: ${l.hoogste === null || l.hoogste === undefined ? "hoogste temperatuur onbekend" : `hoogste ${graden(l.hoogste, 0)}`} · ${esc(KLAAR[l.reden] || l.reden)}</p>`
      : "";
    return `<section class="kaart ${temp !== null ? "zon-kaart" : ""}">
      <div class="label">Zonnebuffer</div>
      <div class="middel">${esc(kop)}</div>
      <p class="sub">${esc(tekst)}</p>
      ${vorige}
    </section>`;
  }

  // Lopende of volgende run, plus de vorige. Met `knop` een stopknop.
  _legionellaKaart(knop) {
    const d = this._data;
    const lopend = d.lopend;
    const laatste = d.laatste;
    const vorige = laatste
      ? `<p class="sub">Vorige run ${this._dag(laatste.start)}: ${laatste.hoogste === null || laatste.hoogste === undefined ? "hoogste temperatuur onbekend" : `hoogste ${graden(laatste.hoogste, 0)}`}
          ${laatste.gestopt ? '<span class="chip">gestopt</span>' : laatste.gehaald ? '<span class="chip goed">gehaald</span>' : '<span class="chip waarschuwing">niet gehaald</span>'}</p>`
      : "";
    if (lopend) {
      return `<section class="kaart legionella-kaart">
        <div class="rij">
          <div>
            <div class="label">Legionellarun loopt</div>
            <div class="groot">${fmt(lopend.temperatuur)} <small>°C tot ${this._tijd(lopend.einde)}</small></div>
          </div>
        </div>
        <p class="sub">Hoogste boilertemperatuur tot nu toe ${graden(lopend.hoogste, 0)}. Daarna terug naar ${graden(lopend.vorige, 0)}.</p>
        ${knop ? `<div class="knoppen"><button class="knop licht" data-actie="run-stoppen" ${this._bezig.has("stoppen") ? "disabled" : ""}>Nu stoppen</button></div>` : ""}
      </section>`;
    }
    const v = d.volgende;
    const p = d.planning || {};
    const g = p.gepland;
    let verwachting = "";
    if (v && g) {
      const kwh = (waarde) => `${fmt(waarde, 1)} kWh`;
      const zon = g.zon_kwh >= 0.05 ? `, waarvan ~${kwh(g.zon_kwh)} zon` : "";
      const buiten = g.buiten === null || g.buiten === undefined ? "" : ` · buiten ~${graden(g.buiten, 0)}`;
      const waarom = g.bron === "vast"
        ? "Geen zonvoorspelling: vast tijdstip op de laatste dag."
        : "Gekozen op de minste netstroom per dag sinds de boiler voor het laatst heet was.";
      verwachting = `<p class="sub">Verwacht ~${kwh(g.stroom_kwh)} stroom${zon}${buiten}. ${waarom}</p>`;
    }
    const chip = v && g?.vast ? ' <span class="chip">ligt vast</span>' : "";
    return `<section class="kaart">
      <div class="label">Volgende legionellarun</div>
      ${v
        ? `<div class="middel">${this._dag(v.start)} · ${this._tijd(v.start)}–${this._tijd(v.einde)}${chip}</div>
           <p class="sub">Boiler naar ${graden(v.temperatuur, 0)}, daarna terug naar de huidige temperatuur.</p>
           ${verwachting}`
        : p.actief === false
          ? '<div class="middel">Planning staat uit</div><p class="sub">Zet de legionellaplanning aan via Instellingen.</p>'
          : '<div class="middel">Nog niet gepland</div>'}
      ${this._heetRegel()}
      ${vorige}
    </section>`;
  }

  // Wanneer de boiler voor het laatst heet was, en het venster dat daarop volgt.
  _heetRegel() {
    const p = this._data?.planning;
    if (!p) return "";
    const h = p.laatste_heet;
    const datum = (iso) => this._tijd(`${iso}T12:00:00`, { weekday: "short", day: "numeric", month: "short" });
    const laatste = h
      ? `Laatst heet: ${this._dagTijd(h.moment)} · ${esc(HEET_BRON[h.bron] || h.bron)}${h.temperatuur === null || h.temperatuur === undefined ? "" : ` · ${graden(h.temperatuur, 0)}`}.`
      : "Nog niet heet geweest sinds de planning bestaat.";
    return `<p class="sub">${laatste} Venster vanaf ${datum(p.venster_vanaf)}, uiterlijk ${datum(p.uiterlijk)}.</p>`;
  }

  // -- Grafieken ------------------------------------------------------------

  _grafieken() {
    const h = this._historie;
    const segment = `<div class="segment vier" role="radiogroup" aria-label="Periode">${BEREIKEN.map(
      ([id, naam]) => `<button class="${id === this._bereik ? "actief" : ""}" data-actie="bereik" data-waarde="${id}" role="radio" aria-checked="${id === this._bereik}">${naam}</button>`,
    ).join("")}</div>`;
    const fout = this._historieFout ? `<div class="kaart waarschuwing">Geschiedenis laden mislukt: ${esc(this._historieFout)}</div>` : "";
    if (!h || h.bereik !== this._bereik) {
      return `${segment}${fout}<div class="kaart">Geschiedenis laden…</div>`;
    }
    const B = this._grafiekBreedte;
    const reeks = (rol, schaal = 1) => {
      const id = this._extern(rol);
      return (h.reeksen[id] || [])
        .map((p) => ({ t: p.t, v: getal(p.s) === null ? null : getal(p.s) * schaal }))
        .filter((p) => p.v !== null);
    };
    // Opbrengst staat in kW, opgenomen vermogen in W.
    const opbrengstSchaal = this._st(this._extern("opbrengst"))?.attributes?.unit_of_measurement === "W" ? 0.001 : 1;
    // Eigen warmtemeting; voor de periode zonder: Vaillants opbrengst + stroom.
    const eigen = (h.reeksen[EIGEN.warmte] || [])
      .map((p) => ({ t: p.t, v: getal(p.s) === null ? null : getal(p.s) / 1000 }))
      .filter((p) => p.v !== null);
    const sindsEigen = eigen.length ? eigen[0].t : Infinity;
    // In kW. De eenheid kan in de geschiedenis wisselen (W ↔ kW); een
    // warmtepomp neemt nooit 10 kW op, dus vanaf 10 is het W.
    const vermogenNu = reeks("vermogen").map((p) => ({ t: p.t, v: p.v >= 10 ? p.v / 1000 : p.v }));
    const vermogenOp = (t) => {
      let v = null;
      for (const p of vermogenNu) {
        if (p.t > t) break;
        v = p.v;
      }
      return v;
    };
    const warmteReeks = [
      ...reeks("opbrengst", opbrengstSchaal)
        .filter((p) => p.t < sindsEigen)
        .map((p) => ({ t: p.t, v: p.v + (p.v > 0 ? vermogenOp(p.t) ?? 0 : 0) })),
      ...eigen,
    ];

    return `${segment}${fout}
      <section class="kaart">
        <h2>Temperatuur binnen en buiten</h2>
        <div class="grafiek">${this._lijnGrafiek(B, [
          { data: reeks("binnen"), kleur: "var(--wp-warm)", as: "l", naam: "binnen" },
          { data: reeks("buiten"), kleur: "var(--wp-koel)", as: "r", vlak: true, naam: "buiten" },
        ], { eenheidL: "°", eenheidR: "°", minBereikL: 1, minBereikR: 1, label: "Binnen- en buitentemperatuur", tip: "temperatuur" })}</div>
        <div class="legenda">
          <span><i style="background:var(--wp-warm)"></i>binnen (links)</span>
          <span><i style="background:var(--wp-koel)"></i>buiten (rechts)</span>
        </div>
      </section>

      <section class="kaart">
        <h2>Boiler</h2>
        <div class="grafiek">${this._lijnGrafiek(B, [
          { data: reeks("boiler_doel"), kleur: "var(--wp-doel)", as: "l", trap: true, streep: true, naam: "gewenst" },
          { data: reeks("boiler"), kleur: "var(--wp-water)", as: "l", vlak: true, naam: "boiler" },
        ], { eenheidL: "°", minBereikL: 1, label: "Boilertemperatuur en gewenste temperatuur", tip: "boiler" })}</div>
        <div class="legenda">
          <span><i style="background:var(--wp-water)"></i>boiler</span>
          <span><i class="lijn streep" style="border-color:var(--wp-doel)"></i>gewenst</span>
        </div>
      </section>

      <section class="kaart">
        <h2>Aanvoer en retour</h2>
        <div class="grafiek">${this._lijnGrafiek(B, [
          { data: reeks("aanvoer_wens").filter((p) => p.v > 0), kleur: "var(--secondary-text-color)", as: "l", trap: true, streep: true, naam: "wens" },
          { data: reeks("retour"), kleur: "var(--wp-water)", as: "l", naam: "retour" },
          { data: reeks("aanvoer"), kleur: "var(--wp-warm)", as: "l", naam: "aanvoer" },
        ], { eenheidL: "°", minBereikL: 1, label: "Aanvoer-, retour- en gewenste aanvoertemperatuur", tip: "aanvoer" })}</div>
        <div class="legenda">
          <span><i style="background:var(--wp-warm)"></i>aanvoer</span>
          <span><i style="background:var(--wp-water)"></i>retour</span>
          <span><i class="lijn streep" style="border-color:var(--secondary-text-color)"></i>wens</span>
        </div>
      </section>

      <section class="kaart">
        <h2>Vermogen</h2>
        <div class="grafiek">${this._lijnGrafiek(B, [
          { data: vermogenNu, kleur: "var(--wp-net)", as: "l", trap: true, vlak: true, naam: "opgenomen", dec: 2 },
          { data: warmteReeks, kleur: "var(--wp-warm)", as: "l", trap: true, naam: "warmte", dec: 2 },
        ], { eenheidL: " kW", minL: 0, label: "Opgenomen vermogen en warmteopbrengst", tip: "vermogen" })}</div>
        <div class="legenda">
          <span><i style="background:var(--wp-net)"></i>opgenomen</span>
          <span><i style="background:var(--wp-warm)"></i>warmte</span>
        </div>
      </section>

      ${this._extern("integraal") ? this._integraalGrafiek(B, reeks) : ""}

      <section class="kaart">
        <h2>Status</h2>
        <div class="grafiek">${this._statusBalk(B)}</div>
        <div class="legenda">
          ${this._statusSoorten().map((s) => `<span><i style="background:${SOORTEN[s][1]}"></i>${SOORTEN[s][0].toLowerCase()}</span>`).join("")}
        </div>
      </section>

      <section class="kaart">
        <h2>Verbruik per dag</h2>
        <div class="grafiek">${this._verbruikGrafiek(B)}</div>
        <div class="legenda">
          <span><i style="background:var(--wp-warm)"></i>verwarming</span>
          <span><i style="background:var(--wp-water)"></i>warm water</span>
          <span><i style="background:var(--wp-koel)"></i>koelen</span>
        </div>
      </section>

      ${this._extern("status") ? `<section class="kaart">
        <h2>Verwarmingsruns en buitentemperatuur per dag</h2>
        <div class="grafiek">${this._runsGrafiek(B)}</div>
        <div class="legenda">
          <span><i style="background:var(--wp-warm)"></i>gemiddelde duur van een run (links)</span>
          <span><i style="background:var(--wp-koel)"></i>gemiddelde buitentemperatuur (rechts)</span>
        </div>
        <p class="sub">Een run telt mee op de dag waarop hij begon. Warm water telt niet mee, het korte naverwarmen erna ook niet. Vandaag (lichter) is tot nu toe; een run die nog loopt telt pas mee als hij klaar is, tenzij het de enige is.</p>
      </section>

      ` : ""}${this._copKaart(B)}${this._extern("graaddag") ? `

      <section class="kaart">
        <h2>Verwarming kWh per graaddag</h2>
        <div class="grafiek">${this._graaddagGrafiek(B)}</div>
        <p class="sub">Daggemiddelde. Alleen op dagen met een 24-uursgemiddelde buiten onder 14 °C.</p>
      </section>` : ""}`;
  }

  _copKaart(B) {
    const segment = `<div class="segment drie" role="radiogroup" aria-label="COP per">${COP_PERIODES.map(
      ([id, naam]) => `<button class="${id === this._copPeriode ? "actief" : ""}" data-actie="copperiode" data-waarde="${id}" role="radio" aria-checked="${id === this._copPeriode}">${naam}</button>`,
    ).join("")}</div>`;
    return `<section class="kaart">
        <div class="kop-rij"><h2>COP</h2>${segment}</div>
        <div class="grafiek">${this._copGrafiek(B)}</div>
        <div class="legenda">
          <span><i style="background:var(--wp-warm)"></i>verwarming</span>
          <span><i style="background:var(--wp-water)"></i>warm water</span>
          <span><i class="lijn" style="border-color:var(--primary-text-color)"></i>samen</span>
        </div>
        <p class="sub">Warmte uit doorstroming × ΔT, gedeeld door de opgenomen stroom, opgeteld per periode. Stand-by telt mee als stroom.</p>
      </section>`;
  }

  // Staven per periode: COP verwarming en warm water naast elkaar, streep = samen.
  _copGrafiek(breedte) {
    if (!this._cop && this._statistiekBezig) return '<p class="sub">Laden…</p>';
    if (this._cop && this._cop.periode !== this._copPeriode) return '<p class="sub">Laden…</p>';
    const lijst = this._copLijst();
    if (!lijst.length) return '<p class="sub">Nog geen gegevens. De tellers lopen sinds versie 0.2.0; na het eerste uur verschijnt hier de eerste staaf.</p>';
    const W = Math.max(280, Math.round(breedte));
    const H = 190;
    const m = { l: 36, r: 8, t: 20, b: 22 };
    const waarden = lijst.flatMap((p) => Object.values(p.cop)).filter((v) => v !== null);
    const as = asSchaal(Math.max(1, ...waarden));
    const y = (v) => H - m.b - (Math.max(0, v) / as.boven) * (H - m.t - m.b);
    const kolom = (W - m.l - m.r) / lijst.length;
    const balk = Math.max(2, Math.min(18, (kolom * 0.7) / 2));
    const periode = this._copPeriode;
    const label = (t) => {
      const d = new Date(t);
      if (periode === "maand") return d.toLocaleString("nl-NL", { timeZone: this._tz, month: "short" }).replace(".", "");
      if (periode === "week") return `${d.getDate()}/${d.getMonth() + 1}`;
      return d.toLocaleString("nl-NL", { timeZone: this._tz, day: "numeric" });
    };
    const delen = [yAs(as, y, W, m, "COP")];
    const elke = Math.max(1, Math.ceil(36 / kolom));
    lijst.forEach((p, i) => {
      const midden = m.l + (i + 0.5) * kolom;
      [["verwarming", "var(--wp-warm)", -balk], ["warm_water", "var(--wp-water)", 0]].forEach(([soort, kleur, dx]) => {
        const v = p.cop[soort];
        if (v === null) return;
        delen.push(`<rect x="${midden + dx}" y="${y(v)}" width="${balk}" height="${Math.max(1, H - m.b - y(v))}" style="fill:${kleur}"/>`);
      });
      if (p.cop.totaal !== null) {
        const yy = y(p.cop.totaal);
        delen.push(`<line x1="${midden - balk - 2}" x2="${midden + balk + 2}" y1="${yy}" y2="${yy}" style="stroke:var(--primary-text-color);stroke-width:2"/>`);
      }
      if ((lijst.length - 1 - i) % elke === 0) {
        delen.push(`<text x="${midden}" y="${H - 6}" class="as as-m">${esc(label(p.start))}</text>`);
      }
    });
    const svg = `<svg width="${W}" height="${H}" viewBox="0 0 ${W} ${H}" role="img" aria-label="COP per ${periode}, verwarming en warm water">${delen.join("")}</svg>`;
    const kop = (t) => {
      if (periode === "maand") return this._tijd(t, { month: "long", year: "numeric" });
      if (periode === "week") return `week van ${this._tijd(t, { day: "numeric", month: "short" })}`;
      return this._tijd(t, { weekday: "short", day: "numeric", month: "short" });
    };
    const namen = { verwarming: ["verwarming", "var(--wp-warm)"], warm_water: ["warm water", "var(--wp-water)"] };
    return this._tipVak("cop", W, svg, (x) => {
      const p = lijst[Math.floor((x - m.l) / kolom)];
      if (!p) return null;
      const regels = Object.entries(namen)
        .filter(([soort]) => (p.stroom[soort] ?? 0) > 0)
        .map(([soort, [naam, kleur]]) => `<div class="waarde"><i style="background:${kleur}"></i>${naam}<b>${p.cop[soort] === null ? "–" : fmt(p.cop[soort], 1)}</b></div>
          <div class="bron">${fmt(p.warmte[soort] ?? 0, 1)} kWh warmte uit ${fmt(p.stroom[soort], 1)} kWh stroom</div>`);
      return {
        html: `<div class="kopregel">${esc(kop(p.start))}</div>${regels.join("")}
          <div class="waarde totaal">samen<b>${p.cop.totaal === null ? "–" : fmt(p.cop.totaal, 1)}</b></div>`,
        boven: m.t,
      };
    });
  }

  // Staven: gemiddelde kWh per graaddag per dag (14 dagen).
  _graaddagGrafiek(breedte) {
    const lijst = this._graaddag || [];
    if (!lijst.length && this._statistiekBezig) return '<p class="sub">Laden…</p>';
    if (!lijst.length) return '<p class="sub">Nog geen graaddagwaarden.</p>';
    const W = Math.max(280, Math.round(breedte));
    const H = 170;
    const m = { l: 36, r: 8, t: 20, b: 22 };
    const as = asSchaal(Math.max(0.5, ...lijst.map((p) => p.v)));
    // Vaste kolommen voor 14 dagen, zodat lege dagen zichtbaar blijven.
    const begin = this._verbruik?.begin ?? lijst[0].start;
    const dagen = 14;
    const kolom = (W - m.l - m.r) / dagen;
    const balk = Math.max(6, kolom * 0.62);
    const sleutel = (t) => new Date(t).toLocaleDateString("en-CA", { timeZone: this._tz });
    const perDag = new Map(lijst.map((p) => [sleutel(p.start), p.v]));
    const delen = [yAs(as, (v) => H - m.b - (v / as.boven) * (H - m.t - m.b), W, m, "kWh")];
    for (let i = 0; i < dagen; i++) {
      const dag = new Date(begin);
      dag.setDate(dag.getDate() + i);
      const xx = m.l + i * kolom + (kolom - balk) / 2;
      const v = perDag.get(sleutel(dag.getTime()));
      const dagNaam = dag.toLocaleString("nl-NL", { timeZone: this._tz, weekday: "short" }).slice(0, 2);
      if (W >= 420 || i % 2 === dagen % 2 || i === dagen - 1) {
        delen.push(`<text x="${xx + balk / 2}" y="${H - 6}" class="as as-m">${dagNaam}</text>`);
      }
      if (v === undefined) continue;
      const hh = Math.max(1, (v / as.boven) * (H - m.t - m.b));
      const yy = H - m.b - hh;
      delen.push(`<rect x="${xx}" y="${yy}" width="${balk}" height="${hh}" style="fill:var(--wp-warm)"/>`);
      if (W >= 520 || i === dagen - 1 || i % 2 === (dagen - 1) % 2) {
        delen.push(`<text x="${xx + balk / 2}" y="${yy - 4}" class="as as-m">${fmt(v, 2)}</text>`);
      }
    }
    const svg = `<svg width="${W}" height="${H}" viewBox="0 0 ${W} ${H}" role="img" aria-label="Verwarming in kWh per graaddag, per dag">${delen.join("")}</svg>`;
    return this._tipVak("graaddag", W, svg, (x) => {
      const i = Math.floor((x - m.l) / kolom);
      if (i < 0 || i >= dagen) return null;
      const dag = new Date(begin);
      dag.setDate(dag.getDate() + i);
      const v = perDag.get(sleutel(dag.getTime()));
      return {
        html: `<div class="kopregel">${esc(this._tijd(dag.getTime(), { weekday: "short", day: "numeric", month: "short" }))}</div>
          ${v === undefined ? '<div class="bron">geen waarde (te warm of geen gegevens)</div>' : `<div class="waarde"><i style="background:var(--wp-warm)"></i>verwarming<b>${fmt(v, 2)} kWh per graaddag</b></div>`}`,
        boven: m.t,
      };
    });
  }

  // Twee staven per dag, elk op een eigen schaal met dezelfde nullijn:
  // gemiddelde duur van een verwarmingsrun en gemiddelde buitentemperatuur.
  _runsGrafiek(breedte) {
    const r = this._runs;
    if (!r) return `<p class="sub">${this._statistiekBezig ? "Laden…" : "Geen statusgeschiedenis."}</p>`;
    const sleutel = (t) => new Date(t).toLocaleDateString("en-CA", { timeZone: this._tz });
    const buiten = new Map(r.buiten.map((p) => [sleutel(p.start), p.v]));
    const perDag = new Map();
    for (const run of r.runs) {
      const dag = sleutel(run.begin);
      if (!perDag.has(dag)) perDag.set(dag, []);
      perDag.get(dag).push(run);
    }
    const lijst = Array.from({ length: RUN_DAGEN }, (_, i) => {
      const dag = new Date(r.begin);
      dag.setDate(dag.getDate() + i);
      const runs = perDag.get(sleutel(dag.getTime())) || [];
      const klaar = runs.filter((run) => run.eind !== null).map((run) => run.eind - run.begin);
      const open = runs.find((run) => run.eind === null);
      const lopend = open ? r.nu - open.begin : null;
      const duur = klaar.length ? klaar.reduce((a, b) => a + b, 0) / klaar.length : lopend;
      return { start: dag.getTime(), aantal: klaar.length, lopend, duur, buiten: buiten.get(sleutel(dag.getTime())) ?? null, vandaag: i === RUN_DAGEN - 1 };
    });
    if (lijst.every((d) => d.duur === null && d.buiten === null)) return '<p class="sub">Geen gegevens in deze periode.</p>';
    const W = Math.max(280, Math.round(breedte));
    const H = 190;
    const m = { l: 36, r: 36, t: 20, b: 22 };
    const temps = lijst.map((d) => d.buiten).filter((v) => v !== null);
    const koudst = Math.min(0, ...temps);
    // Links minuten, rechts graden; beide assen delen de rasterlijnen. Bij
    // vorst komen er onder de nullijn stappen bij, hooguit evenveel als erboven.
    const duurAs = asSchaal(Math.max(10, ...lijst.map((d) => (d.duur ?? 0) / 60_000)));
    const tempStap = asStap(Math.max(5, -koudst, ...temps), duurAs.aantal);
    const onderNul = Math.ceil(-koudst / tempStap - 1e-9);
    const vak = (H - m.b - (onderNul ? 14 : 0) - m.t) / (duurAs.aantal + onderNul);
    const nul = m.t + duurAs.aantal * vak;
    const kolom = (W - m.l - m.r) / RUN_DAGEN;
    const balk = Math.max(6, Math.min(24, kolom * 0.36));
    const breed = W >= 420;
    const delen = [];
    for (let i = -onderNul; i <= duurAs.aantal; i++) {
      const yy = nul - i * vak;
      delen.push(`<line x1="${m.l}" x2="${W - m.r}" y1="${yy}" y2="${yy}" class="${i ? "raster-lijn" : "nul-lijn"}"/>`);
      if (i >= 0) delen.push(`<text x="${m.l - 5}" y="${yy + 4}" class="as as-l">${asTekst(i * duurAs.stap, duurAs.stap)}</text>`);
      delen.push(`<text x="${W - m.r + 5}" y="${yy + 4}" class="as">${asTekst(i * tempStap, tempStap)}</text>`);
    }
    delen.push(`<text x="${m.l - 5}" y="${m.t - 10}" class="as as-l">min</text>`);
    delen.push(`<text x="${W - m.r + 5}" y="${m.t - 10}" class="as">°C</text>`);
    lijst.forEach((d, i) => {
      const midden = m.l + (i + 0.5) * kolom;
      const dekking = d.vandaag ? ";opacity:.6" : "";
      if (d.duur !== null) {
        const hh = Math.max(1, (d.duur / 60_000 / duurAs.stap) * vak);
        delen.push(`<rect x="${midden - balk - 1}" y="${nul - hh}" width="${balk}" height="${hh}" style="fill:var(--wp-warm)${dekking}"/>`);
        if (breed) delen.push(`<text x="${midden - balk / 2 - 1}" y="${nul - hh - 4}" class="as as-m">${fmt(d.duur / 60_000)}</text>`);
      }
      if (d.buiten !== null) {
        const hh = Math.max(1, (Math.abs(d.buiten) / tempStap) * vak);
        const vorst = d.buiten < 0;
        delen.push(`<rect x="${midden + 1}" y="${vorst ? nul : nul - hh}" width="${balk}" height="${hh}" style="fill:var(--wp-koel)${dekking}"/>`);
        if (breed) delen.push(`<text x="${midden + balk / 2 + 1}" y="${vorst ? nul + hh + 11 : nul - hh - 4}" class="as as-m">${fmt(d.buiten, 1)}°</text>`);
      }
      const naam = d.vandaag ? (breed ? "vandaag" : "nu") : new Date(d.start).toLocaleString("nl-NL", { timeZone: this._tz, weekday: "short" }).slice(0, 2);
      delen.push(`<text x="${midden}" y="${H - 6}" class="as as-m">${naam}</text>`);
    });
    const svg = `<svg width="${W}" height="${H}" viewBox="0 0 ${W} ${H}" role="img" aria-label="Gemiddelde duur van een verwarmingsrun en gemiddelde buitentemperatuur, per dag">${delen.join("")}</svg>`;
    return this._tipVak("runs", W, svg, (x) => {
      const d = lijst[Math.floor((x - m.l) / kolom)];
      if (!d) return null;
      const uitleg = d.aantal ? `${d.aantal} ${d.aantal === 1 ? "run" : "runs"}` : d.lopend === null ? "geen run begonnen" : "";
      const loopt = d.lopend === null ? "" : `loopt nu: ${duurTekst(d.lopend)}`;
      return {
        html: `<div class="kopregel">${esc(this._tijd(d.start, { weekday: "short", day: "numeric", month: "short" }))}${d.vandaag ? " (tot nu)" : ""}</div>
          <div class="waarde"><i style="background:var(--wp-warm)"></i>gemiddelde run<b>${d.duur === null ? "–" : duurTekst(d.duur)}</b></div>
          <div class="bron">${[uitleg, loopt].filter(Boolean).join(" · ")}</div>
          <div class="waarde"><i style="background:var(--wp-koel)"></i>buiten gemiddeld<b>${graden(d.buiten)}</b></div>`,
        boven: m.t,
      };
    });
  }

  // Energie-integraal met de grenzen waarop de compressor start en stopt.
  _integraalGrafiek(B, reeks) {
    const h = this._historie;
    const eenheid = this._st(this._extern("integraal"))?.attributes?.unit_of_measurement || "°min";
    let start = this._extern("integraal_start") ? reeks("integraal_start") : [];
    // Een instelling die niet veranderd is, heeft soms geen geschiedenis.
    const startNu = this._rolGetal("integraal_start");
    if (!start.length && startNu !== null) start = [{ t: h.van, v: startNu }];
    const integraal = reeks("integraal");
    return `<section class="kaart">
        <h2>Energie-integraal</h2>
        <div class="grafiek">${!integraal.length ? '<p class="sub">Geen gegevens in deze periode.</p>' : this._lijnGrafiek(B, [
          { data: start, kleur: "var(--wp-doel)", as: "l", trap: true, streep: true, naam: "start", dec: 0 },
          { data: [{ t: h.van, v: INTEGRAAL_STOP }], kleur: "var(--secondary-text-color)", as: "l", trap: true, streep: true, naam: "stop", dec: 0 },
          { data: integraal, kleur: "var(--wp-net)", as: "l", naam: "integraal", dec: 0 },
        ], { eenheidL: ` ${eenheid}`, label: "Energie-integraal met start- en stopgrens van de compressor", tip: "integraal" })}</div>
        <div class="legenda">
          <span><i style="background:var(--wp-net)"></i>integraal (${esc(eenheid)})</span>
          <span><i class="lijn streep" style="border-color:var(--wp-doel)"></i>compressor start</span>
          <span><i class="lijn streep" style="border-color:var(--secondary-text-color)"></i>compressor stopt</span>
        </div>
      </section>`;
  }

  // Lijngrafiek met tijdas over het gekozen bereik; reeksen op as l of r.
  _lijnGrafiek(breedte, reeksen, opties = {}) {
    const h = this._historie;
    if (!reeksen.some((r) => r.data.length)) return '<p class="sub">Geen gegevens in deze periode.</p>';
    const W = Math.max(280, Math.round(breedte));
    const H = W < 500 ? 180 : 220;
    const heeftR = reeksen.some((r) => r.as === "r" && r.data.length);
    const m = { l: 36, r: heeftR ? 36 : 12, t: 20, b: 24 };
    const t0 = opties.van ?? h.van;
    const t1 = opties.tot ?? h.tot;
    const xt = (t) => m.l + ((Math.max(t0, Math.min(t1, t)) - t0) / (t1 - t0)) * (W - m.l - m.r);
    const schaal = (as, vast) => {
      const waarden = reeksen.filter((r) => r.as === as).flatMap((r) => r.data.filter((p) => p.t >= t0 - 3_600_000).map((p) => p.v));
      let lo = opties[`min${as.toUpperCase()}`] ?? Math.min(...waarden);
      let hi = opties[`max${as.toUpperCase()}`] ?? Math.max(...waarden);
      lo = Math.min(lo, ...waarden);
      hi = Math.max(hi, ...waarden);
      if (!Number.isFinite(lo) || !Number.isFinite(hi)) return null;
      // Kleinste bereik van de as (standaard 2). Bij een vlakke lijn het
      // bereik rond het midden leggen.
      const minBereik = opties[`minBereik${as.toUpperCase()}`] ?? 2;
      if (hi - lo < minBereik) {
        const midden = (hi + lo) / 2;
        lo = midden - minBereik / 2;
        hi = midden + minBereik / 2;
      }
      // Hooguit vier ronde stappen; de rechteras krijgt er evenveel als de
      // linker, zodat ze de rasterlijnen delen.
      const macht = 10 ** Math.floor(Math.log10((hi - lo) / 4));
      for (const stap of [1, 2, 5, 10, 20, 50].map((f) => f * macht)) {
        const begin = Math.floor(lo / stap + 1e-9) * stap;
        const nodig = Math.max(1, Math.ceil((hi - begin) / stap - 1e-9));
        const aantal = vast ?? nodig;
        if (nodig <= Math.min(4, aantal)) return { lo: begin, hi: begin + aantal * stap, stap, aantal };
      }
      return null;
    };
    const links = schaal("l");
    const assen = { l: links, r: heeftR ? schaal("r", links?.aantal) : null };
    const y = (as, v) => {
      const s = assen[as];
      return m.t + (1 - (v - s.lo) / (s.hi - s.lo)) * (H - m.t - m.b);
    };
    const delen = [];
    for (const as of ["l", "r"]) {
      const s = assen[as];
      if (!s) continue;
      const plek = as === "l" ? `x="${m.l - 5}" class="as as-l"` : `x="${W - m.r + 5}" class="as"`;
      for (let i = 0; i <= s.aantal; i++) {
        const v = s.lo + s.stap * i;
        const yy = y(as, v);
        if (as === "l") delen.push(`<line x1="${m.l}" x2="${W - m.r}" y1="${yy}" y2="${yy}" class="${Math.abs(v) < 1e-9 ? "nul-lijn" : "raster-lijn"}"/>`);
        delen.push(`<text ${plek} y="${yy + 4}">${asTekst(v, s.stap)}</text>`);
      }
      const eenheid = (opties[`eenheid${as.toUpperCase()}`] ?? "").trim();
      delen.push(`<text ${plek} y="${m.t - 10}">${esc(eenheid === "°" ? "°C" : eenheid)}</text>`);
    }
    // Meer metingen dan pixels: per kolom van DUN_PX pixels alleen het laagste
    // en hoogste punt (in tijdvolgorde), zodat pieken en dalen blijven. Trappen niet:
    // die springen echt van waarde naar waarde. De tooltip gebruikt alles.
    const dun = (data) => {
      const uit = [];
      let kolom = null;
      let lo = null;
      let hi = null;
      const sluit = () => {
        if (!lo) return;
        if (lo === hi) uit.push(lo);
        else if (lo.t <= hi.t) uit.push(lo, hi);
        else uit.push(hi, lo);
      };
      for (const p of data) {
        const k = Math.floor(xt(p.t) / DUN_PX);
        if (k !== kolom) {
          sluit();
          kolom = k;
          lo = hi = p;
          continue;
        }
        if (p.v < lo.v) lo = p;
        if (p.v > hi.v) hi = p;
      }
      sluit();
      return uit;
    };
    for (const r of reeksen) {
      if (!r.data.length || !assen[r.as]) continue;
      // Laatste waarde doortrekken tot nu.
      const punten = [...(r.trap ? r.data : dun(r.data)), { t: t1, v: r.data[r.data.length - 1].v }];
      let pad = "";
      punten.forEach((p, i) => {
        const xx = xt(p.t).toFixed(1);
        const yy = y(r.as, p.v).toFixed(1);
        if (i === 0) pad = `M${xx},${yy}`;
        else if (r.trap) pad += `H${xx}V${yy}`;
        else pad += `L${xx},${yy}`;
      });
      if (r.vlak) {
        const basis = (H - m.b).toFixed(1);
        delen.push(`<path d="${pad}V${basis}H${xt(punten[0].t).toFixed(1)}Z" class="vlak" style="fill:${r.kleur}"/>`);
      }
      delen.push(`<path d="${pad}" class="lijn ${r.streep ? "streep" : ""}" style="stroke:${r.kleur}"/>`);
    }
    delen.push(this._tijdas(W, H, m, t0, t1, xt));
    const svg = `<svg width="${W}" height="${H}" viewBox="0 0 ${W} ${H}" role="img" aria-label="${esc(opties.label || "Grafiek")}">${delen.join("")}</svg>`;
    if (!opties.tip) return svg;
    // Tooltip: tijdstip onder de muis en per reeks de waarde op dat moment.
    return this._tipVak(opties.tip, W, svg, (x) => {
      if (x < m.l || x > W - m.r) return null;
      const t = t0 + ((x - m.l) / (W - m.l - m.r)) * (t1 - t0);
      const regels = [];
      const punten = [];
      for (const r of reeksen) {
        if (!r.data.length || !assen[r.as]) continue;
        let p = null;
        for (const q of r.data) {
          if (q.t > t) break;
          p = q;
        }
        if (!p) continue;
        const eenheid = opties.tipEenheid ?? opties[`eenheid${r.as.toUpperCase()}`] ?? "";
        const yy = y(r.as, p.v);
        regels.push({ yy, html: `<div class="waarde"><i style="background:${r.kleur}"></i>${esc(r.naam || "")}<b>${fmt(p.v, r.dec ?? 1)}${eenheid}</b></div>` });
        punten.push({ y: yy, kleur: r.kleur });
      }
      if (!regels.length) return null;
      // Zelfde volgorde als de lijnen in de grafiek: bovenste eerst.
      regels.sort((a, b) => a.yy - b.yy);
      return {
        html: `<div class="kopregel">${esc(this._tijd(t, { weekday: "short", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" }))}</div>${regels.map((g) => g.html).join("")}`,
        lijn: { x, boven: m.t, onder: H - m.b },
        punten,
        boven: m.t,
      };
    });
  }

  // Grafiek met tooltip: `vind(x)` geeft voor een x in svg-eenheden
  // { html, boven, lijn?, punten? } terug, of null voor geen tooltip.
  _tipVak(sleutel, W, svg, vind) {
    (this._tips ??= new Map()).set(sleutel, vind);
    return `<div class="tipvak" data-tip="${sleutel}" data-w="${W}">${svg}</div>`;
  }

  _tip(ev) {
    const vak = ev?.target?.closest?.(".tipvak");
    for (const oud of this.shadowRoot.querySelectorAll(".tip, .tip-lijn, .tip-punt")) {
      if (!vak || oud.parentNode !== vak) oud.remove();
    }
    if (!vak) return;
    const vind = this._tips?.get(vak.dataset.tip);
    const svg = vak.querySelector("svg");
    if (!vind || !svg) return;
    const rect = svg.getBoundingClientRect();
    const schaal = rect.width / Number(vak.dataset.w);
    const uit = vind((ev.clientX - rect.left) / schaal);
    const wissen = () => vak.querySelectorAll(".tip, .tip-lijn, .tip-punt").forEach((e) => e.remove());
    if (!uit) {
      wissen();
      return;
    }
    let tip = vak.querySelector(".tip");
    if (!tip) {
      tip = document.createElement("div");
      tip.className = "tip";
      vak.appendChild(tip);
    }
    tip.innerHTML = uit.html;
    vak.querySelectorAll(".tip-lijn, .tip-punt").forEach((e) => e.remove());
    if (uit.lijn) {
      const lijn = document.createElement("div");
      lijn.className = "tip-lijn";
      lijn.style.cssText = `left:${uit.lijn.x * schaal}px;top:${uit.lijn.boven * schaal}px;height:${(uit.lijn.onder - uit.lijn.boven) * schaal}px`;
      vak.appendChild(lijn);
    }
    for (const p of uit.punten || []) {
      const punt = document.createElement("div");
      punt.className = "tip-punt";
      punt.style.cssText = `left:${uit.lijn.x * schaal}px;top:${p.y * schaal}px;background:${p.kleur}`;
      vak.appendChild(punt);
    }
    // Naast de muis, binnen de breedte van de grafiek.
    const px = ev.clientX - vak.getBoundingClientRect().left;
    const breed = tip.offsetWidth;
    tip.style.left = `${px + 14 + breed > vak.clientWidth ? Math.max(0, px - 14 - breed) : px + 14}px`;
    tip.style.top = `${(uit.boven ?? 0) * schaal}px`;
  }

  _tijdas(W, H, m, t0, t1, xt) {
    const uren = (t1 - t0) / 3_600_000;
    const stap =
      uren <= 6 ? (W < 500 ? 2 : 1)
      : uren <= 12 ? (W < 500 ? 3 : 2)
      : uren <= 24 ? (W < 500 ? 6 : 3)
      : uren <= 72 ? (W < 500 ? 12 : 6)
      : 24;
    const delen = [];
    const eerste = new Date(t0);
    eerste.setMinutes(0, 0, 0);
    for (let t = eerste.getTime() + 3_600_000; t < t1; t += 3_600_000) {
      const uur = Number(new Date(t).toLocaleString("en-GB", { timeZone: this._tz, hour: "2-digit", hour12: false }));
      if (uur % stap !== 0) continue;
      const xx = xt(t);
      const tekst = uur === 0 ? new Date(t).toLocaleString("nl-NL", { timeZone: this._tz, weekday: "short" }) : `${String(uur).padStart(2, "0")}:00`;
      delen.push(`<line x1="${xx}" x2="${xx}" y1="${H - m.b}" y2="${H - m.b + 4}" class="raster-lijn"/>`);
      delen.push(`<text x="${xx}" y="${H - 7}" class="as as-m">${tekst}</text>`);
    }
    return delen.join("");
  }

  // Soorten die in de statusbalk voorkomen, in vaste volgorde, voor de legenda.
  _statusSoorten() {
    const data = this._historie?.reeksen?.[this._extern("status")] || [];
    const gezien = new Set(data.map((p) => balkSoort(p.s === "unavailable" || p.s === "unknown" ? null : p.s)));
    const volgorde = ["verwarmen", "verwarmen_uit", "warm_water", "warm_water_uit", "koelen", "koelen_uit", "ontdooien", "vorst", "melding", "standby"];
    const lijst = volgorde.filter((s) => gezien.has(s));
    return lijst.length ? lijst : ["verwarmen", "warm_water", "standby"];
  }

  // Tijdlijn van de status van de buitenunit als gekleurde balk.
  _statusBalk(breedte) {
    const h = this._historie;
    const data = h.reeksen[this._extern("status")] || [];
    if (!data.length) return '<p class="sub">Geen statusgeschiedenis.</p>';
    const W = Math.max(280, Math.round(breedte));
    const H = 58;
    const m = { l: 8, r: 8, t: 4, b: 24 };
    const t0 = h.van;
    const t1 = h.tot;
    const xt = (t) => m.l + ((Math.max(t0, Math.min(t1, t)) - t0) / (t1 - t0)) * (W - m.l - m.r);
    // Aaneengesloten stukken per soort. Een korte onderbreking van de
    // verbinding (unknown/unavailable) telt als de soort ervoor.
    // Ook per oorspronkelijke status (voor de tooltip), op dezelfde manier.
    const stukken = [];
    const statussen = [];
    data.forEach((p, i) => {
      const eind = i + 1 < data.length ? data[i + 1].t : t1;
      const weg = p.s === "unavailable" || p.s === "unknown";
      const vorige = stukken[stukken.length - 1];
      const vorigeStatus = statussen[statussen.length - 1];
      let soort = balkSoort(weg ? null : p.s);
      let status = weg ? null : p.s;
      if (weg && vorige && eind - p.t < 10 * 60 * 1000) {
        soort = vorige.soort;
        status = vorigeStatus.status;
      }
      if (vorige && vorige.soort === soort) vorige.eind = eind;
      else stukken.push({ soort, begin: p.t, eind });
      if (vorigeStatus && vorigeStatus.status === status) vorigeStatus.eind = eind;
      else statussen.push({ status, soort, begin: p.t, eind });
    });
    const delenTip = statussen.filter((s) => s.eind > t0);
    const delen = [];
    for (const s of stukken) {
      // Op hele pixels, zodat aangrenzende stukken zonder naad aansluiten.
      const a = Math.round(xt(s.begin));
      const b = Math.round(xt(s.eind));
      if (b <= a) continue;
      delen.push(`<rect x="${a}" y="${m.t}" width="${b - a}" height="${H - m.t - m.b}" style="fill:${SOORTEN[s.soort][1]}" shape-rendering="crispEdges"/>`);
    }
    delen.push(this._tijdas(W, H, m, t0, t1, xt));
    const svg = `<svg width="${W}" height="${H}" viewBox="0 0 ${W} ${H}" role="img" aria-label="Status van de warmtepomp door de tijd">${delen.join("")}</svg>`;
    // Tooltip: status, begin, einde en duur onder de muis.
    return this._tipVak("status", W, svg, (x) => {
      if (x < m.l || x > W - m.r) return null;
      const t = t0 + ((x - m.l) / (W - m.l - m.r)) * (t1 - t0);
      const deel = delenTip.find((d) => d.begin <= t && t < d.eind);
      if (!deel) return null;
      const [hoofd, detail] = soortVan(deel.status);
      const omschrijving = deel.status === null
        ? "Onbekend"
        : hoofd === "melding" ? detail : SOORTEN[hoofd][0] + (detail ? `: ${detail}` : "");
      const moment = (ms) => this._tijd(ms, { weekday: "short", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
      const begin = Math.max(deel.begin, t0);
      const minuten = Math.round((deel.eind - begin) / 60000);
      const duur = minuten < 60 ? `${minuten} min` : `${Math.floor(minuten / 60)} u ${String(minuten % 60).padStart(2, "0")} min`;
      return {
        html: `<div class="kopregel"><i style="background:${SOORTEN[deel.soort][1]}"></i>${esc(omschrijving)}</div>
          ${deel.status && deel.status !== omschrijving ? `<div class="bron">${esc(deel.status)}</div>` : ""}
          <div>${esc(moment(begin))} – ${deel.eind >= t1 ? "nu" : esc(moment(deel.eind))}</div>
          <div>Duur: ${duur}${deel.begin < t0 ? " (of langer)" : ""}</div>`,
        boven: H - m.b + 6,
      };
    });
  }

  // Gestapelde staven: kWh per dag voor verwarming, warm water en koelen.
  _verbruikGrafiek(breedte) {
    const v = this._verbruik;
    if (!v && this._statistiekBezig) return '<p class="sub">Laden…</p>';
    if (!v) return '<p class="sub">Geen verbruiksstatistieken.</p>';
    const soorten = [
      ["energie_verwarming", "var(--wp-warm)"],
      ["energie_warm_water", "var(--wp-water)"],
      ["energie_koelen", "var(--wp-koel)"],
    ];
    const dagen = new Map();
    for (const [rol] of soorten) {
      for (const rij of v.reeksen[this._extern(rol)] || []) {
        const start = ms(rij.start);
        const sleutel = new Date(start).toLocaleDateString("en-CA", { timeZone: this._tz });
        const dag = dagen.get(sleutel) || { start, waarden: {} };
        dag.waarden[rol] = Math.max(0, getal(rij.change) || 0);
        dagen.set(sleutel, dag);
      }
    }
    const lijst = [...dagen.values()].sort((a, b) => a.start - b.start);
    if (!lijst.length) return '<p class="sub">Geen verbruiksstatistieken.</p>';
    const W = Math.max(280, Math.round(breedte));
    const H = 170;
    const m = { l: 36, r: 8, t: 20, b: 22 };
    const totaal = (dag) => soorten.reduce((som, [rol]) => som + (dag.waarden[rol] || 0), 0);
    const as = asSchaal(Math.max(1, ...lijst.map(totaal)));
    const kolom = (W - m.l - m.r) / lijst.length;
    const balk = Math.max(6, kolom * 0.62);
    const hoogte = (k) => (k / as.boven) * (H - m.t - m.b);
    const delen = [yAs(as, (k) => H - m.b - hoogte(k), W, m, "kWh")];
    lijst.forEach((dag, i) => {
      const xx = m.l + i * kolom + (kolom - balk) / 2;
      let basis = H - m.b;
      for (const [rol, kleur] of soorten) {
        const hh = hoogte(dag.waarden[rol] || 0);
        if (hh <= 0) continue;
        delen.push(`<rect x="${xx}" y="${basis - hh}" width="${balk}" height="${hh}" style="fill:${kleur}"/>`);
        basis -= hh;
      }
      const dagNaam = new Date(dag.start).toLocaleString("nl-NL", { timeZone: this._tz, weekday: "short" }).slice(0, 2);
      if (W >= 420 || i % 2 === lijst.length % 2 || i === lijst.length - 1) {
        delen.push(`<text x="${xx + balk / 2}" y="${H - 6}" class="as as-m">${dagNaam}</text>`);
      }
      const som = totaal(dag);
      if (som > 0 && (W >= 520 || i === lijst.length - 1 || i % 2 === (lijst.length - 1) % 2)) {
        delen.push(`<text x="${xx + balk / 2}" y="${basis - 4}" class="as as-m">${fmt(som, som < 10 ? 1 : 0)}</text>`);
      }
    });
    const svg = `<svg width="${W}" height="${H}" viewBox="0 0 ${W} ${H}" role="img" aria-label="Verbruik per dag in kWh, per soort">${delen.join("")}</svg>`;
    const namen = { energie_verwarming: "verwarming", energie_warm_water: "warm water", energie_koelen: "koelen" };
    return this._tipVak("verbruik", W, svg, (x) => {
      const i = Math.floor((x - m.l) / kolom);
      const dag = lijst[i];
      if (!dag) return null;
      const regels = soorten
        .filter(([rol]) => dag.waarden[rol] > 0)
        .map(([rol, kleur]) => `<div class="waarde"><i style="background:${kleur}"></i>${namen[rol]}<b>${fmt(dag.waarden[rol], 1)} kWh</b></div>`);
      return {
        html: `<div class="kopregel">${esc(this._tijd(dag.start, { weekday: "short", day: "numeric", month: "short" }))}</div>
          ${regels.join("")}<div class="waarde totaal">totaal<b>${fmt(totaal(dag), 1)} kWh</b></div>`,
        boven: m.t,
      };
    });
  }

  // -- meldingen --------------------------------------------------------------

  async _laadMeldingen() {
    try {
      this._meldingen = await this._hass.callWS({ type: "warmtepomp/meldingen" });
    } catch (err) {
      if (!verbindingWeg(err)) this._meldingen = { fout: foutTekst(err) };
    }
  }

  async _meldingWijzigen(dienst, wijziging) {
    const toestel = this._meldingen?.toestellen?.find((t) => t.dienst === dienst);
    if (!toestel) return;
    const nieuw = { ...toestel, ...wijziging(toestel) };
    Object.assign(toestel, nieuw);
    const sleutel = `melding:${dienst}`;
    this._bezig.add(sleutel);
    this._render();
    try {
      this._meldingen = await this._hass.callWS({
        type: "warmtepomp/melding_bewaren",
        dienst,
        aan: nieuw.aan,
        soorten: nieuw.soorten,
      });
    } catch (err) {
      this._melding(foutTekst(err));
      await this._laadMeldingen();
    } finally {
      this._bezig.delete(sleutel);
    }
    this._render();
  }

  _meldingenKaart() {
    const m = this._meldingen;
    const kop = '<h2 class="tussenkop">Meldingen</h2>';
    if (!m) return `${kop}<section class="kaart"><p class="sub">Laden…</p></section>`;
    if (m.fout) return `${kop}<section class="kaart waarschuwing">Meldingen laden mislukt: ${esc(m.fout)}</section>`;
    const beheerder = !!this._hass?.user?.is_admin;
    const toestellen = (m.toestellen || []).map((t) => {
      const uit = !beheerder || this._bezig.has(`melding:${t.dienst}`) ? "disabled" : "";
      const dienst = esc(t.dienst);
      const soorten = (m.soorten || []).map((s) => {
        const aan = t.soorten.includes(s.id);
        return `<button class="vink ${aan ? "actief" : ""}" role="checkbox" aria-checked="${aan}" data-actie="melding-soort" data-dienst="${dienst}" data-waarde="${esc(s.id)}" ${uit}>
          <span class="vakje" aria-hidden="true"></span><span><span class="vink-naam">${esc(s.naam)}</span><span class="sub">${esc(s.uitleg)}</span></span></button>`;
      }).join("");
      return `<section class="kaart">
        <div class="schakelrij">
          <div><div class="rij-titel">${esc(t.naam)}</div><div class="sub">${t.gebruiker ? `${esc(t.gebruiker)} · ` : ""}${t.aan ? `${t.soorten.length} van ${(m.soorten || []).length} soorten` : "geen pushmeldingen"}</div></div>
          <button class="schakelaar ${t.aan ? "aan" : ""}" role="switch" aria-checked="${t.aan}" aria-label="Pushmeldingen naar ${esc(t.naam)}" data-actie="melding-aan" data-dienst="${dienst}" ${uit}><span></span></button>
        </div>
        ${t.aan ? `<div class="vinklijst">${soorten}</div>` : ""}
      </section>`;
    }).join("");
    return `${kop}
      ${toestellen || '<section class="kaart"><p class="sub">Nog geen telefoon met de Home Assistant-app gekoppeld.</p></section>'}
      <p class="sub uitleg">Pushmeldingen via de Home Assistant-app. Een nieuw gekoppelde telefoon krijgt niets tot hij hier aan staat.${beheerder ? "" : " Alleen een beheerder kan dit wijzigen."}</p>`;
  }

  // -- Instellingen ---------------------------------------------------------

  _instellingen() {
    const d = this._data;
    const p = d.planning || {};
    const bezig = this._bezig.has("planning") ? "disabled" : "";
    const velden = PLANNING_VELDEN.map(([veld, label, min, max, stap, eenheid]) => {
      const bovengrens = veld === "venster_dagen" ? Math.max((p.interval_dagen ?? 7) - 1, 0) : max;
      const waarde = p[veld] ?? min;
      return `<label>${label} <output id="planning-${veld}">${fmt(waarde)} ${eenheid}</output>
        <input type="range" min="${min}" max="${bovengrens}" step="${stap}" value="${waarde}" data-planning="${veld}" data-toon="planning-${veld}" data-eenheid="${eenheid}" ${bezig}>
      </label>`;
    }).join("");
    const bronnen = [p.zonprognose ? "zonvoorspelling (Solcast)" : null, p.weer ? "weersverwachting" : null].filter(Boolean);

    return `
      <h2 class="tussenkop">Legionella</h2>
      ${this._legionellaKaart(true)}
      <section class="kaart">
        <div class="schakelrij">
          <div><div class="rij-titel">Legionellaplanning</div><div class="sub">${p.actief ? `Uiterlijk elke ${fmt(p.interval_dagen)} dagen naar ${graden(p.temperatuur, 0)}` : "Uit: geen runs"}</div></div>
          <button class="schakelaar ${p.actief ? "aan" : ""}" role="switch" aria-checked="${!!p.actief}" aria-label="Legionellaplanning aan" data-actie="planning-actief" data-waarde="${p.actief ? "aan" : "uit"}" ${bezig}><span></span></button>
        </div>
        <div class="formulier ${p.actief ? "" : "gedimd"}">${velden}</div>
      </section>
      <p class="sub uitleg">Elke keer dat de boiler de runtemperatuur haalt, door een run of door de zonnebuffer, begint de teller opnieuw. Vanaf het venster gaat de zonnebuffer naar de runtemperatuur, zodat een zonnige dag de run vervangt. Lukt dat niet, dan draait de run uiterlijk op de laatste dag, overdag, in het blok dat per dag de minste netstroom kost: zo laat mogelijk, tenzij een eerder blok veel zonniger of warmer is. ${bronnen.length ? `De keuze gebruikt de ${bronnen.join(" en de ")}.` : "Zonder voorspelling draait de run om 13:00 op de laatste dag."} Het blok ligt vast vanaf 2 uur voor de start. Na de run gaat de boiler terug naar de vorige temperatuur, of naar ${graden(d.normale_temperatuur, 0)} als hij al op runtemperatuur stond.</p>

      <h2 class="tussenkop">Zonnebuffer</h2>
      ${this._zonnebufferKaart()}
      <p class="sub uitleg">Bij zonnestroom over zet de integratie de boiler tijdelijk op ${graden(d.zonnebuffer?.eigen_temperatuur ?? 60, 0)}, in het legionellavenster op ${graden(p.temperatuur ?? 65, 0)}, hooguit één keer per dag. Vooraf kijkt hij met de zonvoorspelling of het overschot lang genoeg blijft; zo niet, dan een lagere temperatuur of geen start. Een legionellarun gaat voor, en de auto zolang hij nog energie nodig heeft voor zijn vertrekdoel. Daarna telt wat de auto op zon laadt mee als overschot: is het genoeg voor de boiler, dan gaat de boiler voor en laadt de auto met de rest.</p>

      ${this._meldingenKaart()}

      <h2 class="tussenkop">Integratie</h2>
      <section class="kaart">
        <p class="sub">Gekoppelde entiteiten, de normale boilertemperatuur en de zonnebuffer zijn te wijzigen in de opties van de integratie. De huidige waarden staan op het tabblad Status.</p>
        <div class="knoppen">
          ${this._hass?.user?.is_admin ? '<button class="knop" data-actie="opties">Opties wijzigen</button>' : ""}
        </div>
      </section>`;
  }
}

const CSS = `
  :host {
    --wp-warm: #ff9800;
    --wp-water: #2196f3;
    --wp-koel: #00bcd4;
    --wp-ontdooi: #ab47bc;
    --wp-vorst: #7986cb;
    /* Dekkend gemengd met de kaart, zodat balk en legenda gelijk zijn in licht en donker. */
    --wp-rust: color-mix(in srgb, var(--secondary-text-color, #808080) 35%, var(--wp-kaart));
    --wp-warm-uit: color-mix(in srgb, var(--wp-warm) 40%, var(--wp-kaart));
    --wp-water-uit: color-mix(in srgb, var(--wp-water) 40%, var(--wp-kaart));
    --wp-koel-uit: color-mix(in srgb, var(--wp-koel) 40%, var(--wp-kaart));
    --wp-onbekend: color-mix(in srgb, var(--secondary-text-color, #808080) 12%, var(--wp-kaart));
    --wp-net: #7e57c2;
    --wp-doel: #f57c00;
    --wp-legionella: #e8543a;
    --wp-zon: #f2a900;
    --wp-groen: var(--success-color, #2fb46e);
    /* Donkerder groen: witte tekst erop haalt een contrast van 4,5:1. */
    --wp-groen-vol: var(--paneel-knop-kleur, color-mix(in srgb, var(--wp-groen) 78%, #000));
    --wp-op-groen: var(--paneel-knop-tekst, #fff);
    --wp-link: color-mix(in srgb, var(--primary-color) 60%, var(--primary-text-color));
    --wp-rand: var(--divider-color, rgba(127,127,127,.25));
    --wp-kaart: var(--card-background-color, var(--ha-card-background, #fff));
    display: flex;
    flex-direction: column;
    height: 100%;
    padding-left: var(--safe-area-content-inset-left, 0px);
    padding-right: var(--safe-area-content-inset-right, 0px);
    box-sizing: border-box;
    background: var(--primary-background-color);
    color: var(--primary-text-color);
    font-family: var(--paper-font-body1_-_font-family, Roboto, system-ui, sans-serif);
    -webkit-font-smoothing: antialiased;
    font-variant-numeric: tabular-nums;
  }
  * { box-sizing: border-box; }
  button:active:not(:disabled) { opacity: .6; }
  .kop {
    flex: none;
    display: flex; align-items: center; gap: 4px;
    --wp-veilig-boven: var(--safe-area-inset-top, env(safe-area-inset-top, 0px));
    height: calc(var(--header-height, 56px) + var(--wp-veilig-boven));
    padding: var(--wp-veilig-boven) 12px 0;
    background: var(--app-header-background-color, var(--primary-color));
    color: var(--app-header-text-color, #fff);
  }
  .titel { font-size: 20px; font-weight: 400; margin-left: 4px; }
  .tabs {
    flex: none;
    display: grid; grid-template-columns: repeat(3, 1fr); gap: 4px;
    padding: 8px max(8px, calc((100% - 944px) / 2));
    background: var(--primary-background-color);
    border-bottom: 1px solid var(--wp-rand);
  }
  .scroll { flex: 1; min-height: 0; overflow-y: auto; -webkit-overflow-scrolling: touch; overscroll-behavior: contain; }
  .tabs button {
    min-height: 40px; border-radius: 20px; border: 1px solid var(--wp-rand);
    background: var(--wp-kaart); color: var(--primary-text-color);
    font: inherit; font-size: 14px; cursor: pointer; padding: 0 6px;
  }
  .tabs button.actief { background: var(--wp-groen-vol); border-color: var(--wp-groen-vol); color: var(--wp-op-groen); font-weight: 500; }
  main {
    max-width: 960px; margin: 0 auto;
    padding: 12px 12px calc(24px + env(safe-area-inset-bottom));
    display: grid; gap: 12px;
    grid-template-columns: minmax(0, 1fr);
  }
  h2 { font-size: 16px; font-weight: 500; margin: 0 0 8px; }
  .tussenkop { margin: 12px 4px 0; color: var(--secondary-text-color); font-size: 14px; text-transform: uppercase; letter-spacing: .04em; }
  .kaart {
    background: var(--wp-kaart); border-radius: var(--ha-card-border-radius, 12px);
    border: 1px solid var(--wp-rand); padding: 14px 16px;
    box-shadow: var(--ha-card-box-shadow, none);
  }
  .kaart.waarschuwing { border-color: var(--warning-color, #e6a100); }
  .legionella-kaart { border-color: var(--wp-legionella); }
  .label { font-size: 12px; color: var(--secondary-text-color); display: flex; align-items: center; gap: 6px; }
  .label.boven { margin-top: 10px; }
  .sub { font-size: 13px; color: var(--secondary-text-color); margin: 4px 0 0; line-height: 1.4; }
  .sub.midden { text-align: center; display: flex; align-items: center; justify-content: center; gap: 6px; }
  .uitleg { margin: 0 4px; }
  .groot { font-size: 28px; font-weight: 500; line-height: 1.15; margin: 2px 0 4px; }
  .groot small, .middel small { font-size: 15px; font-weight: 400; color: var(--secondary-text-color); margin-left: 2px; }
  .middel small { font-size: 13px; }
  .middel { font-size: 18px; font-weight: 500; margin-top: 2px; }
  .trend { font-size: 12px; margin-left: 6px; vertical-align: 2px; color: var(--secondary-text-color); }
  .trend.op { color: var(--wp-warm); }
  .trend.af { color: var(--wp-water); }
  .rij { display: flex; justify-content: space-between; align-items: center; gap: 8px; flex-wrap: wrap; }
  .rij h2 { margin: 0; }
  .rij-titel { font-size: 15px; font-weight: 500; }
  .reden { margin: 8px 0 0; font-size: 15px; line-height: 1.4; }
  .reden:empty { display: none; }
  .pil {
    display: inline-block; padding: 4px 14px; border-radius: 16px; font-weight: 500;
    background: color-mix(in srgb, var(--kleur) 18%, transparent); color: var(--primary-text-color);
    border: 1px solid var(--kleur);
  }
  .chip {
    display: inline-block; font-size: 12px; padding: 2px 8px; border-radius: 10px;
    background: color-mix(in srgb, var(--secondary-text-color) 15%, transparent); color: var(--secondary-text-color);
  }
  .chip.goed { background: color-mix(in srgb, var(--wp-groen) 18%, transparent); color: color-mix(in srgb, var(--wp-groen) 60%, var(--primary-text-color)); }
  .chip.waarschuwing { background: color-mix(in srgb, var(--warning-color, #e6a100) 20%, transparent); color: var(--warning-color, #b07800); }
  .chip.legionella { background: color-mix(in srgb, var(--wp-legionella) 18%, transparent); color: color-mix(in srgb, var(--wp-legionella) 60%, var(--primary-text-color)); }
  .chip.zon { background: color-mix(in srgb, var(--wp-zon) 20%, transparent); color: color-mix(in srgb, var(--wp-zon) 75%, var(--primary-text-color)); }
  .zon-kaart { border-color: var(--wp-zon); }
  .stip { width: 8px; height: 8px; border-radius: 50%; display: inline-block; }


  .integraal {
    display: flex; flex-wrap: wrap; align-items: baseline; gap: 4px 10px;
    margin-top: 12px; padding-top: 10px; border-top: 1px solid var(--wp-rand);
  }
  .integraal .sub { margin: 0; }

  .knop, .schakelaar, .segment button, .link, .dagen button { -webkit-tap-highlight-color: transparent; }
  .knop {
    min-height: 44px; padding: 0 18px; border-radius: 22px; border: none;
    background: var(--wp-groen-vol); color: var(--wp-op-groen); font: inherit; font-weight: 500; cursor: pointer;
  }
  .knop.licht { background: transparent; color: color-mix(in srgb, var(--wp-groen) 60%, var(--primary-text-color)); border: 1px solid var(--wp-groen); }
  .legionella-kaart .knop.licht { color: color-mix(in srgb, var(--wp-legionella) 60%, var(--primary-text-color)); border-color: var(--wp-legionella); }
  .knop:disabled, .schakelaar:disabled { opacity: .5; cursor: default; }
  .knoppen { display: flex; gap: 8px; flex-wrap: wrap; margin-top: 12px; }
  .knoppen:empty { display: none; }
  .link { background: none; border: none; color: var(--wp-link); font: inherit; text-decoration: underline; cursor: pointer; }

  .vinklijst { display: grid; gap: 4px; margin-top: 12px; }
  .vink {
    display: flex; align-items: flex-start; gap: 12px; width: 100%; padding: 8px 4px;
    background: none; border: 0; border-radius: 8px; color: inherit; font: inherit; text-align: left; cursor: pointer;
    -webkit-tap-highlight-color: transparent;
  }
  .vink:disabled { opacity: .5; cursor: default; }
  .vink .vakje {
    flex: none; width: 20px; height: 20px; margin-top: 1px; border-radius: 5px;
    border: 2px solid var(--secondary-text-color); position: relative;
  }
  .vink.actief .vakje { background: var(--wp-groen); border-color: var(--wp-groen); }
  .vink.actief .vakje::after {
    content: ""; position: absolute; left: 5px; top: 1px; width: 5px; height: 10px;
    border: solid #fff; border-width: 0 2px 2px 0; transform: rotate(45deg);
  }
  .vink-naam { display: block; font-size: 15px; }
  .vink .sub { display: block; margin-top: 2px; }
  .schakelrij { display: flex; justify-content: space-between; align-items: center; gap: 16px; }
  .schakelaar {
    flex: none; width: 52px; height: 32px; border-radius: 16px; border: none; padding: 0;
    background: var(--wp-rand); position: relative; cursor: pointer; transition: background .2s;
  }
  .schakelaar span {
    position: absolute; top: 4px; left: 4px; width: 24px; height: 24px; border-radius: 50%;
    background: #fff; box-shadow: 0 1px 3px rgba(0,0,0,.3); transition: transform .2s;
  }
  .schakelaar.aan { background: var(--wp-groen); }
  .schakelaar.aan span { transform: translateX(20px); }

  .grafiek { width: 100%; overflow: hidden; }
  .grafiek:has(.tipvak) { overflow: visible; }
  .tipvak { position: relative; overflow-x: clip; overflow-y: visible; touch-action: pan-y; }
  .tip {
    position: absolute; z-index: 2; pointer-events: none; white-space: nowrap;
    background: var(--wp-kaart); color: var(--primary-text-color);
    border: 1px solid var(--wp-rand); border-radius: 8px; padding: 6px 10px;
    font-size: 12px; line-height: 1.5; box-shadow: 0 2px 8px rgba(0,0,0,.25);
  }
  .tip .kopregel { font-weight: 500; font-size: 13px; }
  .tip i { display: inline-block; width: 10px; height: 10px; border-radius: 50%; margin-right: 6px; }
  .tip .bron { color: var(--secondary-text-color); }
  .tip .waarde { display: flex; align-items: center; gap: 0; }
  .tip .waarde b { margin-left: auto; padding-left: 14px; font-weight: 500; }
  .tip .totaal { border-top: 1px solid var(--wp-rand); margin-top: 2px; padding-top: 2px; padding-left: 16px; }
  .tip-lijn { position: absolute; width: 0; border-left: 1px dashed var(--secondary-text-color); pointer-events: none; }
  .tip-punt { position: absolute; width: 8px; height: 8px; margin: -5px 0 0 -5px; border-radius: 50%; border: 1px solid var(--wp-kaart); pointer-events: none; }
  .grafiek svg { display: block; }
  .raster-lijn { stroke: var(--wp-rand); stroke-width: 1; }
  .nul-lijn { stroke: var(--secondary-text-color); stroke-width: 1; opacity: .6; }
  .as { font-size: 11px; fill: var(--secondary-text-color); }
  .as-l { text-anchor: end; }
  .as-m { text-anchor: middle; }
  .lijn { fill: none; stroke-width: 2.25; stroke-linejoin: round; }
  .lijn.streep { stroke-width: 1.75; stroke-dasharray: 5 4; }
  .vlak { opacity: .15; stroke: none; }
  .legenda { display: flex; flex-wrap: wrap; gap: 6px 14px; margin-top: 8px; font-size: 12px; color: var(--secondary-text-color); }
  .legenda i { display: inline-block; width: 12px; height: 12px; border-radius: 3px; margin-right: 5px; vertical-align: -2px; }
  .legenda i.lijn { height: 0; border-radius: 0; border-top: 2px solid; background: none; vertical-align: 3px; }
  .legenda i.lijn.streep { border-top-style: dashed; }

  .formulier { display: grid; gap: 12px; margin-top: 12px; }
  .formulier.gedimd { opacity: .55; }
  label { display: grid; gap: 6px; font-size: 13px; color: var(--secondary-text-color); }
  .tijden { display: grid; grid-template-columns: 1fr 1fr; gap: 12px; }
  input[type="time"] {
    padding: 0 12px; border-radius: 8px; border: 1px solid var(--wp-rand);
    background: var(--primary-background-color); color: var(--primary-text-color); font: inherit; font-size: 16px;
    width: 100%; max-width: 100%; min-width: 0; box-sizing: border-box; display: block;
    /* Mobiele browsers geven tijdvelden een eigen breedte en zetten de waarde
       bovenaan: vaste hoogte + regelhoogte centreert, links uitlijnen. */
    -webkit-appearance: none; appearance: none; text-align: left;
    height: 44px; line-height: 42px;
  }
  input[type="time"]::-webkit-date-and-time-value { text-align: left; margin: 0; line-height: 42px; }
  input[type="time"]::-webkit-datetime-edit { padding: 0; line-height: 42px; }
  input[type="range"] { width: 100%; min-height: 32px; accent-color: var(--wp-legionella); }
  output { color: var(--primary-text-color); font-weight: 500; }
  .segment { display: grid; grid-template-columns: 1fr 1fr; border: 1px solid var(--wp-rand); border-radius: 22px; overflow: hidden; }
  .segment.vier { grid-template-columns: repeat(4, 1fr); background: var(--wp-kaart); }
  .segment.drie { grid-template-columns: repeat(3, 1fr); width: 190px; }
  .kop-rij { display: flex; align-items: center; justify-content: space-between; gap: 12px; margin-bottom: 8px; }
  .kop-rij h2 { margin: 0; }
  .segment button { min-height: 40px; border: none; background: transparent; color: var(--primary-text-color); font: inherit; font-size: 14px; cursor: pointer; padding: 0 4px; }
  .segment button.actief { background: var(--wp-groen-vol); color: var(--wp-op-groen); }
  .dagen { display: grid; grid-template-columns: repeat(7, minmax(0, 1fr)); gap: 6px; }
  .dagen button {
    min-height: 40px; padding: 0; border-radius: 20px; border: 1px solid var(--wp-rand);
    background: transparent; color: var(--primary-text-color); font: inherit; font-size: 14px; cursor: pointer;
  }
  .dagen button.actief { background: var(--wp-groen-vol); border-color: var(--wp-groen-vol); color: var(--wp-op-groen); }
  .dagen button:disabled { opacity: .5; }

  .cijfers { display: grid; grid-template-columns: repeat(auto-fit, minmax(160px, 1fr)); gap: 10px 16px; margin: 12px 0 4px; }
  .cijfers dt { font-size: 12px; color: var(--secondary-text-color); }
  .cijfers dd { margin: 2px 0 0; font-size: 18px; font-weight: 500; }
  .cijfers dd.sub { font-size: 12px; font-weight: 400; }
  .gegevens { display: grid; grid-template-columns: auto 1fr; gap: 8px 16px; margin: 0; font-size: 14px; }
  .gegevens dt { color: var(--secondary-text-color); }
  .gegevens dd { margin: 0; text-align: right; }

  /* Installatieschema */
  .schema { width: 100%; height: auto; display: block; margin-top: 4px; }
  .schema text { font-family: inherit; }
  .schema .t-label { font-size: 13px; fill: var(--secondary-text-color); }
  .schema .t-waarde { font-size: 19px; font-weight: 500; fill: var(--primary-text-color); }
  .schema .t-groot { font-size: 26px; font-weight: 500; fill: var(--primary-text-color); }
  .schema .t-sub { font-size: 12px; fill: var(--secondary-text-color); }
  .schema .t-kop { font-size: 14px; font-weight: 500; fill: var(--primary-text-color); }
  .schema .t-muur { font-size: 11px; letter-spacing: .08em; fill: var(--secondary-text-color); }
  .schema .t-leg { font-size: 12px; font-weight: 500; fill: var(--wp-legionella); }
  .schema .t-zon { font-size: 12px; font-weight: 500; fill: color-mix(in srgb, var(--wp-zon) 75%, var(--primary-text-color)); }
  .schema .m { text-anchor: middle; }
  .schema .e { text-anchor: end; }
  .schema .buis { fill: none; stroke: var(--wp-rust); stroke-width: 7; stroke-linecap: round; stroke-linejoin: round; transition: stroke .4s; }
  .schema .buis.warm { stroke: var(--wp-warm); }
  .schema .buis.koud { stroke: var(--wp-water); }
  .schema .buis.slang { stroke-width: 4; }
  .schema .stroom { fill: none; stroke: rgba(255,255,255,.85); stroke-width: 2.5; stroke-linecap: round; stroke-dasharray: 1 15; animation: wp-stroom .9s linear infinite; }
  .schema .stroom.dun { stroke-width: 1.8; }
  @keyframes wp-stroom { to { stroke-dashoffset: -16; } }
  .schema .muur { stroke: var(--secondary-text-color); stroke-width: 1.5; stroke-dasharray: 6 6; opacity: .6; }
  .schema .kast { fill: color-mix(in srgb, var(--secondary-text-color) 8%, var(--wp-kaart)); stroke: var(--wp-rand); stroke-width: 1.5; }
  .schema .badge { fill: var(--wp-kaart); stroke: var(--wp-rand); stroke-width: 1.2; }
  .schema .waaier { fill: none; stroke: var(--secondary-text-color); stroke-width: 1.5; }
  .schema .blad { fill: color-mix(in srgb, var(--secondary-text-color) 30%, transparent); }
  .schema .naaf { fill: var(--secondary-text-color); }
  /* Draaipunt staat inline (transform-origin in viewBox-coördinaten). */
  .schema .draait { animation: wp-draai 1.2s linear infinite; transform-box: view-box; }
  @keyframes wp-draai { to { transform: rotate(360deg); } }
  .schema .condensor { stroke: var(--secondary-text-color); stroke-width: 1; }
  .schema .pomp { fill: var(--wp-kaart); stroke: var(--secondary-text-color); stroke-width: 1.5; }
  .schema .pomp-pijl { fill: var(--wp-rust); }
  .schema .pomp-pijl.aan { fill: var(--wp-warm); }
  .schema .klep { stroke: var(--secondary-text-color); stroke-width: 1.2; fill: var(--wp-rust); }
  .schema .klep.open { fill: var(--wp-warm); }
  .schema .knoop { fill: var(--wp-water); }
  .schema .vat { stroke: var(--secondary-text-color); stroke-width: 1.5; }
  .schema .vat.legionella { stroke: var(--wp-legionella); stroke-width: 2.5; }
  .schema .vat.zon { stroke: var(--wp-zon); stroke-width: 2.5; }
  .schema .vloer { fill: color-mix(in srgb, var(--secondary-text-color) 6%, var(--wp-kaart)); stroke: var(--wp-rand); stroke-width: 1.5; }
  @media (prefers-reduced-motion: reduce) {
    .schema .stroom, .schema .draait { animation: none; }
  }

  @media (min-width: 700px) {
    main { padding: 8px 24px 32px; gap: 16px; }
  }
  @media (max-width: 380px) {
    .tabs button, .segment button { font-size: 13px; }
    .groot { font-size: 24px; }
  }
`;

if (!customElements.get("warmtepomp-panel")) {
  customElements.define("warmtepomp-panel", WarmtepompPanel);
}
