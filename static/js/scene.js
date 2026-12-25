// The corridor behind the interface. One fragment shader draws it all: rays are
// intersected with the corridor analytically, so it stays cheap at any size.
// Lighting and movement follow what the app is doing.

import { reducedMotion } from './dom.js';
import { modeOf } from './queue.js';
import { store } from './store.js';

const VERTEX = 'attribute vec2 at; void main() { gl_Position = vec4(at, 0., 1.); }';

const FRAGMENT = `
precision highp float;
uniform vec2 size;
uniform float time, travel, sweep, shield, alarm, flow;
uniform vec2 look;
uniform vec3 key, accent;

const float P = 4.4;            // length of one section of the corridor
const float SECTIONS = 48.;     // after this many it repeats, which keeps numbers small

float hash(float n) { return fract(sin(n * 127.1) * 43758.5453); }
float hash(vec2 p) { return fract(sin(dot(p, vec2(127.1, 311.7))) * 43758.5453); }
float section(float z) { return mod(floor(z / P), SECTIONS); }
float box(vec2 p, vec2 b) { vec2 q = abs(p) - b; return length(max(q, 0.)) + min(max(q.x, q.y), 0.); }

/* Lamps misbehave now and then. */
float lamp(float s) {
  float mood = hash(s * 3.7 + 1.3);
  float f = 1.;
  if (mood > .8) f = .35 + .65 * step(.36, hash(floor(time * 11.) + s));
  else if (mood > .62) f = .82 + .18 * sin(time * 2.1 + s * 5.);
  return f * (.72 + .28 * hash(s + 9.1));
}

void side(vec2 n, float d, float id, vec2 o, vec2 r, inout float t, inout float hit, inout vec2 normal) {
  float v = dot(n, r);
  if (v > 1e-5) {
    float s = (d - dot(n, o)) / v;
    if (s < t) { t = s; hit = id; normal = -n; }
  }
}

/* Where a ray leaves the corridor's cross-section, made smaller by inset. */
float leave(vec2 o, vec2 r, float inset, out float hit, out vec2 normal) {
  float t = 1e4;
  const float S = .70711;
  side(vec2(0., -1.), 1.22 - inset * .12, 1., o, r, t, hit, normal);
  side(vec2(0., 1.), 1.36 - inset, 2., o, r, t, hit, normal);
  side(vec2(1., 0.), 2.05 - inset, 3., o, r, t, hit, normal);
  side(vec2(-1., 0.), 2.05 - inset, 4., o, r, t, hit, normal);
  side(vec2(S, S), 2.09 - inset, 5., o, r, t, hit, normal);
  side(vec2(-S, S), 2.09 - inset, 6., o, r, t, hit, normal);
  side(vec2(S, -S), 2.14 - inset * .6, 7., o, r, t, hit, normal);
  side(vec2(-S, -S), 2.14 - inset * .6, 8., o, r, t, hit, normal);
  return t;
}

float noise(vec2 p) {
  vec2 i = floor(p), f = fract(p);
  f = f * f * (3. - 2. * f);
  return mix(mix(hash(i), hash(i + vec2(1., 0.)), f.x), mix(hash(i + vec2(0., 1.)), hash(i + vec2(1., 1.)), f.x), f.y);
}

/* Riveted sheet: x = shade, y = how close to a raised edge. */
vec2 panel(vec2 p, vec2 pitch, float offset, float aa) {
  float row = floor(p.y / pitch.y);
  p.x += row * pitch.x * offset;
  vec2 cell = floor(p / pitch);
  vec2 q = (fract(p / pitch) - .5) * pitch;
  float d = -box(q, pitch * .5);                         // distance to the seam
  float detail = clamp(1.4 - aa * 16., 0., 1.);
  float seam = mix(.8, smoothstep(.012, .028 + aa, d), detail);
  float ridge = (smoothstep(.05, .062 + aa, d) - smoothstep(.074, .09 + aa, d)) * detail;
  float shade = (.72 + .4 * hash(cell + 4.)) * seam * (.74 + .5 * noise(p * vec2(1.3, 2.7)));
  return vec2(shade, ridge);
}

vec3 stars(vec3 d) {
  vec2 p = d.xy / max(abs(d.z), .15) * 9. + d.z * 7.;
  float s = hash(floor(p));
  float glow = smoothstep(.4, 0., length(fract(p) - .5));
  return vec3(.55, .65, 1.) * step(.965, s) * glow;
}

/* The room on the other side of a window. */
vec3 room(vec3 p, vec3 r, float s, float dir) {
  float t = (3.4) / max(abs(r.x), .08);
  vec3 q = p + r * t;
  vec3 c = mix(vec3(.025, .02, .07), vec3(.09, .055, .22), smoothstep(1.6, -1.4, q.y));
  c += vec3(.5, .52, .85) * smoothstep(.09, .0, abs(q.y - 1.15)) * step(.35, fract(q.z * .16 + s * .37)) * .7;
  vec2 g = fract(vec2(q.z * .9, q.y * 1.7)) - .5;
  float lit = step(.78, hash(vec2(floor(q.z * .9) + s * 7., floor(q.y * 1.7))));
  c += mix(vec3(.12, .3, 1.), vec3(1., .75, .3), step(.93, hash(vec2(floor(q.z * .9), s)))) * lit * smoothstep(.05, .0, box(g, vec2(.07, .17)));
  c += stars(r) * .35 * step(.6, hash(s + dir));
  return c;
}

void main() {
  vec2 uv = (gl_FragCoord.xy * 2. - size) / size.y;
  float bob = sin(time * .9) * .5 + sin(time * .37) * .5;
  vec3 o = vec3(look.x * .5, .08 + look.y * .22 + bob * .018, mod(travel, P * SECTIONS));
  vec3 r = normalize(vec3(uv.x * .62 + look.x * .2, uv.y * .62 + look.y * .1 - .02, 1.));
  float roll = look.x * .02 + bob * .004;
  r.xy = mat2(cos(roll), -sin(roll), sin(roll), cos(roll)) * r.xy;

  // --- geometry: the shell, and ribs standing out from it at every section
  float hit, ribHit;
  vec2 normal2, ribNormal;
  float tShell = leave(o.xy, r.xy, 0., hit, normal2);
  float tRib = leave(o.xy, r.xy, .24, ribHit, ribNormal);
  float t = tShell;
  vec3 n = vec3(normal2, 0.);
  float rib = 0.;
  const float W = .52;                                    // width of a rib
  float zr = o.z + r.z * tRib;
  float local = mod(zr, P);
  if (local < W) { t = tRib; n = vec3(ribNormal, 0.); rib = 1.; hit = ribHit; }
  else {
    float tFace = (floor(zr / P) * P + P - o.z) / r.z;     // front face of the next rib
    if (tFace < tShell) { t = tFace; n = vec3(0., 0., -1.); rib = 2.; }
  }
  t = min(t, 60.);
  vec3 p = o + r * t;
  float s = section(p.z);
  float u = mod(p.z, P);
  float aa = t * 2.2 / size.y / max(abs(dot(n, r)), .06);

  // --- surfaces
  vec3 base = vec3(.6, .12, .13);
  vec3 emit = vec3(0.);
  float gloss = .18;
  float level = .0;
  if (rib > .5) {
    base = vec3(.2, .17, .25);
    vec2 e = rib < 1.5 ? vec2(min(local, W - local), 0.) : vec2(.3, 0.);
    base *= rib < 1.5 ? mix(.55, 1.25, smoothstep(.02, .05 + aa, e.x)) : .8;
    if (rib < 1.5 && hit > 2.5 && hit < 4.5) {             // lamp let into the rib
      float d = box(vec2(local - W * .5, p.y + .1), vec2(.035, .5));
      emit += accent * (smoothstep(.02 + aa, 0., d) * 1.5 + .05 / (.02 + d * d * 60.) * .16);
    }
    gloss = .35;
  } else if (hit > 2.5 && hit < 4.5) {                     // walls
    float dir = hit < 3.5 ? 1. : -1.;
    vec2 q = vec2(p.z * dir, p.y + 1.22);
    vec2 sheet = panel(q, vec2(1.72, .82), .5, aa);
    base = mix(vec3(.56, .075, .085), vec3(.5, .09, .15), hash(floor(q / vec2(3.4, 1.7)))) * sheet.x;
    base += vec3(.5, .13, .15) * sheet.y;
    float kind = hash(s * 1.7 + dir * 13.);
    vec2 w = vec2(u - (P + W) * .5, p.y - .12);
    if (kind > .62) {                                      // window
      float d = box(w, vec2(1.25, .62));
      if (d < .0) {
        emit += room(vec3(0., p.y, p.z), r, s, dir) * 1.25;
        vec2 m = abs(fract(vec2(w.x + w.y, w.x - w.y) * 5.5) - .5);
        float mesh = smoothstep(.06 + aa * 5., .0, min(m.x, m.y));
        emit *= 1. - .55 * mesh * clamp(1.5 - aa * 24., 0., 1.);
        base = vec3(.02);
        gloss = .9;
      } else if (d < .1) {
        base = vec3(.13, .1, .15) * smoothstep(.1, .06, d);
      }
    } else if (kind > .4) {                                // keypad
      vec2 k = w - vec2(.2 * dir, -.05);
      float d = box(k, vec2(.17, .25));
      if (d < .0) {
        base = vec3(.45, .06, .07) * smoothstep(-.0, -.02, d);
        vec2 g = (k + vec2(.12, .2)) / vec2(.08, .09);
        vec2 f = abs(fract(g) - .5);
        float in3 = step(0., g.x) * step(g.x, 3.) * step(0., g.y) * step(g.y, 4.);
        emit += vec3(.05, 1., .16) * in3 * step(max(f.x, f.y), .38) * (.35 + .5 * step(.28, max(f.x, f.y))) * 1.3;
      }
      emit += vec3(.02, .5, .1) * .012 / (.02 + d * d * 8.) * step(0., d);
    } else if (kind > .28) {                               // status display
      float d = box(w, vec2(.55, .3));
      if (d < 0.) {
        float line = floor((w.y + .3) * 16. + floor(time * 1.5));
        float run = step(fract(w.x * .9 + .5), hash(line * 1.3 + s) * .9 + .06) * step(.45, fract((w.y + .3) * 16.));
        emit += accent * run * step(.2, hash(vec2(floor(w.x * 16.), line))) * .9 + accent * .06;
        base = vec3(.02);
      } else if (d < .06) base = vec3(.15, .13, .18);
      emit += accent * .01 / (.03 + d * d * 6.) * step(0., d);
    } else if (kind > .16) {                               // vent
      float d = box(w, vec2(.7, .42));
      if (d < 0.) base = mix(vec3(.05, .02, .03), vec3(.3, .07, .08), smoothstep(.25, .5, abs(fract(w.y * 11.) - .5)));
      else if (d < .05) base *= .35;
    }
  } else if (hit < 1.5) {                                   // floor
    vec2 sheet = panel(vec2(p.x + 10.25, p.z), vec2(.683, .733), 0., aa);
    base = vec3(.21, .1, .115) * sheet.x + vec3(.06, .02, .025) * sheet.y;
    gloss = .75;
  } else if (hit < 2.5) {                                   // ceiling
    vec2 sheet = panel(vec2(p.x + 10.8, p.z), vec2(1.2, 1.1), 0., aa);
    base = vec3(.27, .07, .09) * sheet.x;
    float d = box(vec2(p.x, u - (P + W) * .5), vec2(.42, .95));
    float grid = .55 + .45 * step(.12, abs(fract(p.x * 3.571) - .5) * 2. - 0.) ;
    emit += mix(key, vec3(1.), .5) * smoothstep(.03 + aa, 0., d) * lamp(s) * 2.6 * grid;
    base *= step(.0, d) * smoothstep(.0, .12, d);
  } else if (hit < 6.5) {                                   // upper corners: light channel
    base = vec3(.2, .14, .19);
    float across = dot(p.xy, vec2(hit < 5.5 ? 1. : -1., -1.) * .70711) - .49;
    float tube = smoothstep(.055 + aa, .02, abs(across));
    float wave = fract(p.z * .085 + time * .55 * flow);
    float run = pow(wave, 9.) * flow;
    emit += accent * (tube * (.55 + 3. * run) + .009 / (.02 + across * across * 5.) * (.45 + 3. * run));
  } else {                                                  // skirting
    base = vec3(.09, .07, .1);
  }

  // --- light from the lamps overhead
  vec3 light = vec3(.016, .012, .034) + key * .014;
  float here = floor(p.z / P);
  vec3 h = vec3(0.);
  for (int i = -1; i <= 1; i++) {
    float c = here + float(i);
    vec3 L = vec3(0., 1.25, c * P + (P + W) * .5);
    vec3 v = L - p;
    float dd = dot(v, v);
    vec3 l = v / sqrt(dd);
    float power = lamp(mod(c, SECTIONS)) / (.3 + dd * 1.12);
    light += mix(key, vec3(1., .82, .8), .12) * (max(dot(n, l), 0.) * .9 + .1) * power * 4.1;
    h += key * pow(max(dot(n, normalize(l - r)), 0.), 24.) * power * 5. * gloss;
  }
  // the light channels in the corners wash the walls
  float corner = length(vec2(abs(p.x) - 1.7, p.y - 1.12));
  light += accent * (.05 + .34 * flow) / (.16 + corner * corner * 2.6);
  // contact shadows where surfaces meet
  float low = smoothstep(0., .5, p.y + 1.25), wide = smoothstep(0., .5, 2.08 - abs(p.x)), high = smoothstep(0., .4, 1.4 - p.y);
  float ao = (hit < 1.5 && rib < .5) ? wide : (hit > 2.5 && hit < 4.5) ? low * high : 1.;
  light *= .22 + .78 * ao;
  if (rib < .5) light *= .3 + .7 * smoothstep(0., .6, min(u - W, P - u) + .04);

  vec3 c = base * light + h * .25 + emit;

  // wet-looking floor: the lamps and channels mirrored in it
  if (hit < 1.5 && rib < .5) {
    vec3 m = vec3(r.x, -r.y, r.z);
    float tm = 2.58 / max(m.y, .02);
    vec3 q = p + m * tm;
    float d = box(vec2(q.x, mod(q.z, P) - (P + W) * .5), vec2(.42, .95));
    float fresnel = .12 + .6 * pow(1. - max(-r.y, 0.), 6.);
    c += mix(key, vec3(1.), .35) * lamp(section(q.z)) * smoothstep(.45, -.15, d) * fresnel * exp(-tm * .035);
    float glint = 1. - smoothstep(0., .34, abs(abs(q.x) - 1.85));
    c += accent * glint * fresnel * (.12 + .3 * flow);
  }

  // a scanning plane of light travelling down the corridor
  if (sweep > .01) {
    float at = o.z + mod(time * 7., 26.) + .5;
    float d = abs(p.z - at);
    c += accent * sweep * (.055 / (.015 + d * d * 2.) + .5 * smoothstep(1.6, 0., at - p.z) * step(p.z, at) * smoothstep(-1.6, 0., p.z - at));
  }

  // --- air: haze, and light hanging under the lamps
  float haze = 1. - exp(-t * .05);
  vec3 far = key * .012 + accent * .006;
  c = mix(c, far, haze);
  float first = floor(o.z / P);
  for (int i = 0; i < 5; i++) {
    float k = first + float(i);
    vec3 L = vec3(0., 1.2, k * P + (P + W) * .5);
    vec3 q = o - L;
    float b = dot(r, q), m = 1. / sqrt(max(dot(q, q) - b * b, .012));
    c += key * lamp(mod(k, SECTIONS)) * m * (atan((t + b) * m) - atan(b * m)) * .0105 * exp(-float(i) * .2);
  }

  // --- the security shield, up while the queue is on hold
  if (shield > .01) {
    float ts = 7.4 / r.z;
    if (ts < t + 1.) {
      vec2 q = (o + r * ts).xy - vec2(0., .06);
      float R = 1.12, len = length(q);
      float ring = smoothstep(.035, .012, abs(len - R)) * step(.12, abs(fract(atan(q.y, q.x) / 6.28318 * 6. + time * .02) - .5) + .1);
      vec3 beam = vec3(0.);
      if (len < R + .1) {
        float near = 1e3;
        for (int i = 0; i < 9; i++) {
          float a = float(i) * .69813 + time * .05;
          for (int j = 3; j < 5; j++) {
            float b = a + float(j) * .69813 + sin(time * .21 + float(i)) * .16;
            vec2 A = R * vec2(cos(a), sin(a)), B = R * vec2(cos(b), sin(b));
            vec2 e = B - A, f = q - A;
            near = min(near, length(f - e * clamp(dot(f, e) / dot(e, e), 0., 1.)));
          }
        }
        beam = vec3(.25, .6, 1.) * (.00035 / (.00016 + near * near) + .035) * smoothstep(R + .02, R - .02, len);
        c *= 1. - .35 * shield * step(len, R);
      }
      float grow = smoothstep(0., 1., shield);
      c += (vec3(.85, .95, 1.) * ring * 1.5 + beam * (.85 + .15 * sin(time * 7.)) + vec3(.2, .45, 1.) * .012 / (.02 + pow(abs(len - R), 2.) * 6.)) * grow;
    }
  }

  c *= 1. + alarm * (.55 * sin(time * 5.2) + .1);
  c = 1. - exp(-c * 1.5);
  c = pow(c, vec3(.56));
  c = max(mix(vec3(dot(c, vec3(.3, .55, .15))), c, 1.16), 0.);
  c *= 1. - .22 * dot(uv * vec2(.52, .8), uv * vec2(.52, .8));
  c += (hash(gl_FragCoord.xy + fract(time) * 91.) - .5) * .026;
  gl_FragColor = vec4(c, 1.);
}`;

