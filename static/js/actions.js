// Commands that more than one part of the page can give.

import { api } from './api.js';
import { act, say } from './messages.js';
import { store } from './store.js';
import { confirmDialog } from './dialogs/dialog.js';

/** act(), and then a redraw: which buttons can be used may have changed meanwhile. */
async function command(work, options) {
  const result = await act(work, options);
  if (store.state) store.emit('state', store.state);
  return result;
}

/** pause, resume, recheck, run_now, skip, unskip, move_up, ... */
export function listAction(id, action, options = {}) {
  const { button, done, ...body } = options;
  return command(async () => {
    const item = await api.patch(`/downloads/${id}`, { action, ...body });
    store.patchList(item);
    return item;
  }, { button, done });
}

export async function removeList(d) {
  const sure = await confirmDialog({
    title: 'Remove list',
    text: `Remove "${d.label}" from the queue?`,
    note: 'Downloaded files stay on disk. Add the same address again and it carries on where it left off.',
    yes: 'Remove', danger: true,
  });
  if (!sure) return false;
  return (await act(() => api.remove(`/downloads/${d.id}`), { done: `Removed "${d.label}"` })) !== undefined;
}

export async function openFolder(d) {
  await act(async () => {
    try {
      const { path } = await api.post(`/downloads/${d.id}/open-folder`);
      say(`Opened ${path}`, 'success');
    } catch (error) {
      if (error.status !== 403) throw error;
      // On another device the folder can't be opened, but its path is still useful.
      await copy(d.folder, 'This only works on the computer the app runs on. Path copied instead.');
    }
  });
}

export async function copy(text, done = 'Copied') {
  try {
    await navigator.clipboard.writeText(text);
  } catch {
    const area = document.createElement('textarea'); // no clipboard access over plain http
    area.value = text;
    area.style.cssText = 'position:fixed;opacity:0';
    (document.querySelector('dialog[open]') || document.body).append(area);
    area.select();
    document.execCommand('copy');
    area.remove();
  }
  say(done, 'success');
}

export const setHeld = (held, button) => {
  const show = (value) => { store.state.stats.held = value; store.emit('state', store.state); };
  show(held);   // at once, so pressing again before the answer comes undoes it
  return command(async () => {
    try {
      await api.post(held ? '/queue/hold' : '/queue/release');
    } catch (error) {
      show(!held);
      throw error;
    }
  }, { button, done: held ? 'Queue on hold: nothing downloads until you release it' : 'Queue released' });
};

export const recheckAll = (button) => command(() => api.post('/queue/recheck'), {
  button, done: ({ queued }) => (queued ? `Checking ${queued} list(s) for new videos` : 'Nothing to check: no finished lists'),
});

export const updateEngine = (button) => command(() => api.post('/engine/update'), { button });
export const cancelEngine = (button) => command(() => api.post('/engine/cancel'), { button });
