// The side panel on the right: one window, five pages.

import { el, flash, parts, setAttr, setText, show } from './dom.js';
import { icon } from './icons.js';
import { sound } from './sound.js';
import { store } from './store.js';
import { EnginePage } from './pages/engine.js';
import { FilesPage } from './pages/files.js';
import { LogPage } from './pages/log.js';
import { ProxyPage } from './pages/proxy.js';
import { SettingsPage } from './pages/settings.js';

export const PAGES = {
  log: { title: 'Log', item: 'log', hint: 'LOG: everything the app and yt-dlp report, as it happens', make: LogPage },
  files: { title: 'Files', item: 'canister', hint: 'FILES: every video of one list, with its state', make: FilesPage },
  engine: { title: 'Engine', item: 'terminal', hint: 'ENGINE: installed programs and their updates', make: EnginePage },
  proxy: { title: 'Proxy', item: 'antenna', hint: 'PROXY: what happens when a site blocks your connection', make: ProxyPage },
  settings: { title: 'Settings', item: 'figure', hint: 'SETTINGS: default download settings, cookies, folders and more', make: SettingsPage },
};

const FRAME = `
<div class="mfd-win win">
  <div class="mfd-screen" data-part="screen"></div>
  <div class="tab"><button class="tab-btn" type="button" data-part="close" aria-label="Close this panel" data-hint="Close this panel">${icon('collapse')}</button><span class="tab-text engraved" data-part="tab"></span></div>
  <i class="cell-lamp strip v"></i>
</div>`;

const built = {};
let p = null;
let shown = null;
const wide = matchMedia('(min-width: 1100px)');

export function installPanel(root) {
  const frame = el(FRAME);
  root.append(frame);
  p = { root, ...parts(frame) };
  p.close.addEventListener('click', closePanel);
  root.addEventListener('keydown', (e) => { if (e.key === 'Escape' && !wide.matches) closePanel(); });
  // On small screens the panel covers the queue, so it starts out closed there.
  if (store.prefs.panel && wide.matches) openPage(store.prefs.page, false);
  else setOpen(false);
}

function setOpen(open) {
  document.documentElement.dataset.panel = open ? 'open' : 'closed';
  store.emit('panel');
}

export const currentPage = () => (document.documentElement.dataset.panel === 'open' ? shown : null);

export function openPage(name, animate = true) {
  const known = PAGES[name] ? name : 'log';
  const page = built[known] ||= new PAGES[known].make();
  if (shown && shown !== known) {
    show(built[shown].node, false);
    built[shown].leave?.();
  }
  if (!page.node.isConnected) p.screen.append(page.node);
  const changed = shown !== known || currentPage() === null;
  shown = known;
  setOpen(true);
  show(page.node, true);
  setText(p.tab, PAGES[known].title);
  setAttr(p.root, 'aria-label', `${PAGES[known].title} panel`);
  page.enter?.();
  if (changed) {
    store.setPref('page', known);
    store.setPref('panel', true);
    if (animate) { flash(p.screen, 'switching', 380); sound.press(); }
    store.emit('panel');
  }
  return page;
}

function closePanel() {
  if (shown) built[shown].leave?.();
  setOpen(false);
  store.setPref('panel', false);
  sound.close();
}

/** Open a page, or close the panel if that page is already showing. */
export function togglePage(name) {
  if (currentPage() === name) closePanel();
  else openPage(name);
}
