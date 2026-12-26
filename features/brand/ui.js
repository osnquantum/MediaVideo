import {h, icon, call, toast, guard, add} from '/web/lib.js';

export default function (app, root) {
  const frame = kind => guard(async () => {
    const m = await call('brand/frame', {kind, format: app.project.format}); await app.refresh();
    const old = app.project.clips.filter(c => app.media(c.media)?.card === kind); app.project.clips = app.project.clips.filter(c => !old.includes(c));
    app.addMedia(m.id, {track: 'video', at: kind === 'open' ? 'begin' : 'end', extra: {dur: kind === 'open' ? 2 : 4, noLogo: true, motion: 'gentle', ...(kind === 'close' && app.project.clips.some(c => c.track === 'video') ? {trans: {type: 'curve', dur: .4}} : {})}});
  });
  const again = guard(async () => { let n = 0; for (const c of app.project.clips) { const m = app.media(c.media); if (m?.card) { c.media = (await call('brand/frame', {kind: m.card, format: app.project.format})).id; n++; } } if (n) { await app.refresh(); app.commit(); } });
  add(root, h('div.stack', h('button', {onclick: frame('open')}, icon('badge'), 'Add opening frame'), h('button', {onclick: frame('close')}, icon('badge'), 'Add closing frame'),
    h('button', {onclick: guard(async () => { const {text} = await call('brand/post_text', {text: ''}); app.project.post_text = [app.project.post_text, text].filter(Boolean).join('\n\n'); app.pick(null); app.commit(); toast('Name, phone and hashtags were added to the post text on the right.'); })}, 'Add details to post text')),
    h('h3', 'Logo'), h('div.stack', h('button', {onclick: guard(async () => { const [f] = await app.pickFiles('image/png,image/webp,image/jpeg', false); if (!f) return; const data = await new Promise((ok, no) => { const r = new FileReader(); r.onload = () => ok(r.result); r.onerror = no; r.readAsDataURL(f); }); const x = await call('brand/logo', {data}); app.logoRev++; await again(); app.preview.draw(); toast(x.see_through ? 'Your new logo is in use.' : 'Your new logo is in use, but its background is not see-through. A PNG without background looks better.', !x.see_through); })}, 'Use another logo'),
      h('button', {onclick: guard(async () => { await call('brand/logo', {reset: true}); app.logoRev++; await again(); app.preview.draw(); toast('The Mayas logo is in use again.'); })}, 'Back to the Mayas logo')),
    h('h3', 'Details on the closing frame'), app.settingsForm('brand', null, again));
}
