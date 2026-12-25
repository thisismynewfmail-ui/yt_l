// PROXY: what happens when a site limits or blocks the connection.

import { api } from '../api.js';
import { el, fit, flash, parts, setAttr, setClass, setText, show } from '../dom.js';
import { clock, plural } from '../format.js';
import { icon } from '../icons.js';
import { act, say } from '../messages.js';
import { sound } from '../sound.js';
import { store } from '../store.js';

const MODES = {
  off: ['Off', 'Always download directly. When a site limits or blocks you, the list waits and then goes on (TIMEOUT WAIT on the SETTINGS page).'],
  auto: ['Auto', 'Download directly, and switch to a proxy for a while when a site blocks you. "Too many requests" is waited out instead, unless you enter proxies of your own.'],
  always: ['Always', 'Send every download through a proxy.'],
};

export class ProxyPage {
  constructor() {
    this.node = el(`<section class="page scroll" aria-label="Proxy">
      <div class="page-title display"><strong data-part="title"></strong><span data-part="sum"></span></div>
      <fieldset class="group"><legend>Mode</legend>
        <div class="segments" role="radiogroup" aria-label="Proxy mode" data-part="modes"></div><p class="hint" data-part="about"></p></fieldset>
      <fieldset class="group"><legend>Your own proxies</legend>
        <textarea class="field" data-part="own" rows="2" spellcheck="false" autocomplete="off" aria-label="Your own proxies, one per line" placeholder="http://user:password@host:port, one per line"></textarea>
        <span class="field-error" data-part="ownError" role="alert"></span>
        <div class="row"><button class="key" type="button" data-part="apply">Apply</button><p class="hint grow">Leave this empty to use a pool of public proxies. Those are run by strangers, are slow, and often blocked.</p></div></fieldset>
      <fieldset class="group"><legend>Options</legend>
        <div class="setting"><div><label for="proxy-time">Switch back to direct after</label><p class="hint">In AUTO mode, in minutes</p></div><input class="field short" id="proxy-time" type="number" min="1" max="1440" step="1" data-part="minutes"></div>
        <div class="setting"><div><span id="proxy-cookies">Public proxies while cookies are applied</span><p class="hint">Off protects your account: signing in through strangers' proxies can get it locked</p></div>
          <button class="lever amber" type="button" role="switch" aria-labelledby="proxy-cookies" data-part="cookies"><span class="lever-track"><i class="lever-knob"></i></span></button></div></fieldset>
      <fieldset class="group"><legend>Pool</legend>
        <div class="row"><button class="btn" type="button" data-part="refresh" data-hint="Fetch the lists of proxies again and test them">${icon('recheck')}Refresh</button>
          <button class="btn" type="button" data-part="test" data-hint="Check which proxies of the pool answer">${icon('check')}Test</button>
          <button class="btn" type="button" data-part="off" data-hint="Go back to a direct connection now">${icon('stop')}Disengage</button><span class="hint grow" data-part="busy"></span></div>
        <ol class="pool" data-part="pool"></ol></fieldset>
    </section>`);
    this.p = parts(this.node);
    this.modes = Object.fromEntries(Object.entries(MODES).map(([mode, [name]]) => {
      const button = el(`<button type="button" role="radio">${name}</button>`);
      button.addEventListener('click', () => this.save({ proxy_mode: mode }));
      this.p.modes.append(button);
      return [mode, button];
    }));
    this.p.modes.addEventListener('keydown', (e) => {
      const step = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 }[e.key];
      if (!step) return;
      e.preventDefault();
      const names = Object.keys(MODES);
      const next = names[(names.indexOf(store.state.config.proxy_mode) + step + names.length) % names.length];
      this.modes[next].focus();
      this.save({ proxy_mode: next });
    });
    this.p.own.addEventListener('input', () => { this.p.apply.disabled = this.p.own.value.trim() === this.ownBase; this.#ownError(''); fit(this.p.own); });
    this.p.apply.addEventListener('click', () => this.applyOwn());
    this.p.minutes.addEventListener('change', () => this.save({ proxy_active_seconds: Math.round(Number(this.p.minutes.value) * 60) }, 'Saved'));
    this.p.cookies.addEventListener('click', () => this.save({ proxy_with_cookies: this.p.cookies.getAttribute('aria-checked') !== 'true' }));
    this.p.refresh.addEventListener('click', () => this.run('/proxy/refresh', this.p.refresh, 'Fetching and testing proxies'));
    this.p.test.addEventListener('click', () => this.run('/proxy/test', this.p.test, 'Testing the pool'));
    this.p.off.addEventListener('click', () => this.run('/proxy/disengage', this.p.off, 'Back to a direct connection'));
    this.open = false;
    store.on('state', () => this.render());
    this.render();
  }

  enter() {
    this.open = true;
    this.load();
    requestAnimationFrame(() => fit(this.p.own));
  }

  leave() {
    this.open = false;
    clearTimeout(this.timer);
  }

  async save(values, done = '', button = null) {
    const saved = await act(() => api.put('/config', values), { done, button });
    if (saved) store.setConfig(saved);
    this.render();
    return saved;
  }

  async applyOwn() {
    const { p } = this;
    p.apply.disabled = true;
    try {
      const saved = await api.put('/config', { proxy_list: p.own.value });
      this.ownBase = saved.config.proxy_list;
      p.own.value = this.ownBase;
      fit(p.own);
      this.#ownError('');
      store.setConfig(saved);
      say(this.ownBase ? 'Proxies applied' : 'Your own proxies are no longer used', 'success');
      this.load();
    } catch (error) {
      p.apply.disabled = false;
      this.#ownError(error.message);
      flash(p.own, 'shake', 400);
      sound.bad();
    }
  }

  #ownError(message) {
    setText(this.p.ownError, message);
    setAttr(this.p.own, 'aria-invalid', message ? 'true' : null);
  }

