// Small helpers shared by the editor and every feature panel.
const token = document.querySelector('meta[name=mv-token]').content;

export async function call(path, body = {}) {
  let r;
  const isFeature = path.includes('/');
  try {
    r = await fetch(`/api/${isFeature ? 'x/' : ''}${path}`, {method: 'POST', headers: {'X-MediaVideo': token, 'Content-Type': 'application/json'}, body: JSON.stringify(body)});
  } catch { throw new Error('MediaVideo is not running. Start it again on this computer.'); }
  const d = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(d.error || `Something went wrong (${r.status}).`);
  return d;
}
export const getJSON = async u => { const r = await fetch(u); if (!r.ok) throw new Error('Not available'); return r.json(); };

export function upload(file, onProgress) {
  return new Promise((ok, no) => {
    const x = new XMLHttpRequest();
    x.open('POST', `/api/upload?name=${encodeURIComponent(file.name)}`);
    x.setRequestHeader('X-MediaVideo', token);
    x.upload.onprogress = e => onProgress && onProgress(e.loaded / e.total);
    x.onload = () => { let d = {}; try { d = JSON.parse(x.responseText); } catch {} x.status === 200 ? ok(d) : no(new Error(d.error || 'The file could not be added.')); };
    x.onerror = () => no(new Error('The file could not be added. Is MediaVideo still running?'));
    x.send(file);
  });
}

// h('button.main', {onclick}, 'Text', child)
export function h(tag, props, ...kids) {
  if (props instanceof Node || typeof props === 'string' || Array.isArray(props)) { kids.unshift(props); props = null; }
  const [name, ...cls] = tag.split('.');
  const el = document.createElement(name || 'div');
  if (cls.length) el.className = cls.join(' ');
  for (const [k, v] of Object.entries(props || {})) {
    if (v == null || v === false) continue;
    if (k.startsWith('on')) el[k] = v;
    else if (k === 'style' && typeof v === 'object') for (const [a, b] of Object.entries(v)) a.startsWith('--') ? el.style.setProperty(a, b) : el.style[a] = b;
    else if (k in el && k !== 'list' && typeof v !== 'string') el[k] = v;
    else if (k === 'value' || k === 'textContent') el[k] = v;
    else el.setAttribute(k, v === true ? '' : v);
  }
  for (const c of kids.flat(3)) if (c != null && c !== false) el.append(c);
  return el;
}

const flat = k => k.flat(4).filter(c => c != null && c !== false);
export const add = (el, ...kids) => el.append(...flat(kids));            // like append, but skips empty values and opens lists
export const fill = (el, ...kids) => el.replaceChildren(...flat(kids));

