import {el} from './view.js';

const LIMIT = 200;
const detectionLabels = {
  blink: 'Blink detected',
  yawn: 'Yawn-like event',
  face_entered: 'Face entered',
  face_left: 'Face left'
};
const modes = {
  off: ['Logging off', 'Turn on logging to record events.'],
  ready: ['Ready to log', 'Events will be logged when monitoring starts.'],
  restart: ['Restart to log', 'Restart monitoring to record events.'],
  recording: ['Logging on', 'New alerts and detections will appear here.']
};
const number = new Intl.NumberFormat(undefined, {maximumFractionDigits: 2});
const date = new Intl.DateTimeFormat(undefined, {year:'numeric', month:'short', day:'numeric'});
const time = new Intl.DateTimeFormat(undefined, {hour:'numeric', minute:'2-digit', second:'2-digit'});

function reading({value, unit}) {
  if (value === 1 && unit === 'faces') unit = 'face';
  if (value === 1 && unit === 'events') unit = 'event';
  return number.format(value) + (['%', '°'].includes(unit) ? '' : ' ') + unit;
}

function createEntry(event, alertLabels) {
  const isAlert = Object.hasOwn(alertLabels, event.type);
  const category = isAlert ? 'alert' : 'detection';
  const label = isAlert ? alertLabels[event.type] : detectionLabels[event.type] || event.type.replaceAll('_', ' ');
  const recorded = new Date(event.at);
  const clock = time.format(recorded);

  const row = document.createElement('tr');
  const name = row.insertCell();
  const tag = document.createElement('span');
  tag.className = 'badge';
  tag.dataset.tone = isAlert ? 'error' : 'good';
  tag.textContent = isAlert ? 'Alert' : 'Detection';
  const title = document.createElement('strong');
  title.textContent = label;
  name.append(title, tag);
  row.insertCell().textContent = reading(event);
  const stamp = document.createElement('time');
  stamp.dateTime = recorded.toISOString();
  const day = document.createElement('small');
  day.textContent = date.format(recorded);
  stamp.append(clock, day);
  row.insertCell().append(stamp);
  return {row, category, label, clock, dateTime:stamp.dateTime};
}

export function setupEventLog(alertLabels) {
  const entries = [];
  const filter = el('event-filter');
  const log = el('event-log');
  const clear = el('clear-log');
  const latestTime = el('latest-time');
  const label = el('log-label');
  let mode = 'off';

  function renderEmpty() {
    const hasHistory = entries.length > 0;
    el('event-empty-title').textContent = hasHistory ? 'No matching events' : 'No events logged';
    el('event-empty-detail').textContent = hasHistory ? 'Choose a different filter to see other events.' : modes[mode][1];
  }

  function render() {
    const selected = filter.value;
    let alerts = 0;
    let visible = 0;
    for (const {row, category} of entries) {
      if (category === 'alert') alerts++;
      const match = selected === 'all' || selected === category;
      row.hidden = !match;
      if (match) visible++;
    }

    el('event-total').textContent = entries.length;
    el('event-alerts').textContent = alerts;
    el('event-detections').textContent = entries.length - alerts;
    const latest = entries[0];
    el('latest-event').textContent = latest?.label ?? '—';
    latestTime.hidden = !latest;
    latestTime.textContent = latest?.clock ?? '';
    latestTime.dateTime = latest?.dateTime ?? '';
    clear.disabled = !latest;
    el('event-history').hidden = visible === 0;
    el('event-empty').hidden = visible > 0;
    renderEmpty();
  }

  filter.onchange = render;
  clear.onclick = () => {
    entries.length = 0;
    log.replaceChildren();
    render();
  };

  return {
    setMode(next) {
      if (mode === next) return;
      mode = next;
      label.textContent = modes[mode][0];
      label.dataset.tone = {recording:'good', restart:'warn'}[mode] || '';
      renderEmpty();
    },
    append(events) {
      if (!events.length) return;
      for (const event of events) {
        const entry = createEntry(event, alertLabels);
        entries.unshift(entry);
        log.prepend(entry.row);
      }
      while (entries.length > LIMIT) entries.pop().row.remove();
      render();
    }
  };
}
