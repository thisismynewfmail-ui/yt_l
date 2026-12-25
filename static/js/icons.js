// Every drawing in the UI: small embossed glyphs for buttons, and shaded "items"
// for the inventory and equipment slots. Kept as one inline sprite so gradients work.

const GLYPHS = {
  collapse: '<path d="M12 2v6M9 5l3 3 3-3M12 22v-6M9 19l3-3 3 3M2 12h6M5 9l3 3-3 3M22 12h-6M19 9l-3 3 3 3"/>',
  expand: '<path d="M12 9V3M9 6l3-3 3 3M12 15v6M9 18l3 3 3-3M9 12H3M6 9l-3 3 3 3M15 12h6M18 9l3 3-3 3"/>',
  close: '<path d="M5 5l14 14M19 5L5 19"/>',
  up: '<path d="M5 15l7-7 7 7"/>',
  down: '<path d="M5 9l7 7 7-7"/>',
  left: '<path d="M15 5l-7 7 7 7"/>',
  right: '<path d="M9 5l7 7-7 7"/>',
  plus: '<path d="M12 4v16M4 12h16"/>',
  play: '<path d="M7 4l12 8-12 8z" fill="currentColor"/>',
  pause: '<path d="M7 4h3v16H7zM14 4h3v16h-3z" fill="currentColor" stroke="none"/>',
  stop: '<path d="M6 6h12v12H6z" fill="currentColor"/>',
  now: '<path d="M13 2L5 14h6l-1 8 9-13h-7z" fill="currentColor" stroke-linejoin="round"/>',
  recheck: '<path d="M20 11a8 8 0 0 0-14.5-4M4 13a8 8 0 0 0 14.5 4M5 2.5V7.5h5M19 21.5V16.5h-5"/>',
  files: '<path d="M4 6h2M9 6h11M4 12h2M9 12h11M4 18h2M9 18h11"/>',
  folder: '<path d="M3 6h7l2 3h9v10H3z"/>',
  gear: '<path d="M12 8.5a3.5 3.5 0 1 0 0 7 3.5 3.5 0 0 0 0-7zM12 2.5v3M12 18.5v3M2.5 12h3M18.5 12h3M5.3 5.3l2.1 2.1M16.6 16.6l2.1 2.1M18.7 5.3l-2.1 2.1M7.4 16.6l-2.1 2.1"/>',
  trash: '<path d="M4 7h16M9 7V4h6v3M6 7l1 14h10l1-14M10 11v6M14 11v6"/>',
  search: '<path d="M10.5 4a6.5 6.5 0 1 0 0 13 6.5 6.5 0 0 0 0-13zM15.5 15.5L21 21"/>',
  check: '<path d="M4 13l5 5L20 6"/>',
  reset: '<path d="M4 10h11a5 5 0 0 1 0 10H9M8 5.5L3.5 10 8 14.5"/>',
  copy: '<path d="M8 8h12v13H8zM16 8V3H4v13h4"/>',
  warn: '<path d="M12 3l10 18H2zM12 10v5M12 17.5v1"/>',
  link: '<path d="M10 14a4.5 4.5 0 0 0 6.5.3l3-3a4.6 4.6 0 0 0-6.5-6.5l-1.5 1.5M14 10a4.5 4.5 0 0 0-6.5-.3l-3 3a4.6 4.6 0 0 0 6.5 6.5l1.5-1.5"/>',
  home: '<path d="M3 11l9-8 9 8M6 9.5V20h12V9.5"/>',
  drive: '<path d="M3 13l3-8h12l3 8v6H3zM3 13h18M16.5 16h1"/>',
  hold: '<path d="M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18zM5.7 5.7l12.6 12.6"/>',
  skip: '<path d="M4 5l7 7-7 7M12 5l7 7-7 7M21 5v14"/>',
  crosshair: '<path d="M12 2v7M12 15v7M2 12h7M15 12h7"/>',
  sound: '<path d="M4 9v6h4l5 4V5L8 9zM16.5 8.5a5 5 0 0 1 0 7M19 6a8.5 8.5 0 0 1 0 12"/>',
};

