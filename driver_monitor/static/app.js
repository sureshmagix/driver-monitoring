import {browserPacket, MAX_JPEG, previewPacket, STALE, VERSION} from './protocol.js';
import {badge, createSignals, el, groups, overlay, renderSignals} from './view.js';
import {setupCalibration} from './calibration.js';

const video = el('video');
const canvas = document.createElement('canvas');
const context = canvas.getContext('2d', {alpha:false});
const previewCanvas = el('rtsp-canvas');
const preview = previewCanvas.getContext('2d', {alpha:false});
const form = el('session-form');
const featureLabels = {eyes:'Eye activity', mouth:'Mouth activity', pose:'Head pose', winks:'Wink candidates', gestures:'Gesture demo'};
const alertLabels = {eye_closure:'Prolonged eye closure', perclos:'Elevated PERCLOS', yawns:'Repeated yawn-like events',
  head_away:'Head away', head_down:'Head down', tracking_lost:'Tracking lost'};
const thresholdLabels = {left_eye:'Left eye closure (EAR)', right_eye:'Right eye closure (EAR)', blink_min:'Minimum blink (s)',
  blink_max:'Maximum blink (s)', eye_closure:'Closure alert (s)', perclos:'PERCLOS fraction (0–1)', window:'Rolling window (s)',
  coverage:'Minimum coverage (0–1)', max_gap:'Maximum observation gap (s)', mouth:'Mouth opening (MAR)',
  yawn_duration:'Yawn-like duration (s)', yawn_count:'Repeated event count', yaw:'Yaw limit (°)', pitch:'Pitch limit (°)',
  roll:'Roll limit (°)', neutral_yaw:'Neutral yaw (°)', neutral_pitch:'Neutral pitch (°)', neutral_roll:'Neutral roll (°)',
  away_duration:'Head away alert (s)', down_duration:'Head down alert (s)', tracking_lost:'Tracking lost alert (s)', cooldown:'Alert cooldown (s)'};
const calibration = setupCalibration();
let options;
let active = null;
let audio = null;
let gesture = null;

function notice(message, error = false) {
  const node = el('notice');
  node.textContent = message;
  node.hidden = !message;
  node.dataset.tone = error ? 'error' : 'info';
}

function sourceState(value, detail) {
  badge('source-state', value);
  el('empty-title').textContent = value === 'Idle' ? 'No active feed' : value;
  el('empty-detail').textContent = detail;
}

function sourceFields() {
  const kind = el('source').value;
  el('webcam-fields').hidden = kind !== 'webcam';
  el('file-fields').hidden = kind !== 'file';
  for (const id of ['rtsp-address','rtsp-fields','test-rtsp']) el(id).hidden = kind !== 'rtsp';
  el('rtsp-url').required = kind === 'rtsp';
  el('file').required = kind === 'file';
  for (const input of el('rtsp-fields').querySelectorAll('input,select')) input.disabled = kind !== 'rtsp' || !!active;
  el('start').disabled = !options || !!active || (kind === 'rtsp' && !options.rtsp.available);
  el('test-rtsp').disabled = !options?.rtsp.available || !!active;
  el('start').textContent = kind === 'rtsp' ? 'Connect' : 'Start monitoring';
  el('stop').textContent = kind === 'rtsp' ? 'Disconnect' : 'Stop';
  el('stop').hidden = !active;
  for (const id of ['source','backend','camera','file','rtsp-url']) el(id).disabled = !!active;
}

function addChecks(parent, labels, prefix, checked) {
  for (const [name, label] of Object.entries(labels)) {
    const wrapper = document.createElement('label');
    wrapper.className = 'check';
    const input = document.createElement('input');
    input.type = 'checkbox';
    input.id = prefix + name;
    input.checked = checked(name);
    wrapper.append(input, label);
    el(parent).append(wrapper);
  }
}

