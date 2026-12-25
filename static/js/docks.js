// The docks around the edges: equipment, vital signs, and the panel buttons.

import { recheckAll, setHeld } from './actions.js';
import { openAddList } from './dialogs/add-list.js';
import { openHelp } from './dialogs/help.js';
import { openMap } from './dialogs/map.js';
import { el, flash, parts, setAttr, setClass, setText, setVar, show } from './dom.js';
import { bytes, clock, plural, speed } from './format.js';
import { icon } from './icons.js';
import { rest } from './messages.js';
import { currentPage, openPage, PAGES, togglePage } from './panel.js';
import { describeGear, GEAR } from './pages/engine.js';
import { describeNow, modeOf, timedOutList } from './queue.js';
import { store } from './store.js';

/** The running list worth talking about: the one on show, else the first. */
function mainList() {
  const running = store.lists.filter((d) => store.liveOf(d.id));
  return running.find((d) => d.id === store.picked) || running[0] || null;
}

// ---- equipment ------------------------------------------------------------------------
export class Equip {
  constructor(root) {
    root.append(el('<div class="panel-head"><h2 class="engraved">Equip</h2></div>'));
    this.grid = el('<div class="equip-grid"></div>');
    root.append(this.grid);
    const slot = (key, item, kind, open) => {
      const node = el(`<button type="button" class="gear ${kind}">${icon(`i:${item}`)}</button>`);
      node.addEventListener('click', open);
      this.grid.append(node);
      return node;
    };
    const engine = () => openPage('engine');
    this.gear = {};
    for (const [key, kind] of [['yt-dlp', 'tall'], ['ffmpeg', 'big'], ['wget2', ''], ['cookies', ''], ['deno', ''], ['aria2c', ''], ['proxy', '']]) {
      this.gear[key] = key === 'cookies'
        ? slot(key, 'card', kind, () => { const page = openPage('settings'); page.showCookies(); })
        : key === 'proxy' ? slot(key, 'antenna', kind, () => openPage('proxy')) : slot(key, GEAR[key], kind, engine);
    }
    this.grid.append(el('<i class="slot blank" aria-hidden="true"></i>'));   // fills up the two-row layout
    store.on('state', () => this.render());
  }

  #set(key, state, hint) {
    const node = this.gear[key];
    node.dataset.state = state;
    setAttr(node, 'data-hint', hint);
    setAttr(node, 'aria-label', hint);
  }

  render() {
    const { engine, cookies, stats: { proxy } } = store.state;
    for (const c of engine.components) {
      const node = this.gear[c.key];
      if (!node) continue;
      const [state, words] = describeGear(c, engine);
      const busy = state === 'busy';
      this.#set(c.key, busy ? (c.state === 'missing' ? 'missing' : 'ok') : state === 'off' ? 'missing' : state, `${c.key}${c.version ? ` ${c.version}` : ''}, ${c.role.toLowerCase()}: ${words.toLowerCase()}`);
      setClass(node, 'busy', busy);
      setClass(node, 'needed', state === 'missing');
      if (busy) setVar(node, '--p', engine.activity.phase === 'downloading' ? (engine.activity.percent || 0) / 100 : engine.activity.phase === 'checking' ? 0 : 1);
    }
    this.#set('cookies', { off: 'off', loaded: 'ok', error: 'error' }[cookies.state], {
      off: 'Cookies: none applied. Click to set the location of your cookies.txt',
      loaded: `Cookies: ${plural(cookies.count || 0, 'cookie')} in use`, error: `Cookies: ${cookies.error}`,
    }[cookies.state]);
    this.#set('proxy', proxy.active ? 'ok' : 'off', proxy.active ? `Proxy: engaged, using ${proxy.current}` : `Proxy: ${proxy.mode === 'off' ? 'off' : 'standing by'}, direct connection`);
    setClass(this.gear.proxy, 'on', proxy.active);
  }
}