const GRADIENTS = `
  <linearGradient id="gm" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#f4f6fb"/><stop offset=".45" stop-color="#a3a8b5"/><stop offset="1" stop-color="#4b4e58"/></linearGradient>
  <linearGradient id="gmh" x1="0" y1="0" x2="1" y2="0"><stop offset="0" stop-color="#5d606b"/><stop offset=".3" stop-color="#f0f2f7"/><stop offset=".62" stop-color="#a7abb7"/><stop offset="1" stop-color="#42454e"/></linearGradient>
  <linearGradient id="gd" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#5a5d68"/><stop offset="1" stop-color="#1b1d22"/></linearGradient>
  <linearGradient id="gv" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#8a90e6"/><stop offset=".5" stop-color="#4a4fa3"/><stop offset="1" stop-color="#23254f"/></linearGradient>
  <linearGradient id="gt" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#5ff0cb"/><stop offset=".5" stop-color="#12936f"/><stop offset="1" stop-color="#05402f"/></linearGradient>
  <linearGradient id="gr" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#ff8a80"/><stop offset=".5" stop-color="#b3202e"/><stop offset="1" stop-color="#4c0a13"/></linearGradient>
  <linearGradient id="ga" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#ffe39a"/><stop offset=".45" stop-color="#d8952a"/><stop offset="1" stop-color="#6b3d0c"/></linearGradient>
  <linearGradient id="gah" x1="0" y1="0" x2="1" y2="0"><stop offset="0" stop-color="#7a4a10"/><stop offset=".35" stop-color="#ffd67a"/><stop offset="1" stop-color="#8a5613"/></linearGradient>
  <linearGradient id="gb" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#9fdcff"/><stop offset=".5" stop-color="#2f7fd0"/><stop offset="1" stop-color="#0d2f66"/></linearGradient>
  <radialGradient id="gg" cx=".4" cy=".35" r=".75"><stop offset="0" stop-color="#fff4c8"/><stop offset=".4" stop-color="#e0b04a"/><stop offset="1" stop-color="#6d4510"/></radialGradient>
  <radialGradient id="gk" cx=".38" cy=".3" r=".9"><stop offset="0" stop-color="#4a4e57"/><stop offset=".5" stop-color="#121417"/><stop offset="1" stop-color="#000"/></radialGradient>
  <radialGradient id="ge" cx=".5" cy=".5" r=".6"><stop offset="0" stop-color="#d9ffe9"/><stop offset=".4" stop-color="#2bff77"/><stop offset="1" stop-color="#0a7a2c"/></radialGradient>`;

