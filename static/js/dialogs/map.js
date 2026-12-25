// The archive map: a deck plan of everything. Every list is a room and every video
// a floor tile coloured by its state; corridors join the lists in queue order.

import { el, parts, reducedMotion, rem, setAttr, setText } from '../dom.js';
import { plural } from '../format.js';
import { modeOf } from '../queue.js';
import { store } from '../store.js';
import { dialogOpen, openDialog } from './dialog.js';

const COLORS = { done: '#22c79a', fresh: '#9dffe4', failed: '#d63a48', gone: '#4a4d57', todo: '#0b3a2e' };
const LEGEND = [['done', 'Downloaded'], ['fresh', 'New'], ['todo', 'To get'], ['failed', 'Failed'], ['gone', 'Gone']];

/** Squarified treemap: rectangles for ``items`` (with .weight) filling the box. */
function layout(items, x, y, w, h) {
  const rooms = [];
  let rest = [...items].sort((a, b) => b.weight - a.weight);
  let total = rest.reduce((sum, i) => sum + i.weight, 0);
  while (rest.length) {
    const side = Math.min(w, h);
    const scale = (w * h) / total;
    const worst = (row, sum) => Math.max(...row.map((i) => {
      const thickness = (sum * scale) / side;
      const length = (i.weight * scale) / thickness;
      return Math.max(length / thickness, thickness / length);
    }));
    let row = [rest[0]];
    let sum = rest[0].weight;
    for (const item of rest.slice(1)) {
      if (worst([...row, item], sum + item.weight) > worst(row, sum)) break;
      row.push(item);
      sum += item.weight;
    }
    const thickness = (sum * scale) / side;
    let at = 0;
    for (const item of row) {
      const length = (item.weight * scale) / thickness;
      rooms.push(w >= h ? { item, x, y: y + at, w: thickness, h: length } : { item, x: x + at, y, w: length, h: thickness });
      at += length;
    }
    if (w >= h) { x += thickness; w -= thickness; } else { y += thickness; h -= thickness; }
    total -= sum;
    rest = rest.slice(row.length);
  }
  return rooms;
}