const I = {
  media: '<rect x="3" y="5" width="18" height="14" rx="2"/><path d="m10 9 5 3-5 3z"/>', text: '<path d="M5 6V4h14v2M12 4v16M9 20h6"/>',
  fx: '<path d="M4 20 15 9M13 5l1-2 1 2 2 1-2 1-1 2-1-2-2-1zM19 12l.7-1.500.7 1.500 1.500.7-1.500.7-.7 1.500-.7-1.500-1.500-.7z"/>', wand: '<path d="m4 20 11-11M14 4v3M12.500 5.500h3M19 9v3M17.500 10.500h3M19 3v2M18 4h2"/>',
  check: '<path d="M12 3l7 3v6c0 4.500-3 7.500-7 9-4-1.500-7-4.500-7-9V6z"/><path d="m9 12 2 2 4-4"/>',
  link: '<path d="M10 14a4 4 0 0 0 6 .4l3-3a4 4 0 0 0-5.700-5.700L12 7M14 10a4 4 0 0 0-6-.4l-3 3a4 4 0 0 0 5.700 5.700L12 17"/>', mic: '<rect x="9" y="3" width="6" height="11" rx="3"/><path d="M5 11a7 7 0 0 0 14 0M12 18v3"/>',
  badge: '<path d="M4 4h16v10H4zM4 20c5-4 10 2 16-2"/>', folder: '<path d="M3 6a1 1 0 0 1 1-1h5l2 2h9a1 1 0 0 1 1 1v10a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1z"/>', puzzle: '<path d="M9 4a2 2 0 1 1 4 0v2h4a1 1 0 0 1 1 1v4h1a2 2 0 1 1 0 4h-1v4a1 1 0 0 1-1 1h-4v-1a2 2 0 1 0-4 0v1H5a1 1 0 0 1-1-1V7a1 1 0 0 1 1-1h4z"/>',
  play: '<path d="M7 4v16l13-8z" fill="currentColor"/>', pause: '<path d="M8 5v14M16 5v14" stroke-width="3.500"/>', back: '<path d="M6 5v14M19 5 9 12l10 7z"/>', undo: '<path d="M9 7 4 12l5 5M4 12h10a6 6 0 0 1 6 6"/>', redo: '<path d="m15 7 5 5-5 5M20 12H10a6 6 0 0 0-6 6"/>',
  cut: '<circle cx="6" cy="6" r="2.500"/><circle cx="6" cy="18" r="2.500"/><path d="M8 8l12 9M8 16 20 7"/>', trash: '<path d="M4 7h16M9 7V4h6v3M6 7l1 13h10l1-13"/>', copy: '<rect x="8" y="8" width="12" height="12" rx="2"/><path d="M16 8V5a1 1 0 0 0-1-1H5a1 1 0 0 0-1 1v10a1 1 0 0 0 1 1h3"/>',
  eye: '<path d="M2 12s4-7 10-7 10 7 10 7-4 7-10 7S2 12 2 12z"/><circle cx="12" cy="12" r="3"/>', noeye: '<path d="M3 3l18 18M6 7c-2.500 2-4 5-4 5s4 7 10 7c1.700 0 3.200-.5 4.500-1.300M10 5.200c.6-.1 1.300-.2 2-.2 6 0 10 7 10 7s-.8 1.500-2.300 3"/>',
  sound: '<path d="M4 9v6h4l5 4V5L8 9zM17 9a4 4 0 0 1 0 6"/>', mute: '<path d="M4 9v6h4l5 4V5L8 9zM17 10l4 4M21 10l-4 4"/>', magnet: '<path d="M5 4v8a7 7 0 0 0 14 0V4h-4v8a3 3 0 0 1-6 0V4zM5 8h4M15 8h4"/>', plus: '<path d="M12 5v14M5 12h14"/>', x: '<path d="M6 6l12 12M18 6 6 18"/>',
  share: '<rect x="3" y="5" width="12" height="9" rx="1.500"/><path d="M6 18h6M9 14v4"/><rect x="17" y="9" width="5" height="10" rx="1.200"/>',
  down: '<path d="M12 4v11M7 11l5 5 5-5M5 20h14"/>', gear: '<circle cx="12" cy="12" r="3"/><path d="M12 3v3M12 18v3M3 12h3M18 12h3M5.600 5.600l2.100 2.100M16.300 16.300l2.100 2.100M5.600 18.400l2.100-2.100M16.300 7.700l2.100-2.100"/>', music: '<path d="M9 18V5l11-2v13"/><circle cx="6.500" cy="18" r="2.500"/><circle cx="17.500" cy="16" r="2.500"/>', film: '<rect x="4" y="4" width="16" height="16" rx="2"/><path d="M8 4v16M16 4v16M4 9h4M4 15h4M16 9h4M16 15h4"/>',
};
export function icon(name) { const s = document.createElement('span'); s.innerHTML = `<svg viewBox="0 0 24 24" aria-hidden="true">${I[name] || I.puzzle}</svg>`; return s.firstChild; }

export function toast(text, bad = false, ms) {
  const el = h('div' + '.toast' + (bad ? '.bad' : ''), {role: bad ? 'alert' : null}, text);
  document.getElementById('toasts').append(el);
  setTimeout(() => el.remove(), ms || (bad ? 9000 : 4500));
  return el;
}
export const guard = fn => async (...a) => { try { return await fn(...a); } catch (e) { toast(e.message, true); } };

