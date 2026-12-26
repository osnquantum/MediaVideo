import {h, icon, call, toast, guard, dialog, fmtTime, add, fill} from '/web/lib.js';

const last = new Map();
export default async function (app, root) {
  const res = h('div'), id0 = app.project.id, [st, box] = await Promise.all([call('claude/state'), call('claude/inbox', {id: id0})]), w = box.waiting;
  const show = () => {
    const r = last.get(app.project.id); if (!r) return fill(res);
    const old = (app.project.rev || 0) !== r.rev || app.dirty, bad = r.found.filter(f => f.level === 'fix').length;
    fill(res, h('p', {style: 'margin:14px 0 4px;font-weight:600'}, r.found.length ? `${bad} to fix, ${r.found.length - bad} to look at` : 'No problems found.'), old && h('p.small.dim', 'The video was changed after this check. Check again.'),
      h('div.list', r.found.map(f => h('div', {style: 'align-items:flex-start'}, h('button.plain', {style: 'padding:0 6px;font-variant-numeric:tabular-nums', title: 'Show this moment', onclick: () => { if (f.clip && app.clip(f.clip)) app.pick(f.clip); app.preview.seek(f.time + (f.clip ? .4 : 0)); }}, fmtTime(f.time)), h('span.pill' + (f.level === 'fix' ? '.bad' : ''), f.level === 'fix' ? 'Fix' : 'Look'), h('span.t.small', {style: 'white-space:normal'}, f.text)))));
  };
  const go = h('button.main', {style: 'width:100%', onclick: guard(async () => { go.disabled = true; try { await app.save(); const id = app.project.id, r = await app.job(call('claude/check', {id})); last.set(id, r); show(); } finally { go.disabled = false; } })}, icon('check'), 'Check this video');
  const ask = 'Do the final touch-up of my newest MediaVideo project. Check it, look at it, fix what is needed, look again, and tell me what you changed. Ask me before you remove a clip or make the finished video.';
  const set = (route, done) => guard(async () => { await call('claude/' + route); toast(done, false, 9000); app.show('claude'); });
  if (w) add(root, h('div', {style: 'border:1px solid var(--accent);border-radius:8px;padding:12px;margin-bottom:14px'}, h('b', `Claude has ${w.count} correction${w.count > 1 ? 's' : ''}`), w.note && h('p.small', {style: 'margin:6px 0 10px;white-space:pre-wrap'}, w.note), w.older && h('p.small.dim', 'You changed the video after Claude checked it. Look at the result afterwards.'),
    h('button.main', {style: 'width:100%', onclick: guard(async () => { await app.save(); await call('claude/use', {id: id0}); await app.takeOver(); app.show('claude'); })}, 'Use these corrections')));
  add(root, h('p.small.dim', 'Finds text that is too short, too low or covered, black gaps, dark clips, cut voice lines and wrong loudness.'), go, res,
    h('h3', 'Claude checks from Google Drive'), h('p.small.dim', 'A small copy goes to 3_For_Claude_Review. Then ask Claude in any chat that has your Google Drive: "Check my newest video in 3_For_Claude_Review". Its corrections appear here, and you decide.'),
    h('button', {style: 'width:100%', onclick: guard(async e => { const b = e.currentTarget; b.disabled = true; try { await app.save(); const r = await app.job(call('claude/send', {id: app.project.id})); toast(`Sent to 3_For_Claude_Review / ${r.folder}. Wait until Google Drive has uploaded it.`, false, 9000); } finally { b.disabled = false; } })}, icon('folder'), 'Send to Google Drive for Claude'),
    h('h3', 'Claude Desktop works directly in MediaVideo'),
    !st.installed ? h('p.small', 'Claude Desktop was not found on this computer. Install it from claude.ai/download, open it once, then come back here.')
      : st.connected && st.current ? [h('p.small', h('span.pill.ok', st.seen ? 'Connected' : 'Ready'), ' ', st.seen ? `Last used ${new Date(st.seen * 1000).toLocaleString([], {dateStyle: 'medium', timeStyle: 'short'})}` : 'Quit Claude Desktop completely and open it again.'),
        h('p.small.dim', 'Then paste this into a new chat in Claude Desktop:'), h('div', {style: 'background:#0c1115;border:1px solid var(--line);border-radius:6px;padding:9px;font-size:12.5px;user-select:text;margin-bottom:8px'}, ask),
        h('button', {style: 'width:100%', onclick: guard(async () => { await app.save(); await navigator.clipboard.writeText(ask); toast('Copied. Paste it in Claude Desktop.'); })}, icon('copy'), 'Copy'),
        h('button.plain', {style: 'width:100%;margin-top:6px', onclick: set('disconnect', 'Claude is disconnected. Restart Claude Desktop to finish.')}, 'Disconnect Claude')]
      : [h('button', {style: 'width:100%', onclick: set('connect', 'Added. Open Claude Desktop now. If it was still open, quit it completely and open it again.')}, icon('link'), st.connected ? 'Connect again (MediaVideo was moved)' : 'Connect Claude Desktop'), h('p.small.dim', {style: 'margin-top:8px'}, 'Quit Claude Desktop completely first (Mac: Cmd+Q). Press the button, then open Claude Desktop again.')],
    h('p.small.dim', {style: 'margin-top:12px'}, 'All video work stays on this computer. When Claude helps, still pictures, captions and project details are sent to Claude. The video files and sound are not.'),
    h('button', {style: 'width:100%', onclick: () => dialog('What Claude may do', app.settingsForm('claude'))}, icon('gear'), 'What Claude may do'));
  show();
}
