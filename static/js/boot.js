// The start-up screen. It reports what the app has actually found, then the
// interface switches on. Click or press a key to skip it.

import { el, reducedMotion, setVar } from './dom.js';
import { bytes, plural } from './format.js';
import { store } from './store.js';

const SEEN = 'media-downloader.booted';

const pause = (ms) => new Promise((resolve) => { setTimeout(resolve, ms); });

function seen() {
  try {
    const before = sessionStorage.getItem(SEEN);
    sessionStorage.setItem(SEEN, '1');
    return before !== null;
  } catch {
    return false;
  }
}

const REPORT = [
  ['Queue', ({ downloads }) => (downloads.length
    ? `${plural(downloads.length, 'list')}, ${plural(downloads.reduce((n, d) => n + d.done, 0), 'video')} downloaded` : 'empty')],
  ['Engine', ({ engine }) => (engine.version ? `yt-dlp ${engine.version}` : engine.updating ? 'installing yt-dlp' : ['yt-dlp not installed', true])],
  ['Cookies', ({ cookies }) => ({ off: 'none', loaded: plural(cookies.count || 0, 'cookie'), error: ['the file has a problem', true] }[cookies.state])],
  ['Storage', ({ disk }) => (disk ? `${bytes(disk.free)} free` : 'unknown')],
  ['Downloads', ({ stats }) => (stats.held ? ['on hold', true] : 'running')],
];

/** Resolves once the first state is here and the screen has been cleared. */
export async function boot(root) {
  const arrived = store.state ? Promise.resolve() : new Promise((resolve) => {
    const listener = store.on('state', () => { store.off('state', listener); resolve(); });
  });
  const quick = seen() || !store.prefs.boot || reducedMotion();
  let skipped = quick;
  const skip = () => { skipped = true; };
  root.addEventListener('click', skip);
  addEventListener('keydown', skip, { once: true });

  const screen = el('<div><h1>Media Downloader</h1><div class="boot-lines"></div><div class="boot-bar"><i></i></div></div>');
  const [title, lines, bar] = screen.children;
  const row = (name) => {
    const line = el('<p><span></span><i></i><b></b></p>');
    line.firstElementChild.textContent = name;
    lines.append(line);
    return line.lastElementChild;
  };
  const answer = (cell, value) => {
    const [text, bad] = Array.isArray(value) ? value : [value, false];
    cell.textContent = text;
    if (bad) cell.className = 'warn-text';
  };

  if (!quick) root.append(screen);
  const link = row('Link to the app');
  const late = setTimeout(() => {
    root.append(screen);
    answer(link, ['no answer yet, still trying', true]);
  }, quick ? 900 : 3500);
  title.classList.add('typed');
  if (!skipped) await pause(260);
  await arrived;
  clearTimeout(late);
  answer(link, 'ok');
  link.className = '';

  let step = 0;
  for (const [name, read] of REPORT) {
    if (skipped) break;
    step += 1;
    setVar(bar.firstElementChild, '--p', step / REPORT.length);
    const cell = row(name);
    await pause(70);
    answer(cell, read(store.state));
    await pause(85);
  }
  if (!skipped) await pause(280);
  root.classList.add('done');
  if (!quick) await pause(160);
  setTimeout(() => root.remove(), reducedMotion() ? 0 : 560);
}