// 48 x 48 unless noted. Strokes stay thin so the shapes read as objects, not icons.
const ITEMS = {
  // audio log: violet recorder with a gold disc
  log: `<g transform="rotate(24 24 24)"><circle cx="13" cy="25" r="11" fill="url(#gg)"/><circle cx="13" cy="25" r="3" fill="#3a2608"/>
    <path d="M13 9h22l4 4v22l-4 4H13z" fill="url(#gv)" stroke="#15162f"/><path d="M15 11h19l3 3" fill="none" stroke="#c3c7ff" stroke-width="1.2" opacity=".8"/>
    <rect x="19" y="15" width="14" height="13" rx="1" fill="#0a0a12"/><path d="M22 25v-7h3.5v4.5H30V18" fill="none" stroke="#ff3b46" stroke-width="2"/>
    <path d="M20 32h12v4H20z" fill="url(#gm)"/><path d="M36 17l5 2v10l-5 2z" fill="url(#gd)"/></g>`,
  terminal: `<path d="M13 5h17l4 3v32l-4 4H13l-3-4V8z" fill="url(#gd)" stroke="#0b0c0f"/><rect x="13" y="9" width="14" height="17" fill="#071a3c"/>
    <rect x="13" y="9" width="14" height="17" fill="url(#gb)" opacity=".7"/><path d="M20 12c-3 0-3.6 3-3 5.5.4 1.9 1.6 3.5 3 3.5s2.6-1.6 3-3.5C23.6 15 23 12 20 12z" fill="#e8f6ff"/><path d="M15 26c.6-3 2.6-4 5-4s4.4 1 5 4z" fill="#bfe4ff"/>
    <path d="M13 12h14M13 16h14M13 20h14M13 24h14" stroke="#04122b" stroke-width=".8" opacity=".6"/><rect x="29" y="11" width="6" height="21" rx="2" fill="url(#gm)"/><rect x="30.8" y="13" width="2.4" height="10" rx="1" fill="url(#ge)"/>
    <path d="M13 30h13M13 33h9M13 36h13" stroke="#8d92a0" stroke-width="1.6"/><path d="M12 44l4-4h12l4 4z" fill="#16181c"/>`,
  figure: `<g fill="url(#gm)" stroke="#23252b" stroke-width=".7"><path d="M24 4.5c-3.6 0-5.2 2.5-5 5.7.2 3 2 6 5 6s4.8-3 5-6c.2-3.2-1.4-5.7-5-5.7z"/><path d="M21 16.5h6v2.5h-6z"/>
    <path d="M13 20.5l8-2 3 2.5 3-2.5 8 2 3 6-4 2-3 1.5v5l1 9H16l1-9v-5L14 28.5l-4-2z"/><path d="M9.5 27.5l4 2-1.5 8 1 6H8l-1-7zM38.5 27.5l-4 2 1.5 8-1 6h5l1-7z"/></g>
    <path d="M21.2 9.5h2M24.8 9.5h2" stroke="#15161a" stroke-width="1.7"/><path d="M17 25l7 2.5 7-2.5M18 32h12M19 36h10M24 27.5V44" stroke="#3b3e47" fill="none" stroke-width="1.1"/>
    <path d="M4 6h7v9H4z" fill="none" stroke="#6c707c"/><path d="M38 6h6M38 9h4M38 12h6M38 15h4" stroke="#6c707c"/>`,
  // counters: white canister, cyber module
  canister: `<path d="M13 6c0-2 14-2 14 0v36c0 2-14 2-14 0z" fill="url(#gmh)" stroke="#2b2d33"/><path d="M13 6c0-2 14-2 14 0v5H13zM13 37h14v5c0 2-14 2-14 0z" fill="#355c50"/><path d="M13 6c0-2 14-2 14 0v5H13zM13 37h14v5c0 2-14 2-14 0z" fill="url(#gmh)" opacity=".28"/>
    <rect x="15" y="15" width="3" height="7" fill="#0c0d10"/><rect x="15" y="25" width="10" height="6" fill="#0c0d10"/><path d="M16.5 28.5h3" stroke="#e8d27a" stroke-width="1.6"/><circle cx="23" cy="18" r="2" fill="#777b87"/>
    <path d="M28 10l8 1.5v27L28 41z" fill="url(#gm)" stroke="#2b2d33"/><path d="M30 14l4 .8v20l-4 1z" fill="#0b0c0f"/><path d="M31 24v8" stroke="#1f7a4e" stroke-width="1.6"/>`,
  module: `<g transform="rotate(36 24 24)"><path d="M16 3h16l5 7v20l-5 6H16l-5-6V10z" fill="url(#gm)" stroke="#2b2d33"/><ellipse cx="24" cy="12.5" rx="8" ry="6.5" fill="url(#gk)"/><ellipse cx="24" cy="26" rx="8.5" ry="7" fill="url(#gk)"/>
    <path d="M20 12.5h8M22 9.5l4 6M20.5 25h7M19.5 27.5h9" stroke="#31e04f" stroke-width="1.5"/><rect x="21" y="18" width="6" height="2.4" fill="#2f3fd6"/><path d="M15 36h7v8h-7zM26 36h7v8h-7z" fill="#c98d5c" stroke="#5a3a20" stroke-width=".7"/><path d="M15 36h7v3h-7zM26 36h7v3h-7z" fill="#2f6b4c"/></g>`,
  // equipment
  wrench: `<path d="M9 2c-5 1-7.5 5-7 9.5C2.4 15 4.5 17.5 7 19l1 5h8l1-5c3-2 4.8-5 4.8-8.3C21.8 7 20 4.5 17 3l-1.5 7-3.7 1.5L8.5 9z" fill="url(#ga)" stroke="#3b1f08"/><path d="M9 2L8.5 9l3.3 2.5 3.7-1.5L17 3l1.2.8-1.2 8-5.2 2.4L6.8 11l.6-8.3z" fill="#7c2f17"/><circle cx="12" cy="17.5" r="3" fill="url(#gm)" stroke="#2b1708"/>
    <path d="M8.5 23h7v46h-7z" fill="url(#gah)" stroke="#3b1f08" stroke-width=".8"/><rect x="10.8" y="38" width="2.6" height="13" rx="1.3" fill="url(#ge)"/><path d="M7.5 68h9l1 24-2 3h-7l-2-3z" fill="url(#gmh)" stroke="#1b1c20"/><path d="M7.2 74h9.6M7 79h10M6.9 84h10.2" stroke="#34363e"/><circle cx="14.6" cy="71" r="1.4" fill="#ff3f3f"/>`,
  splicer: `<g><circle cx="17" cy="17" r="14" fill="url(#gm)" stroke="#23252b"/><circle cx="17" cy="17" r="10.5" fill="#17191d"/><g fill="url(#gm)"><circle cx="17" cy="10.5" r="3"/><circle cx="23.2" cy="15" r="3"/><circle cx="20.8" cy="22.3" r="3"/><circle cx="13.2" cy="22.3" r="3"/><circle cx="10.8" cy="15" r="3"/></g><circle cx="17" cy="17" r="2" fill="#c8ccd6"/>
    <path d="M26 24h17l3 3v14l-3 4H20l-3-4v-8z" fill="url(#gt)" stroke="#03261d"/><path d="M21 34h22M21 38h22" stroke="#052e23" stroke-width="1.6"/><rect x="29" y="27.5" width="12" height="3.4" fill="#06120e"/><path d="M30 29.2h7" stroke="#2bff77" stroke-width="1.3"/><path d="M20 41h23v2H20z" fill="#0a5c46"/></g>`,
  implant: `<path d="M19 3v10M27 2v11" stroke="url(#gm)" stroke-width="2.6"/><path d="M10 15l15-4 13 5v20l-14 9-14-7z" fill="#0b6b50" stroke="#03261d"/><path d="M10 15l15-4 13 5-14 6z" fill="#5ff0cb"/><path d="M24 22l14-6v20l-14 9z" fill="#0a4a38"/><path d="M13 21l8 3.5M13 26l8 3.5M13 31l8 3.5" stroke="#2fd6a6" stroke-width="1.5"/><circle cx="31" cy="29" r="3.2" fill="url(#ge)"/>`,
  coil: `<path d="M7 14h34v22H7z" fill="url(#gd)" stroke="#0b0c0f"/><path d="M10.3 9h3.4v30h-3.4z" fill="url(#gt)"/><path d="M18.3 9h3.4v30h-3.4z" fill="url(#gb)"/><path d="M26.3 9h3.4v30h-3.4z" fill="url(#ga)"/><path d="M34.3 9h3.4v30h-3.4z" fill="url(#gr)"/><path d="M8 8h32v5H8zM8 35h32v5H8z" fill="url(#gm)" stroke="#23252b"/>`,
  hypo: `<g transform="rotate(38 24 24)"><path d="M23 2h2v8h-2z" fill="#dfe3ea"/><path d="M19 10h10v5H19z" fill="url(#gm)"/><path d="M17 15h14v19H17z" fill="#0d2a24" stroke="#8d92a0"/><path d="M18.5 20h11v13h-11z" fill="url(#gt)"/><path d="M20 21v11" stroke="#d5fff2" stroke-width="1.3" opacity=".7"/><path d="M15 34h18v4H15zM22 38h4v5h-4zM18 43h12v3H18z" fill="url(#gm)" stroke="#23252b" stroke-width=".6"/></g>`,
  card: `<g transform="rotate(-9 24 24)"><path d="M5 12h34l4 4v20H5z" fill="url(#gm)" stroke="#1b1c20"/><path d="M5 12h34l4 4H5z" fill="#d23c2d"/><rect x="8.5" y="19" width="11" height="13" fill="#1b2430"/><circle cx="14" cy="23.5" r="2.5" fill="#cfd6e2"/><path d="M9.5 32c.4-4 2.5-5 4.5-5s4.1 1 4.5 5z" fill="#cfd6e2"/><path d="M23 21h15M23 25h11M23 29h13" stroke="#2c2f37" stroke-width="1.7"/><rect x="34" y="30" width="6" height="4" fill="url(#ga)"/></g>`,
  antenna: `<path d="M22 26h4l5 19H17z" fill="url(#gd)" stroke="#0b0c0f"/><path d="M7 9c0 13 9 21 22 20z" fill="url(#gm)" stroke="#23252b"/><path d="M7 9c6 1 19 12 22 20" fill="none" stroke="#2c2f37" stroke-width="1.3"/><path d="M18 19l11-10" stroke="#c8ccd6" stroke-width="2"/><circle cx="30" cy="8" r="3" fill="url(#ge)"/><path d="M35 5c3 2.5 3.5 6 2 9.5M39.5 2.5c5 4 5.5 10 3 15" fill="none" stroke="#2bff77" stroke-width="1.6" opacity=".8"/>`,
  // archived videos: four kinds of data media, tinted per video
  tape: `<path d="M5 13h38v23l-3 3H8l-3-3z" fill="url(#gd)" stroke="#0b0c0f"/><path d="M8 15h32v11H8z" fill="var(--tint,#4a4fa3)"/><path d="M8 15h32v4H8z" fill="#fff" opacity=".28"/><path d="M11 22h16" stroke="#0b0c0f" stroke-width="1.5" opacity=".6"/><circle cx="16" cy="32" r="4" fill="url(#gm)"/><circle cx="32" cy="32" r="4" fill="url(#gm)"/><circle cx="16" cy="32" r="1.5" fill="#0b0c0f"/><circle cx="32" cy="32" r="1.5" fill="#0b0c0f"/><path d="M20 32h8" stroke="#0b0c0f" stroke-width="3"/>`,
  cart: `<path d="M12 4h20l5 5v32l-3 3H12l-3-3V7z" fill="var(--tint,#12936f)" stroke="#0b0c0f"/><path d="M12 4h20l5 5v32l-3 3H12l-3-3V7z" fill="url(#gm)" opacity=".25"/><path d="M14 9h15v14H14z" fill="#0b0c0f"/><path d="M16 19l3-5 3 3 2-3 3 5" fill="none" stroke="#2bff77" stroke-width="1.5"/><path d="M13 28h20M13 32h20" stroke="#0b0c0f" stroke-width="1.8" opacity=".7"/><path d="M14 38h4v6h-4zM21 38h4v6h-4zM28 38h4v6h-4z" fill="url(#ga)"/>`,
  disc: `<circle cx="24" cy="24" r="19" fill="url(#gg)" stroke="#3b2608"/><circle cx="24" cy="24" r="19" fill="var(--tint,#d8952a)" opacity=".42"/><path d="M24 5a19 19 0 0 1 16 9L27 22.5zM24 43a19 19 0 0 1-16-9l13-8.5z" fill="#fff" opacity=".34"/><circle cx="24" cy="24" r="7" fill="url(#gd)"/><circle cx="24" cy="24" r="2.6" fill="#000"/>`,
  chip: `<path d="M12 12h24v24H12z" fill="url(#gd)" stroke="#0b0c0f"/><path d="M15.5 15.5h17v17h-17z" fill="var(--tint,#2f7fd0)"/><path d="M15.5 15.5h17l-17 17z" fill="#fff" opacity=".2"/><path d="M20 24h8M24 20v8" stroke="#0b0c0f" stroke-width="2.2"/><path d="M16 5v7M24 5v7M32 5v7M16 36v7M24 36v7M32 36v7M5 16h7M5 24h7M5 32h7M36 16h7M36 24h7M36 32h7" stroke="#d6b160" stroke-width="2.2"/>`,
};
const BOXES = { wrench: '0 0 24 96' };