/** How the corridor looks for each thing the app can be doing. */
const RED = [1.0, 0.11, 0.12];
const MOODS = {
  idle: { key: RED, accent: [0.0, 0.8, 0.56], speed: 0.1, flow: 0.12 },
  run: { key: [1.0, 0.17, 0.14], accent: [0.0, 1.0, 0.68], speed: 1.15, flow: 1 },
  scan: { key: [0.85, 0.14, 0.2], accent: [0.0, 1.0, 0.78], speed: 0.45, flow: 0.4, sweep: 1 },
  sleep: { key: [0.14, 0.3, 1.0], accent: [0.2, 0.66, 1.0], speed: 0.14, flow: 0.15 },
  hold: { key: [0.62, 0.13, 0.08], accent: [1.0, 0.5, 0.06], speed: 0.02, flow: 0.05, shield: 1 },
  alarm: { key: [1.0, 0.06, 0.05], accent: [1.0, 0.18, 0.1], speed: 0.05, flow: 0.2, alarm: 1 },
  update: { key: [0.62, 0.16, 0.42], accent: [0.2, 0.8, 1.0], speed: 0.3, flow: 0.7 },
};
const NAMES = ['speed', 'flow', 'sweep', 'shield', 'alarm'];
const flat = (mood) => [...mood.key, ...mood.accent, ...NAMES.map((name) => mood[name] || 0)];

