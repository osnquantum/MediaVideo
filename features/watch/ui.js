import {h, icon, call, toast, guard, dialog, field, add} from '/web/lib.js';

export default async function (app, root, f) {
  const v = await call('watch/view'), reload = () => app.show('watch');
  // one click to use the folder of another Google account
  function pick() {
    const list = v.choices.map(c => [c.path, c.account + (c.used ? '' : ' (new, empty)')]);
    if (v.folder && !list.some(([p]) => p === v.folder)) list.unshift([v.folder, 'Folder from settings']);
    const without = v.accounts.filter(a => !v.choices.some(c => c.account === a));
    return [list.length > 0 && field({type: 'choice', label: 'Google Drive account', options: list}, v.folder, guard(async path => { await call('feature.settings', {id: 'watch', values: {folder: path}}); await app.refresh(); toast('The folder was changed. Files in the other account stay where they are.'); reload(); })),
      without.length > 0 && h('p.small.dim', `No "Mayas Auto" folder in: ${without.join(', ')}`), !v.accounts.length && h('p.small.dim', 'Google Drive was not found on this computer. Install Google Drive for desktop and sign in.')];
  }
  add(root, h('p.small.dim', 'Put raw videos in 1_Raw_Upload. Finished promos appear in 2_Ready_to_Post.'), pick(), h('p.small.dim', {style: 'overflow-wrap:anywhere'}, v.folder ? v.folder : 'No folder chosen yet.'), v.folder && !v.exists && h('p.small', {style: 'color:var(--bad)'}, 'This folder is not on this computer right now. Is Google Drive open and signed in?'), v.note && h('p.small.dim', v.note),
    v.other_app && h('p.small', {style: 'color:var(--bad)'}, 'The old Mayas Auto Promo app is also working in this folder, so videos can be made twice. Close it, or untick "Automatic" in it.'),
    h('div.row.wrap', {style: 'margin-bottom:14px'}, h('span.pill' + (v.auto ? '.ok' : ''), v.auto ? 'Starts by itself' : 'Starts only when you ask'), h('button', {onclick: () => dialog('Watch folder settings', app.settingsForm('watch', null, reload))}, icon('gear'), 'Settings')));
  if (!v.folder) return;
  add(root, h('div.stack', h('button.main', {onclick: guard(async () => { const r = await app.job(call('watch/scan')); await app.refresh(); toast(r.made.length ? `Ready: ${r.made.join(', ')}` : r.note || 'No new videos in the folder.'); (r.notes || []).forEach(n => toast(n, false, 8000)); reload(); })}, 'Make promos from new videos now'), h('button', {onclick: guard(() => call('watch/open', {what: 'raw'}))}, icon('folder'), 'Open raw folder'), h('button', {onclick: guard(() => call('watch/open', {what: 'ready'}))}, icon('folder'), 'Open finished folder')),
    h('h3', 'Raw videos'), v.raw.length ? h('div.list', v.raw.map(r => h('div', h('span.t.small', {title: r.name}, r.name), r.new && h('span.pill.ok', 'new'), h('button.plain', {title: 'Use in this project', onclick: guard(async () => { await call('watch/add', {name: r.name}); await app.refresh(); toast('Added to Media.'); })}, 'Use')))) : h('p.empty', 'This folder is empty.'),
    v.ready.length > 0 && h('h3', 'Finished'), h('div.list', v.ready.map(n => h('div', h('span.t.small', n)))));
}
