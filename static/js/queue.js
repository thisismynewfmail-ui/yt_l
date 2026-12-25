// The queue: a cell for every list, with everything there is to know and set.

import { api } from './api.js';
import { copy, listAction, openFolder, removeList } from './actions.js';
import { openAddList } from './dialogs/add-list.js';
import { pickFolder } from './dialogs/folders.js';
import { el, fit, flash, parts, reducedMotion, rem, setAttr, setClass, setText, setVar, show } from './dom.js';
import { ago, bytes, clock, exact, plural, span, speed } from './format.js';
import { icon } from './icons.js';
import { say } from './messages.js';
import { openPage } from './panel.js';
import { sound } from './sound.js';
import { store } from './store.js';

const TABS = {
  scan: 'Scan', prep: 'Active', run: 'Active', join: 'Merge', sleep: 'Sleep', wait: 'Queued',
  paused: 'Paused', done: 'Done', failed: 'Failed', cool: 'Retry', skip: 'Skipped',
};
const ACTIVE = new Set(['scan', 'prep', 'run', 'join', 'sleep']);
const FILTERS = {
  all: ['All', () => true],
  active: ['Active', (d) => ACTIVE.has(modeOf(d))],
  waiting: ['Waiting', (d) => ['wait', 'paused', 'cool'].includes(modeOf(d))],
  done: ['Done', (d) => modeOf(d) === 'done'],
  failed: ['Failed', (d) => modeOf(d) === 'failed' || d.failed > 0],
  skipped: ['Skipped', (d) => d.skip],
};

/** The list that waits because its site doesn't answer, if any. */
export const timedOutList = () => store.lists.find((d) => modeOf(d) === 'cool' && d.timeouts);

/** One word for what a list is doing; decides how its cell looks. */
export function modeOf(d) {
  const live = store.liveOf(d.id);
  if (live) {
    return { scanning: 'scan', sleeping: 'sleep', starting: 'prep', checking: 'prep', merging: 'join', processing: 'join' }[live.stage] || 'run';
  }
  if (d.skip) return 'skip';
  return { queued: 'wait', paused: 'paused', completed: 'done', failed: 'failed', rate_limited: 'cool' }[d.status] || 'scan';
}

/** The status line of a cell: what is happening, in words and numbers. */
export function describeNow(d, live = store.liveOf(d.id)) {
  const place = live?.items ? `${live.item} / ${live.items}` : '';
  switch (modeOf(d)) {
    case 'scan':
      return { tag: 'Scanning', text: live?.items ? `Reading the lists inside it (${place})` : 'Reading the list to see what is in it' };
    case 'prep':
      return { tag: live.stage === 'checking' ? 'Checking' : 'Starting', text: live.title || 'Looking up the next video', dim: place };
    case 'sleep': {
      const left = Math.max(0, live.sleep_until - store.now());
      return { tag: 'Sleeping', text: live.title ? `Next: ${live.title}` : 'Pausing before the next download', num: clock(left), dim: place, p: live.sleep_total ? left / live.sleep_total : 0 };
    }
    case 'join':
      return { tag: live.stage === 'merging' ? 'Merging' : 'Finishing', text: live.title || '', dim: place };
    case 'run': {
      const share = live.percent === null || live.percent === undefined ? null : live.percent;
      return {
        tag: { video: 'Video', audio: 'Audio' }[live.stage] || 'File', text: live.title || '', dim: place,
        num: share === null ? bytes(live.done) : `${share.toFixed(share < 10 ? 1 : 0)}%`,
        rate: speed(live.speed), left: live.eta ? clock(live.eta) : '', p: (share || 0) / 100,
      };
    }
    case 'wait':
      if (store.state.stats.held) return { tag: 'On hold', text: 'The queue is on hold. Release it to continue.' };
      if (!store.state.engine.ready) return { tag: 'Waiting', text: 'Starts as soon as yt-dlp is installed (see ENGINE)' };
      return { tag: `No. ${d.queue_rank ?? '-'}`, text: d.queue_rank > 1 ? `${plural(d.queue_rank - 1, 'list')} ahead of it` : 'Next in line' };
    case 'paused':
      return { tag: 'Paused', text: 'Press RESUME to put it back in the queue' };
    case 'done': {
      const next = store.state.stats.next_recheck_at;
      const again = d.recheck && next && !store.state.stats.held ? `next check in ${clock(next - store.now())}` : '';
      if (d.total && d.unavailable === d.total) {
        const why = d.error ? `: ${d.error.replace(/^\[[^\]]+\] \S+: /, '')}` : '';
        return { tag: 'Unavailable', tone: 'warn', text: d.total === 1 ? (why.slice(2) || 'This video can\'t be downloaded') : `None of the ${d.total} videos can be downloaded${why}`, dim: again };
      }
      const troubles = [d.failed && `${d.failed} failed`, d.unavailable && `${d.unavailable} unavailable`].filter(Boolean).join(', ');
      const left = Math.max(0, d.total - d.done - d.failed - d.unavailable);  // filters, --max-downloads
      const notes = [troubles && `${troubles}; tried again once a day or with CHECK`, left && `${plural(left, 'video')} left out by the download settings`].filter(Boolean);
      if (notes.length) return { tag: 'Finished', text: notes.join('. '), dim: again };
      return { tag: 'Up to date', text: d.kind === 'video' ? 'The video is downloaded' : 'Every video is downloaded', dim: d.kind === 'video' ? '' : again };
    }
    case 'failed':
      return { tag: 'Failed', text: d.error || 'Something went wrong' };
    case 'cool': {
      const left = d.retry_at ? Math.max(0, new Date(d.retry_at).getTime() / 1000 - store.now()) : 0;
      if (!d.timeouts) return { tag: 'Retry', text: d.error || 'Cooling down', num: clock(left), left };
      const next = d.continues_with ? `Continues with "${d.continues_with}"` : 'Continues where it was';
      if (store.state.stats.held && !left) return { tag: 'On hold', text: `${next} when you release the queue`, num: '', left };
      return { tag: 'Timeout', text: `${next}. ${(d.error || '').replace(/^\[[^\]]+\] \S+: /, '')}`, num: clock(left), dim: d.timeouts > 1 ? `${d.timeouts} in a row` : '', left };
    }
    default:
      return { tag: 'Skipped', text: 'Passed over until SKIP is switched off' };
  }
}

