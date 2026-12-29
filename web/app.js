import {h, icon, call, getJSON, upload, toast, guard, dialog, field, fmtTime, fmtSize, uid, clamp, add, fill} from './lib.js';
import {Preview, transLen} from './preview.js';
import {Timeline, TRACKS} from './timeline.js';

const root = document.getElementById('app');
const round = v => Math.round(v * 1000) / 1000;

class App {
  constructor() {
    this.project = null; this.selected = new Set(); this.state = null; this.panels = new Map(); this.logoRev = 0; this.jobs = []; this.waits = new Map(); this.uploads = 0;
    this.preview = new Preview(this); this.timeline = new Timeline(this);
    this.panelId = 'media'; this.clipboard = [];
  }
  async start() {
    await this.refresh(); this.boot = null; this.poll();
    const last = location.hash.slice(1);
    if (last && this.state.projects.some(p => p.id === last)) await this.open(last); else this.home();
    addEventListener('keydown', e => this.key(e));
    addEventListener('dragover', e => { if ([...(e.dataTransfer?.types || [])].includes('Files')) e.preventDefault(); });
    addEventListener('drop', e => { if (e.dataTransfer?.files.length) { e.preventDefault(); this.addFiles(e.dataTransfer.files); } });
    addEventListener('beforeunload', e => { if (this.dirty) { this.save(); e.preventDefault(); } });
    call('update.check').then(u => { this.update = u; if (u.available) { this.drawTop?.(); toast(`A new version is ready (${u.changes.length} change${u.changes.length > 1 ? 's' : ''}). See Features & updates.`); } }).catch(() => {});
  }
  async refresh() {
    this.state = await getJSON('/api/state'); this.byId = new Map(this.state.media.map(m => [m.id, m]));
    await this.loadFeatures();
  }
  media(id) { return this.byId.get(id); }
  clip(id) { return this.project?.clips.find(c => c.id === id); }

  // ---------- features: panels are loaded, replaced and removed while the editor is open ----------
  async loadFeatures() {
    const want = new Map(this.state.features.filter(f => f.on && f.ui).map(f => [f.id, f]));
    for (const [id, p] of this.panels) if (p.feature && (!want.has(id) || want.get(id).ui !== p.src)) { this.panels.delete(id); }
    for (const f of want.values()) if (!this.panels.has(f.id)) {
      try { const mod = await import(f.ui); this.panels.set(f.id, {id: f.id, title: f.name, icon: f.icon, order: f.order, feature: true, src: f.ui, render: r => mod.default(this, r, f)}); }
      catch (e) { console.error(e); toast(`The ${f.name} panel could not be opened: ${e.message}`, true); }
    }
    const core = [['media', 'Media', 'media', 0], ['text', 'Text', 'text', 5], ['fx', 'Transitions & looks', 'fx', 8], ['features', 'Features & updates', 'puzzle', 99]];
    for (const [id, title, ic, order] of core) this.panels.set(id, {id, title, icon: ic, order, render: r => this['panel_' + id](r)});
    this.drawRail?.();
  }
  feature(id) { return this.state.features.find(f => f.id === id); }
  settingsForm(id, keys, done) {
    const f = this.feature(id), box = h('div');
    for (const s of f.settings) if (!keys || keys.includes(s.key)) {
      const secret = s.type === 'secret';
      add(box, field({...s, placeholder: secret && f.values[s.key + '_saved'] ? 'Saved. Type a new key to change it.' : s.placeholder}, f.values[s.key], guard(async v => { if (secret && !v) return; await call('feature.settings', {id, values: {[s.key]: v}}); await this.refresh(); toast('Saved.', false, 1600); done && done(s.key, v); })));
    }
    return box;
  }

  // ---------- jobs ----------
  async poll() {
    for (;;) {
      try {
        const d = await getJSON('/api/jobs');
        if (this.lost) { this.lost.remove(); this.lost = null; }
        if (this.boot && this.boot !== d.boot) { this.dirty = false; location.reload(); return; }     // MediaVideo was updated or restarted
        this.boot = d.boot; this.jobs = d.jobs; let need = false;
        for (const j of d.jobs) {
          const old = this.seen?.get(j.id); if (old !== j.state && ['done', 'failed', 'cancelled'].includes(j.state) && (this.seen || this.waits.has(j.id))) { need ||= j.state === 'done'; this.finish(j); }
          this.waits.get(j.id)?.tick?.(j);
        }
        this.seen = new Map(d.jobs.map(j => [j.id, j.state]));
        this.news ??= d.news; if (need || (this.state && (d.revision !== this.state.revision || d.news !== this.news))) { this.news = d.news; await this.refresh(); if (this.project) this.redraw(); else if (!document.querySelector('dialog[open]')) this.home(); }
        if (this.project && d.touched?.[this.project.id] > (this.project.rev || 0) && !this.saving) await this.takeOver();
        for (const [k, text] of Object.entries(d.notices || {})) if (!(this.told ||= new Set()).has(k + text)) { this.told.add(k + text); toast(text, false, 9000); }
        this.drawJobs();
      } catch { if (!this.lost) { this.lost = h('div.toast.bad', 'MediaVideo stopped running on this computer. Start it again; this page will continue by itself.'); document.getElementById('toasts').append(this.lost); } }
      await new Promise(r => setTimeout(r, this.jobs.some(j => ['waiting', 'working'].includes(j.state)) ? 600 : 2500));
    }
  }
  finish(j) {
    const w = this.waits.get(j.id); this.waits.delete(j.id);
    if (w) return j.state === 'done' ? w.ok(j.result) : w.no(new Error(j.state === 'cancelled' ? 'Stopped.' : j.error));
    if (j.state === 'failed') toast(`${j.title}: ${j.error}`, true);
    else if (j.state === 'done' && j.kind === 'export') { toast(`${j.result.file} is ready.`); }
  }
  // starts work on the server and waits until it is finished
  job(promise, tick) { return promise.then(({job}) => new Promise((ok, no) => this.waits.set(job, {ok, no, tick}))); }
  drawJobs() {
    const act = this.jobs.filter(j => ['waiting', 'working'].includes(j.state)); if (!this.jobBox) this.jobBox = h('div'); const box = this.jobBox;
    if (!box.isConnected) document.getElementById('toasts').append(box);
    fill(box, ...act.slice(0, 4).map(j => h('div.toast', {style: 'margin-bottom:8px'}, h('div.row', h('div.grow', h('b', j.title), h('div.dim.small', j.state === 'waiting' ? 'Waiting' : `${j.note || 'Working'} ${Math.round(j.progress * 100)}%${j.eta > 4 ? `, about ${j.eta > 90 ? Math.round(j.eta / 60) + ' min' : Math.round(j.eta) + ' s'} left` : ''}`)),
      h('button.plain', {onclick: guard(() => call('job.cancel', {id: j.id}))}, 'Stop')), h('div.bar', h('div', {style: {width: j.progress * 100 + '%'}})))));
  }

