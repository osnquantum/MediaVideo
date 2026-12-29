// Timeline: drag, trim, split, snap, magnet, zoom.
import {h, icon, clamp, fmtTime} from './lib.js';
import {transLen} from './preview.js';

export const TRACKS = [['text', 'Text', 'var(--text-clip)'], ['overlay', 'Overlay', 'var(--overlay-clip)'], ['video', 'Main video', 'var(--video-clip)'], ['voice', 'Voice', 'var(--voice-clip)'], ['sfx', 'Effects', 'var(--sfx-clip)'], ['music', 'Music', 'var(--music-clip)']];
const HEAD = 118;

export class Timeline {
  constructor(app) {
    this.app = app; this.pps = 60; this.magnet = true;
    this.ruler = h('div.ruler', {onpointerdown: e => this.scrub(e)}, h('canvas'));
    this.lanes = h('div.lanes'); this.line = h('div.head-line'); this.snapLine = h('div.snap', {style: 'display:none'});
    this.scroll = h('div.scroll', {onwheel: e => { if (e.ctrlKey || e.metaKey) { e.preventDefault(); this.zoom(this.pps * (e.deltaY < 0 ? 1.15 : .87), e.clientX); } }, onscroll: () => this.drawRuler()}, this.lanes);
    new ResizeObserver(() => this.drawRuler()).observe(this.scroll);
  }
  x(t) { return HEAD + t * this.pps; }
  timeAt(cx) { return Math.max(0, (cx - this.scroll.getBoundingClientRect().left + this.scroll.scrollLeft - HEAD) / this.pps); }
  zoom(v, cx) {
    const r = this.scroll.getBoundingClientRect(), at = cx ?? Math.min(r.right, Math.max(r.left + HEAD, r.left + this.x(this.app.preview.t) - this.scroll.scrollLeft)), t = this.timeAt(at);
    this.pps = clamp(v, 6, 400); this.draw(); this.scroll.scrollLeft = this.x(t) - (at - r.left); this.app.onZoom(this.pps);
  }
  fitAll() { const e = Math.max(3, this.app.preview.end()); this.pps = clamp((this.scroll.clientWidth - HEAD - 60) / e, 6, 400); this.draw(); this.scroll.scrollLeft = 0; this.app.onZoom(this.pps); }

  draw() {
    const p = this.app.project; if (!p) return;
    const total = Math.max(this.app.preview.end() + 20, (this.scroll.clientWidth - HEAD) / this.pps);
    this.lanes.replaceChildren(this.ruler); this.lanes.style.width = HEAD + total * this.pps + 'px';
    for (const [id, name, color] of TRACKS) {
      const st = (p.tracks[id] ||= {}), sees = ['text', 'overlay', 'video'].includes(id), hears = id !== 'text';
      const area = h('div.area', {onpointerdown: e => { if (e.target === area) { this.app.pick(null); this.scrub(e); } }});
      const lane = h('div.lane' + (id === 'video' ? '.v' : ''), {'data-track': id, style: {'--c': color}}, area, h('div.head', h('span', name),
        sees && h('button.plain', {title: st.hidden ? 'Show' : 'Hide', 'aria-label': `${st.hidden ? 'Show' : 'Hide'} ${name}`, onclick: () => { st.hidden = !st.hidden; this.app.commit(); }}, icon(st.hidden ? 'noeye' : 'eye')),
        hears && h('button.plain', {title: st.muted ? 'Sound on' : 'Sound off', 'aria-label': `${st.muted ? 'Unmute' : 'Mute'} ${name}`, onclick: () => { st.muted = !st.muted; this.app.commit(); }}, icon(st.muted ? 'mute' : 'sound'))));
      for (const c of p.clips) if (c.track === id) area.append(this.block(c));
      this.lanes.append(lane);
    }
    this.lanes.append(this.line, this.snapLine); this.move(this.app.preview.t); this.drawRuler();
  }

