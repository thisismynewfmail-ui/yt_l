// Interface sounds, synthesised on the spot. Off until switched on in SETTINGS.

import { store } from './store.js';

let context = null;

function play(notes, volume = 0.05) {
  if (!store.prefs.sound) return;
  try {
    context ||= new AudioContext();
    if (context.state === 'suspended') context.resume();
    const filter = context.createBiquadFilter();
    filter.type = 'bandpass';
    filter.frequency.value = 1500;
    filter.Q.value = 0.6;
    filter.connect(context.destination);
    let at = context.currentTime + 0.005;
    for (const [frequency, length, type = 'square', slide = 1] of notes) {
      const tone = context.createOscillator();
      const gain = context.createGain();
      tone.type = type;
      tone.frequency.setValueAtTime(frequency, at);
      tone.frequency.exponentialRampToValueAtTime(frequency * slide, at + length);
      gain.gain.setValueAtTime(0, at);
      gain.gain.linearRampToValueAtTime(volume, at + 0.004);
      gain.gain.exponentialRampToValueAtTime(0.0001, at + length);
      tone.connect(gain).connect(filter);
      tone.start(at);
      tone.stop(at + length + 0.02);
      at += length * 0.8;
    }
  } catch { /* no audio device */ }
}

export const sound = {
  hover: () => play([[2100, 0.018, 'sine']], 0.018),
  press: () => play([[880, 0.03], [1320, 0.04]], 0.04),
  open: () => play([[420, 0.05, 'sawtooth', 1.8], [980, 0.06]], 0.035),
  close: () => play([[980, 0.05], [420, 0.06, 'sawtooth', 0.6]], 0.035),
  ok: () => play([[990, 0.06], [1480, 0.1]], 0.045),
  bad: () => play([[220, 0.12, 'sawtooth'], [170, 0.2, 'sawtooth']], 0.07),
  saved: () => play([[740, 0.06, 'triangle'], [1110, 0.06, 'triangle'], [1660, 0.16, 'triangle']], 0.07),
  start: () => play([[180, 0.18, 'sawtooth', 3.2], [1200, 0.08]], 0.045),
};