  // ---------- projects ----------
  async home() {
    if (this.dirty) await this.save();
    this.preview.playing && this.preview.pause(); this.preview.reset(); this.project = null; this.selected.clear(); this.drawTop = this.drawRail = null; location.hash = '';
    const auto = this.panels.get('autopromo'), make = (fmt, then) => guard(async () => { const p = await call('project.new', {format: fmt}); await this.refresh(); await this.open(p.id); then && this.show(then); });
    const shape = (f, l) => h('button', {onclick: make(f)}, `${f} ${l}`);
    fill(root, h('div.home', h('div',
      h('div.hd', h('img', {src: '/web/icon.svg', alt: ''}), h('h1', 'MediaVideo'), h('span.grow'), h('button', {onclick: () => this.finished()}, icon('film'), 'Finished videos'), h('button', {onclick: () => { const r = h('div'); this.panel_features(r); dialog('Features & updates', r); }}, icon('puzzle'), 'Features & updates')),
      h('div.starts',
        auto && h('button.start', {onclick: make('9:16', 'autopromo')}, icon('wand'), h('b', 'Auto promo'), h('span.dim', 'Pick raw videos. The scenes, captions, voice, music and logo are added for you.')),
        h('div.start', icon('film'), h('b', 'Empty video'), h('span.dim', 'Start from nothing and choose a shape.'), h('div.shapes', shape('9:16', 'Reels, TikTok'), shape('1:1', 'Facebook'), shape('16:9', 'YouTube'), shape('4:5', 'Feed')))),
      h('h2', 'Your projects'),
      this.state.projects.length ? h('div.list', {style: 'margin-top:10px'}, this.state.projects.map(p => h('div', h('button.plain.t', {style: 'justify-content:flex-start', onclick: guard(() => this.open(p.id))}, p.name), h('span.dim.small', `${p.format}, ${fmtTime(p.dur)}`), h('span.dim.small', new Date(p.updated * 1000).toLocaleString([], {dateStyle: 'medium', timeStyle: 'short'})),
        h('button.plain.icon', {title: 'Make a copy', 'aria-label': `Copy ${p.name}`, onclick: guard(async () => { await call('project.copy', {id: p.id}); await this.refresh(); this.home(); })}, icon('copy')),
        h('button.plain.icon.danger', {title: 'Delete', 'aria-label': `Delete ${p.name}`, onclick: () => dialog('Delete this project?', h('p', `"${p.name}" will be deleted. Your videos and finished files stay.`), [['Cancel', () => {}], ['Delete project', async () => { await call('project.remove', {id: p.id}); await this.refresh(); this.home(); }, 'main']])}, icon('trash'))))) : h('p.empty', 'Nothing here yet. Start with one of the choices above.'))));
  }
  async open(id) {
    const p = await call('project.get', {id}); p.tracks ||= {}; p.logo ||= {on: false}; p.sound ||= {duck: true, level: true};
    this.preview.reset(); this.project = p; this.selected.clear(); this.past = [JSON.stringify(p)]; this.future = []; this.dirty = false; location.hash = id; this.preview.t = 0;
    this.layoutEditor(); requestAnimationFrame(() => { this.preview.fit(); this.timeline.fitAll(); this.preview.draw(); this.onTime(0); });
  }
  save() {
    clearTimeout(this.timer); if (!this.project || !this.dirty) return Promise.resolve();
    const sent = JSON.stringify(this.project); this.dirty = false; this.saving = true; this.saveNote('Saving');
    return call('project.save', {project: JSON.parse(sent)}).then(r => { if (r.changed) return this.takeOver(); if (this.project) this.project.rev = r.rev; this.saveNote(this.dirty ? '' : 'Saved'); }).catch(e => { this.dirty = true; this.saveNote('Not saved'); toast(e.message, true); this.timer = setTimeout(() => this.save(), 5000); }).finally(() => { this.saving = false; });
  }
  // Claude (or another window) changed the open project: show the new version, and keep the old one one Undo away
  async takeOver() {
    const id = this.project?.id; if (!id || this.taking) return; this.taking = true;
    try {
      const p = await call('project.get', {id}); if (this.project?.id !== id || p.rev === this.project.rev) return;
      const before = JSON.stringify(this.project); await this.refresh(); p.tracks ||= {}; clearTimeout(this.timer); this.dirty = false;
      if (this.past[this.past.length - 1] !== before) this.past.push(before); this.project = p; this.past.push(JSON.stringify(p)); this.future = [];
      this.selected = new Set([...this.selected].filter(i => this.clip(i))); this.preview.fit(); this.redraw(); this.saveNote('Saved'); toast(p.by && p.by !== 'Claude' ? `Newer version from ${p.by}. Press Undo to go back to yours.` : 'Claude changed this video. Press Undo to go back.', false, 7000);
    } finally { this.taking = false; }
  }
  saveNote(t) { if (this.note) this.note.textContent = t; }

