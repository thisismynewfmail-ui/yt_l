// FILES: every video of the list shown in the inventory.

import { copy, openFolder } from '../actions.js';
import { el, flash, parts, setAttr, setText, show } from '../dom.js';
import { ago, bytes, clock, exact, plural } from '../format.js';
import { icon, mediaItem } from '../icons.js';
import { store } from '../store.js';
import { slotState, videos } from '../videos.js';

const VIEWS = {
  all: ['All', () => true],
  done: ['Downloaded', (v) => v.status === 'done'],
  fresh: ['New', (v) => v.status === 'done' && v.is_new],
  todo: ['To get', (v) => v.status === 'pending'],
  trouble: ['Problems', (v) => v.status === 'failed' || v.status === 'unavailable' || v.missing],
};
const WORDS = {
  done: 'Downloaded', pending: 'To get', failed: 'Failed', unavailable: 'Gone', kept: 'Kept', lost: 'File not found',
};

export class FilesPage {
  constructor() {
    this.node = el(`<section class="page files-page" aria-label="Files">
      <div class="page-title display"><strong data-part="title"></strong><span data-part="sum"></span></div>
      <div class="page-bar"><div class="filters" data-part="views" role="group" aria-label="Show"></div></div>
      <div class="page-bar"><label class="queue-find grow">${icon('search')}<span class="sr">Find a video</span><input class="field" type="search" data-part="find" placeholder="Find a video" autocomplete="off" spellcheck="false"></label>
        <button class="btn" type="button" data-part="folder" data-hint="Open the folder of this list">${icon('folder')}Open</button></div>
      <ol class="files" data-part="list" tabindex="0" aria-label="Videos"></ol></section>`);
    this.p = parts(this.node);
    this.view = 'all';
    this.buttons = Object.fromEntries(Object.entries(VIEWS).map(([key, [name]]) => {
      const button = el(`<button type="button">${name}<b></b></button>`);
      button.addEventListener('click', () => { this.view = key; this.render(); });
      this.p.views.append(button);
      return [key, button];
    }));
    this.p.find.addEventListener('input', () => this.render());
    this.p.folder.addEventListener('click', () => { if (store.shown) openFolder(store.shown); });
    this.open = false;
    videos.on(() => { if (this.open) this.render(); });
    store.on('live', () => { if (this.open) this.markCurrent(); });
  }

  enter() {
    this.open = true;
    this.render();
  }

  leave() {
    this.open = false;
  }

  render() {
    const { p } = this;
    const { list, items } = videos;
    setText(p.title, list ? list.label : 'No list');
    const size = items.reduce((n, v) => n + (v.filesize || 0), 0);
    setText(p.sum, list ? [plural(items.length, 'video'), size && bytes(size)].filter(Boolean).join(' \u00b7 ') : '');
    p.folder.disabled = !list;
    const words = p.find.value.trim().toLowerCase();
    for (const [key, button] of Object.entries(this.buttons)) {
      const count = items.filter(VIEWS[key][1]).length;
      setText(button.lastElementChild, count);
      setAttr(button, 'aria-pressed', key === this.view);
      show(button, key === 'all' || key === this.view || count > 0);
    }
    const chosen = items.filter((v) => VIEWS[this.view][1](v) && (!words || `${v.title || ''} ${v.video_key}`.toLowerCase().includes(words)));
    const scroll = p.list.scrollTop;
    p.list.replaceChildren(...chosen.map((v) => this.#row(v)));
    if (!chosen.length) p.list.append(el(`<li class="hint none">${items.length ? 'No video matches.' : list && !list.total ? 'This list has not been read yet.' : 'Nothing here.'}</li>`));
    p.list.scrollTop = scroll;
    this.markCurrent();
  }

  #row(v) {
    const state = slotState(v);
    const { item, tint } = mediaItem(v.video_key);
    const row = el(`<li><span class="file-no"></span>${icon(item)}<div><p></p><small></small></div><span class="file-state"></span></li>`);
    row.dataset.state = state;
    row.dataset.key = v.video_key;
    row.style.setProperty('--tint', tint);
    row.children[0].textContent = v.listed ? v.position : '-';
    const [name, more] = row.children[2].children;
    name.textContent = v.title || v.video_key;
    name.title = v.filepath || v.url || '';
    const details = v.status === 'done'
      ? [v.filesize && bytes(v.filesize), v.duration && clock(v.duration), v.downloaded_at && ago(v.downloaded_at)]
      : [v.error, !v.error && v.duration && clock(v.duration)];
    if (state === 'kept') details.push('no longer in the playlist, file kept');
    if (state === 'lost') details.push('moved or deleted since');
    more.textContent = details.filter(Boolean).join(' \u00b7 ');
    if (v.downloaded_at) more.title = `Downloaded ${exact(v.downloaded_at)}`;
    row.children[3].textContent = v.is_new && v.status === 'done' ? 'New' : WORDS[state];
    if (/^https?:/i.test(v.url || '')) {
      const link = el(`<button type="button" class="file-link" aria-label="Copy the address" title="Copy the address">${icon('link')}</button>`);
      link.addEventListener('click', () => copy(v.url, 'Address copied'));
      row.append(link);
    }
    return row;
  }

  /** Scroll to one video and point it out. */
  reveal(key) {
    if (this.view !== 'all' || this.p.find.value) {
      this.view = 'all';
      this.p.find.value = '';
      this.render();
    }
    const row = [...this.p.list.children].find((r) => r.dataset.key === key);
    if (!row) return;
    row.scrollIntoView({ block: 'center' });
    flash(row, 'pointed', 1600);
  }

  markCurrent() {
    const live = videos.list && store.liveOf(videos.list.id);
    for (const row of this.p.list.children) {
      const current = Boolean(live?.video_key) && row.dataset.key === live.video_key;
      if (row.classList.contains('current') !== current) {
        row.classList.toggle('current', current);
        if (current && !this.node.matches(':hover, :focus-within')) row.scrollIntoView({ block: 'nearest' });
      }
    }
    show(this.p.views, videos.items.length > 0);
  }
}
