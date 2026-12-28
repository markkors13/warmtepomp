// Achtergrond van het paneel Warmtepomp: De buitenunit in de sneeuw, met een warm verlicht raam ernaast.
// Een getekende afbeelding (SVG) achter de kop en de tabbladen, die onderaan
// overloopt in de achtergrondkleur. Schuift mee met de inhoud.

const VOORVOEGSEL = "wp";
// Vanaf deze x staat het onderwerp; op een smal scherm is alleen dat deel te zien.
const FOCUS = 545;
const LICHT = {base:'#e8eff4',sky:['#9fc4dc','#cfe2ee','#f1f6f9']};
const DONKER = {base:'#0d151d',sky:['#0b1826','#1b3a52','#3f6780']};

// De tekening is 1180 breed; de grond (y = 300) komt vlak boven de eerste kaart.
const BREEDTE = 1180;
const GROND = 300;
// Hoogte van de tekening die onder de tabbladen zichtbaar blijft.
const ZICHTBAAR = 240;

// -- tekenhulpjes -----------------------------------------------------------

const rep=(n,f)=>Array.from({length:n},(_,i)=>f(i)).join('');
const seed=(i,m)=>((i*7919+i*i*131)%m);
const grad=(id,a,b,c)=>`<linearGradient id="${id}" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="${a}"></stop>${c?`<stop offset=".6" stop-color="${b}"></stop>`:''}<stop offset="1" stop-color="${c||b}"></stop></linearGradient>`;
const R=(x,y,w,h,f,r=0,e='')=>`<rect x="${x}" y="${y}" width="${w}" height="${h}" rx="${r}" fill="${f}" ${e}></rect>`;
const P=(d,f,e='')=>`<path d="${d}" fill="${f}" ${e}></path>`;
const L=(d,s,w=2,e='')=>`<path d="${d}" fill="none" stroke="${s}" stroke-width="${w}" stroke-linecap="round" stroke-linejoin="round" ${e}></path>`;
const C=(x,y,r,f,e='')=>`<circle cx="${x}" cy="${y}" r="${r}" fill="${f}" ${e}></circle>`;
const E=(x,y,a,b,f,e='')=>`<ellipse cx="${x}" cy="${y}" rx="${a}" ry="${b}" fill="${f}" ${e}></ellipse>`;
const dennen=(xs,y,c)=>xs.map(([x,h])=>P(`M${x} ${y-h}L${x+h*.2} ${y-h*.55}L${x+h*.11} ${y-h*.55}L${x+h*.28} ${y-h*.2}L${x+h*.14} ${y-h*.2}L${x+h*.33} ${y}L${x-h*.33} ${y}L${x-h*.14} ${y-h*.2}L${x-h*.28} ${y-h*.2}L${x-h*.11} ${y-h*.55}L${x-h*.2} ${y-h*.55}Z`,c)).join('');
const fan=(x,y,d)=>C(x,y,33,d?'#11181b':'#20292d')+rep(5,i=>`<path d="M${x} ${y}C${x+6} ${y-14} ${x+18} ${y-24} ${x+8} ${y-29}C${x-4} ${y-30} ${x-7} ${y-14} ${x} ${y}Z" fill="${d?'#54656d':'#7d8d94'}" transform="rotate(${i*72} ${x} ${y})"></path>`)+C(x,y,6,'#cfd8dc')+[14,22,31].map(r=>`<circle cx="${x}" cy="${y}" r="${r}" fill="none" stroke="${d?'#7a8b93':'#a9b7bd'}" stroke-width="1"></circle>`).join('');

// -- tekening (d: donker) ---------------------------------------------------

function teken(d) {const sn=d?'#a9c3d2':'#ffffff';return dennen([[60,130],[130,90],[205,150],[300,100],[380,130],[455,84]],262,d?'#122a38':'#7fa3b5')
 +dennen([[60,64],[205,72],[380,62]],196,d?'#6f93a6':'#f4f9fb')
 +rep(46,i=>C(8+seed(i+5,764),20+seed(i+2,230),i%3?2:3.2,'#fff','opacity=".8"'))
 +P('M840 300V70L1350 -230V300Z',d?'#74392f':'#a9513f')+rep(11,r=>L(`M840 ${84+r*18}H1190`,d?'#642f27':'#964434',1.4))
 +P('M815 84L1355 -243V-268L800 70Z',sn)
 +R(930,112,170,112,d?'#c9cbd0':'#fbfbf8',4)+R(938,120,154,96,'#ffc56e',2)+R(938,120,154,96,'#ff9a4d',2,'opacity=".35"')+R(1012,120,6,96,d?'#c9cbd0':'#fbfbf8')
 +[0,1,2,3,4,5].map(i=>R(948+i*9,176,6,34,'#fff3e0',2)).join('')+R(922,222,186,9,sn,4)
 +C(1050,160,9,'#8a4a2c')+P('M1036 216C1034 180 1040 170 1050 170S1066 180 1064 216Z','#8a4a2c')
 +P('M-10 262C200 246 420 258 640 262S1000 268 1190 262V540H-10Z',d?'#33505f':'#f3f8fb')
 +E(740,272,86,9,'#000','opacity=".18"')+R(684,258,20,12,'#4a565c',2)+R(776,258,20,12,'#4a565c',2)
 +R(672,98,136,162,d?'#c6d0d5':'#f2f5f6',9)+R(672,98,14,162,d?'#8f9ca3':'#c8d1d6',7)+R(692,106,92,146,d?'#2a353b':'#4b585e',6)+fan(738,143,d)+fan(738,215,d)+R(789,232,13,6,'#2fb46e',3)
 +P('M668 102C668 86 690 88 700 86S770 82 790 87S812 92 812 102Z',sn)
 +L('M808 238H842',d?'#e8604c':'#d9503d',5)+L('M808 224H842','#4a90e2',5)
 +[0,1,2].map(i=>L(`M${640-i*24} ${150}c-10 12 10 24 0 36s10 24 0 36`,d?'#8fd0ee':'#4a90c2',4,`opacity="${.9-i*.25}"`)).join('')}