  // ---------- changing the project ----------
  layout() { return new Map(this.project.clips.filter(c => c.track === 'video').map(c => [c.id, {start: c.start, dur: c.dur}])); }
  // With the magnet on, main clips stay next to each other, and text, overlays and voice follow the clip they belong to.
  pack(before) {
    const main = this.project.clips.filter(c => c.track === 'video').sort((a, b) => (a.start + (before.get(a.id) ? 0 : -1e-4)) - (b.start + (before.get(b.id) ? 0 : -1e-4)) || 0);
    let t = 0; for (const c of main) { c.start = round(t); t += c.dur; }
    const now = this.layout();
    for (const c of this.project.clips) if (['text', 'overlay', 'voice', 'sfx'].includes(c.track) && !this.moving?.has(c.id)) {
      for (const [id, o] of before) if (c.start >= o.start - .02 && c.start < o.start + o.dur - .02) {
        const n = now.get(id); if (!n) break; const fitted = c.start + c.dur <= o.start + o.dur + .02;
        c.start = round(Math.max(0, c.start + n.start - o.start)); if (c.track === 'text' && fitted && c.start + c.dur > n.start + n.dur) c.dur = round(Math.max(.4, n.start + n.dur - c.start)); break;
      }
    }
  }
  commit(before, opt = {}) {
    const old = JSON.parse(this.past[this.past.length - 1]);
    if (this.timeline.magnet && opt.pack !== false) {
      before ||= new Map(old.clips.filter(c => c.track === 'video').map(c => [c.id, {start: c.start, dur: c.dur}]));
      const was = new Map(old.clips.map(c => [c.id, c])); this.moving = new Set(this.project.clips.filter(c => c.track !== 'video' && (!was.has(c.id) || Math.abs(was.get(c.id).start - c.start) > .001)).map(c => c.id));
      this.pack(before); this.moving = null;
    }
    for (const c of this.project.clips) for (const k of ['start', 'dur', 'in']) if (c[k] != null) c[k] = round(c[k]);
    const s = JSON.stringify(this.project); if (s !== this.past[this.past.length - 1]) { this.past.push(s); if (this.past.length > 120) this.past.shift(); this.future = []; this.touch(); }
    this.redraw(opt.keep);
  }
  touch() { this.dirty = true; this.saveNote('Changed'); clearTimeout(this.timer); this.timer = setTimeout(() => this.save(), 900); }
  step(dir) {
    const [from, to] = dir < 0 ? [this.past, this.future] : [this.future, this.past]; if (from.length < (dir < 0 ? 2 : 1)) return;
    to.push(from.pop()); const p = JSON.parse(this.past[this.past.length - 1]); p.rev = this.project.rev; this.project = p; this.selected = new Set([...this.selected].filter(i => this.clip(i))); this.preview.fit(); this.touch(); this.redraw();
  }
  redraw(keepInspector) { if (!this.project) return; this.timeline.draw(); this.preview.playing || this.preview.draw(); this.drawTop?.(); if (!keepInspector) this.panelInspector(); if (this.panelId === 'media') this.show('media', true); this.onTime(this.preview.t); }
  pick(id, add) {
    if (!add) { if (id && this.selected.size === 1 && this.selected.has(id)) return; this.selected.clear(); } if (id) this.selected.has(id) && add ? this.selected.delete(id) : this.selected.add(id);
    this.timeline.lanes.querySelectorAll('.clip').forEach(n => n.classList.toggle('on', this.selected.has(n.dataset.id))); this.panelInspector(); this.preview.playing || this.preview.draw();
  }
  fits(c, track) { if (!track) return false; if (c.track === 'text' || track === 'text') return track === c.track; const m = this.media(c.media); return m && (['voice', 'sfx', 'music'].includes(track) ? m.kind === 'audio' : m.kind !== 'audio'); }

