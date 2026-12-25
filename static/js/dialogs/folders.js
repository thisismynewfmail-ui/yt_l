// A folder browser for the computer the app runs on.

import { api } from '../api.js';
import { el, flash, parts, setAttr, setText } from '../dom.js';
import { bytes } from '../format.js';
import { icon } from '../icons.js';
import { sound } from '../sound.js';
import { openDialog } from './dialog.js';

const BODY = `
<form class="folders" novalidate>
  <div class="with-btn"><label class="sr" for="folder-path">Folder</label>
    <input class="field" id="folder-path" data-part="path" spellcheck="false" autocomplete="off" data-hint="Type or paste a path and press Enter to go there">
    <button class="btn" type="submit" data-part="go">Go</button></div>
  <div class="row" data-part="places"></div>
  <ul class="folder-list" data-part="list" aria-label="Folders"></ul>
  <span class="field-error" data-part="error" role="alert"></span>
  <div class="with-btn"><input class="field" data-part="newName" placeholder="New folder name" aria-label="New folder name" autocomplete="off" maxlength="120">
    <button class="btn" type="button" data-part="make">${icon('plus')}Create folder</button></div>
  <div class="row end"><span class="hint grow" data-part="free"></span>
    <button class="btn" type="button" data-part="cancel">Cancel</button>
    <button class="key" type="button" data-part="use">Use this folder</button></div>
</form>`;

/** Let the user pick a folder. Resolves to its path, or null if cancelled. */
export async function pickFolder(start = '') {
  const body = el(BODY);
  const p = parts(body);
  const dialog = openDialog({ title: 'Folder', body });
  let here = null;

  const open = async (path) => {
    setText(p.error, '');
    try {
      const info = await api.get(`/folders?path=${encodeURIComponent(path || '')}`);
      here = info;
      p.path.value = info.path;
      draw(info);
      return true;
    } catch (error) {
      setText(p.error, error.message);
      flash(body, 'shake', 400);
      sound.bad();
      return false;
    }
  };

  const draw = (info) => {
    const place = (name, path, glyph, hint) => {
      const button = el(`<button class="btn" type="button">${icon(glyph)}<span></span></button>`);
      button.lastElementChild.textContent = name;
      setAttr(button, 'data-hint', hint);
      button.addEventListener('click', () => open(path));
      return button;
    };
    p.places.replaceChildren(
      ...(info.parent ? [place('Up', info.parent, 'up', 'Go to the folder above')] : []),
      place('Default', info.default, 'folder', 'The download folder from SETTINGS'),
      place('Home', info.home, 'home', 'Your home folder'),
      ...info.drives.map((drive) => place(drive.replace('\\', ''), drive, 'drive', `Drive ${drive}`)),
    );
    p.list.replaceChildren(...info.folders.map((name) => {
      const item = el(`<li><button type="button">${icon('folder')}<span></span></button></li>`);
      item.querySelector('span').textContent = name;
      item.firstElementChild.addEventListener('click', () => open(info.path.endsWith(info.separator) ? info.path + name : info.path + info.separator + name));
      return item;
    }));
    if (!info.folders.length) p.list.append(el('<li class="hint">No folders in here</li>'));
    p.list.scrollTop = 0;
    setText(p.free, info.writable ? (info.free === null ? '' : `${bytes(info.free)} free`) : 'You can not write in this folder');
    setAttr(p.free, 'class', `grow ${info.writable ? 'hint' : 'bad-text'}`);
    p.use.disabled = !info.writable;
    setAttr(p.use, 'data-hint', `Use ${info.path}`);
  };

  body.addEventListener('submit', (e) => { e.preventDefault(); open(p.path.value); });
  p.make.addEventListener('click', async () => {
    if (!p.newName.value.trim() || !here) { p.newName.focus(); return; }
    try {
      const { path } = await api.post('/folders', { path: here.path, name: p.newName.value });
      p.newName.value = '';
      await open(path);
    } catch (error) {
      setText(p.error, error.message);
      flash(body, 'shake', 400);
    }
  });
  p.newName.addEventListener('keydown', (e) => { if (e.key === 'Enter') { e.preventDefault(); p.make.click(); } });
  // Up and down move through the list like in a file manager.
  p.list.addEventListener('keydown', (e) => {
    const step = { ArrowDown: 1, ArrowUp: -1 }[e.key];
    if (!step) return;
    e.preventDefault();
    const items = [...p.list.querySelectorAll('button')];
    items[Math.min(Math.max(items.indexOf(document.activeElement) + step, 0), items.length - 1)]?.focus();
  });
  p.cancel.addEventListener('click', () => dialog.close());
  p.use.addEventListener('click', async () => {
    // A path typed but not opened yet counts too.
    if (here && p.path.value.trim() !== here.path && !(await open(p.path.value))) return;
    dialog.close(here.path);
  });
  await open(start);
  return dialog.closed;
}

