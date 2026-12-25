// Puts the page together.

import { recheckAll, setHeld, updateEngine } from './actions.js';
import { boot } from './boot.js';
import { openAddList } from './dialogs/add-list.js';
import { dialogOpen } from './dialogs/dialog.js';
import { openHelp } from './dialogs/help.js';
import { openMap } from './dialogs/map.js';
import { Ammo, Bio, Equip, installReticle } from './docks.js';
import { el, setText, show } from './dom.js';
import { installSprite } from './icons.js';
import { Inventory } from './inventory.js';
import { installHints, say } from './messages.js';
import { installPanel, PAGES, togglePage } from './panel.js';
import { Queue } from './queue.js';
import { Scene } from './scene.js';
import { sound } from './sound.js';
import { store } from './store.js';

const at = (id) => document.getElementById(id);
const root = document.documentElement;

function applyPrefs() {
  root.style.setProperty('--scale', Math.min(Math.max(Number(store.prefs.scale) || 100, 70), 200) / 100);
  root.dataset.motion = store.prefs.motion ? 'on' : 'off';
  dispatchEvent(new Event('resize')); // everything measured in rem has a new size
}

installSprite();
applyPrefs();
store.on('prefs', (name) => { if (name === 'scale' || name === 'motion') applyPrefs(); });

const queue = new Queue(at('queue'));
const inventory = new Inventory(at('inventory'));
new Equip(at('equip'));
new Bio(at('bio'));
new Ammo(at('ammo'));
installReticle(at('reticle'));
installPanel(at('mfd'));
installHints();
const scene = new Scene(at('scene'));

// ---- a video was saved: rush forward ---------------------------------------------------
let saved = null;
store.on('state', () => {
  const { files } = store.state.stats;
  if (saved !== null && files > saved) scene.boost();
  saved = files;
});

// ---- the connection to the app -----------------------------------------------------------
const lost = at('link-lost');
lost.append(el('<strong>Link lost</strong>'), el('<p></p>'));
let losing = 0;
store.on('link', (up) => {
  clearTimeout(losing);
  if (up) {
    if (root.dataset.link === 'lost') say('Link to the app restored', 'success');
    delete root.dataset.link;
    show(lost, false);
    return;
  }
  losing = setTimeout(() => {
    if (at('boot')) return;     // the start-up screen reports this itself
    root.dataset.link = 'lost';
    setText(lost.lastElementChild, 'The app is not answering. Is it still running? Trying again ...');
    show(lost, true);
    sound.bad();
  }, 1500);
});
store.on('trouble', (message) => say(message, 'error'));

// ---- keyboard ---------------------------------------------------------------------------------
const pages = Object.keys(PAGES);
const KEYS = {
  n: openAddList,
  h: () => setHeld(!store.state.stats.held),
  c: () => recheckAll(),
  u: () => updateEngine(),
  m: openMap,
  '?': openHelp,
  '/': () => queue.focusFind(),
  '[': () => inventory.turn(-1),
  ']': () => inventory.turn(1),
  ...Object.fromEntries(pages.map((name, i) => [String(i + 1), () => togglePage(name)])),
};
addEventListener('keydown', (e) => {
  const altGraph = e.getModifierState?.('AltGraph'); // needed for [ and ] on some keyboards
  if (e.metaKey || ((e.ctrlKey || e.altKey) && !altGraph) || e.repeat || e.isComposing) return;
  if (at('hud').inert || dialogOpen() || e.target.closest?.('input, textarea, select')) return;
  const run = KEYS[e.key.toLowerCase()];
  if (!run) return;
  e.preventDefault();
  run();
});

store.connect();
await boot(at('boot'));
at('hud').inert = false;