  addMedia(id, opt = {}) {
    const m = this.media(id); if (!m) return; const t = this.preview.t, main = this.project.clips.filter(c => c.track === 'video');
    const track = opt.track || (m.kind === 'audio' ? (m.id.startsWith('builtin_sfx') ? 'sfx' : /music/i.test(m.name) || m.dur > 25 ? 'music' : 'voice') : m.id.startsWith('builtin_logo') ? 'overlay' : 'video');
    const c = {id: uid(), track, media: id, start: opt.start ?? (track === 'video' ? Math.max(0, ...main.map(x => x.start + x.dur)) : track === 'music' ? 0 : t), in: 0, dur: m.kind === 'image' ? 3 : m.dur};
    if (track === 'video') { c.fit = opt.fit || (m.h / m.w < .8 * this.project.h / this.project.w && m.kind === 'video' ? 'blur' : 'cover'); if (main.length) c.trans = {type: 'fade', dur: .35}; }
    if (track === 'overlay') { c.fit = 'box'; c.scale = 45; }
    if (track === 'music') { Object.assign(c, {loop: true, vol: 80, fadeIn: .3, fadeOut: 1.4}); const e = this.preview.end(); if (e > 1) c.dur = e; }
    Object.assign(c, opt.extra || {});
    if (opt.at === 'begin') { delete c.trans; const before = this.layout(); this.project.clips.unshift(c); c.start = -1; for (const x of main) if (!x.trans && x !== c) { x.trans = {type: 'curve', dur: .4}; break; } this.selected = new Set([c.id]); this.timeline.magnet ? this.commit(before) : (this.project.clips.forEach(x => { if (x !== c && x.track !== 'music') x.start += c.dur; }), c.start = 0, this.commit()); }
    else { this.project.clips.push(c); this.selected = new Set([c.id]); this.commit(); }
    if (track === 'music' || opt.quiet) return c; this.preview.seek(c.start + Math.min(.6, c.dur / 2)); return c;
  }
  addText(text = 'यहाँ *लेख्नुहोस्*', extra = {}) {
    const c = {id: uid(), track: 'text', text, start: this.preview.t, dur: 2.5, ypos: 66, anim: 'up', style: {...this.state.style, boxAlpha: 0}, ...extra};
    this.project.clips.push(c); this.selected = new Set([c.id]); this.commit(); this.preview.seek(c.start + .5); return c;
  }
  split() {
    const t = this.preview.t, hit = this.project.clips.filter(c => t > c.start + .08 && t < c.start + c.dur - .08), pick = hit.filter(c => this.selected.has(c.id)), use = pick.length ? pick : hit.filter(c => c.track === 'video');
    if (!use.length) return toast('Move the white line over a clip first, then split.');
    for (const c of use) { const b = JSON.parse(JSON.stringify(c)), a = t - c.start; b.id = uid(); b.start = t; b.dur = c.dur - a; b.in = (c.in || 0) + a * (c.speed || 1); delete b.trans; delete b.fadeIn; c.dur = a; delete c.fadeOut; this.project.clips.push(b); this.selected = new Set([b.id]); }
    this.commit(null, {pack: false});
  }
  remove() { if (!this.selected.size) return; this.project.clips = this.project.clips.filter(c => !this.selected.has(c.id)); this.selected.clear(); this.commit(); }
  copy() { this.clipboard = this.project.clips.filter(c => this.selected.has(c.id)).map(c => JSON.parse(JSON.stringify(c))); if (this.clipboard.length) toast('Copied.', false, 1200); }
  paste() {
    if (!this.clipboard.length) return; const t0 = Math.min(...this.clipboard.map(c => c.start)); this.selected.clear();
    for (const c of this.clipboard) if (c.track === 'text' || this.media(c.media)) { const n = {...JSON.parse(JSON.stringify(c)), id: uid(), start: this.preview.t + c.start - t0}; this.project.clips.push(n); this.selected.add(n.id); } this.commit();
  }
  key(e) {
    if (!this.project || document.querySelector('dialog[open]')) return; const tag = e.target.tagName; if (/INPUT|TEXTAREA|SELECT/.test(tag) && e.target.type !== 'range' && e.target.type !== 'checkbox') return;
    const cmd = e.ctrlKey || e.metaKey, k = e.key.toLowerCase(), f = 1 / 30, go = fn => { e.preventDefault(); fn(); };
    if (cmd && k === 'z') return go(() => this.step(e.shiftKey ? 1 : -1)); if (cmd && k === 'y') return go(() => this.step(1)); if (cmd && k === 's') return go(() => this.save());
    if (cmd && k === 'c' && this.selected.size) return go(() => this.copy()); if (cmd && k === 'v') return go(() => this.paste()); if (cmd && k === 'd') return go(() => { this.copy(); this.paste(); });
    if (cmd && k === 'a') return go(() => { this.selected = new Set(this.project.clips.map(c => c.id)); this.redraw(); }); if (cmd) return;
    if (k === ' ' && tag !== 'BUTTON') go(() => this.preview.toggle()); else if (k === 's') go(() => this.split()); else if (k === 'delete' || k === 'backspace') go(() => this.remove());
    else if (k === 'arrowleft') go(() => this.preview.seek(this.preview.t - (e.shiftKey ? 1 : f))); else if (k === 'arrowright') go(() => this.preview.seek(this.preview.t + (e.shiftKey ? 1 : f)));
    else if (k === 'home') go(() => this.preview.seek(0)); else if (k === 'end') go(() => this.preview.seek(this.preview.end())); else if (k === '+' || k === '=') this.timeline.zoom(this.timeline.pps * 1.25); else if (k === '-') this.timeline.zoom(this.timeline.pps * .8);
  }