function svg(donker) {
  const { base, sky } = donker ? DONKER : LICHT;
  // Randen: een strookje van de buitenkant uitgerekt, voor brede schermen.
  const rand = (id, x, naar) =>
    `<clipPath id="${id}"><rect x="${x}" y="-600" width="2" height="1400"></rect></clipPath>
     <g transform="translate(${naar} 0) scale(600 1)"><g clip-path="url(#${id})"><use href="#scene"></use></g></g>`;
  return `<svg aria-hidden="true" preserveAspectRatio="none">
    <defs>${grad("lucht", ...sky)}<linearGradient id="weg" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="${base}" stop-opacity="0"></stop><stop offset="1" stop-color="${base}"></stop></linearGradient></defs>
    ${rand("links", 0, -1199)}${rand("rechts", BREEDTE - 2, BREEDTE - 1 - (BREEDTE - 2) * 600)}
    <mask id="midden" maskUnits="userSpaceOnUse" x="-1" y="-600" width="${BREEDTE + 2}" height="1400"><rect x="-0.5" y="-600" width="${BREEDTE + 1}" height="1400" fill="#fff"></rect></mask>
    <g mask="url(#midden)"><g id="scene">${R(-10, -600, 1200, 540, sky[0])}${R(-10, -61, 1200, 371, "url(#lucht)")}${teken(donker)}
      ${R(-10, GROND, 1200, 170, "url(#weg)")}${R(-10, 469, 1200, 331, base)}</g></g>
  </svg>`
    // Eigen voorvoegsel, zodat de id's niet botsen met die van het paneel.
    .replace(/id="/g, 'id="ag-').replace(/url\(#/g, "url(#ag-").replace(/href="#/g, 'href="#ag-');
}

const CSS = `
  :host { position: relative; background: var(--ag-basis); }
  .achtergrond { position: absolute; top: 0; left: 0; right: 0; bottom: 0; overflow: hidden; pointer-events: none; }
  .achtergrond svg { display: block; will-change: transform, opacity; }
  .kop, .tabs, .scroll { position: relative; }
  .kop { background: none; color: var(--primary-text-color); }
  .titel { font-weight: 500; }
  .tabs { background: none; border-bottom: none; }
  .tabs button, .kaart, .tegel { background: color-mix(in srgb, var(--${VOORVOEGSEL}-kaart) 94%, transparent); }
  main { padding-top: var(--ag-ruimte); }
  /* Staat op de tekening in plaats van op een kaart. */
  main > .tussenkop:first-child { color: var(--primary-text-color); }
`;

export class Achtergrond {
  // paneel: het paneel zelf, met kop, tabbladen en .scroll al in de shadow root.
  constructor(paneel) {
    this._paneel = paneel;
    const root = paneel.shadowRoot;
    this._scroll = root.querySelector(".scroll");
    const stijl = document.createElement("style");
    stijl.textContent = CSS;
    this._vak = document.createElement("div");
    this._vak.className = "achtergrond";
    root.querySelector(".kop").before(stijl, this._vak);
    this._scroll.addEventListener("scroll", () => this._schuif(), { passive: true });
    new ResizeObserver(() => this._maat()).observe(this._scroll);
  }

  zetDonker(donker) {
    if (donker === this._donker) return;
    this._donker = donker;
    this._paneel.style.setProperty("--ag-basis", (donker ? DONKER : LICHT).base);
    this._vak.innerHTML = svg(donker);
    this._svg = this._vak.firstElementChild;
    this._maat();
  }

  _maat() {
    const breedte = this._vak.clientWidth;
    const hoogte = this._vak.clientHeight;
    if (!this._svg || !breedte || !hoogte) return;
    // Telefoon: 540 van de 1180 in beeld. Heel breed: iets groter. Laag scherm
    // (telefoon liggend): kleiner, zodat de kaarten in beeld blijven.
    const schaal = Math.min(
      breedte < 540 ? breedte / 540 : Math.min(1.25, Math.max(1, breedte / 1400)),
      Math.max(0.4, hoogte / 750),
    );
    const beeld = breedte / schaal;
    const links = beeld >= BREEDTE
      ? (BREEDTE - beeld) / 2
      : FOCUS * Math.min(1, (BREEDTE - beeld) / (BREEDTE - 540));
    const ruimte = Math.round(ZICHTBAAR * schaal);
    this._ruimte = ruimte;
    const grond = this._scroll.offsetTop + ruimte - 4 * schaal;
    const totaal = grond + 170 * schaal;
    this._svg.setAttribute("width", breedte);
    this._svg.setAttribute("height", totaal);
    this._svg.setAttribute("viewBox", `${links} ${GROND - grond / schaal} ${beeld} ${totaal / schaal}`);
    this._paneel.style.setProperty("--ag-ruimte", `${ruimte}px`);
    this._schuif();
  }

  _schuif() {
    if (!this._svg) return;
    const y = Math.max(0, this._scroll.scrollTop);
    this._svg.style.transform = `translateY(${-y}px)`;
    // Vervaagt onderweg, zodat de titel en losse tekst leesbaar blijven.
    this._svg.style.opacity = Math.max(0, 1 - y / (0.6 * this._ruimte)).toFixed(3);
  }
}