// ---- vital signs --------------------------------------------------------------------------
export class Bio {
  constructor(root) {
    const node = el(`<div><div class="dock-lamp"><i class="strip"></i></div><div class="dock"><div class="dock-row">
      <div class="vitals">
        <div class="bar" data-part="health" role="progressbar" aria-label="Whole archive" aria-valuemin="0" aria-valuemax="100"><i class="bar-fill"></i><i class="bar-line"></i><i class="bar-glint"></i><i class="bar-notch"></i><svg class="ico" viewBox="0 0 24 24" aria-hidden="true"><path d="M8 2h8v6h6v8h-6v6H8v-6H2V8h6z" fill="#000"/></svg></div>
        <output data-part="healthNo"></output>
        <div class="bar pink" data-part="psi" role="progressbar" aria-label="Current file" aria-valuemin="0" aria-valuemax="100"><i class="bar-fill"></i><i class="bar-line"></i><i class="bar-glint"></i><i class="bar-notch"></i><svg class="ico" viewBox="0 0 24 24" aria-hidden="true"><path d="M17 2.5A10 10 0 1 0 17 21.5 11 11 0 0 1 17 2.5z" fill="#000"/></svg></div>
        <output data-part="psiNo"></output>
      </div>
      <div class="tube btn" data-part="tube" role="img"><svg viewBox="0 0 24 60" aria-hidden="true"><path d="M5 4h14M7 5v43a5 5 0 0 0 10 0V5" fill="#0b0c0f" stroke="#aeb2be" stroke-width="1.8"/><clipPath id="tube-clip"><path d="M8 5v43a4 4 0 0 0 8 0V5z"/></clipPath><g clip-path="url(#tube-clip)"><rect class="tube-liquid" data-part="liquid" x="7" y="5" width="10" height="48" fill="url(#gt)"/></g><path d="M10 9v36" stroke="#fff" stroke-width="1.2" opacity=".4"/></svg></div>
      <div class="mini-keys"><button class="btn" type="button" data-part="help" aria-label="Help" data-hint="HELP: what everything does, and keyboard shortcuts (?)">?</button><button class="btn" type="button" data-part="map" data-hint="MAP: your whole archive at a glance (M)">Map</button></div>
      <div class="counter" data-part="filesBox">${icon('i:canister')}<output data-part="files"></output></div>
      <div class="counter" data-part="sizeBox">${icon('i:module')}<output data-part="size"></output></div>
    </div></div></div>`);
    root.append(...node.childNodes);
    this.p = parts(root);
    this.lamp = root.querySelector('.dock-lamp');
    this.p.help.addEventListener('click', openHelp);
    this.p.map.addEventListener('click', openMap);
    store.on('state', () => this.render());
    store.on('live', () => this.renderLive());
    setInterval(() => { if (!document.hidden && store.state) this.renderLive(); }, 500);
  }

  render() {
    const { p } = this;
    const { stats, disk } = store.state;
    const counted = store.lists.filter((d) => !d.skip);
    const total = counted.reduce((n, d) => n + d.total, 0);
    const done = counted.reduce((n, d) => n + d.done, 0);
    const share = total ? done / total : 0;
    setVar(p.health, '--p', share.toFixed(4));
    setAttr(p.health, 'aria-valuenow', Math.floor(share * 100));
    setText(p.healthNo, total ? `${Math.floor(share * 100)}%` : '-');
    setAttr(p.health, 'data-hint', total ? `Whole archive: ${done.toLocaleString()} of ${plural(total, 'video')} downloaded` : 'Whole archive: nothing in the queue yet');
    if (disk) {
      const used = 1 - disk.free / disk.total;
      p.liquid.style.transform = `scaleY(${Math.max(0.03, used).toFixed(3)})`;
      setAttr(p.liquid, 'fill', used > 0.95 ? 'url(#gr)' : used > 0.85 ? 'url(#ga)' : 'url(#gt)');
      const text = `Drive with your downloads: ${bytes(disk.free)} free of ${bytes(disk.total)}`;
      setAttr(p.tube, 'data-hint', text);
      setAttr(p.tube, 'aria-label', text);
    }
    show(p.tube, Boolean(disk));
    if (this.files !== undefined && stats.files > this.files) flash(p.filesBox, 'arrived', 700);
    this.files = stats.files;
    setText(p.files, stats.files.toLocaleString());
    setAttr(p.filesBox, 'data-hint', `${plural(stats.files, 'file')} downloaded in total`);
    setText(p.size, bytes(stats.bytes).replace(/\.\d+/, stats.bytes >= 10 * 1024 ** 4 || stats.bytes < 1024 ** 3 ? '' : '$&'));
    setAttr(p.sizeBox, 'data-hint', `${bytes(stats.bytes)} of downloaded files`);
    this.renderLive();
  }