  // ---------- the editor window ----------
  layoutEditor() {
    const top = h('div.top'), rail = h('nav.rail', {'aria-label': 'Tools'}), T = this.timeline, P = this.preview; this.side = h('aside.side'); this.insp = h('aside.insp', {'aria-label': 'Properties'}); this.note = h('span.dim.small.hide-s');
    this.drawTop = () => {
      const p = this.project, u = this.update?.available;
      fill(top, h('button.plain.brandmark', {onclick: guard(() => this.home()), title: 'All projects'}, h('img', {src: '/web/icon.svg', alt: ''}), 'MediaVideo'),
        h('input.name', {value: p.name, 'aria-label': 'Project name', onchange: e => { p.name = e.target.value.trim() || 'New video'; this.commit(); }}),
        h('select', {'aria-label': 'Shape', onchange: e => { p.format = e.target.value; [p.w, p.h] = this.state.formats[p.format]; this.reframe().then(() => { P.reset(); this.commit(); }); }}, Object.keys(this.state.formats).map(f => h('option', {value: f, selected: f === p.format}, f))),
        h('button.plain.icon', {title: 'Undo (Ctrl+Z)', 'aria-label': 'Undo', disabled: this.past.length < 2, onclick: () => this.step(-1)}, icon('undo')), h('button.plain.icon', {title: 'Redo (Ctrl+Shift+Z)', 'aria-label': 'Redo', disabled: !this.future.length, onclick: () => this.step(1)}, icon('redo')),
        this.note, h('span.grow'), u && h('button.on', {onclick: () => this.show('features')}, icon('down'), 'Update'), h('button', {onclick: () => this.finished()}, icon('film'), 'Finished'), h('button.main', {onclick: () => this.exportBox()}, 'Make video'));
    };
    this.drawRail = () => fill(rail, ...[...this.panels.values()].sort((a, b) => a.order - b.order).map(p => h('button' + (p.id === this.panelId ? '.on' : ''), {onclick: () => this.show(p.id)}, icon(p.icon), p.title)));
    this.playBtn = h('button.icon', {onclick: () => P.toggle(), title: 'Play or stop (Space)', 'aria-label': 'Play'}, icon('play')); this.time = h('span.time');
    this.zoomer = h('input', {type: 'range', min: '0', max: '100', 'aria-label': 'Timeline zoom', oninput: e => T.zoom(6 * Math.pow(400 / 6, e.target.value / 100))});
    const mag = h('button.plain' + (T.magnet ? '.on' : ''), {title: 'Magnet: main clips close gaps, and text and voice follow their clip', onclick: () => { T.magnet = !T.magnet; mag.classList.toggle('on', T.magnet); mag.setAttribute('aria-pressed', T.magnet); if (T.magnet) this.commit(); }}, icon('magnet'), 'Magnet');
    const grip = h('div.grip', {onpointerdown: e => { const y = e.clientY, h0 = ed.querySelector('.tl').offsetHeight, mv = v => { ed.style.setProperty('--tlh', clamp(h0 + y - v.clientY, 170, innerHeight - 260) + 'px'); }, up = () => { removeEventListener('pointermove', mv); removeEventListener('pointerup', up); }; addEventListener('pointermove', mv); addEventListener('pointerup', up); e.preventDefault(); }});
    const ed = h('div', {id: 'ed'}, top, rail, this.side, h('main.stage', P.root, h('div.play', h('button.plain.icon', {onclick: () => P.seek(0), 'aria-label': 'To the start'}, icon('back')), this.playBtn, this.time)), this.insp,
      h('section.tl', {'aria-label': 'Timeline'}, grip, h('div.tools', h('button.plain', {onclick: () => this.split(), title: 'Split at the white line (S)'}, icon('cut'), 'Split'), h('button.plain', {onclick: () => { this.copy(); this.paste(); }, title: 'Duplicate (Ctrl+D)'}, icon('copy'), 'Duplicate'), h('button.plain', {onclick: () => this.remove(), title: 'Delete (Del)'}, icon('trash'), 'Delete'), h('span.sep'), h('button.plain', {onclick: () => this.addText()}, icon('text'), 'Add text'), mag, h('span.grow'), h('button.plain', {onclick: () => T.fitAll()}, 'Fit'), this.zoomer), T.scroll));
    fill(root, ed); this.drawTop(); this.show(this.panels.has(this.panelId) ? this.panelId : 'media'); this.panelInspector();
  }
  async reframe() { const f = this.panels.has('brand'); if (!f) return; for (const c of this.project.clips) { const m = this.media(c.media); if (m?.card) { const n = await call('brand/frame', {kind: m.card, format: this.project.format}); c.media = n.id; } } await this.refresh(); }
  onPlay(on) { if (this.playBtn) { fill(this.playBtn, icon(on ? 'pause' : 'play')); this.playBtn.setAttribute('aria-label', on ? 'Stop' : 'Play'); } }
  onTime(t) { if (!this.time || !this.project) return; this.time.textContent = `${fmtTime(t)} / ${fmtTime(this.preview.end())}`; this.timeline.move(t); }
  onZoom(v) { if (this.zoomer) this.zoomer.value = Math.log(v / 6) / Math.log(400 / 6) * 100; }
  show(id, soft) {
    if (!this.project) return; const p = this.panels.get(id) || this.panels.get('media'); if (soft && this.side.contains(document.activeElement) && document.activeElement.matches('input,textarea,select')) return;
    const top = soft ? this.side.scrollTop : 0; this.panelId = p.id; this.drawRail(); const body = h('div'); fill(this.side, h('header', h('h2', p.title)), body); this.side.setAttribute('aria-label', p.title); Promise.resolve(p.render(body)).catch(e => add(body, h('p', e.message))); this.side.scrollTop = top;
  }