  block(c) {
    const m = this.app.media(c.media), w = Math.max(3, c.dur * this.pps);
    const name = c.track === 'text' ? (c.text || '').replace(/[*/]/g, ' ') : m ? m.name : 'Missing file';
    const el = h('div.clip' + (this.app.selected.has(c.id) ? '.on' : '') + (!m && c.track !== 'text' || m && m.missing ? '.bad' : ''), {'data-id': c.id, tabIndex: 0, 'aria-label': `${name}, ${fmtTime(c.start)} to ${fmtTime(c.start + c.dur)}`,
      style: {left: c.start * this.pps + 'px', width: w + 'px'}, onpointerdown: e => this.down(e, c), onfocus: () => {}, onkeydown: e => { if (e.key === 'Enter') this.app.pick(c.id); }});
    if (m && m.strip && !['voice', 'sfx'].includes(c.track)) {
      const hh = c.track === 'video' ? 56 : 38, fw = hh * (m.w / m.h || .56), sp = c.speed || 1, box = h('div.pic', {style: 'overflow:hidden'});
      for (let x = 0; x < w && x < 6000; x += fw) { const i = clamp(Math.floor(((c.in || 0) + (x / this.pps) * sp) / m.dur * m.strip_n), 0, m.strip_n - 1); box.append(h('div', {style: {position: 'absolute', left: x + 'px', top: 0, width: fw + 1 + 'px', height: '100%', backgroundImage: `url(/media/${m.id}/strip)`, backgroundSize: `${fw * m.strip_n}px ${hh}px`, backgroundPosition: `${-i * fw}px 0`}})); }
      el.append(box);
    } else if (m && m.kind === 'image') el.append(h('div.pic', {style: {background: `url(/media/${m.id}/file) left/auto 100% repeat-x`}}));
    if (m && m.wave && ['voice', 'sfx', 'music'].includes(c.track)) {
      const full = m.dur / (c.speed || 1) * this.pps;
      el.append(h('div.wav', {style: {backgroundImage: `url(/media/${m.id}/wave)`, backgroundSize: `${full}px 100%`, backgroundRepeat: c.loop ? 'repeat-x' : 'no-repeat', backgroundPosition: `${-(c.in || 0) / (c.speed || 1) * this.pps}px 0`}}));
    }
    const td = transLen(c); if (td) el.append(h('u', {style: {width: td * this.pps + 'px'}}));
    if (w > 26) el.append(h('b', name));
    el.append(h('i.l'), h('i.r'));
    return el;
  }

  move(t) {
    this.line.style.left = this.x(t) + 'px';
    if (this.app.preview.playing) { const v = this.x(t) - this.scroll.scrollLeft; if (v > this.scroll.clientWidth - 60 || v < HEAD) this.scroll.scrollLeft = this.x(t) - HEAD - 80; }
  }
  drawRuler() {
    const c = this.ruler.firstChild, w = this.scroll.clientWidth, d = devicePixelRatio || 1; if (!w) return;
    c.width = w * d; c.height = 26 * d; c.style.width = w + 'px'; c.style.height = '26px'; c.style.left = this.scroll.scrollLeft + 'px';
    const g = c.getContext('2d'); g.scale(d, d); g.fillStyle = '#93a4af'; g.strokeStyle = '#33424c'; g.font = '11px system-ui'; g.textBaseline = 'middle';
    const step = [.1, .2, .5, 1, 2, 5, 10, 15, 30, 60, 120].find(s => s * this.pps > 62) || 300, t0 = Math.floor(this.scroll.scrollLeft / this.pps / step) * step;
    for (let t = t0; ; t += step) { const x = this.x(t) - this.scroll.scrollLeft; if (x > w) break; if (x < HEAD - 1) continue; g.beginPath(); g.moveTo(x + .5, 16); g.lineTo(x + .5, 26); g.stroke(); g.fillText(step < 1 ? t.toFixed(1) : `${Math.floor(t / 60)}:${String(Math.round(t % 60)).padStart(2, '0')}`, x + 4, 11); }
    g.clearRect(0, 0, HEAD, 26);
  }
  scrub(e) {
    if (e.button) return; const go = ev => this.app.preview.seek(this.timeAt(ev.clientX)); go(e);
    const up = () => { removeEventListener('pointermove', go); removeEventListener('pointerup', up); };
    addEventListener('pointermove', go); addEventListener('pointerup', up); e.preventDefault();
  }