function makeSettings() {
  for (const backend of options.backends) {
    const label = backend.name + (backend.unavailable ? ' · unavailable' : '');
    const option = new Option(label, backend.id);
    option.disabled = !!backend.unavailable;
    option.title = backend.unavailable || backend.capabilities.join(', ');
    el('backend').add(option);
  }
  for (const transport of options.rtsp.transports) el('transport').add(new Option(transport.toUpperCase(), transport));
  for (const [key, value] of Object.entries(options.thresholds)) {
    const label = document.createElement('label');
    label.textContent = thresholdLabels[key];
    const input = document.createElement('input');
    input.id = 'threshold-' + key;
    input.type = 'number';
    input.step = 'any';
    input.value = value;
    label.append(input);
    el('thresholds').append(label);
  }
  el('restore').onclick = () => {
    for (const [key, value] of Object.entries(options.thresholds)) el('threshold-' + key).value = value;
  };
  addChecks('features', featureLabels, 'feature-', name => !['winks','gestures'].includes(name));
  addChecks('alerts-settings', alertLabels, 'alert-', () => true);
}

function sessionSettings(test) {
  const number = id => el(id).valueAsNumber;
  const source = el('source').value;
  const settings = {type:test ? 'test' : 'start', v:VERSION, source, width:Number(el('width').value)};
  if (source === 'rtsp') settings.rtsp = {
    url: el('rtsp-url').value.trim(), name: el('rtsp-name').value.trim() || 'IP camera', transport: el('transport').value,
    preview_fps: number('preview-fps'), open_timeout_ms: number('open-timeout'), read_timeout_ms: number('read-timeout'),
    retry_s: number('retry-s'), reconnect: el('reconnect').checked
  };
  if (test) return settings;
  settings.backend = el('backend').value;
  settings.fps = number('fps');
  settings.quality = number('quality');
  settings.thresholds = Object.fromEntries(Object.keys(options.thresholds).map(key => [key, number('threshold-' + key)]));
  settings.features = Object.fromEntries(Object.keys(featureLabels).map(key => [key, el('feature-' + key).checked]));
  settings.alerts = Object.keys(alertLabels).filter(key => el('alert-' + key).checked);
  settings.logging = el('logging').checked;
  const saved = calibration.selected();
  if (saved && ['mediapipe','lbf'].includes(saved.backend) && saved.threshold && typeof saved.threshold === 'object') settings.calibration = saved;
  return settings;
}

async function cameras() {
  try {
    const devices = await navigator.mediaDevices?.enumerateDevices();
    if (!devices) return;
    const camera = el('camera');
    const previous = camera.value;
    camera.replaceChildren(new Option('Default camera', ''));
    for (const device of devices.filter(d => d.kind === 'videoinput' && d.deviceId)) {
      camera.add(new Option(device.label || 'Camera ' + camera.options.length, device.deviceId));
    }
    if ([...camera.options].some(option => option.value === previous)) camera.value = previous;
  } catch { /* Camera names can be unavailable until permission is granted. */ }
}

function clearReadings(session, hidePreview = false) {
  session.result = null;
  session.resultAt = 0;
  renderSignals(null);
  draw();
  if (hidePreview) {
    session.previewSeed++;
    session.previewFrame = session.highestPreview = 0;
    session.pendingPreview = null;
    previewCanvas.hidden = true;
    el('empty').hidden = false;
  }
  el('presence').textContent = 'Face presence unavailable';
  el('alert-banner').hidden = true;
  session.lastPresence = null;
  session.lastGestures = [];
}

function draw() {
  const s = active;
  overlay(s?.result, s?.previewFrame, s?.id, s?.resultAt, s?.settings.source === 'rtsp');
}