  // ---------- panels ----------
  async addFiles(files) {
    for (const f of files) {
      const bar = h('div'), t = h('div.toast', `Adding ${f.name}`, h('div.bar', bar)); document.getElementById('toasts').append(t);
      try { const m = await upload(f, v => { bar.style.width = v * 100 + '%'; }); await this.refresh(); this.project && this.show('media'); this.lastAdded = m.id; } catch (e) { toast(`${f.name}: ${e.message}`, true); } finally { t.remove(); }
    }
  }
  pickFiles(accept = 'video/*,audio/*,image/*,.mkv,.mts,.m4v', multiple = true) { return new Promise(ok => { const i = h('input', {type: 'file', accept, multiple, onchange: () => ok([...i.files])}); i.click(); }); }
  tile(m, onclick, opt = {}) {
    const bg = m.kind === 'image' ? `url(/media/${m.id}/file)` : m.strip ? `url(/media/${m.id}/strip)` : null, fw = 92 * (m.w / m.h || 1), i = m.strip ? Math.floor(m.strip_n / 3) : 0;
    const thumb = h('div.thumb', m.strip ? h('div', {style: {width: Math.min(fw, 134) + 'px', height: '92px', backgroundImage: bg, backgroundSize: `${fw * m.strip_n}px 92px`, backgroundPosition: `${-i * fw - Math.max(0, fw - 134) / 2}px 0`}}) : bg ? null : m.kind === 'audio' ? icon('music') : h('span.small', 'Preparing'));
    if (bg && !m.strip) thumb.style.backgroundImage = bg; if (m.card || /white/.test(m.name)) thumb.style.backgroundColor = '#fff';
    return h('div.tile' + (opt.on ? '.on' : ''), {role: 'button', tabIndex: 0, title: m.missing ? 'The file was moved or deleted' : m.name, onclick, onkeydown: e => { if (e.key === 'Enter' && e.target === e.currentTarget) onclick(); }}, thumb, m.dur > 0 && h('span.len', fmtTime(m.dur)), h('div.cap', m.missing ? '(missing) ' : '', m.name), opt.extra);
  }
  panel_media(r) {
    const drop = h('div.drop', {ondragover: e => { e.preventDefault(); drop.classList.add('over'); }, ondragleave: () => drop.classList.remove('over')}, h('button.main', {onclick: async () => this.addFiles(await this.pickFiles())}, icon('plus'), 'Add files'), h('div.small', {style: 'margin-top:8px'}, 'or drop videos, pictures and sound here'));
    const kinds = [['', 'All'], ['video', 'Video'], ['image', 'Pictures'], ['audio', 'Sound']], list = this.state.media.filter(m => !this.kind || m.kind === this.kind);
    add(r, drop, h('div.row.wrap', {style: 'margin-bottom:12px'}, kinds.map(([k, l]) => h('button' + ((this.kind || '') === k ? '.on' : ''), {style: 'padding:4px 10px', onclick: () => { this.kind = k; this.show('media'); }}, l))),
      h('p.small.dim', 'Click a file to add it to the timeline.'),
      list.length ? h('div.grid', list.map(m => this.tile(m, () => m.missing ? toast('This file was moved or deleted. Add it again.', true) : this.addMedia(m.id), {extra: !m.builtin && h('button.x', {title: 'Remove from the library', 'aria-label': `Remove ${m.name}`, onclick: guard(async e => { e.stopPropagation(); const go = async force => { const u = await call('media.remove', {id: m.id, force}); if (u.used) dialog('This file is used', h('p', `It is used in: ${u.used.join(', ')}. Those clips will show "Missing file".`), [['Keep it', () => {}], ['Remove anyway', () => go(true), 'main']]); else { await this.refresh(); this.redraw(); } }; if (this.project.clips.some(c => c.media === m.id)) return toast('This file is on the timeline. Delete the clip first.', true); await go(false); })}, icon('trash'))}))) : h('p.empty', 'Nothing here yet.'));
  }
  panel_text(r) {
    const s = this.state.style, kind = (label, text, extra, st) => h('button', {style: 'min-height:56px;font-size:16px', onclick: () => this.addText(text, {...extra, style: {...s, ...st}})}, label);
    add(r, h('div.stack', kind('Big headline', 'नयाँ *आयो!*', {ypos: 42, anim: 'pop'}, {size: 190, boxAlpha: 0}), kind('Caption', 'सेन्टरमा / *फेसियल*', {ypos: 66, anim: 'up'}, {size: 110, boxAlpha: 0}), kind('Caption with box', 'आजै *मेसेज* गर्नुहोस्', {ypos: 72, anim: 'fade'}, {size: 84, boxAlpha: 165}), kind('Small line', 'शंखमूल चोक, काठमाडौं', {ypos: 82, anim: 'fade'}, {size: 52, boxAlpha: 0})),
      h('p.small.dim', 'Put a star on both sides of a word to give it the highlight colour: *ग्लो*. Use / for a new line. Drag the text in the picture to move it.'));
  }
  panel_fx(r) {
    const sel = this.project.clips.filter(c => this.selected.has(c.id) && ['video', 'overlay'].includes(c.track)), use = fn => { if (!sel.length) return toast('Click a clip on the timeline first.'); sel.forEach(fn); this.commit(); this.show('fx'); };
    const group = (title, map, now, set) => [h('h3', title), h('div.grid', Object.entries(map).map(([k, l]) => h('button' + (sel.length === 1 && now(sel[0]) === k ? '.on' : ''), {onclick: () => use(c => set(c, k))}, l)))];
    add(r, h('p.small.dim', sel.length ? 'Changes the clip you selected.' : 'Click a clip on the timeline, then choose here.'),
      group('Transition into the clip', this.state.transitions, c => c.trans?.type || 'none', (c, k) => { c.trans = k === 'none' ? undefined : {type: k, dur: c.trans?.dur || .35}; this.preview.t = Math.max(0, c.start - .4); }),
      h('button', {style: 'width:100%;margin-top:9px', onclick: () => { const mix = ['fade', 'smoothleft', 'flash', 'curve', 'slideleft', 'zoom']; this.project.clips.filter(c => c.track === 'video').sort((a, b) => a.start - b.start).forEach((c, i) => { if (i) c.trans = {type: mix[(i - 1) % mix.length], dur: c.trans?.dur || .35}; }); this.commit(); toast('Mixed transitions were added to all main clips.'); }}, 'Mix on all main clips'),
      group('Look', this.state.looks, c => c.look || 'none', (c, k) => { c.look = k; }), group('Movement', this.state.motions, c => c.motion || 'none', (c, k) => { c.motion = k; }));
  }
  panel_features(r) {
    const u = this.update, box = h('div'), draw = () => fill(box, ...[h('div.row', h('b.grow', `MediaVideo ${this.state.version}`), h('button', {onclick: guard(async () => { this.update = await call('update.check'); draw(); this.drawTop?.(); if (!this.update.available && !this.update.note) toast('You have the newest version.'); })}, 'Check for updates')),
      this.update?.note && h('p.small.dim', {style: 'margin-top:8px'}, this.update.note), this.update?.available && h('div', {style: 'margin-top:10px'}, h('ul.small', {style: 'padding-left:18px;margin:0 0 10px'}, this.update.changes.map(c => h('li', c))),
        h('button.main', {onclick: guard(async () => { await this.save(); const x = await this.job(call('update.apply')); this.update = {...this.update, available: false}; toast(x.restart ? 'Updated. MediaVideo is restarting.' : 'Updated. Everything is already in use.'); draw(); this.drawTop?.(); })}, 'Update now'))].filter(Boolean)); draw();
    add(r, box, h('h3', 'Features'), h('div.list', this.state.features.map(f => h('div', {style: 'align-items:flex-start'}, h('input', {type: 'checkbox', checked: f.on, 'aria-label': `${f.name} on`, style: 'margin-top:3px', onchange: guard(async e => { await call('feature.toggle', {id: f.id, on: e.target.checked}); await this.refresh(); toast(`${f.name} is ${e.target.checked ? 'on' : 'off'}.`, false, 1800); }) }),
      h('div.t', {style: 'white-space:normal'}, h('b', f.name), ' ', h('span.pill' + (f.error ? '.bad' : ''), f.error ? 'Problem' : `v${f.version}`), !f.builtin && h('span.pill', 'yours'), h('div.small.dim', f.error || f.description)),
      f.settings.length > 0 && h('button.plain.icon', {title: 'Settings', 'aria-label': `${f.name} settings`, onclick: () => dialog(`${f.name} settings`, this.settingsForm(f.id))}, icon('gear'))))),
      h('div.row.wrap', {style: 'margin-top:14px'}, h('button', {onclick: guard(async () => { const x = await call('feature.reload'); await this.refresh(); const bad = Object.keys(x.errors); toast(bad.length ? `Problem in: ${bad.join(', ')}` : 'Features were loaded again.', bad.length > 0); })}, 'Load features again'), h('button', {onclick: guard(() => call('open', {what: 'features'}))}, 'Open my features folder')),
      h('p.small.dim', {style: 'margin-top:12px'}, `Your projects and files: ${this.state.data}`));
  }