  edges(skip) {
    const out = [0, this.app.preview.t]; for (const c of this.app.project.clips) if (!skip.has(c.id)) out.push(c.start, c.start + c.dur);
    return out;
  }
  snap(t, edges) {
    let best = null; for (const e of edges) if (Math.abs(e - t) * this.pps < 8 && (best == null || Math.abs(e - t) < Math.abs(best - t))) best = e;
    this.snapLine.style.display = best == null ? 'none' : ''; if (best != null) this.snapLine.style.left = this.x(best) + 'px';
    return best;
  }

  down(e, c) {
    if (e.button) return; e.preventDefault(); e.stopPropagation(); e.currentTarget.focus({preventScroll: true});
    const app = this.app, side = e.target.classList.contains('l') ? 'l' : e.target.classList.contains('r') ? 'r' : null;
    if (e.shiftKey || e.ctrlKey || e.metaKey) return app.pick(c.id, true);
    if (!app.selected.has(c.id)) app.pick(c.id); else app.panelInspector();
    const sx = e.clientX, sl = this.scroll.scrollLeft, m = app.media(c.media), o = {start: c.start, dur: c.dur, in: c.in || 0}, sp = c.speed || 1;
    const group = side ? [c] : app.project.clips.filter(x => app.selected.has(x.id)), from = new Map(group.map(x => [x.id, x.start])), edges = this.edges(new Set(group.map(x => x.id)));
    const free = !m || m.kind === 'image' || c.loop, before = app.layout(); let moved = false, track = c.track;
    const el = id => this.lanes.querySelector(`[data-id="${id}"]`);
    const mv = ev => {
      if (!moved && Math.abs(ev.clientX - sx) < 4) { if (side || Math.abs(ev.clientY - e.clientY) < 14) return; } moved = true;
      let dt = (ev.clientX - sx + this.scroll.scrollLeft - sl) / this.pps;
      if (side === 'r') {
        let end = o.start + o.dur + dt; const s = this.snap(end, edges); if (s != null) end = s;
        c.dur = clamp(end - o.start, .1, free ? 3600 : Math.max(.1, (m.dur - o.in) / sp));
      } else if (side === 'l') {
        let st = o.start + dt; const s = this.snap(st, edges); if (s != null) st = s;
        const low = free ? 0 : Math.max(0, o.start - o.in / sp); st = clamp(st, low, o.start + o.dur - .1);
        c.start = st; c.dur = o.dur - (st - o.start); if (!free) c.in = o.in + (st - o.start) * sp;
      } else {
        const min = Math.min(...from.values()); dt = Math.max(dt, -min);
        const a = this.snap(o.start + dt, edges), b = a == null ? this.snap(o.start + o.dur + dt, edges) : null;
        if (a != null) dt = a - o.start; else if (b != null) dt = b - o.start - o.dur;
        for (const x of group) x.start = Math.max(0, from.get(x.id) + dt);
        if (group.length === 1) {
          const lane = document.elementsFromPoint(ev.clientX, ev.clientY).find(n => n.classList && n.classList.contains('lane')), to = lane && lane.dataset.track;
          this.lanes.querySelectorAll('.lane').forEach(l => l.classList.toggle('drop', l === lane && to !== c.track && app.fits(c, to)));
          track = to && app.fits(c, to) ? to : c.track;
        }
      }
      for (const x of group) { const n = el(x.id); if (n) { n.style.left = x.start * this.pps + 'px'; n.style.width = x.dur * this.pps + 'px'; n.style.zIndex = 5; } }
      app.preview.playing || app.preview.draw();
    };
    const up = () => {
      removeEventListener('pointermove', mv); removeEventListener('pointerup', up); this.snapLine.style.display = 'none';
      if (!moved) { return; }
      if (track !== c.track) { c.track = track; if (track === 'video') delete c.fit; if (track === 'overlay' && !c.fit) { c.fit = 'box'; c.scale = 45; } }
      app.commit(before);
    };
    addEventListener('pointermove', mv); addEventListener('pointerup', up);
  }
}