function stop(detail = 'Select a source and start monitoring.', error = false, label = 'Idle') {
  const s = active;
  if (s) {
    active = null;
    clearTimeout(s.reconnectTimer);
    s.socket?.close();
    s.stream?.getTracks().forEach(track => track.stop());
    if (s.videoCallback != null) video.cancelVideoFrameCallback?.(s.videoCallback);
    video.pause();
    video.srcObject = null;
    video.removeAttribute('src');
    video.load();
    if (s.objectUrl) URL.revokeObjectURL(s.objectUrl);
    clearReadings(s, true);
  }
  video.hidden = true;
  video.controls = false;
  el('active-model').textContent = 'No active model';
  el('gesture-panel').hidden = true;
  gesture = null;
  calibration.session(null);
  sourceFields();
  sourceState(label, detail);
  el('log-label').textContent = el('logging').checked ? 'Log armed' : 'Log off';
  notice(error || label === 'Test passed' ? detail : '', error);
}

const cameraErrors = {
  NotAllowedError:'Camera access denied. Allow the camera in the browser and macOS privacy settings.',
  NotFoundError:'No matching camera was found. Select the default camera or reconnect your device.',
  NotReadableError:'The camera could not start. Close other apps using it and retry.',
  OverconstrainedError:'The selected camera or capture setting is unavailable. Try the default camera.'
};
async function prepareVideo(session) {
  const {settings} = session;
  if (settings.source === 'webcam') {
    if (!window.isSecureContext || !navigator.mediaDevices?.getUserMedia) {
      throw new Error('Webcam capture requires a supported browser and a secure context. Open the localhost dashboard.');
    }
    const deviceId = el('camera').value;
    const stream = await navigator.mediaDevices.getUserMedia({
      audio:false, video: {width:{ideal:settings.width}, ...(deviceId ? {deviceId:{exact:deviceId}} : {})}
    });
    if (active !== session) {
      stream.getTracks().forEach(track => track.stop());
      return;
    }
    session.stream = stream;
    video.srcObject = stream;
    for (const track of stream.getVideoTracks()) track.onended = () => {
      if (active === session) stop('Camera disconnected. Choose a camera and restart.', true, 'Disconnected');
    };
    void cameras();
  } else {
    const file = el('file').files[0];
    if (!file) throw new Error('Choose a video file.');
    session.objectUrl = URL.createObjectURL(file);
    video.src = session.objectUrl;
    video.controls = true;
  }
  await video.play();
  if (active !== session) return;
  video.hidden = false;
  el('empty').hidden = true;
  if (video.requestVideoFrameCallback) watchVideo(session);
}

async function start(test) {
  if (active) return;
  const inputs = [el('rtsp-url'), ...el('rtsp-fields').querySelectorAll('input,select')];
  if (test ? !inputs.every(input => input.reportValidity()) : !form.reportValidity()) return;
  const settings = sessionSettings(test);
  if (el('sound').checked && !audio) prepareAudio();
  const s = active = {
    settings, test, attempts:0, previewFrame:0, highestPreview:0, previewSeed:0, sequence:0,
    busy:null, lastSample:0, lastMedia:null, resultAt:0, result:null, ready:false, id:null, captureFps:null, epoch:0
  };
  sourceFields();
  sourceState('Connecting', settings.rtsp ? settings.rtsp.name + ' · opening RTSP' : 'Waiting for the browser source');
  notice('');
  try {
    if (settings.source !== 'rtsp') await prepareVideo(s);
    if (active === s) connect(s);
  } catch (error) {
    if (active === s) stop(cameraErrors[error.name] || error.message || 'This source could not be opened.', true, 'Disconnected');
  }
}