export function openMap() {
  if (dialogOpen() || !store.state) return;
  const body = el(`<div class="map"><div class="map-view" data-part="view"><canvas data-part="canvas"></canvas><div class="map-labels" data-part="labels"></div></div>
    <div class="map-foot"><ul class="legend">${LEGEND.map(([key, name]) => `<li><i style="background:${COLORS[key]}"></i>${name}</li>`).join('')}</ul><span class="hint grow" data-part="about"></span></div></div>`);
  const p = parts(body);
  const dialog = openDialog({ title: 'Map', body, size: 'huge', light: true });
  const paint = p.canvas.getContext('2d');
  const wiring = document.createElement('canvas');   // never changes, so drawn once per size
  let rooms = [];            // in queue order
  let unit = 16;
  let hovered = null;
  let frame = 0;

  /** Rows and columns for a room of ``count`` tiles, in a space of w x h. */
  const shape = (count, tile, w) => {
    const columns = Math.min(count, Math.max(Math.ceil(Math.sqrt(count * 1.9)), Math.min(count, Math.floor((unit * 8) / tile)), 1), Math.max(1, Math.floor(w / tile)));
    return [columns, Math.ceil(count / columns)];
  };

  const arrange = () => {
    const w = p.view.clientWidth;
    const h = p.view.clientHeight;
    if (!w || !h) return;
    unit = rem();
    const ratio = Math.min(devicePixelRatio || 1, 2);
    for (const canvas of [p.canvas, wiring]) [canvas.width, canvas.height] = [w * ratio, h * ratio];
    paint.setTransform(ratio, 0, 0, ratio, 0, 0);
    drawWiring(wiring.getContext('2d'), w, h, ratio);
    const items = store.lists.map((d) => ({ d, weight: Math.max(d.total, 4) ** 0.72 }));
    const margin = unit;
    const spaces = items.length ? layout(items, margin, margin, w - 2 * margin, h - 2 * margin) : [];
    const [pad, head, gap] = [unit * 0.6, unit * 2.1, unit * 1.5];
    // One scale for the whole deck: the largest tile that fits every room.
    let tile = unit * 2.4;
    for (; tile > 1.5; tile *= 0.94) {
      if (spaces.every(({ item, w: sw, h: sh }) => {
        const [columns, rows] = shape(Math.max(item.d.total, 1), tile, sw - gap - 2 * pad);
        return columns * tile <= sw - gap - 2 * pad && rows * tile <= sh - gap - head - pad;
      })) break;
    }
    rooms = items.map(({ d }) => {
      const space = spaces.find((s) => s.item.d === d);
      const [columns, rows] = shape(Math.max(d.total, 1), tile, space.w - gap - 2 * pad);
      const rw = Math.min(Math.max(columns * tile + 2 * pad, unit * 15), space.w - gap * 0.6);
      const rh = Math.min(rows * tile + head + pad, space.h - gap * 0.6);
      return { d, tile, columns, w: rw, h: rh, x: Math.round(space.x + (space.w - rw) / 2), y: Math.round(space.y + (space.h - rh) / 2), seed: d.id };
    });
    p.labels.replaceChildren(...rooms.map((room) => {
      const button = el('<button type="button"><span></span><small></small></button>');
      button.style.cssText = `left:${room.x}px;top:${room.y}px;width:${room.w}px;height:${room.h}px`;
      const enter = () => { hovered = room; describe(); };
      button.addEventListener('pointerenter', enter);
      button.addEventListener('focus', enter);
      button.addEventListener('pointerleave', () => { hovered = null; describe(); });
      button.addEventListener('blur', () => { hovered = null; describe(); });
      button.addEventListener('click', () => {
        if (store.picked !== room.d.id) store.pick(room.d.id);
        dialog.close();
        document.querySelector(`.cell[data-id="${room.d.id}"]`)?.scrollIntoView({ block: 'center', behavior: reducedMotion() ? 'auto' : 'smooth' });
      });
      return button;
    }));
    hovered = null;
    label();
  };

  const label = () => rooms.forEach((room, i) => {
    const d = room.d = store.list(room.d.id) || room.d;
    const button = p.labels.children[i];
    setText(button.children[0], d.label);
    setText(button.children[1], d.total ? `${d.done}/${d.total}` : '?');
    setAttr(button, 'aria-label', `${d.label}: ${d.done} of ${d.total} downloaded`);
    button.className = modeOf(d);
  });
  const describe = () => {
    const d = hovered?.d;
    setText(p.about, d ? `${d.label}: ${d.total ? `${d.done} of ${plural(d.total, 'video')} downloaded` : 'not read yet'}` : 'Every room is a list and every tile a video. Click a room to go to its list');
  };

  const draw = (time) => {
    frame = requestAnimationFrame(draw);
    const w = p.view.clientWidth;
    const h = p.view.clientHeight;
    const still = reducedMotion();
    if (still) time = 0;
    paint.drawImage(wiring, 0, 0, w, h);

    // corridors, in the order the lists are worked through
    const center = (r) => [r.x + r.w / 2, r.y + r.h / 2];
    const route = new Path2D();
    rooms.forEach((room, i) => {
      if (!i) return;
      const [ax, ay] = center(rooms[i - 1]);
      const [bx, by] = center(room);
      route.moveTo(ax, ay);
      if (i % 2) { route.lineTo(bx, ay); route.lineTo(bx, by); } else { route.lineTo(ax, by); route.lineTo(bx, by); }
    });
    paint.lineJoin = 'miter';
    paint.strokeStyle = '#187a67';
    paint.lineWidth = unit * 1.05;
    paint.stroke(route);
    paint.strokeStyle = '#010705';
    paint.lineWidth = unit * 1.05 - 3;
    paint.stroke(route);
    paint.strokeStyle = 'rgba(53, 227, 180, .5)';
    paint.lineWidth = 2;
    paint.setLineDash([3, unit * 0.8]);
    paint.lineDashOffset = -time / 60;
    paint.stroke(route);
    paint.setLineDash([]);

    for (const room of rooms) {
      const { d, x, y } = room;
      const active = Boolean(store.liveOf(d.id));
      const tone = room === hovered ? '#c8fff0' : active ? '#00ffb8' : d.skip ? '#a5620e' : '#24b196';
      // alcoves along the walls
      const random = randomFrom(room.seed);
      paint.fillStyle = '#010705';
      paint.strokeStyle = tone;
      paint.lineWidth = 1.5;
      for (let i = 0; i < 5; i += 1) {
        const size = unit * (0.5 + random() * 0.7);
        const depth = unit * 0.38;
        const along = random();
        const spot = [
          [x + unit + along * (room.w - 3 * unit), y - depth, size, depth * 2], [x + unit + along * (room.w - 3 * unit), y + room.h - depth, size, depth * 2],
          [x - depth, y + unit + along * Math.max(0, room.h - 3 * unit), depth * 2, size], [x + room.w - depth, y + unit + along * Math.max(0, room.h - 3 * unit), depth * 2, size],
        ][Math.floor(random() * 4)];
        paint.fillRect(...spot);
        paint.strokeRect(...spot);
      }
      const cut = unit * 0.55;
      paint.beginPath();
      paint.moveTo(x + cut, y);
      paint.lineTo(x + room.w, y);
      paint.lineTo(x + room.w, y + room.h - cut);
      paint.lineTo(x + room.w - cut, y + room.h);
      paint.lineTo(x, y + room.h);
      paint.lineTo(x, y + cut);
      paint.closePath();
      paint.fillStyle = active ? '#02231a' : '#010d0a';
      paint.fill();
      paint.lineWidth = active || room === hovered ? 3 : 2;
      paint.stroke();

      const count = d.total;
      const { tile, columns } = room;
      const inner = Math.max(tile * 0.8, 1);
      const left = x + (room.w - columns * tile) / 2 + (tile - inner) / 2;
      const top = y + unit * 2.1;
      const known = [['done', d.done - d.new], ['fresh', d.new], ['failed', d.failed], ['gone', d.unavailable]];
      let kind = 0;
      let rest = known[0][1];
      for (let i = 0; i < count; i += 1) {
        while (kind < known.length && rest <= 0) { kind += 1; rest = known[kind]?.[1] ?? 0; }
        const name = kind < known.length ? known[kind][0] : 'todo';
        rest -= 1;
        paint.globalAlpha = d.skip ? 0.4 : active && name === 'todo' && !still ? 0.75 + 0.25 * Math.sin(time / 260 - i * 0.35) : 1;
        paint.fillStyle = COLORS[name];
        paint.fillRect(left + (i % columns) * tile, top + Math.floor(i / columns) * tile, inner, inner);
      }
      paint.globalAlpha = 1;
      if (active) {   // "you are here"
        const beat = still ? 0.4 : (time / 1100) % 1;
        const [mx, my] = [x + room.w - unit * 1.5, y + room.h];
        paint.fillStyle = '#000';
        paint.fillRect(mx - unit * 0.42, my - unit * 0.42, unit * 0.84, unit * 0.84);
        paint.strokeStyle = `rgba(255, 190, 60, ${1 - beat})`;
        paint.lineWidth = 2;
        paint.beginPath();
        paint.arc(mx, my, unit * (0.25 + beat * 0.8), 0, Math.PI * 2);
        paint.stroke();
        paint.fillStyle = '#ffbe3c';
        paint.fillRect(mx - unit * 0.22, my - unit * 0.22, unit * 0.44, unit * 0.44);
      }
    }
  };

  const resize = new ResizeObserver(arrange);
  resize.observe(p.view);
  const refresh = store.on('state', () => {
    const same = rooms.length === store.lists.length && rooms.every((r, i) => r.d.id === store.lists[i].id && r.d.total === store.lists[i].total);
    if (same) label(); else arrange();
  });
  describe();
  frame = requestAnimationFrame(draw);
  dialog.closed.then(() => { cancelAnimationFrame(frame); resize.disconnect(); store.off('state', refresh); });
}

