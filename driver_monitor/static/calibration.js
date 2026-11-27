import {el} from './view.js';

const STORAGE = 'driver-monitor-calibration-v1';
const steps = [
  ['eyes', 'Look forward with both eyes open', ['left_eye','right_eye']],
  ['eyes', 'Keep both eyes gently closed', ['left_eye','right_eye']],
  ['mouth', 'Keep your mouth closed and your face neutral', ['mouth']],
  ['mouth', 'Open your mouth comfortably', ['mouth']],
  ['pose', 'Face the camera straight on', ['yaw','pitch','roll']],
  ['pose', 'Turn your head to the side to your preferred limit', ['yaw']],
  ['pose', 'Tilt your head down to your preferred limit', ['pitch']]
];

export function setupCalibration() {
  let backend = null, available = [], sequence = [], index = 0, samples = null, collected = {}, draft = null, started = 0;
  let stored;
  try { stored = JSON.parse(localStorage.getItem(STORAGE)); } catch { /* Storage is optional. */ }
  const message = text => { el('calibration-info').textContent = text; };
  function redraw() {
    el('calibrate').disabled = !available.length || sequence.length > 0;
    el('sample').hidden = !sequence.length;
    el('sample').disabled = Boolean(samples);
    el('cancel-cal').hidden = !sequence.length;
    el('save-cal').disabled = !draft;
  }
  function cancel(text) {
    sequence = [];
    samples = null;
    if (text) message(text);
    redraw();
  }
  el('calibrate').onclick = () => {
    sequence = available;
    index = 0;
    collected = {};
    message(sequence[index][1] + ', then capture a sample.');
    redraw();
  };
  el('sample').onclick = () => {
    started = performance.now();
    samples = [];
    message(sequence[index][1] + ' for at least one second…');
    redraw();
  };
  el('cancel-cal').onclick = () => cancel('Calibration cancelled.');
  el('save-cal').onclick = () => {
    try {
      localStorage.setItem(STORAGE, JSON.stringify(draft));
      stored = draft;
      message('Calibration saved for ' + draft.backend + ' on this browser.');
    } catch { message('Browser storage is unavailable. Calibration is still applied to the page.'); }
  };
  el('forget-cal').onclick = () => {
    try { localStorage.removeItem(STORAGE); } catch { /* Storage is optional. */ }
    stored = draft = null;
    message('Saved calibration cleared. Use Restore defaults to reset the current thresholds.');
    redraw();
  };

  return {
    session(model, capabilities = [], features = {}) {
      if (model && backend && model !== backend) draft = null;
      if (model) backend = model;
      available = steps.filter(([key]) => capabilities.includes(key) && features[key]);
      cancel(model
        ? (available.length ? 'Use a single visible face and steady lighting.' : 'This session has no enabled calibration measurements.')
        : 'Start a landmark-capable session to collect calibration samples.');
    },
    selected() { return draft || stored; },
    tick() {
      if (samples && performance.now() - started > 8000) {
        samples = null;
        message('Sample timed out. Reposition your face and capture this step again.');
        redraw();
      }
    },
    result(result) {
      if (!samples) return;
      const [, label, keys] = sequence[index];
      if (result.monitored == null || !keys.every(key => Number.isFinite(result.values[key]))) {
        samples = [];
        message(label + '. Waiting for a steady, visible face.');
        return;
      }
      if (samples.length && result.stamp - samples.at(-1).stamp > 1.25) samples = [];
      samples.push({stamp: result.stamp, values: result.values});
      if (samples.length < 3 || result.stamp - samples[0].stamp < 0.9) return;
      collected[label] = Object.fromEntries(keys.map(key => {
        const sorted = samples.map(entry => entry.values[key]).sort((a,b) => a - b);
        return [key, sorted[Math.floor(sorted.length / 2)]];
      }));
      samples = null;
      index++;
      if (index < sequence.length) {
        message(sequence[index][1] + ', then capture a sample.');
        redraw();
        return;
      }
      const threshold = {};
      const data = steps.map(([, instruction]) => collected[instruction]);
      const clamp = (number, low, high) => Math.max(low, Math.min(number, high));
      const delta = (angle, neutral) => ((angle - neutral + 540) % 360) - 180;
      if (data[0]) for (const key of ['left_eye','right_eye']) {
        if (data[0][key] - data[1][key] < 0.03) return cancel('Eye samples overlap. Repeat calibration with clearer open and closed samples.');
        threshold[key] = clamp((data[0][key] + data[1][key]) / 2, 0.02, 0.8);
      }
      if (data[2]) {
        if (data[3].mouth - data[2].mouth < 0.05) return cancel('Mouth samples overlap. Repeat calibration with a clearer open sample.');
        threshold.mouth = clamp((data[3].mouth + data[2].mouth) / 2, 0.03, 1);
      }
      if (data[4]) {
        const yaw = Math.abs(delta(data[5].yaw, data[4].yaw));
        const pitch = delta(data[6].pitch, data[4].pitch);
        if (yaw < 8 || pitch < 8) return cancel('Head samples are too close to neutral. Repeat with a clearer turn and downward tilt.');
        for (const key of ['yaw','pitch','roll']) threshold['neutral_' + key] = clamp(data[4][key], -60, 60);
        threshold.yaw = clamp(yaw, 3, 85);
        threshold.pitch = clamp(pitch, 3, 85);
      }
      draft = {backend, threshold};
      cancel('Calibration will apply on the next start with this model. Save to retain it after closing the page.');
    }
  };
}
