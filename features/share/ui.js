import {h, icon, call, toast, guard, dialog, add} from '/web/lib.js';

const ago = t => { const m = Math.round((Date.now() / 1000 - t) / 60); return m < 2 ? 'just now' : m < 60 ? `${m} minutes ago` : m < 2880 ? `${Math.round(m / 60)} hours ago` : `${Math.round(m / 1440)} days ago`; };

export default async function (app, root) {
  const v = await call('share/view'), reload = () => app.show('share');
  add(root, h('p.small.dim', 'Start a video on one computer and continue on another. Projects, their files and the working copies are kept in Google Drive, in 4_MediaVideo_Projects.'),
    h('div.row.wrap', {style: 'margin-bottom:14px'}, h('span.pill' + (v.on && v.folder && !v.error ? '.ok' : ''), !v.on ? 'Off' : v.checked ? `Checked ${ago(v.checked)}` : 'Checking'), h('button', {onclick: () => dialog('Your computers', app.settingsForm('share', null, reload))}, icon('gear'), 'Settings')),
    v.note && h('p.small.dim', v.note), v.error && h('p.small', {style: 'color:var(--bad)'}, v.error));
  if (!v.on) return;
  add(root, h('button.main', {style: 'width:100%', onclick: guard(async () => { await app.save(); await app.job(call('share/now')); await app.refresh(); toast('Everything is up to date with Google Drive.'); reload(); })}, 'Check Google Drive now'),
    h('h3', 'Computers'), h('div.list', h('div', h('span.t.small', v.me), h('span.pill.ok', 'this one')), v.computers.map(c => h('div', h('span.t.small', c.name), h('span.small.dim', c.now ? 'on now' : ago(c.time))))),
    !v.computers.length && h('p.small.dim', 'No other computer yet. Install MediaVideo there and sign in to the same Google Drive account. It appears here by itself.'),
    h('p.small.dim', 'If the same video is changed on two computers at once, the newest keeps its name and the other one is saved as a copy.'));
}
