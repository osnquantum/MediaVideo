// Live preview. Uses the same numbers as mediavideo/render.py, so what you see is what is made.
import {h, call, clamp} from './lib.js';

const ease = p => 1 - Math.pow(1 - p, 3);
const io = p => p < .5 ? 4 * p * p * p : 1 - Math.pow(-2 * p + 2, 3) / 2;
export const transLen = c => { const t = c.trans; return !t || !t.type || t.type === 'none' ? 0 : Math.min(clamp(t.dur || .35, .1, 2), Math.max(.1, c.dur - .05)); };
const V = (v, d) => v == null || Number.isNaN(+v) ? d : +v;
const LOOK = {bright: 'brightness(1.07) saturate(1.04)', cool: 'hue-rotate(-5deg) saturate(.97)', warm: 'sepia(.16) saturate(1.12)', soft: 'contrast(.92) brightness(1.03) saturate(.95)', vivid: 'contrast(1.1) saturate(1.3)', bw: 'grayscale(1) contrast(1.08)'};
export function cssFilter(c) {
  const f = [], g = V(c.gamma, 100) / 100, b = V(c.bright, 0) / 100, k = V(c.contrast, 100), s = V(c.sat, 100);
  const light = 1 + b * 1.6 + (g - 1) * .55;
  if (Math.abs(light - 1) > .004) f.push(`brightness(${light.toFixed(3)})`);
  if (k !== 100) f.push(`contrast(${k / 100})`);
  if (s !== 100) f.push(`saturate(${s / 100})`);
  if (LOOK[c.look]) f.push(LOOK[c.look]);
  if (V(c.blur, 0) > 0) f.push(`blur(${c.blur}px)`);
  return f.join(' ');
}

export class Preview {
  constructor(app) {
    this.app = app; this.t = 0; this.playing = false; this.els = new Map(); this.texts = new Map(); this.logoKey = '';
    this.screen = h('div.screen'); this.logo = h('img', {alt: '', style: 'position:absolute;z-index:500;pointer-events:none'}); this.box = h('div.sel-box', {style: 'z-index:900;display:none'});
    this.root = h('div.view', this.screen);
    this.screen.append(this.logo, this.box);
    new ResizeObserver(() => this.fit()).observe(this.root);
    this.root.onpointerdown = e => this.grab(e);
  }
  fit() {
    const p = this.app.project; if (!p) return;
    const r = this.root.getBoundingClientRect(), k = Math.min((r.width - 28) / p.w, (r.height - 28) / p.h);
    this.k = Math.max(.02, k);
    Object.assign(this.screen.style, {width: p.w + 'px', height: p.h + 'px', transform: `scale(${this.k}) translate(-50%,-50%)`});
  }
  reset() { for (const e of this.els.values()) this.drop(e); this.els.clear(); this.logoKey = ''; this.fit(); }
  drop(e) { if (e.v) { e.v.pause(); e.v.removeAttribute('src'); e.v.load(); } e.wrap && e.wrap.remove(); }

  end() { const c = this.app.project.clips; const main = c.filter(x => x.track !== 'music'); return Math.max(0, ...(main.length ? main : c).map(x => x.start + x.dur)); }
  play() { if (this.playing) return; if (this.t >= this.end() - .05) this.t = 0; this.playing = true; this.last = performance.now(); this.app.onPlay(true); this.loop(); }
  pause() { this.playing = false; this.app.onPlay(false); this.draw(); }
  toggle() { this.playing ? this.pause() : this.play(); }
  seek(t) { this.t = clamp(t, 0, Math.max(this.end(), 0)); this.last = performance.now(); if (!this.playing) this.draw(); this.app.onTime(this.t); }
  loop() {
    if (!this.playing) return;
    const now = performance.now(); this.t += Math.min(.25, (now - this.last) / 1000); this.last = now;
    if (this.t >= this.end()) { this.t = this.end(); this.playing = false; this.draw(); this.app.onPlay(false); this.app.onTime(this.t); return; }
    this.draw(); this.app.onTime(this.t);
    requestAnimationFrame(() => this.loop());
  }

  tails() {
    const out = {}, p = this.app.project;
    for (const tr of ['video', 'overlay']) {
      const row = p.clips.filter(c => c.track === tr).sort((a, b) => a.start - b.start);
      row.forEach((b, i) => { const a = row[i - 1], ty = b.trans && b.trans.type; if (a && ty && ty !== 'none' && ty !== 'flash' && Math.abs(a.start + a.dur - b.start) < .05) out[a.id] = transLen(b); });
    }
    return out;
  }