  // ---------- properties ----------
  panelInspector() {
    if (!this.insp || !this.project) return; const r = this.insp, p = this.project, one = this.selected.size === 1 ? this.clip([...this.selected][0]) : null; fill(r, );
    const live = fn => v => { fn(v); this.preview.playing || this.preview.draw(); }, done = fn => v => { fn(v); this.commit(null, {keep: true}); };
    if (this.selected.size > 1) return add(r, h('h2', `${this.selected.size} clips selected`), h('p.dim', {style: 'margin-top:10px'}, 'Drag to move them together, or press Delete.'));
    if (!one) {
      const L = p.logo, S = p.sound, set = (o, k) => [v => { o[k] = v; }]; const f = (spec, o, k) => field(spec, o[k], done(...set(o, k)), live(...set(o, k)));
      add(r, h('h2', 'Whole video'), h('h3', 'Logo'), f({type: 'bool', label: 'Logo on every frame'}, L, 'on'), f({type: 'choice', label: 'Place', options: {top_center: 'Top middle', top_left: 'Top left', top_right: 'Top right', bottom_center: 'Bottom middle'}}, L, 'pos'), f({type: 'range', label: 'Size (% of width)', min: 12, max: 80, reset: 40}, L, 'size'),
        f({type: 'choice', label: 'Style', options: {transparent: 'See-through', white: 'White', white_plate: 'On a white plate'}}, L, 'style'), h('h3', 'Sound'), f({type: 'bool', label: 'Music goes quieter while the voice speaks'}, S, 'duck'), f({type: 'bool', label: 'Same loudness as other Reels and TikToks'}, S, 'level'),
        h('h3', 'Post text'), field({type: 'area', label: 'Saved next to the finished video', rows: 6}, p.post_text, done(v => { p.post_text = v; })));
      return;
    }
    const c = one, m = this.media(c.media), g = (k, d) => c[k] ?? d, F = (spec, k, d) => { const set = v => { c[k] = v; }; return field(spec, g(k, d), done(set), live(set)); };
    const R = (label, k, d, min, max, step) => F({type: 'range', label, min, max, step, reset: d}, k, d);
    if (c.track === 'text') {
      c.style ||= {...this.state.style}; const st = (spec, k) => { const set = v => { c.style = {...c.style, [k]: v}; }; return field(spec, c.style[k], done(set), live(set)); };
      add(r, h('h2', 'Text'), h('div', {style: 'margin-top:12px'}, F({type: 'area', label: 'Words ( *word* = highlight, / = new line )', rows: 3}, 'text', '')), st({type: 'range', label: 'Size', min: 24, max: 320, reset: 92}, 'size'), R('Height (% from top)', 'ypos', 66, 3, 97, .5), R('Left or right', 'x', 0, -50, 50, .5),
        F({type: 'choice', label: 'Entrance', options: this.state.anims}, 'anim', 'fade'), h('div.row', st({type: 'color', label: 'Text'}, 'color'), st({type: 'color', label: 'Highlight'}, 'hl'), st({type: 'color', label: 'Box'}, 'box')), st({type: 'range', label: 'Box darkness', min: 0, max: 255, reset: 0}, 'boxAlpha'), st({type: 'bool', label: 'Soft shadow'}, 'shadow'),
        h('button', {style: 'width:100%', onclick: () => { p.clips.forEach(x => { if (x.track === 'text') { x.style = {...c.style, size: x.style?.size || c.style.size}; } }); this.commit(); toast('All texts now have these colours.'); }}, 'Use these colours on all texts'));
      if (this.panels.has('voice')) add(r, h('button', {style: 'width:100%;margin-top:8px', onclick: guard(async () => { const id = c.id, x = await this.job(call('voice/speak', {text: c.text})); await this.refresh(); const now = this.clip(id); if (!now) return; if (x.note) toast(x.note, true); this.addMedia(x.media, {track: 'voice', start: now.start, quiet: true}); now.dur = Math.max(now.dur, x.dur); this.commit(); })}, icon('mic'), 'Read this text aloud'));
    } else if (!m) return add(r, h('h2', 'Missing file'), h('p.dim', {style: 'margin-top:10px'}, 'This file is not in the library any more. Delete the clip or add the file again.'));
    else {
      const sees = ['video', 'overlay'].includes(c.track); add(r, h('h2', {style: 'overflow-wrap:anywhere'}, m.name));
      if (sees) {
        add(r, h('h3', 'Picture'), F({type: 'choice', label: 'Fit', options: c.track === 'overlay' ? {box: 'Small picture on top', cover: 'Fill the screen'} : {cover: 'Fill the screen', blur: 'Whole picture, blurred sides', contain: 'Whole picture, black sides'}}, 'fit', c.track === 'overlay' ? 'box' : 'cover'), R('Size (%)', 'scale', 100, 10, 300), R('Left or right', 'x', 0, -100, 100), R('Up or down', 'y', 0, -100, 100), R('See-through (%)', 'opacity', 100, 0, 100),
          h('h3', 'Light and colour'), R('Light in dark areas', 'gamma', 100, 50, 200), R('Brightness', 'bright', 0, -40, 40), R('Contrast', 'contrast', 100, 50, 160), R('Colour', 'sat', 100, 0, 200), F({type: 'choice', label: 'Look', options: this.state.looks}, 'look', 'none'), R('Blur', 'blur', 0, 0, 30), F({type: 'bool', label: 'Enhance picture: less grain, crisper (seen in the finished video)'}, 'enhance', false), F({type: 'bool', label: 'Sharpen (seen in the finished video)'}, 'sharpen', false),
          h('h3', 'Movement'), F({type: 'choice', label: 'Movement', options: this.state.motions}, 'motion', 'none'));
        const tr = c.trans || {type: 'none', dur: .35}; add(r, field({type: 'choice', label: 'Transition into this clip', options: this.state.transitions}, tr.type, done(v => { c.trans = v === 'none' ? undefined : {type: v, dur: tr.dur}; this.panelInspector(); })));
        if (tr.type !== 'none') add(r, field({type: 'range', label: 'Transition length (seconds)', min: .1, max: 1.5, step: .05, reset: .35}, tr.dur, done(v => { c.trans = {...c.trans, dur: v}; }))); if (c.track === 'video') add(r, F({type: 'bool', label: 'Hide the logo on this clip'}, 'noLogo', false));
      }
      if (m.audio) add(r, h('h3', 'Sound'), R('Volume (%)', 'vol', 100, 0, 300), ['video', 'overlay', 'voice'].includes(c.track) && F({type: 'bool', label: 'Remove background noise, even out the voice (heard in the finished video)'}, 'clean', false), R('Fade in (seconds)', 'fadeIn', 0, 0, 5, .1), R('Fade out (seconds)', 'fadeOut', 0, 0, 5, .1), m.kind === 'audio' && F({type: 'bool', label: 'Repeat until the end of the clip'}, 'loop', false)); else if (sees) add(r, R('Fade out (seconds)', 'fadeOut', 0, 0, 3, .1));
      if (m.kind !== 'image') add(r, h('h3', 'Speed'), field({type: 'range', label: 'Speed (1 = normal)', min: .25, max: 4, step: .05, reset: 1}, g('speed', 1), v => { const old = c.speed || 1, before = this.layout(); c.speed = v; if (!c.loop) c.dur = Math.min(c.dur * old / v, (m.dur - (c.in || 0)) / v); this.commit(before); }));
    }
    const before = () => this.layout(), num = (label, k, fn) => field({type: 'number', label, min: 0}, Math.round(c[k] * 100) / 100, v => { const b = before(); fn(v); this.commit(b); });
    add(r, h('h3', 'Time'), h('div.row', num('Start (s)', 'start', v => { c.start = Math.max(0, v); }), num('Length (s)', 'dur', v => { c.dur = clamp(v, .1, !m || m.kind === 'image' || c.loop ? 3600 : (m.dur - (c.in || 0)) / (c.speed || 1)); }), m && m.kind !== 'image' && num('From (s)', 'in', v => { c.in = clamp(v || 0, 0, Math.max(0, m.dur - .1)); if (!c.loop) c.dur = Math.min(c.dur, (m.dur - c.in) / (c.speed || 1)); })));
  }