  renderLive() {
    const { p } = this;
    const list = mainList();
    setClass(this.lamp, 'lit', Boolean(list));
    const now = list ? describeNow(list) : null;
    const sleeping = list && modeOf(list) === 'sleep';
    setClass(p.psi, 'cold', sleeping);
    setClass(p.psi, 'live', Boolean(list));
    setVar(p.psi, '--p', now?.p ? now.p.toFixed(4) : 0);
    setText(p.psiNo, now?.num || '-');
    setAttr(p.psi, 'aria-valuenow', Math.round((now?.p || 0) * 100));
    setAttr(p.psi, 'data-hint', !list ? 'Current file: nothing is being downloaded' : sleeping ? `Sleeping ${now.num} before the next download` : `Current file: ${now.text || now.tag}`);
  }
}

// ---- panels and queue controls ----------------------------------------------------------------
export class Ammo {
  constructor(root) {
    const node = el(`<div><div class="dock-lamp"><i class="strip"></i></div><div class="dock"><div class="dock-row">
      ${Object.entries(PAGES).map(([name, page]) => `<button class="launch" type="button" data-page="${name}" aria-pressed="false" data-hint="${page.hint}" aria-label="${page.title}">${icon(`i:${page.item}`)}<span class="caption">${page.title}</span></button>`).join('')}
      <div class="screen" data-part="screen"><canvas data-part="graph" aria-hidden="true"></canvas><span class="state" data-part="state"></span><span class="speed" data-part="speed"></span><span class="eta" data-part="eta"></span></div>
      <div class="queue-keys"><button class="key" type="button" data-part="hold"></button><button class="key" type="button" data-part="check" data-hint="Check every finished list for new videos now (C)">Check all</button></div>
    </div></div></div>`);
    root.append(...node.childNodes);
    this.p = parts(root);
    this.lamp = root.querySelector('.dock-lamp');
    this.launchers = [...root.querySelectorAll('.launch')];
    this.launchers.forEach((b) => b.addEventListener('click', () => togglePage(b.dataset.page)));
    this.pip = el('<span class="pip" hidden></span>');
    this.launchers[0].append(this.pip);
    this.unseen = 0;
    this.history = new Array(60).fill(0);
    this.p.hold.addEventListener('click', () => setHeld(!store.state.stats.held, this.p.hold));
    this.p.check.addEventListener('click', () => recheckAll(this.p.check));
    store.on('state', () => this.render());
    store.on('live', () => this.renderLive());
    store.on('panel', () => this.markPage());
    store.on('log', ({ line, replaced }) => {
      if (line.level !== 'error' || replaced || currentPage() === 'log') return;
      this.unseen += 1;
      this.#drawPip();
    });
    setInterval(() => {
      if (document.hidden || !store.state) return;
      this.history.push(this.#total());
      this.history.shift();
      this.drawGraph();
      this.renderLive();
    }, 500);
    this.markPage();
  }

  #total() {
    return Object.values(store.live).reduce((sum, l) => sum + (['video', 'audio', 'media'].includes(l.stage) && l.speed ? l.speed : 0), 0);
  }