  make(c, m) {
    const e = {id: c.id, media: c.media, fit: null};
    if (m && m.kind !== 'image' && c.track !== 'text') {
      e.v = document.createElement(m.kind === 'video' && !['voice', 'sfx', 'music'].includes(c.track) ? 'video' : 'audio');
      e.v.preload = 'auto'; e.v.playsInline = true; e.v.src = `/media/${c.media}/${m.kind === 'video' ? 'proxy' : 'file'}`; e.v.disableRemotePlayback = true;
    }
    if (c.track === 'text') e.pic = h('img', {alt: '', draggable: false});
    else if (m && m.kind === 'image') e.pic = h('img', {alt: '', src: `/media/${c.media}/file`, draggable: false});
    else if (e.v && e.v.tagName === 'VIDEO') e.pic = e.v;
    if (e.pic) {
      e.flash = h('div', {style: 'inset:0;background:#fff;opacity:0;pointer-events:none'});
      e.wrap = h('div.layer', {'data-clip': c.id}, e.pic, e.flash); this.screen.insertBefore(e.wrap, this.logo);
    }
    return e;
  }

  draw() {
    const p = this.app.project; if (!p) return;
    const t = this.t, tail = this.tails(), hidden = p.tracks || {}, keep = new Set();
    const talking = p.sound && p.sound.duck !== false && p.clips.some(c => c.track === 'voice' && t >= c.start && t < c.start + c.dur && !(hidden.voice || {}).muted);
    const order = {video: 0, overlay: 200, text: 600};
    let noLogo = false;
    for (const c of p.clips) {
      const len = c.dur + (tail[c.id] || 0), on = t >= c.start - 1e-4 && t < c.start + len && !(hidden[c.track] || {}).hidden;
      const soon = !on && this.playing && c.start > t && c.start < t + 2;
      if (!on && !soon) continue;
      const m = this.app.media(c.media);
      if (c.track !== 'text' && !m) continue;
      keep.add(c.id);
      let e = this.els.get(c.id);
      if (e && e.media !== c.media) { this.drop(e); e = null; }
      if (!e) { e = this.make(c, m); this.els.set(c.id, e); }
      const q = t - c.start;
      if (e.v) this.sync(e, c, m, on, q, len, talking, tail[c.id] || 0, (hidden[c.track] || {}).muted);
      if (!e.wrap) continue;
      e.wrap.style.display = on ? '' : 'none';
      if (!on) continue;
      e.wrap.style.zIndex = order[c.track] + Math.min(190, Math.round(c.start * 1));
      if (c.track === 'text') this.text(e, c, q, p); else { this.place(e, c, m, q, p); if (c.noLogo && q >= transLen(c) / 2 && q < c.dur) noLogo = true; }
    }
    // same z order as the render when clips start close together
    [...this.els.values()].filter(e => e.wrap).sort((a, b) => { const x = p.clips.find(c => c.id === a.id), y = p.clips.find(c => c.id === b.id); return x && y ? x.start - y.start : 0; }).forEach((e, i) => { const c = p.clips.find(c => c.id === e.id); if (c) e.wrap.style.zIndex = order[c.track] + i; });
    for (const [id, e] of this.els) if (!keep.has(id)) {
      const c = p.clips.find(x => x.id === id);
      if (!c || Math.abs(c.start - t) > 12) { this.drop(e); this.els.delete(id); }
      else { if (e.v && !e.v.paused) e.v.pause(); if (e.wrap) e.wrap.style.display = 'none'; }
    }
    this.drawLogo(p, noLogo); this.select();
  }

  sync(e, c, m, on, q, len, talking, tail, muted) {
    const v = e.v, sp = clamp(V(c.speed, 1), .25, 4), d = m.dur || 0;
    let want = V(c.in, 0) + Math.max(0, q) * sp;
    if (c.loop && d) want %= d; else if (d) want = Math.min(want, d - .03);
    if (on && this.playing) {
      if (v.playbackRate !== sp) v.playbackRate = sp;
      if (Math.abs(v.currentTime - want) > .22 * Math.max(1, sp)) v.currentTime = want;
      if (v.paused && !(d && !c.loop && want >= d - .05)) v.play().catch(() => {});
    } else {
      if (!v.paused) v.pause();
      if (Math.abs(v.currentTime - want) > .02) v.currentTime = want;
    }
    const fi = Math.max(V(c.fadeIn, 0), c.track === 'video' ? transLen(c) : 0), fo = Math.max(V(c.fadeOut, 0), tail);
    let vol = V(c.vol, 100) / 100 * (fi ? clamp(q / fi, 0, 1) : 1) * (fo ? clamp((len - q) / fo, 0, 1) : 1);
    if (c.track === 'music' && talking) vol *= .28;
    v.volume = clamp(vol, 0, 1); v.muted = !!muted || !m.audio;
  }