const readout = (name, label, hint, extra = '') => `<div data-part="${name}Box" class="${extra}" data-hint="${hint}"><dt>${label}</dt><dd data-part="${name}"></dd></div>`;

const CELL = `
<article class="cell">
  <div class="cell-win win">
    <div class="cell-main">
      <div class="cell-top">
        <button class="key cell-no" type="button" data-part="no"></button>
        <div class="cell-id">
          <h3 class="cell-name" data-part="name"></h3>
          <a class="cell-url" data-part="url" target="_blank" rel="noreferrer noopener"></a>
          <div class="bar cell-bar" data-part="bar" role="progressbar" aria-label="Downloaded" aria-valuemin="0" aria-valuemax="100">
            <i class="bar-fill failed" data-part="failedFill"></i><i class="bar-fill" data-part="fill"></i><i class="bar-line"></i><i class="bar-glint"></i>
            <span class="bar-text" data-part="percent"></span>
          </div>
        </div>
        <div class="display cell-count" data-part="count" data-hint="Videos downloaded, out of all videos in the list"><p data-part="countText"></p><small>Downloaded</small></div>
      </div>
      <div class="now" data-part="now">
        <i class="now-fill"></i><i class="now-edge"></i><i class="now-beam"></i>
        <span class="now-tag" data-part="tag"></span><span class="now-text" data-part="text"></span>
        <span class="now-num dim" data-part="dim"></span><span class="now-num" data-part="num"></span>
        <span class="now-num dim" data-part="rate"></span><span class="now-num dim" data-part="left"></span>
      </div>
      <dl class="cell-data">
        ${readout('saved', 'Last download', 'When a new file was last saved', 'span2')}
        ${readout('checked', 'Last check', 'When the list was last gone through completely', 'span2')}
        ${readout('fresh', 'New', 'Videos saved by the latest run that found something')}
        ${readout('todo', 'To get', 'Videos that are not downloaded yet')}
        ${readout('failed', 'Failed', 'Videos that failed. They are tried again at the next checks, and later once a day')}
        ${readout('gone', 'Gone', 'Private, removed or blocked videos that can not be downloaded. They are tried again once a day')}
        ${readout('size', 'On disk', 'Size of the downloaded files')}
        ${readout('folder', 'Folder', 'Where the files go. Click to open the folder', 'cell-folder')}
      </dl>
      <form class="cell-args" data-part="args" novalidate>
        <div class="args-head"><label data-part="argsLabel">Download settings (yt-dlp arguments)</label><span class="chip" data-part="chip"></span></div>
        <textarea class="field args-field" data-part="field" rows="1" spellcheck="false" autocapitalize="off" autocomplete="off"
          data-hint="Arguments for this list. Press Enter or APPLY to save them"></textarea>
        <div class="args-keys">
          <button class="key" type="submit" data-part="apply" data-hint="Check these arguments and use them for this list">Apply</button>
          <button class="btn" type="button" data-part="reset" data-hint="Go back to the default download settings">Defaults</button>
        </div>
        <span class="field-error" data-part="argsError" role="alert"></span>
      </form>
      <div class="cell-tools">
        <button class="lever amber skip-lever" type="button" role="switch" data-part="skip" data-hint="Pass over this list until you switch SKIP off again"><span class="lever-track"><i class="lever-knob"></i></span>Skip</button>
        <button class="btn" type="button" data-part="pause"></button>
        <button class="btn" type="button" data-part="nowBtn" data-hint="Move this list to the front and start it">${icon('now')}Run now</button>
        <button class="btn" type="button" data-part="recheck" data-hint="Look for new videos now, and try everything that is missing again">${icon('recheck')}Check</button>
        <button class="btn" type="button" data-part="files" data-hint="See every video in this list">${icon('files')}Files</button>
        <button class="btn" type="button" data-part="config" aria-expanded="false" data-hint="Name, address, folder, archive and more">${icon('gear')}Config</button>
        <span class="gap"></span>
        <button class="btn square" type="button" data-part="up" data-hint="Move up in the queue" aria-label="Move up">${icon('up')}</button>
        <button class="btn square" type="button" data-part="down" data-hint="Move down in the queue" aria-label="Move down">${icon('down')}</button>
        <button class="btn square danger" type="button" data-part="remove" data-hint="Remove this list. Its files stay on disk" aria-label="Remove">${icon('trash')}</button>
      </div>
    </div>
    <div class="tab">
      <button class="tab-btn" type="button" data-part="fold"></button>
      <span class="tab-text engraved" data-part="tab"></span>
    </div>
    <i class="cell-lamp strip v"></i>
  </div>
</article>`;