  #drawPip() {
    setText(this.pip, this.unseen > 99 ? '99+' : this.unseen);
    show(this.pip, this.unseen > 0);
    setAttr(this.launchers[0], 'aria-label', this.unseen ? `Log, ${plural(this.unseen, 'new error')}` : 'Log');
  }

  markPage() {
    const page = currentPage();
    this.launchers.forEach((b) => setAttr(b, 'aria-pressed', b.dataset.page === page));
    if (page === 'log') { this.unseen = 0; this.#drawPip(); }
  }

  render() {
    const { p } = this;
    const { stats } = store.state;
    setText(p.hold, stats.held ? 'Release' : 'Hold');
    setAttr(p.hold, 'aria-pressed', stats.held);
    setAttr(p.hold, 'data-hint', stats.held ? 'Let the queue continue (H)' : 'Stop everything until you release it (H)');
    p.check.disabled = !store.lists.some((d) => ['completed', 'failed'].includes(d.status) && !d.skip);
    this.renderLive();
  }

  renderLive() {
    const { p } = this;
    const list = mainList();
    const total = this.#total();
    setClass(this.lamp, 'lit', Boolean(list) || store.state.engine.updating);
    const now = list ? describeNow(list) : null;
    const { stats, engine } = store.state;
    const waiting = !list && !stats.held && !engine.updating && timedOutList();
    const idle = !total;
    setText(p.state, now ? `${now.tag}${store.lists.filter((d) => store.liveOf(d.id)).length > 1 ? ' +' : ''}` : engine.updating ? 'Engine update' : stats.held ? 'On hold' : waiting ? 'Timeout' : 'Standby');
    const working = engine.updating && engine.activity?.speed;
    setText(p.speed, total ? speed(total) : now && modeOf(list) === 'sleep' ? now.num : working ? speed(engine.activity.speed) : now ? '...' : waiting ? describeNow(waiting).num : 'IDLE');
    setClass(p.speed, 'idle', idle && !now && !working && !waiting);
    setText(p.eta, now?.left ? `${now.left} left` : now && modeOf(list) === 'sleep' ? 'until the next download' : waiting ? 'until it goes on'
      : !now && stats.next_recheck_at && !stats.held ? `next check ${clock(stats.next_recheck_at - store.now())}` : working ? engine.activity.component : '');
    this.#speak(list, now, waiting);
  }

  drawGraph() {
    const { graph } = this.p;
    const w = graph.clientWidth;
    const h = graph.clientHeight;
    if (!w) return;
    if (graph.width !== w || graph.height !== h) { graph.width = w; graph.height = h; }
    const paint = graph.getContext('2d');
    paint.clearRect(0, 0, w, h);
    const top = Math.max(...this.history, 1);
    if (top <= 1) return;
    paint.beginPath();
    paint.moveTo(0, h);
    this.history.forEach((v, i) => paint.lineTo((i / (this.history.length - 1)) * w, h - (v / top) * h * 0.72));
    paint.lineTo(w, h);
    const fill = paint.createLinearGradient(0, 0, 0, h);
    fill.addColorStop(0, 'rgba(0, 255, 184, .5)');
    fill.addColorStop(1, 'rgba(0, 104, 71, .1)');
    paint.fillStyle = fill;
    paint.fill();
  }

  /** Keep the message bar and the browser tab in step with what is going on. */
  #speak(list, now, waiting) {
    const { stats, engine } = store.state;
    const name = 'Media Downloader';
    if (list) {
      const mode = modeOf(list);
      const line = {
        scan: () => `Reading "${list.label}"`, prep: () => `${now.tag}: ${now.text}`, sleep: () => `Sleeping ${now.num} before ${now.text.replace(/^Next: /, '')}`,
        run: () => `Downloading ${now.text} ${now.num}`, join: () => `${now.tag} ${now.text}`,
      }[mode]();
      rest(line);
      document.title = mode === 'run' ? `${now.num} ${list.label}` : `${now.tag} - ${name}`;
      return;
    }
    document.title = stats.held ? `On hold - ${name}` : waiting ? `Timeout - ${name}` : name;
    if (engine.updating) rest(`Engine: ${engine.activity?.component || 'updating'} ${engine.activity?.phase || ''}`);
    else if (!engine.ready) rest('yt-dlp is missing. Press UPDATE on the ENGINE page', 'error');
    else if (stats.held) rest('Queue on hold. Press RELEASE to continue', 'warning');
    else if (!store.lists.length) rest('The queue is empty. Press ADD LIST to begin');
    else if (waiting) rest(`Timeout. ${waiting.continues_with ? `Continuing with ${waiting.continues_with}` : 'Trying again'} in ${describeNow(waiting).num}`, 'warning');
    else if (stats.failed) rest(`${plural(stats.failed, 'list')} failed. See the red cells`, 'error');
    else if (stats.next_recheck_at) rest(`Nothing left to do. Next check in ${clock(stats.next_recheck_at - store.now())}`);
    else if (stats.rate_limited) rest('Waiting to try again');
    else rest('Standing by');
  }
}

export function installReticle(root) {
  const button = el(`<button type="button" data-hint="ADD LIST: a playlist, a channel or a single video (N)"><span class="sight">${icon('plus')}</span>Add list</button>`);
  button.addEventListener('click', () => openAddList());
  root.append(button);
}
