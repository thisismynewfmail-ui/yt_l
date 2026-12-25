// The videos of the list on show, shared by the inventory and the FILES page.

import { api } from './api.js';
import { store } from './store.js';

class Videos {
  list = null;
  items = [];
  #seen = '';
  #busy = false;
  #listeners = [];

  on(listener) {
    this.#listeners.push(listener);
  }

  /** Fetch again whenever a count or state of the shown list moved. */
  async sync() {
    const list = store.shown;
    const seen = list ? [list.id, list.status, list.done, list.new, list.failed, list.unavailable, list.total, list.preserved, list.last_download_at].join() : '';
    const changedList = list?.id !== this.list?.id;
    this.list = list;
    if (seen === this.#seen || this.#busy) return;
    if (list) store.rememberShown(list.id);
    this.#seen = seen;
    if (changedList) { this.items = []; this.#tell(); }
    if (!list) { this.items = []; this.#tell(); return; }
    this.#busy = true;
    let answered = false;
    try {
      const items = await api.get(`/downloads/${list.id}/videos`);
      answered = true;
      if (store.shown?.id === list.id) { this.items = items; this.#tell(); }
    } catch {
      this.#seen = '';  // just removed, or the app is restarting: the next change tries again
    } finally {
      this.#busy = false;
    }
    if (answered) this.sync();  // something may have changed while waiting
  }

  #tell() {
    this.#listeners.forEach((listener) => listener());
  }
}

export const videos = new Videos();
store.on('state', () => videos.sync());
store.on('live', () => { if (store.shown?.id !== videos.list?.id) videos.sync(); });
store.on('pick', () => videos.sync());

/** How a video is drawn. */
export function slotState(video) {
  if (video.status === 'done' && video.missing) return 'lost';
  if (video.status === 'done' && !video.listed) return 'kept';
  return video.status;
}