const DRAWER = `
<form class="cell-config" novalidate>
  <label class="control"><span class="label">Name</span><input class="field" data-part="name" maxlength="200" autocomplete="off"></label>
  <label class="control two"><span class="label">Address</span><input class="field" data-part="url" inputmode="url" spellcheck="false" autocomplete="off"><span class="field-error" data-part="urlError"></span></label>
  <div class="control wide"><label class="label" data-part="dirLabel">Download folder</label>
    <span class="with-btn"><input class="field" data-part="download_dir" spellcheck="false" autocomplete="off"><button class="btn" type="button" data-part="browse">${icon('folder')}Browse</button></span>
    <span class="field-error" data-part="download_dirError"></span></div>
  <label class="control"><span class="label">Sub-folder</span><select class="field" data-part="subfolder">
    <option value="auto">Automatic (one folder per playlist)</option><option value="always">Always</option><option value="never">Never</option></select></label>
  <label class="control"><span class="label">Archive of downloaded IDs</span><select class="field" data-part="archive">
    <option value="default">Same as in SETTINGS</option><option value="on">Keep one</option><option value="off">Don't keep one</option></select></label>
  <label class="control"><span class="label">Retries after an error</span><input class="field" data-part="max_retries" type="number" min="0" max="50" step="1"><span class="field-error" data-part="max_retriesError"></span></label>
  <div class="control"><span class="label">Automatic re-check</span>
    <button class="lever" type="button" role="switch" data-part="recheck"><span class="lever-track"><i class="lever-knob"></i></span><span data-part="recheckText"></span></button></div>
  <div class="control wide"><span class="label">Command this list runs</span><p class="command" data-part="command">...</p></div>
  <div class="row end wide">
    <button class="btn" type="button" data-part="copy">${icon('copy')}Copy command</button>
    <button class="btn" type="button" data-part="cancel">Close</button>
    <button class="key" type="submit" data-part="save">Save</button>
  </div>
</form>`;