function moodNow() {
  if (!store.state) return 'idle';
  const { stats, engine } = store.state;
  const modes = store.lists.filter((d) => store.liveOf(d.id)).map(modeOf);
  if (modes.some((m) => m === 'run' || m === 'join')) return 'run';
  if (modes.some((m) => m === 'scan' || m === 'prep')) return 'scan';
  if (modes.includes('sleep')) return 'sleep';
  if (engine.updating) return 'update';
  if (stats.held) return 'hold';
  if (!engine.ready) return 'alarm';
  return 'idle';
}

export class Scene {
  constructor(canvas) {
    this.canvas = canvas;
    this.values = flat(MOODS.idle);
    this.target = this.values;
    this.look = [0, 0];
    this.aim = [0, 0];
    this.travel = 12;
    this.clock = 20;           // starts late so that the first still frame has some variety
    this.detail = 1;           // lowered on slow graphics
    this.slowness = 0;
    this.surge = 0;
    this.loop = 0;             // only the newest loop goes on
    canvas.addEventListener('webglcontextlost', (e) => { e.preventDefault(); this.gl = null; this.running = false; });
    canvas.addEventListener('webglcontextrestored', () => { this.#prepare(); this.apply(); });
    if (!this.#prepare()) return;
    addEventListener('pointermove', (e) => {
      this.aim = [(e.clientX / innerWidth) * 2 - 1, 1 - (e.clientY / innerHeight) * 2];
    }, { passive: true });
    addEventListener('resize', () => { this.#size(); if (!this.running) this.#still(); });
    document.addEventListener('visibilitychange', () => { this.last = 0; });
    matchMedia('(prefers-reduced-motion: reduce)').addEventListener('change', () => this.apply());
    store.on('state', () => this.mood(moodNow()));
    store.on('live', () => this.mood(moodNow()));
    store.on('prefs', () => this.apply());
    this.apply();
  }

  #prepare() {
    const gl = this.canvas.getContext('webgl', { alpha: false, antialias: false, depth: false, stencil: false, powerPreference: 'low-power' });
    if (!gl) return false;
    const program = gl.createProgram();
    for (const [type, source] of [[gl.VERTEX_SHADER, VERTEX], [gl.FRAGMENT_SHADER, FRAGMENT]]) {
      const shader = gl.createShader(type);
      gl.shaderSource(shader, source);
      gl.compileShader(shader);
      gl.attachShader(program, shader);
      if (!gl.getShaderParameter(shader, gl.COMPILE_STATUS) && !gl.isContextLost()) console.warn(gl.getShaderInfoLog(shader));
    }
    gl.linkProgram(program);
    if (!gl.getProgramParameter(program, gl.LINK_STATUS)) return false;   // the CSS backdrop stays
    gl.useProgram(program);
    gl.bindBuffer(gl.ARRAY_BUFFER, gl.createBuffer());
    gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 3, -1, -1, 3]), gl.STATIC_DRAW);
    const at = gl.getAttribLocation(program, 'at');
    gl.enableVertexAttribArray(at);
    gl.vertexAttribPointer(at, 2, gl.FLOAT, false, 0, 0);
    this.at = {};
    for (const name of ['size', 'time', 'travel', 'look', 'key', 'accent', 'flow', 'sweep', 'shield', 'alarm']) this.at[name] = gl.getUniformLocation(program, name);
    this.gl = gl;
    this.#measure();
    this.#size();
    return true;
  }

  /** Time a small picture: without a graphics card the full one would be a slideshow. */
  #measure() {
    const { gl, canvas } = this;
    [canvas.width, canvas.height] = [192, 108];
    gl.viewport(0, 0, 192, 108);
    const pixel = new Uint8Array(4);
    const draw = () => { this.#draw(); gl.readPixels(0, 0, 1, 1, gl.RGBA, gl.UNSIGNED_BYTE, pixel); };
    draw();                                  // the first one includes setting up
    const started = performance.now();
    draw();
    draw();
    const each = (performance.now() - started) / 2;
    if (each > 6) this.tooSlow = true;       // over 90 ms at full size
    else if (each > 2.5) this.detail = 0.4;
    else if (each < 1) this.detail = 1.6;
  }

  #size() {
    const pixels = 330000 * this.detail;    // plenty for a soft backdrop
    const scale = Math.min(1, Math.sqrt(pixels / Math.max(1, innerWidth * innerHeight)));
    this.canvas.width = Math.max(1, Math.round(innerWidth * scale));
    this.canvas.height = Math.max(1, Math.round(innerHeight * scale));
    this.gl?.viewport(0, 0, this.canvas.width, this.canvas.height);
  }

