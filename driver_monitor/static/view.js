import {matchingResult} from './protocol.js';

export const el = id => document.getElementById(id);
export const groups = {
  'Face & tracking': {face:'Face count', tracking:'Monitored face', tracking_lost:'Tracking lost'},
  'Eye activity': {left_eye:'Left eye', right_eye:'Right eye', eye_closure:'Continuous closure', blinks:'Rolling blinks',
    blink_rate:'Blink rate', perclos:'PERCLOS', coverage:'Eye observation coverage', wink:'Wink candidate'},
  'Mouth activity': {mouth:'Mouth opening', mouth_duration:'Open duration', yawns:'Yawn-like events'},
  'Head pose': {yaw:'Yaw', pitch:'Pitch', roll:'Roll', head_away:'Head away', head_down:'Head down'}
};
const tone = state => ({Detected:'good', Normal:'good', Alert:'error', Warning:'warn', 'Tracking lost':'warn',
  'Insufficient data':'warn', Streaming:'good', Reconnecting:'warn', Disconnected:'error'})[state] || '';

export function badge(id, value) {
  const node = el(id);
  node.textContent = value;
  node.dataset.tone = tone(value);
}

const rows = new Map();
export function createSignals() {
  for (const [title, names] of Object.entries(groups)) {
    const group = document.createElement('section');
    group.className = 'signal-group';
    const head = document.createElement('h3');
    head.textContent = title;
    if (title === 'Head pose') {
      const direction = document.createElement('span');
      direction.id = 'direction';
      head.append(direction);
    }
    group.append(head);
    for (const [key, label] of Object.entries(names)) {
      const row = document.createElement('div');
      row.className = 'reading';
      row.innerHTML = '<div class="reading-top"><span></span><output></output></div><div class="reading-meta"><span></span><progress max="100"></progress><span></span></div>';
      const [name, status, level] = row.querySelectorAll('span');
      name.textContent = label;
      const meter = row.querySelector('progress');
      meter.setAttribute('aria-label', label + ' as percentage of threshold');
      rows.set(key, {row, status, level, meter, output: row.querySelector('output')});
      group.append(row);
    }
    el('signals').append(group);
  }
}

const fmt = n => n.toLocaleString(undefined, {maximumFractionDigits: 2});
export function renderSignals(result) {
  for (const [key, {row, status, level, meter, output}] of rows) {
    const metric = result?.readings[key];
    row.hidden = key === 'wink' && !metric;
    let state = metric?.status || 'Not available';
    if (metric?.value != null && !['Alert','Warning'].includes(state)) {
      if (key === 'left_eye' || key === 'right_eye') state = metric.status === 'Detected' ? 'Detected · closed' : 'Normal · open';
      if (key === 'mouth') state = metric.status === 'Detected' ? 'Detected · open' : 'Normal · closed';
    }
    status.textContent = state;
    row.dataset.tone = tone(metric?.status);
    const prefix = key === 'face' && result?.count_capped ? '≥' : '';
    output.textContent = metric?.value != null ? prefix + fmt(metric.value) + ' ' + metric.unit : '—';
    if (key === 'tracking' && result?.monitored != null) output.textContent = 'Face 1';
    meter.hidden = metric?.level == null;
    meter.value = metric?.level ?? 0;
    level.textContent = metric?.level != null ? Math.round(metric.level) + '% of threshold' : '';
    meter.title = metric?.threshold != null ? (metric.below ? 'Triggers below ' : 'Threshold ') + fmt(metric.threshold) + ' ' + metric.unit : '';
  }
  badge('tracking-state', result?.readings.tracking.status || 'Unavailable');
  el('direction').textContent = result?.direction || '';
  el('capture-fps').textContent = result?.capture_fps == null ? '—' : fmt(result.capture_fps) + ' fps';
  el('analysis-fps').textContent = result?.analysis_fps == null ? '—' : fmt(result.analysis_fps) + ' fps';
  el('latency').textContent = result?.latency_ms == null ? '—' : Math.round(result.latency_ms) + ' ms';
  el('dimensions').textContent = result ? result.width + ' × ' + result.height : '—';
}

export function overlay(result, frameId, session, at, rtsp) {
  const outer = el('viewport');
  const canvas = el('overlay');
  const bounds = outer.getBoundingClientRect();
  const dpr = window.devicePixelRatio || 1;
  const width = Math.round(bounds.width * dpr);
  const height = Math.round(bounds.height * dpr);
  if (canvas.width !== width || canvas.height !== height) {
    canvas.width = width;
    canvas.height = height;
  }
  const ctx = canvas.getContext('2d');
  ctx.clearRect(0, 0, width, height);
  if (!width || !height || !matchingResult(result, frameId, session, performance.now() - at, rtsp)) return;
  const video = el('video');
  const ratio = rtsp ? result.width / result.height : (video.videoWidth / video.videoHeight || result.width / result.height);
  const w = Math.min(width, height * ratio);
  const h = w / ratio;
  const left = (width - w) / 2;
  const top = (height - h) / 2;
  const xy = ([x,y]) => [left + x * w, top + y * h];
  const outline = (points, close) => {
    if (!points?.length) return;
    ctx.beginPath();
    ctx.moveTo(...xy(points[0]));
    for (const point of points.slice(1)) ctx.lineTo(...xy(point));
    if (close) ctx.closePath();
    ctx.stroke();
  };
  ctx.lineWidth = 1.8 * dpr;
  if (el('boxes').checked) result.boxes.forEach(([x,y,bw,bh], index) => {
    ctx.strokeStyle = index === result.monitored ? '#6fe8cd' : '#ffd07b';
    ctx.strokeRect(...xy([x,y]), bw * w, bh * h);
  });
  ctx.fillStyle = '#a4f1df';
  if (el('points').checked) for (const point of result.points) ctx.fillRect(...xy(point), 2 * dpr, 2 * dpr);
  ctx.strokeStyle = '#6fe8cd';
  if (el('outlines').checked) for (const points of Object.values(result.outlines)) outline(points, true);
  const box = result.boxes[result.monitored];
  const {yaw, pitch, roll} = result.values;
  if (el('pose-guide').checked && box && [yaw, pitch, roll].every(Number.isFinite)) {
    const [x,y,bw,bh] = box;
    const cx = x + bw / 2, cy = y + bh / 2;
    const rad = roll * Math.PI / 180;
    const side = bw * 0.22, rise = side * Math.sin(rad) * ratio;
    ctx.strokeStyle = '#f6d27d';
    outline([[cx - side * Math.cos(rad), cy - rise], [cx + side * Math.cos(rad), cy + rise]], false);
    outline([[cx, cy], [cx - yaw / 100 * bw, cy + pitch / 100 * bh]], false);
  }
}
