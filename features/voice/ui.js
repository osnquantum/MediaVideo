import {h, icon, call, toast, guard, dialog, add, fill} from '/web/lib.js';

let text = '';
export default function (app, root, f) {
  const area = h('textarea', {rows: '6', value: text, placeholder: 'मिररमा हेर्दा... रिङ्कल देखिन थाल्यो?', 'aria-label': 'What the voice says', oninput: e => { text = e.target.value; }}), out = h('div', {style: 'margin-top:12px'});
  const make = h('button.main', {style: 'width:100%;margin-top:8px', onclick: guard(async () => {
    make.disabled = true;
    try {
      const r = await app.job(call('voice/speak', {text: area.value})); await app.refresh(); if (r.note) toast(r.note, true);
      fill(out, h('audio', {src: `/media/${r.media}/file`, controls: true, autoplay: true, style: 'width:100%'}), h('button', {style: 'width:100%;margin-top:8px', onclick: () => app.addMedia(r.media, {track: 'voice', quiet: true})}, icon('plus'), 'Add at the white line'));
    } finally { make.disabled = false; }
  })}, icon('mic'), 'Make voice');
  const s = f.values, el = s.engine === 'elevenlabs' || (s.engine === 'auto' && s.key_saved);
  add(root, area, h('div.row.wrap', {style: 'margin-top:8px;gap:5px'}, ['[excited]', '[curious]', '[warmly]', '[whispers]', '[sighs]', '...'].map(t => h('button', {style: 'padding:3px 8px;font-size:12px', onclick: () => { area.setRangeText(t + ' ', area.selectionStart, area.selectionEnd, 'end'); text = area.value; area.focus(); }}, t))), make, out,
    h('p.small.dim', {style: 'margin-top:14px'}, el ? 'Voice: ElevenLabs. Every new line uses credits; lines you made before are free.' : 'Voice: Microsoft (free). Feelings in [ ] need ElevenLabs.'),
    h('button', {style: 'width:100%', onclick: () => dialog('Voice settings', app.settingsForm('voice', null, () => app.show('voice')))}, icon('gear'), s.key_saved ? 'Voice settings' : 'Connect ElevenLabs'),
    h('h3', 'Made before'), h('div.list', app.state.media.filter(m => m.voice_text).slice(0, 30).map(m => h('div', h('span.t.small', {title: m.voice_text}, m.name.replace(/^Voice: /, '')), h('button.plain', {onclick: () => app.addMedia(m.id, {track: 'voice', quiet: true})}, 'Add')))));
}
