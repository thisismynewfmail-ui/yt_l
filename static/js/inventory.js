// The inventory: one slot per video of the list on show, blanked off after the last.

import { el, flash, parts, rem, setAttr, setClass, setText, setVar, show } from './dom.js';
import { ago, bytes } from './format.js';
import { icon, mediaItem } from './icons.js';
import { openPage } from './panel.js';
import { store } from './store.js';
import { slotState, videos } from './videos.js';

const HEAD = `<div class="panel-head"><h2 class="engraved">Inventory</h2><span class="inv-list" data-part="name"></span>
  <span class="inv-pages" data-part="pages"><button type="button" data-part="prev" aria-label="Previous page" data-hint="Previous page of the inventory">${icon('left')}</button><output data-part="page"></output><button type="button" data-part="next" aria-label="Next page" data-hint="Next page of the inventory">${icon('right')}</button></span></div>`;

const WORDS = { done: 'downloaded', pending: 'still to get', failed: 'failed', unavailable: 'not available', kept: 'downloaded; no longer in the playlist', lost: 'was downloaded, but the file is gone' };

export class Inventory {
  constructor(root) {
    this.root = root;
    const head = el(HEAD);
    this.grid = el('<div class="slots" role="group" aria-label="Videos"></div>');
    root.append(head, this.grid);
    this.p = parts(head);
    this.page = 0;
    this.turnedAt = 0;       // when the user last turned a page by hand
    this.capacity = 0;
    this.slots = [];
    this.fills = new Map();  // how far each hologram has filled up
    this.p.prev.addEventListener('click', () => this.turn(-1));
    this.p.next.addEventListener('click', () => this.turn(1));
    this.grid.addEventListener('click', (e) => {
      const slot = e.target.closest('button.slot');
      if (!slot) return;
      const page = openPage('files');
      page.reveal(slot.dataset.key);
    });
    this.grid.addEventListener('keydown', (e) => this.#walk(e));
    new ResizeObserver(() => this.measure()).observe(root);
    addEventListener('resize', () => this.measure());
    videos.on(() => this.render());
    store.on('live', () => this.markCurrent());
    store.on('state', () => this.title());
    this.measure();
  }

  measure() {
    const phone = innerWidth <= 700;
    const rows = phone || innerHeight < 860 ? 2 : 3;
    const height = parseFloat(getComputedStyle(this.grid).gridTemplateRows) || rem() * 2.6;
    const width = this.grid.clientWidth;
    if (!width) return;
    const cols = Math.max(6, Math.min(40, Math.floor(width / (height * 1.12 + rem() * 0.16))));
    document.documentElement.style.setProperty('--rows', rows);
    setClass(document.getElementById('equip'), 'short', rows < 3);
    setVar(this.grid, '--cols', cols);
    if (cols * rows !== this.capacity) {
      this.capacity = cols * rows;
      this.slots = [];
      this.grid.replaceChildren();
      this.render();
    }
    const dock = this.root.parentElement.getBoundingClientRect();
    document.documentElement.style.setProperty('--dock-h', `${dock.bottom}px`);
  }

  get pageCount() {
    return Math.max(1, Math.ceil(videos.items.length / Math.max(1, this.capacity)));
  }

  turn(step) {
    this.turnedAt = Date.now();
    this.page = Math.min(Math.max(this.page + step, 0), this.pageCount - 1);
    this.render();
  }

  title() {
    const { list } = videos;
    setText(this.p.name, list ? list.label : '');
    setAttr(this.p.name, 'title', list?.label);
  }

  render() {
    if (!this.capacity) return;
    if (this.list !== videos.list?.id) {
      this.list = videos.list?.id;
      this.page = 0;
      this.turnedAt = 0;
      this.fills.clear();
    }
    this.title();
    this.#follow();
    this.page = Math.min(this.page, this.pageCount - 1);
    show(this.p.pages, this.pageCount > 1);
    setText(this.p.page, `${this.page + 1}/${this.pageCount}`);
    this.p.prev.disabled = this.page === 0;
    this.p.next.disabled = this.page >= this.pageCount - 1;
    const items = videos.items.slice(this.page * this.capacity, (this.page + 1) * this.capacity);
    for (let i = 0; i < this.capacity; i += 1) this.#draw(i, items[i]);
    this.markCurrent();
  }

  #draw(at, video) {
    const before = this.slots[at];
    if (!video) {
      if (before?.blank) return;
      const node = el('<i class="slot blank" aria-hidden="true"></i>');
      if (before) before.node.replaceWith(node); else this.grid.append(node);
      this.slots[at] = { node, blank: true };
      return;
    }
    let slot = before;
    if (!slot || slot.blank || slot.key !== video.video_key || slot.list !== this.list) {
      const { item, tint } = mediaItem(video.video_key);
      const node = el(`<button class="slot" type="button" tabindex="${at ? -1 : 0}">${icon(item)}</button>`);
      node.dataset.key = video.video_key;
      node.style.setProperty('--tint', tint);
      if (before) before.node.replaceWith(node); else this.grid.append(node);
      slot = this.slots[at] = { node, key: video.video_key, list: this.list, item, state: null };
    }
    const state = slotState(video);
    if (slot.state !== state) {
      if (slot.state && state === 'done') flash(slot.node, 'arrived', 800);
      slot.state = state;
      slot.node.dataset.state = state;
    }
    setClass(slot.node, 'new', video.is_new && state === 'done');
    const name = video.title || video.video_key;
    const extra = video.status === 'done'
      ? [video.filesize && bytes(video.filesize), video.downloaded_at && ago(video.downloaded_at).toLowerCase()].filter(Boolean).join(', ')
      : video.error || '';
    const text = `${video.listed ? `${video.position}. ` : ''}${name}: ${WORDS[state]}${extra ? ` (${extra})` : ''}`;
    setAttr(slot.node, 'data-hint', text);
    setAttr(slot.node, 'aria-label', text);
  }

