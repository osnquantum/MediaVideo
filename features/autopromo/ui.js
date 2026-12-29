import {h, icon, call, toast, guard, dialog, field, add, fill} from '/web/lib.js';

const mem = {picked: new Set(), script: '', kind: null};
export default async function (app, root) {
  const {sets, roles, kinds, kind} = await call('autopromo/scripts'), videos = app.state.media.filter(m => m.kind === 'video' && !m.missing);
  for (const id of [...mem.picked]) if (!videos.some(v => v.id === id)) mem.picked.delete(id);
  const go = h('button.main', {style: 'width:100%', onclick: guard(make)}), label = () => { fill(go, icon('wand'), mem.picked.size ? `Make promo from ${mem.picked.size} video${mem.picked.size > 1 ? 's' : ''}` : 'Choose videos below'); go.disabled = !mem.picked.size; };
  async function make() {
    go.disabled = true;
    try {
      const r = await app.job(call('autopromo/make', {media: [...mem.picked], script: mem.kind === 'interview' ? '' : mem.script, kind: mem.kind, format: app.project.format}));
      mem.picked.clear(); await app.save(); await app.refresh(); await app.open(r.project);
      toast(mem.kind === 'interview' ? `Your interview is on the timeline: ${r.scenes} parts in HOOK to CTA order. Change anything, then press Make video.` : `Your promo is on the timeline: ${r.scenes} scenes, ${r.voices} voice lines. Change anything, then press Make video.`, false, 8000); r.notes.forEach(n => toast(n, /No voice|used\.$|not made|key/.test(n), 9000));
    } finally { label(); }
  }
  mem.kind ||= kind || 'services';
  const mine = sets.filter(s => (s.type || 'services') === mem.kind), interview = mem.kind === 'interview';
  if (mem.script && !mine.some(s => s.name === mem.script)) mem.script = '';
  const help = {interview: 'The person speaks for themselves. Umm, long pauses and repeats are cut out, the best sentences go in HOOK, Problem, Curiosity, Education, Proof, Benefit, CTA order, and captions follow the speech. Needs the ElevenLabs key (Voice settings) to read the Nepali words.',
    training: 'A Nepali voice-over with feeling reads a training script over your clips.', offers: 'A Nepali voice-over with feeling reads an offer script over your clips. Put the real offer in the script first.', services: 'A Nepali voice-over with feeling reads a service script over your clips.'}[mem.kind];
  add(root, h('p.small.dim', 'Pick one or more raw videos. You get a new project with light fix, clean sound, captions, sound effects, music, logo, phone and address, and frames. Everything can still be changed.'),
    field({type: 'choice', label: 'Type of video', options: kinds}, mem.kind, v => { mem.kind = v; app.show('autopromo'); }), h('p.small.dim', help),
    !interview && field({type: 'choice', label: 'Script', options: [['', 'Automatic (takes turns)'], ...mine.map(s => [s.name, s.name.replace(/_/g, ' ')])]}, mem.script, v => { mem.script = v; }),
    h('div.row', {style: 'margin-bottom:14px'}, !interview && h('button', {onclick: () => edit(sets)}, 'Edit scripts'), h('button', {onclick: () => dialog('Auto promo settings', app.settingsForm('autopromo'))}, icon('gear'), 'Settings')), go, h('h3', 'Raw videos'),
    videos.length ? h('div.grid', videos.map(m => { const t = app.tile(m, () => { mem.picked.has(m.id) ? mem.picked.delete(m.id) : mem.picked.add(m.id); t.classList.toggle('on', mem.picked.has(m.id)); t.setAttribute('aria-pressed', mem.picked.has(m.id)); label(); }, {on: mem.picked.has(m.id)}); return t; })) : h('p.empty', 'No videos yet.'),
    h('button', {style: 'width:100%;margin-top:10px', onclick: async () => { await app.addFiles(await app.pickFiles('video/*,.mkv,.mts')); app.show('autopromo'); }}, icon('plus'), 'Add raw videos'));
  label();

  function edit(all) {
    let sets = JSON.parse(JSON.stringify(all)), cur = Math.max(0, sets.findIndex(s => s.name === mem.script)); const box = h('div'), pick = h('div');
    const draw = () => {
      const s = sets[cur]; fill(pick, h('div.row.wrap', {style: 'margin-bottom:14px'}, h('select', {style: 'width:auto', 'aria-label': 'Script', onchange: e => { cur = +e.target.value; draw(); }}, sets.map((x, i) => h('option', {value: String(i), selected: i === cur}, x.name.replace(/_/g, ' ')))),
        h('button', {onclick: () => { sets.push({...JSON.parse(JSON.stringify(s)), name: 'my_script_' + (sets.length + 1), rotate: false, review: false, keywords: []}); cur = sets.length - 1; draw(); }}, icon('plus'), 'New from this one'), sets.length > 1 && h('button.danger', {onclick: () => { sets.splice(cur, 1); cur = 0; draw(); }}, icon('trash'), 'Delete')));
      s.voice ||= []; fill(box, field({type: 'text', label: 'Name'}, s.name, v => { s.name = v; }), field({type: 'choice', label: 'Type of video', options: kinds.filter(k => k[0] !== 'interview')}, s.type || 'services', v => { s.type = v; }), field({type: 'bool', label: 'Use in turn for new videos'}, s.rotate ?? true, v => { s.rotate = v; }), s.review && field({type: 'bool', label: 'First draft: the Nepali still needs to be read by someone'}, s.review, v => { s.review = v; }),
        field({type: 'text', label: 'Use when the file name has one of these words (comma between)'}, (s.keywords || []).join(', '), v => { s.keywords = v.split(',').map(x => x.trim()).filter(Boolean); }),
        roles.map((r, i) => h('div', h('h3', r), field({type: 'text', label: 'On screen ( / = new line )'}, s.scenes[i] || '', v => { while (s.scenes.length < i) s.scenes.push(''); s.scenes[i] = v; }), field({type: 'area', label: 'Spoken. Feelings like [excited] or [whispers] work with ElevenLabs', rows: 2}, s.voice[i] || '', v => { while (s.voice.length < i) s.voice.push(''); s.voice[i] = v; }))),
        field({type: 'area', label: 'Post text', rows: 4}, s.post_text || '', v => { s.post_text = v; }));
    };
    draw(); dialog('Scripts', [pick, box], [['Cancel', () => {}], ['Save scripts', async () => { document.activeElement?.blur(); await call('autopromo/save_scripts', {sets}); toast('Scripts saved.'); app.show('autopromo'); }, 'main']], true);
  }
}