class Cell {
  constructor(id) {
    this.id = id;
    this.node = el(CELL);
    this.node.dataset.id = id;
    this.p = parts(this.node);
    this.mode = null;
    this.drawer = null;
    const p = this.p;
    p.field.id = `args-${id}`;
    p.argsLabel.htmlFor = p.field.id;

    p.no.addEventListener('click', () => { if (!this.dragged) store.pick(id); });
    p.fold.addEventListener('click', () => this.fold(!this.folded));
    p.field.addEventListener('input', () => { this.markArgs(); fit(p.field); });
    p.field.addEventListener('keydown', (e) => {
      if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) { e.preventDefault(); this.applyArgs(p.field.value); }
      if (e.key === 'Escape') { e.stopPropagation(); this.setArgs(this.d.args); }
    });
    p.args.addEventListener('submit', (e) => { e.preventDefault(); this.applyArgs(p.field.value); });
    p.reset.addEventListener('click', () => this.applyArgs(store.state.config.default_args));
    p.skip.addEventListener('click', () => {
      const on = !this.d.skip;
      listAction(id, on ? 'skip' : 'unskip', { button: p.skip, done: on ? `Skipping "${this.d.label}" until switched back on` : `"${this.d.label}" is back in the queue` });
    });
    p.pause.addEventListener('click', () => listAction(id, p.pause.dataset.action, { button: p.pause }));
    p.nowBtn.addEventListener('click', () => listAction(id, 'run_now', { button: p.nowBtn }));
    p.recheck.addEventListener('click', () => listAction(id, 'recheck', { button: p.recheck }));
    p.files.addEventListener('click', () => { if (store.picked !== id) store.pick(id); openPage('files'); });
    p.config.addEventListener('click', () => this.toggleDrawer());
    p.up.addEventListener('click', () => listAction(id, 'move_up', { button: p.up }));
    p.down.addEventListener('click', () => listAction(id, 'move_down', { button: p.down }));
    p.remove.addEventListener('click', () => removeList(this.d));
    this.folderButton = el('<button type="button"><bdi></bdi></button>');
    this.folderButton.addEventListener('click', () => openFolder(this.d));
    p.folder.append(this.folderButton);
    this.fold(store.prefs.folded.includes(id), false);
  }

  // ---- drawing ------------------------------------------------------------------
  update(d, index, count) {
    const { p, node } = this;
    const before = this.d;
    this.d = d;
    setText(p.no, index + 1);
    p.no.dataset.digits = String(index + 1).length;
    setAttr(p.no, 'aria-label', `List ${index + 1}: ${d.label}`);
    setAttr(p.no, 'data-hint', store.picked === d.id ? 'Shown in the inventory. Click to follow the running list again. Drag to reorder' : 'Click to show this list in the inventory. Drag to reorder');
    setClass(node, 'picked', store.picked === d.id);
    setText(p.name, d.label);
    setAttr(p.name, 'title', d.name && d.title && d.name !== d.title ? `${d.name} (${d.title})` : d.label);
    setText(p.url, d.url);
    setAttr(p.url, 'href', /^https?:\/\//i.test(d.url) ? d.url : null);

    const share = d.total ? d.done / d.total : 0;
    setVar(p.fill, '--p', share.toFixed(4));
    setVar(p.failedFill, '--p', (d.total ? (d.done + d.failed) / d.total : 0).toFixed(4));
    setText(p.percent, d.total ? `${Math.floor(share * 100)}%` : '');
    setAttr(p.bar, 'aria-valuenow', Math.floor(share * 100));
    const countText = d.total ? `${d.done.toLocaleString()} / ${d.total.toLocaleString()}` : '- / -';
    setText(p.countText, countText);
    setClass(p.countText, 'long', countText.length > 11);
    if (before && d.done > before.done) flash(p.count, 'bump', 700);

    const cell = (name, text, tone, hint) => {
      setText(p[name], text);
      setAttr(p[`${name}Box`], 'class', tone);
      if (hint) setAttr(p[`${name}Box`], 'data-hint', hint);
    };
    const todo = Math.max(0, d.total - d.done - d.failed - d.unavailable);
    cell('fresh', d.new.toLocaleString(), d.new ? 'fresh' : 'zero');
    cell('todo', d.total ? todo.toLocaleString() : '-', todo ? '' : 'zero');
    cell('failed', d.failed.toLocaleString(), d.failed ? 'bad' : 'zero');
    cell('gone', d.unavailable.toLocaleString(), d.unavailable ? 'warn' : 'zero');
    cell('size', d.size_bytes ? bytes(d.size_bytes) : '-', d.size_bytes ? '' : 'zero',
      d.duration_seconds ? `Size of the downloaded files. The whole list plays for ${span(d.duration_seconds)}` : 'Size of the downloaded files');
    setText(this.folderButton.firstElementChild, d.folder);
    setAttr(this.folderButton, 'title', d.folder);
    this.updateTimes();

    if (!before || p.field.value === before.args) this.setArgs(d.args);
    else this.markArgs();

    setAttr(p.skip, 'aria-checked', d.skip);
    const paused = d.status === 'paused';
    const canPause = ['queued', 'extracting', 'downloading', 'rate_limited'].includes(d.status) && !d.skip;
    show(p.pause, (paused && !d.skip) || canPause);
    const action = paused ? 'resume' : 'pause';
    if (p.pause.dataset.action !== action) {
      p.pause.dataset.action = action;
      p.pause.innerHTML = paused ? `${icon('play')}Resume` : `${icon('pause')}Pause`;
      p.pause.dataset.hint = paused ? 'Put this list back in the queue' : 'Stop here and wait until you press RESUME';
    }
    p.up.disabled = index === 0;
    p.down.disabled = index === count - 1;
    this.updateLive(before);
  }

  updateTimes() {
    const { d, p } = this;
    setText(p.saved, ago(d.last_download_at));
    setText(p.checked, ago(d.last_run_at));
    setAttr(p.savedBox, 'data-hint', d.last_download_at ? `A new file was last saved on ${exact(d.last_download_at)}` : 'No file has been saved yet');
    setAttr(p.checkedBox, 'data-hint', d.last_run_at ? `Last gone through completely on ${exact(d.last_run_at)}${d.recheck_count ? `. Checked again ${plural(d.recheck_count, 'time')}` : ''}` : 'Not gone through completely yet');
    setClass(p.savedBox, 'zero', !d.last_download_at);
    setClass(p.checkedBox, 'zero', !d.last_run_at);
  }

  updateLive(before = null) {
    const { d, p, node } = this;
    const mode = modeOf(d);
    const now = describeNow(d);
    if (mode !== this.mode) {
      const was = this.mode;
      this.mode = mode;
      node.dataset.mode = mode;
      setText(p.tab, TABS[mode]);
      this.setActive(ACTIVE.has(mode));
      if (was && mode === 'done') { flash(node, 'finished', 1200); sound.saved(); }
      if (was && mode === 'failed') flash(node, 'broke', 600);
      this.coolFrom = null;
    }
    if (mode === 'cool') {
      this.coolFrom = Math.max(this.coolFrom || 0, now.left, 1);
      now.p = now.left / this.coolFrom;
      now.left = '';
    }
    setText(p.tag, now.tag);
    setAttr(p.tag, 'data-tone', now.tone || null);
    setText(p.text, now.text);
    setAttr(p.text, 'title', now.text);
    setText(p.dim, now.dim);
    setText(p.num, now.num);
    setText(p.rate, now.rate);
    setText(p.left, now.left ? `${now.left} left` : '');
    setVar(p.now, '--p', Math.min(1, Math.max(0, now.p || 0)).toFixed(4));
    setClass(p.bar, 'live', ACTIVE.has(mode));
    const running = ACTIVE.has(mode);
    p.nowBtn.disabled = running;
    p.recheck.disabled = running || (d.status === 'queued' && !d.skip);
    if (before && d.last_download_at !== before.last_download_at && before.last_download_at !== undefined) sound.saved();
  }

  /** Light up (or switch off) the frame of the list being worked on. */
  setActive(on) {
    if (on === Boolean(this.trace)) return;
    setClass(this.node, 'active', on);
    if (!on) {
      this.watcher.disconnect();
      this.trace.remove();
      this.locks.forEach((lock) => lock.remove());
      this.trace = null;
      return;
    }
    sound.start();
    this.trace = el(`<svg class="trace" aria-hidden="true">${['rail', 'run a', 'run b', 'run c'].map((name) => `<path class="${name}" pathLength="1000"/>`).join('')}</svg>`);
    this.locks = ['tl', 'tr', 'br', 'bl'].map((corner) => el(`<i class="lock ${corner}"></i>`));
    this.node.append(this.trace, ...this.locks);
    this.watcher = new ResizeObserver(() => this.drawTrace());
    this.watcher.observe(this.node);
  }

  /** The outline of the metal frame at its current size (see img/frame-heavy.svg). */
  drawTrace() {
    const w = this.node.clientWidth;
    const h = this.node.clientHeight;
    if (!w || !h || !this.trace) return;
    const k = Math.min(rem() / 16, w / 236, h / 48);
    const [c, run, step, slope] = [15, 112, 6, 3].map((v) => v * k);
    const path = `M${w / 2} ${step}H${w - run - slope}L${w - run} 0H${w - c}L${w} ${c}V${h - c}L${w - c} ${h}H${w - run}` +
      `L${w - run - slope} ${h - step}H${run + slope}L${run} ${h}H${c}L0 ${h - c}V${c}L${c} 0H${run}L${run + slope} ${step}Z`;
    for (const line of this.trace.children) line.setAttribute('d', path);
  }

  fold(folded, remember = true) {
    this.folded = folded;
    setClass(this.node, 'folded', folded);
    this.p.fold.innerHTML = icon(folded ? 'expand' : 'collapse');
    setAttr(this.p.fold, 'aria-label', folded ? 'Show details' : 'Hide details');
    setAttr(this.p.fold, 'aria-expanded', !folded);
    setAttr(this.p.fold, 'data-hint', folded ? 'Show the details of this list' : 'Shrink this list to one line');
    if (!folded) requestAnimationFrame(() => fit(this.p.field));
    if (remember) {
      const others = store.prefs.folded.filter((id) => id !== this.id);
      store.setPref('folded', folded ? [...others, this.id] : others);
    }
  }

  // ---- download settings ------------------------------------------------------------
  setArgs(text) {
    const { field, argsError } = this.p;
    if (field.value !== text) {
      field.value = text;
      fit(field);
    }
    setAttr(field, 'aria-invalid', null);
    setText(argsError, '');
    this.markArgs();
  }

  markArgs() {
    const { p, d } = this;
    const dirty = p.field.value.trim() !== d.args.trim();
    const state = dirty ? 'dirty' : d.args_custom ? 'custom' : 'default';
    setAttr(p.chip, 'class', `chip ${state}`);
    setText(p.chip, dirty ? 'Not applied yet' : d.args_custom ? 'Own settings' : 'Default');
    p.apply.disabled = !dirty;
    p.reset.disabled = !dirty && !d.args_custom;
  }

  async applyArgs(text) {
    const { p } = this;
    if (this.saving) return;
    this.saving = true;
    setText(p.chip, 'Checking ...');
    p.apply.disabled = p.reset.disabled = true;
    try {
      const item = await api.patch(`/downloads/${this.id}`, { args: text });
      p.field.value = item.args;
      this.d = { ...this.d, args: item.args, args_custom: item.args_custom };
      store.patchList(item);
      this.setArgs(item.args);
      fit(p.field);
      setAttr(p.chip, 'class', 'chip good');
      setText(p.chip, item.args_custom ? 'Applied' : 'Using the defaults');
      sound.ok();
      setTimeout(() => this.markArgs(), 1800);
    } catch (error) {
      this.markArgs();
      setText(p.argsError, error.message);
      setAttr(p.field, 'aria-invalid', 'true');
      flash(p.args, 'shake', 400);
      sound.bad();
    } finally {
      this.saving = false;
    }
  }

  // ---- configuration drawer -------------------------------------------------------------
  toggleDrawer(open = !this.drawer) {
    setAttr(this.p.config, 'aria-expanded', open);
    if (!open) {
      this.drawer?.remove();
      this.drawer = null;
      return;
    }
    const { d } = this;
    const form = this.drawer = el(DRAWER);
    const f = parts(form);
    f.name.value = d.name || '';
    f.name.placeholder = d.title || 'Uses the title of the playlist';
    f.url.value = d.url;
    f.download_dir.id = `dir-${d.id}`;
    f.dirLabel.htmlFor = f.download_dir.id;
    f.download_dir.value = d.download_dir || store.state.config.output_dir;
    f.subfolder.value = d.subfolder;
    f.archive.value = d.archive;
    f.max_retries.value = d.max_retries;
    const setRecheck = (on) => {
      setAttr(f.recheck, 'aria-checked', on);
      setText(f.recheckText, on ? 'Included' : 'Left out');
    };
    setRecheck(d.recheck);
    f.recheck.addEventListener('click', () => setRecheck(f.recheck.getAttribute('aria-checked') !== 'true'));
    f.browse.addEventListener('click', async () => {
      const path = await pickFolder(f.download_dir.value);
      if (path) f.download_dir.value = path;
    });
    f.cancel.addEventListener('click', () => this.toggleDrawer(false));
    f.copy.addEventListener('click', () => copy(f.command.textContent, 'Command copied'));
    form.addEventListener('keydown', (e) => { if (e.key === 'Escape') { e.stopPropagation(); this.toggleDrawer(false); this.p.config.focus(); } });
    form.addEventListener('submit', async (e) => {
      e.preventDefault();
      const urlChanged = f.url.value.trim() !== d.url;
      const values = {
        name: f.name.value, download_dir: f.download_dir.value, subfolder: f.subfolder.value, archive: f.archive.value,
        max_retries: f.max_retries.value, recheck: f.recheck.getAttribute('aria-checked') === 'true',
        ...(urlChanged ? { url: f.url.value } : {}),
      };
      for (const name of ['url', 'download_dir', 'max_retries']) {
        setText(f[`${name}Error`], '');
        setAttr(f[name], 'aria-invalid', null);
      }
      f.save.disabled = true;
      try {
        store.patchList(await api.patch(`/downloads/${d.id}`, values));
        say(`Saved the settings of "${this.d.label}"`, 'success');
        this.toggleDrawer(false);
      } catch (error) {
        const target = f[`${error.field}Error`];
        if (target) {
          setText(target, error.message);
          setAttr(f[error.field], 'aria-invalid', 'true');
          f[error.field].focus();
        } else say(error.message, 'error');
        flash(form, 'shake', 400);
        f.save.disabled = false;
      }
    });
    this.p.config.closest('.cell-tools').after(form);
    api.get(`/downloads/${d.id}/command`).then(({ command }) => setText(f.command, command), (error) => setText(f.command, error.message));
    f.name.focus({ preventScroll: true });
    form.scrollIntoView({ block: 'nearest', behavior: reducedMotion() ? 'auto' : 'smooth' });
  }
}