  mood(name) {
    if (this.name === name) return;
    this.name = name;
    this.target = flat(MOODS[name]);
    if (!this.running) this.#still();
  }

  /** Something good happened: a short rush forward. */
  boost() {
    this.surge = 1;
  }

  /** Follow the BACKGROUND setting. */
  apply() {
    if (!this.gl) return;
    const wanted = store.prefs.scene;
    this.canvas.style.visibility = wanted === 'off' ? 'hidden' : '';
    const move = wanted === 'live' && !reducedMotion();
    const run = move && !this.tooSlow;
    this.canvas.classList.toggle('drift', move && !run);   // a slow camera over the still picture
    if (run && !this.running) {
      this.running = true;
      this.last = 0;
      this.loop += 1;
      this.#next();
    }
    if (!run) {
      this.running = false;
      if (wanted !== 'off') this.#still();
    }
  }

  #next() {
    const { loop } = this;
    requestAnimationFrame((now) => { if (loop === this.loop) this.#frame(now); });
  }

  #frame(now) {
    if (!this.running || !this.gl) return;
    this.#next();
    if (!this.last) { this.last = this.drawn = now; return; }
    this.#watch(now - this.last);
    this.last = now;
    const elapsed = (now - this.drawn) / 1000;
    if (elapsed < 0.03) return;             // 30 frames a second will do
    this.drawn = now;
    this.#step(Math.min(elapsed, 0.1));
    this.#draw();
  }