function connect(s) {
  const url = new URL('/ws', location.href);
  url.protocol = location.protocol === 'https:' ? 'wss:' : 'ws:';
  const socket = s.socket = new WebSocket(url);
  socket.binaryType = 'arraybuffer';
  s.ready = false;
  s.sequence = 0;
  s.lastMedia = null;
  s.id = null;
  s.busy = null;
  const usesRtsp = s.settings.source === 'rtsp';
  s.deadline = performance.now() + (s.test ? (s.settings.rtsp.open_timeout_ms + s.settings.rtsp.read_timeout_ms + 5000) : 15000);
  socket.onopen = () => {
    if (active === s && s.socket === socket) socket.send(JSON.stringify(s.settings));
  };
  socket.onmessage = ({data}) => {
    if (active !== s || s.socket !== socket) return;
    if (typeof data !== 'string') {
      if (usesRtsp && s.ready && s.streaming) queuePreview(s, data);
      return;
    }
    let message;
    try { message = JSON.parse(data); } catch { return; }
    if (message.v !== VERSION || (s.id && message.session !== s.id)) return;
    if (message.type === 'ready') {
      s.id = message.session;
      s.ready = true;
      s.deadline = 0;
      el('active-model').textContent = message.name + (message.calibrated ? ' · calibrated' : '');
      const detail = [...message.fallback];
      if (message.recalibrate) detail.push('Saved calibration applies to another backend. Calibrate this backend to use its own thresholds.');
      notice(detail.join(' · '));
      calibration.session(message.backend, message.capabilities, s.settings.features);
      el('gesture-panel').hidden = !s.settings.features.gestures;
      for (const button of el('gesture-buttons').querySelectorAll('button')) {
        const key = {blink:'eyes', turn:'pose', smile:'smile'}[button.dataset.gesture];
        button.disabled = !message.capabilities.includes(key) || !s.settings.features[key === 'smile' ? 'mouth' : key];
      }
      el('log-label').textContent = s.settings.logging ? 'Log on' : 'Log off';
    } else if (message.type === 'status') {
      if (message.state === 'tested') { stop(message.detail, false, 'Test passed'); return; }
      if (message.state === 'disconnected') { stop(message.detail, true, 'Disconnected'); return; }
      s.streaming = message.state === 'streaming';
      const label = message.state[0].toUpperCase() + message.state.slice(1);
      sourceState(label, (s.settings.rtsp?.name ? s.settings.rtsp.name + ' · ' : '') + message.detail);
      if (!s.streaming) clearReadings(s, usesRtsp);
      if (s.busy && message.frame === s.busy.id) s.busy = null;
    } else if (message.type === 'error') {
      stop(message.detail, true, 'Disconnected');
    } else if (message.type === 'result' && s.ready) {
      if (!usesRtsp) {
        if (!s.busy || s.busy.id !== message.frame) return;
        const {sent, epoch} = s.busy;
        s.busy = null;
        if (epoch !== s.epoch || performance.now() - sent > STALE) return;
        message.latency_ms = performance.now() - sent;
        message.capture_fps = s.captureFps;
        sourceState('Streaming', '');
      }
      if (message.latency_ms > STALE || (s.result && message.frame <= s.result.frame)) return;
      s.attempts = 0;
      s.resultAt = performance.now() - message.latency_ms;
      s.result = message;
      renderSignals(message);
      draw();
      calibration.result(message);
      handleEvents(message);
    }
  };
  socket.onclose = () => {
    if (active !== s || s.socket !== socket) return;
    s.ready = s.streaming = false;
    s.busy = null;
    s.deadline = 0;
    clearReadings(s, usesRtsp);
    if (s.test || s.attempts >= 5) {
      stop('The local monitoring server did not respond. Check that it is running and retry.', true, 'Disconnected');
      return;
    }
    const delay = Math.min(500 * 2 ** s.attempts++, 8000);
    sourceState('Reconnecting', 'Reopening the local connection');
    s.reconnectTimer = setTimeout(() => { if (active === s) connect(s); }, delay);
  };
}

function queuePreview(s, data) {
  const packet = previewPacket(data);
  if (!packet || packet.id <= s.highestPreview) return;
  s.highestPreview = packet.id;
  s.pendingPreview = packet;
  if (!s.decoding) void decodePreview(s);
}