function randomFrom(seed) {
  let state = (seed * 7919 + 13) % 2147483647;
  return () => { state = (state * 16807) % 2147483647; return state / 2147483647; };
}

/** The faint olive circuitry the game draws its maps on. */
function drawWiring(paint, w, h, ratio) {
  paint.setTransform(ratio, 0, 0, ratio, 0, 0);
  paint.fillStyle = '#000';
  paint.fillRect(0, 0, w, h);
  paint.lineWidth = 1;
  const random = randomFrom(7);
  const count = Math.round((w * h) / 5200);
  for (let i = 0; i < count; i += 1) {
    const warm = random();
    paint.strokeStyle = `rgba(${110 + warm * 70}, ${84 + warm * 30}, ${20 + warm * 20}, ${0.12 + random() * 0.26})`;
    let x = Math.round(random() * w / 6) * 6 + 0.5;
    let y = Math.round(random() * h / 6) * 6 + 0.5;
    paint.beginPath();
    paint.moveTo(x, y);
    let across = random() < 0.5;
    for (let turn = 0; turn < 1 + random() * 3; turn += 1) {
      const run = Math.round((random() - 0.5) * 60) * 6;
      if (across) x += run; else y += run;
      across = !across;
      paint.lineTo(x, y);
    }
    paint.stroke();
    if (random() < 0.3) paint.strokeRect(x - 2, y - 2, 4, 4);
  }
}