  place(e, c, m, q, p) {
    const W = p.w, H = p.h, s = e.pic.style, sc = V(c.scale, 100) / 100, ox = V(c.x, 0) / 100, oy = V(c.y, 0) / 100;
    const fit = c.fit || (c.track === 'video' ? 'cover' : 'box'), td = transLen(c), ty = td ? c.trans.type : 'none', pr = td ? clamp(q / td, 0, 1) : 1;
    let w, hh, x, y;
    if (fit === 'box') { w = W * sc; hh = w * m.h / m.w; x = (W - w) / 2 + ox * W; y = (H - hh) / 2 + oy * H; }
    else {
      const k = fit === 'cover' ? Math.max(W * sc / m.w, H * sc / m.h) : Math.min(W * sc / m.w, H * sc / m.h);
      w = m.w * k; hh = m.h * k;
      if (fit === 'blur') { x = (W - w) / 2 + ox * W; y = (H - hh) / 2 + oy * H; }
      else { x = w > W ? clamp((W - w) / 2 + ox * W, W - w, 0) : (W - w) / 2; y = hh > H ? clamp((H - hh) / 2 + oy * H, H - hh, 0) : (H - hh) / 2; }
    }
    Object.assign(s, {width: w + 'px', height: hh + 'px', left: x + 'px', top: y + 'px', filter: cssFilter(c)});
    if (fit === 'blur') {
      if (!e.bg) { e.bg = h('canvas', {style: 'inset:0;filter:blur(26px) brightness(.8);transform:scale(1.08)'}); e.bg.width = Math.round(W / 20); e.bg.height = Math.round(H / 20); e.wrap.prepend(e.bg); }
      e.bg.style.width = W + 'px'; e.bg.style.height = H + 'px';
      const g = e.bg.getContext('2d'), kk = Math.max(e.bg.width / m.w, e.bg.height / m.h);
      try { g.drawImage(e.pic, (e.bg.width - m.w * kk) / 2, (e.bg.height - m.h * kk) / 2, m.w * kk, m.h * kk); } catch {}
    } else if (e.bg) { e.bg.remove(); e.bg = null; }
    const u = clamp(q / Math.max(c.dur, .1), 0, 1);
    let z = {gentle: 1 + .04 * u, zoomin: 1 + .14 * u, zoomout: 1.14 - .14 * u, punch: 1 + .12 * Math.exp(-7 * q)}[c.motion] || 1;
    if (ty === 'zoom') z *= 1 + .35 * Math.pow(1 - pr, 3);
    const o = {opacity: V(c.opacity, 100) / 100, clipPath: 'none', mask: 'none', tx: 0, ty: 0}, r = 1 - ease(pr);
    if (ty === 'fade' || ty === 'zoom') o.opacity *= pr;
    if (ty === 'slideleft') o.tx = r * W; if (ty === 'slideright') o.tx = -r * W; if (ty === 'slideup') o.ty = r * H; if (ty === 'slidedown') o.ty = -r * H;
    const a = io(pr) * 100;
    if (fit !== 'box' && pr < 1) {
      if (ty === 'wipeleft') o.clipPath = `inset(0 0 0 ${100 - a}%)`;
      if (ty === 'wiperight') o.clipPath = `inset(0 ${100 - a}% 0 0)`;
      if (ty === 'smoothleft') { const e1 = 125 - a * 1.5; o.mask = `linear-gradient(to right,transparent ${e1 - 25}%,#000 ${e1 + 25}%)`; }
      if (ty === 'smoothright') { const e1 = 125 - a * 1.5; o.mask = `linear-gradient(to left,transparent ${e1 - 25}%,#000 ${e1 + 25}%)`; }
      if (ty === 'curve') {
        const mg = .23 * W, ed = W + mg - io(pr) * (W + 2 * mg), pts = [];
        for (let i = 0; i <= 28; i++) { const b = i / 28, n = 1 - b; pts.push(`${(ed + .21 * W * (n ** 3 - 2.1 * n * n * b + 3.9 * n * b * b - .8 * b ** 3)).toFixed(1)}px ${(H * (1.08 * n * n * b + 1.86 * n * b * b + b ** 3)).toFixed(1)}px`); }
        o.clipPath = `polygon(${pts.join(',')},${W * 3}px ${H}px,${W * 3}px 0px)`;
      }
    }
    const fo = V(c.fadeOut, 0); let dark = 1;
    if (fo > .02 && q > c.dur - fo) dark = clamp((c.dur - q) / fo, 0, 1);
    Object.assign(e.wrap.style, {background: fit === 'cover' || fit === 'contain' ? '#000' : 'none', opacity: o.opacity * dark, clipPath: o.clipPath, webkitMaskImage: o.mask, maskImage: o.mask, transform: `translate(${o.tx}px,${o.ty}px) scale(${z})`});
    e.flash.style.opacity = ty === 'flash' ? 1 - pr : 0;
  }