const BAR = `
<div class="queue-bar">
  <h2 class="engraved">Queue</h2><span class="queue-sum" data-part="sum"></span>
  <div class="filters" data-part="filters" role="group" aria-label="Show"></div>
  <label class="queue-find">${icon('search')}<span class="sr">Find a list</span><input class="field" type="search" data-part="find" placeholder="Find a list" autocomplete="off" spellcheck="false" data-hint="Show only lists whose name or address contains this"></label>
  <button class="btn square" type="button" data-part="foldAll"></button>
</div>`;

export class Queue {
  constructor(root) {
    this.cells = new Map();
    this.bar = el(BAR);
    this.scroller = el('<div class="cells" data-part="cells" tabindex="-1"></div>');
    root.append(this.bar, this.scroller);
    this.p = parts(this.bar);
    this.filterButtons = Object.fromEntries(Object.entries(FILTERS).map(([name, [label]]) => {
      const button = el(`<button type="button">${label}<b></b></button>`);
      button.addEventListener('click', () => { store.setPref('filter', name); this.render(); });
      this.p.filters.append(button);
      return [name, button];
    }));
    this.p.find.addEventListener('input', () => this.render());
    this.p.foldAll.addEventListener('click', () => {
      const fold = [...this.cells.values()].some((c) => !c.folded);
      this.cells.forEach((c) => c.fold(fold));
      this.render();
    });
    this.scroller.addEventListener('pointerdown', (e) => this.#startDrag(e));
    this.empty = el(`<div class="queue-empty panel cut"><h3 class="engraved">No lists yet</h3>
      <p>Add the address of a playlist, a channel or a single video. The app downloads everything in it, then keeps checking for new videos.</p>
      <button class="key" type="button">${icon('plus')}Add your first list</button></div>`);
    this.empty.querySelector('button').addEventListener('click', () => openAddList());
    this.noMatch = el('<p class="no-match panel">No list matches.</p>');

    let width = 0;
    new ResizeObserver(() => {
      if (this.scroller.clientWidth === width) return;
      width = this.scroller.clientWidth;
      this.cells.forEach((cell) => { if (!cell.folded) fit(cell.p.field); });
    }).observe(this.scroller);

    store.on('state', () => this.render());
    store.on('pick', () => this.render());
    store.on('live', () => this.#each((cell) => cell.updateLive()));
    setInterval(() => { if (!document.hidden && store.state) this.#each((cell) => { cell.updateLive(); cell.updateTimes(); }); }, 500);
  }

  #each(work) {
    this.cells.forEach((cell) => { if (cell.d && !cell.leaving) work(cell); });
  }

  render() {
    if (!store.state) return;
    const lists = store.lists;
    const first = !this.drawnOnce;
    this.drawnOnce = true;

    for (const [id, cell] of this.cells) {
      if (store.list(id) || cell.leaving) continue;
      cell.leaving = true;
      cell.node.classList.add('leaving');
      setTimeout(() => { cell.setActive(false); cell.node.remove(); this.cells.delete(id); this.render(); }, reducedMotion() ? 0 : 320);
    }
    lists.forEach((d, index) => {
      let cell = this.cells.get(d.id);
      if (!cell) {
        cell = new Cell(d.id);
        this.cells.set(d.id, cell);
        this.scroller.append(cell.node);
        if (!first) {
          flash(cell.node, 'entering', 600);
          requestAnimationFrame(() => cell.node.scrollIntoView({ block: 'nearest', behavior: reducedMotion() ? 'auto' : 'smooth' }));
        }
      }
      cell.update(d, index, lists.length);
    });

    // filters
    const name = FILTERS[store.prefs.filter] ? store.prefs.filter : 'all';
    const words = this.p.find.value.trim().toLowerCase();
    let visible = 0;
    for (const [key, button] of Object.entries(this.filterButtons)) {
      const count = lists.filter(FILTERS[key][1]).length;
      setText(button.lastElementChild, count);
      setAttr(button, 'aria-pressed', key === name);
      show(button, key === 'all' || key === name || count > 0);
    }
    for (const d of lists) {
      const matches = FILTERS[name][1](d) && (!words || `${d.label} ${d.title || ''} ${d.url}`.toLowerCase().includes(words));
      show(this.cells.get(d.id).node, matches);
      visible += matches;
    }
    if (!this.dragging) this.#arrange(lists.map((d) => this.cells.get(d.id).node), !first);

    this.#followActive(first);
    this.#place(this.empty, lists.length === 0 && this.cells.size === 0);
    this.#place(this.noMatch, lists.length > 0 && visible === 0);
    show(this.p.filters, lists.length > 1);
    show(this.p.find.parentElement, lists.length > 3 || Boolean(words));
    show(this.p.foldAll, lists.length > 1);
    const allFolded = lists.every((d) => this.cells.get(d.id).folded);
    if (this.foldState !== allFolded) {
      this.foldState = allFolded;
      this.p.foldAll.innerHTML = icon(allFolded ? 'expand' : 'collapse');
      setAttr(this.p.foldAll, 'aria-label', allFolded ? 'Show all details' : 'Shrink all lists');
      setAttr(this.p.foldAll, 'data-hint', allFolded ? 'Show the details of every list' : 'Shrink every list to one line');
    }
    const s = store.state.stats;
    setText(this.p.sum, lists.length ? [plural(lists.length, 'list'), plural(lists.reduce((n, d) => n + d.total, 0), 'video'), s.held && 'on hold'].filter(Boolean).join(' \u00b7 ') : 'empty');
  }

  /** Bring the list being worked on into view when the app moves on to another one,
   *  but never pull the page away from someone who is using it. */
  #followActive(first) {
    const active = store.lists.find((d) => store.liveOf(d.id))?.id;
    if (!active || active === this.followed) return;
    this.followed = active;
    const busy = this.dragging || this.scroller.matches(':hover') || this.scroller.contains(document.activeElement);
    if (busy && !first) return;
    const { node } = this.cells.get(active);
    if (node.hidden) return;
    requestAnimationFrame(() => node.scrollIntoView({ block: 'nearest', behavior: first || reducedMotion() ? 'auto' : 'smooth' }));
  }

  #place(node, on) {
    if (on && !node.isConnected) this.scroller.append(node);
    if (!on && node.isConnected) node.remove();
  }

  /** Put cells in queue order, sliding them from where they were. */
  #arrange(nodes, animate) {
    const current = [...this.scroller.children].filter((n) => nodes.includes(n));
    if (current.length === nodes.length && current.every((n, i) => n === nodes[i])) return;
    const slide = animate && !reducedMotion();
    const before = slide ? new Map(nodes.filter((n) => !n.hidden).map((n) => [n, n.getBoundingClientRect().top])) : null;
    const focused = document.activeElement;
    let next = this.scroller.firstElementChild;
    for (const node of nodes) {
      while (next && !nodes.includes(next)) next = next.nextElementSibling;
      if (node === next) next = next.nextElementSibling;
      else this.scroller.insertBefore(node, next);
    }
    if (focused !== document.activeElement && this.scroller.contains(focused)) focused.focus({ preventScroll: true });
    before?.forEach((top, node) => {
      const moved = top - node.getBoundingClientRect().top;
      if (Math.abs(moved) > 1) node.animate([{ transform: `translateY(${moved}px)` }, { transform: 'none' }], { duration: 340, easing: 'cubic-bezier(.2, .8, .3, 1)' });
    });
  }