  // ---------- making the video ----------
  exportBox() {
    if (!this.project.clips.length) return toast('Add a video, picture or text first.', true); let q = 'normal';
    const miss = this.project.clips.filter(c => c.track !== 'text' && (!this.media(c.media) || this.media(c.media).missing)).length;
    if (miss) return toast(`${miss} clip${miss > 1 ? 's use files that are' : ' uses a file that is'} missing. Delete the red clips first.`, true);
    dialog('Make video', [h('p.dim', `${this.project.format}, ${this.project.w} × ${this.project.h}, ${fmtTime(this.preview.end())}`), field({type: 'choice', label: 'Quality', options: {normal: 'Normal (good for social media)', best: 'Best (slower, larger file)', draft: 'Quick test (small and fast)'}}, q, v => { q = v; }), h('p.small.dim', 'You get the video, a cover picture and the post text. You can keep editing while it is being made.')],
      [['Cancel', () => {}], ['Make video', async () => { this.dirty = true; await this.save(); this.job(call('export', {id: this.project.id, quality: q})).then(async x => { await this.refresh(); this.finished(x.file); }).catch(e => e.message === 'Stopped.' ? toast('Stopped. No video was made.') : toast(e.message, true)); }, 'main']]);
  }
  async finished(show) {
    await this.refresh(); const rows = this.state.exports, view = h('div', {style: 'text-align:center;margin-bottom:14px'}), play = f => fill(view, h('video', {src: `/exports/${encodeURIComponent(f)}`, controls: true, autoplay: !!show, style: 'max-width:100%;max-height:52vh;border-radius:8px;background:#000'})); if (rows.length) play(show || rows[0].file);
    const d = dialog('Finished videos', [view, rows.length ? h('div.list', rows.map(f => h('div', h('button.plain.t', {style: 'justify-content:flex-start', onclick: () => { show = true; play(f.file); }}, f.file), h('span.small.dim', `${fmtSize(f.size)}, ${new Date(f.time * 1000).toLocaleDateString()}`), h('a', {href: `/exports/${encodeURIComponent(f.file)}?download`, download: f.file, title: 'Save a copy'}, 'Download'),
      h('button.plain.icon.danger', {'aria-label': `Delete ${f.file}`, onclick: () => dialog('Delete this video?', h('p', `${f.file} will be deleted from this computer. This cannot be undone.`), [['Cancel', () => {}], ['Delete video', async () => { await call('export.remove', {file: f.file}); d.close(); this.finished(); }, 'main']])}, icon('trash'))))) : h('p.empty', 'No finished videos yet. Open a project and press Make video.')], [['Open folder', async () => { await call('open', {what: 'exports'}); return false; }]], true);
  }
}
const app = new App(); window.mediavideo = app; app.start().catch(e => { root.textContent = e.message; });