export function installSprite() {
  const symbol = (id, box, body, attrs = '') => `<symbol id="${id}" viewBox="${box}"${attrs}>${body}</symbol>`;
  const holder = document.createElement('div');
  holder.setAttribute('aria-hidden', 'true');
  holder.style.cssText = 'position:absolute;width:0;height:0;overflow:hidden';
  holder.innerHTML = `<svg width="0" height="0"><defs>${GRADIENTS}</defs>` +
    Object.entries(GLYPHS).map(([name, body]) => symbol(`g-${name}`, '0 0 24 24',
      `<g fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="square">${body}</g>`)).join('') +
    Object.entries(ITEMS).map(([name, body]) => symbol(`i-${name}`, BOXES[name] || '0 0 48 48', body)).join('') + '</svg>';
  document.body.prepend(holder);
}

/** SVG markup for a glyph ("up") or an item ("i:card"). */
export function icon(name, className = '') {
  const id = name.startsWith('i:') ? `i-${name.slice(2)}` : `g-${name}`;
  return `<svg class="ico ${className}" aria-hidden="true" focusable="false"><use href="#${id}"/></svg>`;
}

// ---- which item a video looks like ---------------------------------------------
const MEDIA = ['tape', 'cart', 'disc', 'chip'];
const TINTS = ['#4a4fa3', '#12936f', '#d8952a', '#2f7fd0', '#a8324a', '#7a4fb0', '#8c919e', '#c0632a'];

/** A video always looks the same, whatever list or page it is shown on. */
export function mediaItem(key) {
  let hash = 2166136261;
  for (const c of String(key)) hash = Math.imul(hash ^ c.codePointAt(0), 16777619);
  hash = Math.imul(hash ^ (hash >>> 15), 2246822507) >>> 0;
  return { item: `i:${MEDIA[hash % MEDIA.length]}`, tint: TINTS[(hash >>> 8) % TINTS.length] };
}