  text(e, c, q, p) {
    const key = JSON.stringify([c.text, c.style, p.w]);
    if (e.key !== key) {
      e.key = key; const hit = this.texts.get(key);
      const use = r => { if (e.key !== key) return; e.size = r; if (e.pic.getAttribute('src') !== r.url) e.pic.src = r.url; };
      if (hit) use(hit); else { clearTimeout(e.wait); e.wait = setTimeout(() => call('text', {text: c.text, style: c.style, width: p.w}).then(r => { this.texts.set(key, r); use(r); this.playing || this.draw(); }).catch(() => {}), e.size ? 140 : 0); }
    }
    if (!e.size) return;
    const {w, h: hh} = e.size, an = c.anim || 'fade', ad = Math.min(.28, c.dur / 3), pr = clamp(q / ad, 0, 1);
    let y = p.h * V(c.ypos, 66) / 100 - hh / 2, z = 1, op = 1;
    if (an !== 'none') op = Math.min(pr, clamp((c.dur - q) / .18, 0, 1));
    if (!this.playing && this.app.selected && this.app.selected.has(c.id)) op = Math.max(op, .35);
    if (an === 'up') y += p.h * .035 * (1 - ease(pr));
    if (an === 'pop') z = .6 + .4 * ease(pr) + .1 * Math.sin(Math.PI * pr);
    Object.assign(e.pic.style, {width: w + 'px', height: hh + 'px', left: p.w * (.5 + V(c.x, 0) / 100) - w / 2 + 'px', top: y + 'px', transform: `scale(${z})`});
    e.pic.className = 'grab'; e.wrap.style.opacity = op; e.wrap.style.pointerEvents = 'none'; e.pic.style.pointerEvents = 'auto';
  }

  drawLogo(p, off) {
    const l = p.logo || {}; this.logo.style.display = l.on && !off ? '' : 'none';
    if (!l.on) return;
    const key = JSON.stringify([l, p.w, p.h, this.app.logoRev]);
    if (key === this.logoKey) return;
    this.logoKey = key;
    call('logo', {w: p.w, h: p.h, logo: l}).then(r => {
      this.logo.src = r.url;
      Object.assign(this.logo.style, {width: r.w + 'px', left: p.w * r.box.x + 'px', top: (r.box.bottom ? p.h - r.h - p.h * .08 : p.h * r.box.y) + 'px'});
    }).catch(() => {});
  }

  select() {
    const id = this.app.selected && this.app.selected.size === 1 ? [...this.app.selected][0] : null, e = id && this.els.get(id), c = id && this.app.clip(id);
    const show = e && e.wrap && e.wrap.style.display !== 'none' && c && (c.track === 'text' || c.track === 'overlay') && !this.playing;
    this.box.style.display = show ? '' : 'none';
    if (show) for (const k of ['left', 'top', 'width', 'height']) this.box.style[k] = e.pic.style[k];
  }

  grab(ev) {
    const w = ev.target.closest && ev.target.closest('.layer'); if (!w || ev.button) return;
    const c = this.app.clip(w.dataset.clip); if (!c) return;
    this.app.pick(c.id, false);
    const p = this.app.project, sx = ev.clientX, sy = ev.clientY, isText = c.track === 'text';
    if (c.track === 'video' && (c.fit || 'cover') === 'cover' && V(c.scale, 100) <= 100 && !ev.altKey) { const m = this.app.media(c.media); if (Math.abs(m.w / m.h - p.w / p.h) < .02) return; }
    const x0 = V(c.x, 0), y0 = isText ? V(c.ypos, 66) : V(c.y, 0); let moved = false;
    const mv = e => {
      const dx = (e.clientX - sx) / this.k / p.w * 100, dy = (e.clientY - sy) / this.k / p.h * 100;
      if (!moved && Math.hypot(e.clientX - sx, e.clientY - sy) < 4) return; moved = true;
      let nx = x0 + dx; if (Math.abs(nx) < 1.5) nx = 0;
      c.x = Math.round(nx * 10) / 10; if (isText) c.ypos = clamp(Math.round((y0 + dy) * 10) / 10, 3, 97); else c.y = Math.round((y0 + dy) * 10) / 10;
      this.draw();
    };
    const up = () => { removeEventListener('pointermove', mv); removeEventListener('pointerup', up); if (moved) this.app.commit(); };
    addEventListener('pointermove', mv); addEventListener('pointerup', up); ev.preventDefault();
  }
}