async function decodePreview(s) {
  s.decoding = true;
  try {
    while (s.pendingPreview && active === s && s.streaming) {
      const packet = s.pendingPreview;
      s.pendingPreview = null;
      const generation = s.previewSeed;
      try {
        const bitmap = await createImageBitmap(packet.image);
        if (active === s && s.streaming && s.previewSeed === generation && packet.id > s.previewFrame) {
          previewCanvas.width = bitmap.width;
          previewCanvas.height = bitmap.height;
          preview.drawImage(bitmap, 0, 0);
          s.previewFrame = packet.id;
          s.previewAt = performance.now();
          previewCanvas.hidden = false;
          el('empty').hidden = true;
          draw();
        }
        bitmap.close();
      } catch { /* Drop a preview that failed to decode. */ }
    }
  } finally { s.decoding = false; }
}

function watchVideo(s) {
  s.videoCallback = video.requestVideoFrameCallback((now, metadata) => {
    if (active !== s) return;
    if (s.settings.source === 'webcam') {
      const previous = s.captureReading;
      if (!previous || now - previous.at >= 750) {
        s.captureFps = previous ? (metadata.presentedFrames - previous.frames) * 1000 / (now - previous.at) : null;
        s.captureReading = {at:now, frames:metadata.presentedFrames};
      }
    }
    sample(s, now, metadata.mediaTime);
    watchVideo(s);
  });
}

function sample(s, now, mediaTime) {
  if (!s.ready || s.busy || video.paused || video.seeking || video.readyState < 2 || !video.videoWidth ||
      !Number.isFinite(mediaTime) || (s.lastMedia != null && mediaTime <= s.lastMedia) ||
      now - s.lastSample < 1000 / s.settings.fps || s.socket?.readyState !== WebSocket.OPEN) return;
  const scale = Math.min(1, s.settings.width / video.videoWidth, 1280 / video.videoHeight);
  canvas.width = Math.max(1, Math.round(video.videoWidth * scale));
  canvas.height = Math.max(1, Math.round(video.videoHeight * scale));
  context.drawImage(video, 0, 0, canvas.width, canvas.height);
  const entry = s.busy = {id:++s.sequence, epoch:s.epoch, sent:performance.now()};
  s.lastSample = now;
  s.lastMedia = mediaTime;
  const socket = s.socket;
  canvas.toBlob(jpeg => {
    if (active !== s || s.socket !== socket || socket.readyState !== WebSocket.OPEN || s.busy !== entry) return;
    if (entry.epoch !== s.epoch || !jpeg || jpeg.size > MAX_JPEG) { s.busy = null; return; }
    const stamp = s.settings.source === 'file' ? mediaTime : now / 1000;
    socket.send(browserPacket(entry.id, stamp, jpeg));
  }, 'image/jpeg', s.settings.quality / 100);
}

function resetObservations() {
  const s = active;
  if (!s || s.settings.source !== 'file') return;
  s.epoch++;
  s.lastMedia = null;
  clearReadings(s);
  if (s.ready && s.socket.readyState === WebSocket.OPEN) s.socket.send(JSON.stringify({type:'reset', v:VERSION}));
}
for (const name of ['seeking','pause','ended','ratechange','waiting']) video.addEventListener(name, resetObservations);
video.addEventListener('error', () => {
  if (active && !video.hidden) stop('The browser could not decode this video.', true, 'Disconnected');
});

function prepareAudio() {
  try {
    const Audio = window.AudioContext || window.webkitAudioContext;
    if (Audio) {
      audio = new Audio();
      void audio.resume().catch(() => {});
    }
  } catch { /* Audio is optional. */ }
}