  async run(path, button, done) {
    await act(() => api.post(path), { button, done });
    this.load();
  }

  /** The pool itself is only fetched while this page is open. */
  async load() {
    clearTimeout(this.timer);
    if (!this.open) return;
    const status = await api.get('/proxy').catch(() => null);
    if (status) {
      const saved = new Set(status.saved.map((f) => f.url));
      this.p.pool.replaceChildren(...status.pool.map((entry) => {
        const row = el('<li><i class="led"></i><span class="mono"></span><small></small></li>');
        row.dataset.state = { good: 'ok', bad: 'error' }[entry.status] || 'off';
        row.children[1].textContent = entry.url;
        row.children[2].textContent = entry.url === status.current ? 'in use' : saved.has(entry.url) ? 'saved' : { good: 'works', bad: 'dead' }[entry.status] || 'not tested';
        return row;
      }));
      if (!status.pool.length) this.p.pool.append(el('<li class="hint">The pool is empty.</li>'));
      setText(this.p.busy, status.busy ? 'Working ...' : `${plural(status.pool_size, 'proxy', 'proxies')}, ${status.good} working`);
      this.p.refresh.disabled = this.p.test.disabled = status.busy;
      this.p.test.disabled ||= !status.pool_size;
    }
    this.timer = setTimeout(() => this.load(), status?.busy ? 1500 : 6000);
  }

  render() {
    if (!store.state) return;
    const { p } = this;
    const { config, stats: { proxy }, cookies } = store.state;
    setText(p.title, proxy.active ? 'Engaged' : { off: 'Off', auto: 'Standing by', always: 'No proxy yet' }[proxy.mode]);
    setText(p.sum, proxy.active
      ? `${proxy.current || 'looking for a proxy'}${proxy.seconds_remaining ? `, direct again in ${clock(proxy.seconds_remaining)}` : ''}`
      : 'Direct connection');
    setClass(this.node, 'engaged', proxy.active);
    for (const [mode, button] of Object.entries(this.modes)) {
      setAttr(button, 'aria-checked', config.proxy_mode === mode);
      setAttr(button, 'tabindex', config.proxy_mode === mode ? 0 : -1);
    }
    setText(p.about, MODES[config.proxy_mode][1] + (cookies.state !== 'off' && config.proxy_mode !== 'off' && !proxy.own_list && !proxy.public_allowed
      ? ' Cookies are applied, so only your own proxies are used.' : ''));
    if (this.ownBase === undefined || p.own.value.trim() === this.ownBase) {
      this.ownBase = config.proxy_list;
      if (p.own.value !== this.ownBase) { p.own.value = this.ownBase; fit(p.own); }
      p.apply.disabled = true;
    }
    if (document.activeElement !== p.minutes) p.minutes.value = Math.max(1, Math.round(config.proxy_active_seconds / 60));
    setAttr(p.cookies, 'aria-checked', config.proxy_with_cookies === 'true');
    p.off.disabled = !proxy.active || proxy.mode === 'always';
    show(p.off, proxy.mode !== 'off');
  }
}