  /** Give up detail, and in the end movement, if the computer can't keep up. */
  #watch(interval) {
    if (interval > 500) return;
    this.slowness = this.slowness * 0.97 + interval * 0.03;
    this.settling = (this.settling || 0) + 1;
    if (this.settling < 90 || this.slowness < 34) return;
    this.settling = 0;
    this.slowness = 16;
    this.detail *= 0.5;
    if (this.detail < 0.1) { this.tooSlow = true; this.apply(); } else this.#size();
  }

  #step(dt) {
    const ease = 1 - Math.exp(-dt * 1.6);
    this.values = this.values.map((v, i) => v + (this.target[i] - v) * ease);
    this.look = this.look.map((v, i) => v + (this.aim[i] - v) * (1 - Math.exp(-dt * 2.4)));
    this.surge *= Math.exp(-dt * 1.4);
    this.clock = (this.clock + dt) % 3600;
    this.travel = (this.travel + dt * (this.values[6] + this.surge * 3)) % (4.4 * 48);
  }

  #still() {
    if (!this.gl || store.prefs.scene === 'off') return;
    this.values = [...this.target];
    this.#draw();
  }

  #draw() {
    const { gl, at, values } = this;
    gl.uniform2f(at.size, this.canvas.width, this.canvas.height);
    gl.uniform1f(at.time, this.clock);
    gl.uniform1f(at.travel, this.travel);
    gl.uniform2f(at.look, this.look[0], this.look[1]);
    gl.uniform3f(at.key, values[0], values[1], values[2]);
    gl.uniform3f(at.accent, values[3], values[4], values[5]);
    NAMES.slice(1).forEach((name, i) => gl.uniform1f(at[name], values[7 + i]));
    gl.drawArrays(gl.TRIANGLES, 0, 3);
  }
}