function handleEvents(message) {
  const activeAlerts = Object.keys(alertLabels).filter(key => message.readings[key]?.status === 'Alert');
  const banner = el('alert-banner');
  const text = activeAlerts.map(key => alertLabels[key]).join(' · ');
  if (banner.textContent !== text) banner.textContent = text;
  banner.hidden = !text;
  if (message.alerts.length && el('sound').checked && !el('mute').checked && audio?.state === 'running') {
    const oscillator = audio.createOscillator(), volume = audio.createGain();
    oscillator.frequency.value = 650;
    volume.gain.setValueAtTime(0.09, audio.currentTime);
    volume.gain.exponentialRampToValueAtTime(0.001, audio.currentTime + 0.2);
    oscillator.connect(volume).connect(audio.destination);
    oscillator.start();
    oscillator.stop(audio.currentTime + 0.2);
  }
  if (el('logging').checked) for (const event of message.events) {
    const li = document.createElement('li');
    const label = alertLabels[event.type] || event.type.replaceAll('_',' ');
    li.textContent = new Date(event.at).toLocaleString() + ' · ' + label + ' · ' + event.value + ' ' + event.unit;
    const log = el('event-log');
    log.prepend(li);
    while (log.children.length > 200) log.lastChild.remove();
  }
  if (active?.settings.features.gestures) {
    const face = message.readings.face.value;
    const previous = active.lastPresence;
    active.lastPresence = face;
    const transition = previous === 0 && face > 0 ? ' · entered' : previous > 0 && face === 0 ? ' · left' : '';
    el('presence').textContent = face === 0 ? 'No face detected' + transition
      : (message.count_capped ? 'At least ' : '') + face + (face === 1 ? ' face present' : ' faces present') + transition;
    const prior = active.lastGestures || [];
    active.lastGestures = message.gestures;
    if (gesture && message.gestures.includes(gesture.kind) && !prior.includes(gesture.kind)) {
      el('gesture').textContent = 'Prompted gesture detected.';
      gesture = null;
    }
  }
}

form.onsubmit = event => {event.preventDefault(); void start(false);};
el('test-rtsp').onclick = () => void start(true);
el('stop').onclick = () => stop();
el('source').onchange = () => {
  sourceFields();
  notice(el('source').value === 'rtsp' && !options?.rtsp.available ? 'This OpenCV build has no supported RTSP backend.' : '');
};
el('clear-log').onclick = () => el('event-log').replaceChildren();
el('sound').onchange = () => { if (el('sound').checked) audio ? void audio.resume().catch(() => {}) : prepareAudio(); };
el('logging').onchange = () => {
  el('log-label').textContent = el('logging').checked ? (active?.settings.logging ? 'Log on' : 'Log armed') : 'Log off';
};
el('split').oninput = () => el('workspace').style.setProperty('--left', el('split').value + '%');
el('overlays').onchange = () => {
  el('viewport').classList.toggle('mirrored', el('mirror').checked);
  draw();
};
for (const button of el('gesture-buttons').querySelectorAll('button')) button.onclick = () => {
  gesture = {kind:button.dataset.gesture, expires:performance.now() + 8000};
  el('gesture').textContent = button.textContent + ' within eight seconds.';
};
window.addEventListener('pagehide', () => stop());
navigator.mediaDevices?.addEventListener('devicechange', cameras);
new ResizeObserver(draw).observe(el('viewport'));
setInterval(() => {
  const s = active;
  const now = performance.now();
  calibration.tick();
  if (gesture && now >= gesture.expires) {
    gesture = null;
    el('gesture').textContent = 'Prompt expired. Choose a gesture to try again.';
  }
  if (!s) return;
  if ((s.deadline && now > s.deadline) || (s.busy && now - s.busy.sent > 3500)) {
    s.deadline = 0;
    s.socket?.close(4000, 'timeout');
  }
  if (s.result && now - s.resultAt > STALE) clearReadings(s);
  if (!previewCanvas.hidden && now - s.previewAt > STALE) {
    previewCanvas.hidden = true;
    s.previewFrame = 0;
    el('empty').hidden = false;
    sourceState('Waiting', 'Waiting for RTSP preview');
    draw();
  }
  if (!video.requestVideoFrameCallback && s.settings.source !== 'rtsp') sample(s, now, video.currentTime);
}, 80);

createSignals();
renderSignals(null);
void cameras();
try {
  const response = await fetch('/api/options');
  if (!response.ok) throw new Error();
  options = await response.json();
  if (options.version !== VERSION) throw new Error();
  makeSettings();
  sourceFields();
} catch { notice('Could not load monitoring settings. Check the local server and reload.', true); }