  // ---- dragging a cell by its number ----------------------------------------------------
  #startDrag(down) {
    const handle = down.target.closest?.('.cell-no');
    if (!handle || down.button !== 0 || store.lists.length < 2) return;
    const node = handle.closest('.cell');
    const cell = this.cells.get(Number(node.dataset.id));
    const { scroller } = this;
    let pointer = down.clientY;
    let grab = 0;            // pointer position inside the cell
    let scrolling = 0;
    cell.dragged = false;

    const top = () => node.offsetTop;
    const place = () => {
      const box = scroller.getBoundingClientRect();
      const wanted = pointer - box.top + scroller.scrollTop - grab;
      node.style.transform = `translateY(${wanted - top()}px)`;
      const middle = wanted + node.offsetHeight / 2;
      const others = [...scroller.children].filter((n) => n !== node && n.classList.contains('cell') && !n.hidden);
      const after = others.find((n) => middle < n.offsetTop + n.offsetHeight / 2) || null;
      const order = [...scroller.children].filter((n) => n.classList.contains('cell') && !n.hidden);
      const nextNow = order[order.indexOf(node) + 1] || null;
      if (after !== nextNow) {
        const was = new Map(others.map((n) => [n, n.getBoundingClientRect().top]));
        scroller.insertBefore(node, after || others[others.length - 1].nextElementSibling);
        node.style.transform = `translateY(${wanted - top()}px)`;
        if (!reducedMotion()) {
          was.forEach((y, n) => {
            const moved = y - n.getBoundingClientRect().top;
            if (Math.abs(moved) > 1) n.animate([{ transform: `translateY(${moved}px)` }, { transform: 'none' }], { duration: 220, easing: 'ease-out' });
          });
        }
        sound.hover();
      }
    };
    const autoScroll = () => {
      const box = scroller.getBoundingClientRect();
      const edge = 60;
      const push = pointer < box.top + edge ? pointer - box.top - edge : pointer > box.bottom - edge ? pointer - box.bottom + edge : 0;
      if (push) { scroller.scrollTop += Math.sign(push) * Math.min(Math.abs(push) / 4, 16); place(); }
      scrolling = requestAnimationFrame(autoScroll);
    };
    const move = (e) => {
      pointer = e.clientY;
      if (!cell.dragged) {
        if (Math.abs(pointer - down.clientY) < 7) return;
        cell.dragged = this.dragging = true;
        grab = down.clientY - node.getBoundingClientRect().top;
        node.classList.add('dragging');
        handle.setPointerCapture(e.pointerId);
        scrolling = requestAnimationFrame(autoScroll);
      }
      place();
    };
    const finish = (e) => {
      removeEventListener('pointermove', move);
      removeEventListener('pointerup', finish);
      removeEventListener('pointercancel', finish);
      cancelAnimationFrame(scrolling);
      if (!cell.dragged) return;
      node.classList.remove('dragging');
      const offset = node.style.transform;
      node.style.transform = '';
      if (!reducedMotion()) node.animate([{ transform: offset }, { transform: 'none' }], { duration: 200, easing: 'ease-out' });
      setTimeout(() => { cell.dragged = false; }); // after the click that follows
      const order = store.lists.map((d) => d.id).filter((id) => id !== cell.id);
      const shown = [...scroller.children].filter((n) => n.classList.contains('cell') && !n.hidden).map((n) => Number(n.dataset.id));
      const at = shown.indexOf(cell.id);
      const index = at > 0 ? order.indexOf(shown[at - 1]) + 1 : at + 1 < shown.length ? order.indexOf(shown[at + 1]) : 0;
      const unchanged = store.lists.findIndex((d) => d.id === cell.id) === index;
      if (e.type === 'pointercancel' || unchanged) { this.dragging = false; this.render(); return; }
      // Reorder our copy too, so the cell stays put until the app confirms.
      const lists = store.state.downloads;
      lists.splice(index, 0, lists.splice(lists.findIndex((d) => d.id === cell.id), 1)[0]);
      this.dragging = false;
      this.render();
      listAction(cell.id, 'move_to', { index });
    };
    addEventListener('pointermove', move);
    addEventListener('pointerup', finish);
    addEventListener('pointercancel', finish);
  }

  focusFind() {
    if (this.p.find.parentElement.hidden) return;
    this.p.find.focus();
    this.p.find.select();
  }
}