  /** Turn to the page of the video being downloaded, unless the user is looking around. */
  #follow() {
    const key = videos.list && store.liveOf(videos.list.id)?.video_key;
    if (!key || Date.now() - this.turnedAt < 20000) return false;
    const at = videos.items.findIndex((v) => v.video_key === key);
    if (at < 0) return false;
    const page = Math.floor(at / this.capacity);
    if (page === this.page) return false;
    this.page = page;
    return true;
  }

  markCurrent() {
    const live = videos.list && store.liveOf(videos.list.id);
    if (this.#follow()) { this.render(); return; }
    for (const slot of this.slots) {
      if (slot.blank) continue;
      const current = Boolean(live?.video_key) && slot.key === live.video_key;
      if (current !== Boolean(slot.fill)) {
        setClass(slot.node, 'current', current);
        if (current) {
          slot.fill = el(`<span class="slot-fill">${icon(slot.item)}</span>`);
          slot.node.append(slot.fill);
        } else {
          slot.fill.remove();
          slot.fill = null;
        }
      }
      if (!current) continue;
      // Video first, then audio, then joining them: one steadily rising level.
      const share = (live.percent || 0) / 100;
      const level = { video: share * 0.88, audio: 0.88 + share * 0.09, media: share * 0.97, merging: 1, processing: 1 }[live.stage] || 0;
      const reached = Math.max(level, this.fills.get(slot.key) || 0);
      this.fills.set(slot.key, reached);
      setVar(slot.node, '--p', reached.toFixed(3));
    }
  }

  /** Arrow keys move between slots; only one slot is a tab stop. */
  #walk(e) {
    const rows = Number(getComputedStyle(document.documentElement).getPropertyValue('--rows')) || 3;
    const step = { ArrowRight: rows, ArrowLeft: -rows, ArrowDown: 1, ArrowUp: -1 }[e.key];
    if (!step) return;
    e.preventDefault();
    const nodes = this.slots.filter((s) => !s.blank).map((s) => s.node);
    const next = nodes[nodes.indexOf(e.target) + step];
    if (!next) return;
    e.target.tabIndex = -1;
    next.tabIndex = 0;
    next.focus();
  }
}