export function dialog(title, body, buttons = [], wide = false) {
  const d = h('dialog' + (wide ? '.wide' : ''), {'aria-label': title});
  const close = () => { d.close(); d.remove(); };
  d.append(h('header', h('h2', title), h('button.plain.icon', {onclick: close, 'aria-label': 'Close'}, icon('x'))), h('div', body));
  if (buttons.length) d.append(h('footer', buttons.map(([label, fn, cls]) => h('button' + (cls ? '.' + cls : ''), {onclick: guard(async () => { if (await fn() !== false) close(); })}, label))));
  d.oncancel = () => setTimeout(() => d.remove());
  document.body.append(d); d.showModal();
  return {el: d, close};
}

// ---- form fields ----
let fid = 0;
export function field(spec, value, onChange, live) {
  const id = `f${++fid}`, opts = spec.options && (Array.isArray(spec.options) ? spec.options : Object.entries(spec.options));
  const help = spec.help && h('div.dim.small', {style: 'margin-top:4px'}, spec.help);
  if (spec.type === 'bool') return h('div', h('label.check', {title: spec.help}, h('input', {type: 'checkbox', checked: !!value, onchange: e => onChange(e.target.checked)}), h('span', spec.label, help)));
  let input;
  if (spec.type === 'choice') input = h('select', {id, onchange: e => onChange(e.target.value)}, opts.map(([v, l]) => h('option', {value: v, selected: v === value}, l)));
  else if (spec.type === 'range') {
    const n = h('input', {type: 'number', id, value: String(value), min: String(spec.min), max: String(spec.max), step: String(spec.step || 1)});
    const r = h('input', {type: 'range', value: String(value), min: String(spec.min), max: String(spec.max), step: String(spec.step || 1), 'aria-label': spec.label});
    r.min = spec.min; r.max = spec.max; r.step = spec.step || 1; r.value = value;
    const set = (v, done) => { v = Math.min(spec.max, Math.max(spec.min, Number(v))); if (Number.isNaN(v)) return; (done ? onChange : live || onChange)(v); };
    r.oninput = () => { n.value = r.value; if (live) set(r.value); }; r.onchange = () => set(r.value, true);
    n.onchange = () => { r.value = n.value; set(n.value, true); };
    r.ondblclick = () => { if (spec.reset != null) { r.value = n.value = spec.reset; set(spec.reset, true); } };
    input = h('div.row', r, n);
  } else if (spec.type === 'number') input = h('input', {type: 'number', id, value: String(value ?? ''), min: String(spec.min ?? ''), max: String(spec.max ?? ''), step: 'any', onchange: e => onChange(Number(e.target.value))});
  else if (spec.type === 'color') input = h('div.row', h('input', {type: 'color', id, value: value || '#ffffff', oninput: e => (live || (() => {}))(e.target.value), onchange: e => onChange(e.target.value)}), h('span.dim.small', spec.note || ''));
  else if (spec.type === 'area') input = h('textarea', {id, value: value || '', rows: String(spec.rows || 3), placeholder: spec.placeholder || null, oninput: e => live && live(e.target.value), onchange: e => onChange(e.target.value)});
  else input = h('input', {type: spec.type === 'secret' ? 'password' : 'text', id, value: value ?? '', placeholder: spec.placeholder || null, autocomplete: 'off', onchange: e => onChange(e.target.value)});
  return h('div.field', h('label', {for: id}, spec.label), input, help);
}

export const fmtTime = t => { t = Math.max(0, t); const m = Math.floor(t / 60), s = t - m * 60; return `${m}:${s < 10 ? '0' : ''}${s.toFixed(1)}`; };
export const fmtSize = b => b > 1e9 ? (b / 1e9).toFixed(1) + ' GB' : b > 1e6 ? (b / 1e6).toFixed(0) + ' MB' : Math.ceil(b / 1e3) + ' KB';
export const uid = () => 'c_' + Math.random().toString(36).slice(2, 12);
export const clamp = (v, a, b) => Math.min(b, Math.max(a, v));
