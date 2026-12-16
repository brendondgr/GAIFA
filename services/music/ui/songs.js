// The Songs tab: every song made here, with its player, words and score, and what can be done with it: write again
// from a point, the same tune in another style, follow an edited score, cover a recording, download, delete.
import { callRoom, header, panel, fmtAgo, MONO } from '/mod-kit.js';
import { clock, statusText } from './song-audio.js';
import { songPlayer, errText, audioUrl, field } from './player.js';

const KIND = { retake: 'written again', restyle: 'restyled', cover: 'cover' };
const busy = s => s.state === 'queued' || s.state === 'running';

export function songsTab(el, ctx, cleanups) {
  const { ui } = ctx, h = ui.h;
  const list = h('div', { style: 'display:flex;flex-direction:column;gap:10px' });
  const q = ui.input({ placeholder: 'Search titles, descriptions, lyrics', type: 'search' });
  q.setAttribute('aria-label', 'Search songs');
  const cover = h('div');
  const more = ui.button('Show more', () => load(true), { small: true });
  let rows = [], total = 0, open = null, timer = 0, gone = false;
  const players = new Map();
  cleanups.push(() => { gone = true; clearTimeout(timer); players.forEach(p => p.stop()); });

  async function load(add = false) {
    try {
      const r = (await ctx.call('GET', '/v1/songs', { query: { q: q.value.trim(), limit: 20, offset: add ? rows.length : 0 } })).json;
      if (gone) return;
      rows = add ? rows.concat(r.songs) : r.songs; total = r.total; draw();
    } catch (e) { list.replaceChildren(ui.badge(errText(e), 'red')); }
  }
  let typing = 0;
  q.addEventListener('input', () => { clearTimeout(typing); typing = setTimeout(load, 250); });

  function draw() {
    players.forEach(p => p.stop()); players.clear();
    list.replaceChildren(...(rows.length ? rows.map(row) : [q.value.trim() ? ui.empty('No song matches') : ui.empty('No songs yet', 'Make one on the Create tab, or ask for one in Chat.')]));
    more.style.display = rows.length < total ? '' : 'none';
    clearTimeout(timer);
    if (rows.some(busy)) timer = setTimeout(load, 4000);
  }

  function row(s) {
    const body = h('div');
    const meta = [KIND[s.kind], s.audio_s ? clock(s.audio_s) : null, fmtAgo(s.created)].filter(Boolean).join(' · ');
    const toggle = ui.button(open === s.id ? 'Close' : 'Open', () => { open = open === s.id ? null : s.id; draw(); }, { small: true });
    const card = panel(
      h('div', { style: 'display:flex;gap:10px;align-items:baseline;flex-wrap:wrap' }, h('strong', { style: 'font-size:14px' }, s.title),
        h('span', { style: 'font-size:12px;color:var(--mut,#8A94A6)' }, meta), h('span', { style: 'flex:1' }), toggle),
      h('div', { style: 'font-size:12.5px;color:var(--mut,#8A94A6);overflow-wrap:anywhere' }, s.description),
      busy(s) ? ui.text(statusText(s), { muted: true }) : s.state === 'failed' ? h('span', { style: 'font-size:12.5px;color:var(--rd,#F85149)' }, s.error || 'It failed') : null, body);
    if (open === s.id) detail(s, body);
    return card;
  }

  async function detail(s, body) {
    body.style.cssText = 'display:flex;flex-direction:column;gap:12px';
    let f;
    try { f = (await ctx.call('GET', `/v1/songs/${s.id}`)).json; } catch (e) { body.replaceChildren(ui.badge(errText(e), 'red')); return; }
    if (gone || open !== s.id) return;
    const act = h('div');
    const again = ui.button('Write again from here', () => form(act, 'Write again from here', [], async () => {
      const from_s = Math.floor(player?.time() || 0);
      await start(`/v1/songs/${s.id}/retake`, { from_s });
    }, () => `The first ${clock(Math.floor(player?.time() || 0))} stay as they are, and the rest is written again as a new song. Move the playhead to choose where.`), { small: true, disabled: !f.can_retake });
    if (!f.can_retake) again.title = 'Its working files were cleared to save space';
    const player = f.audio && !f.file_missing ? songPlayer(ctx, f) : null;
    if (player) players.set(s.id, player);
    const style = () => { const d = ui.textarea({ rows: 2, placeholder: 'The new style: genre, instruments, voice…' }); d.setAttribute('aria-label', 'New style'); return d; };
    const buttons = f.audio ? h('div', { style: 'display:flex;gap:6px;flex-wrap:wrap' }, again,
      ui.button('Restyle', () => { const d = style(), k = ui.input({ type: 'number', value: '0' });
        k.min = '-12'; k.max = '12';
        form(act, 'The same tune in another style', [field(ui, 'Style', d), field(ui, 'Move the key (semitones)', k)], () => start(`/v1/songs/${s.id}/restyle`, { description: d.value.trim(), key_shift: Number(k.value) || 0 })); }, { small: true }),
      f.score ? ui.button('Edit the score', () => { const a = ui.textarea({ rows: 12, value: f.score }); a.style.fontFamily = MONO; a.setAttribute('aria-label', 'Score in ABC notation');
        form(act, 'Follow an edited score', [field(ui, 'Score (ABC notation)', a)], () => start('/v1/songs', { title: s.title, description: s.description, lyrics: f.lyrics || '', duration_s: Math.max(5, Math.round(f.audio_s || 60)), score: a.value })); }, { small: true }) : null,
      ...['flac', 'mp3'].map(x => h('a', { href: audioUrl(s.id, `?format=${x}&download=1`), download: '', style: 'align-self:center;font-size:12px;color:var(--acct,#FFB224)' }, `Download ${x.toUpperCase()}`)),
      h('span', { style: 'flex:1' }), ui.button('Delete', () => remove(s), { small: true, kind: 'ghost' })) : busy(f) ? null : ui.row(ui.button('Delete', () => remove(s), { small: true, kind: 'ghost' }));
    const facts = [f.plan?.bpm && `${f.plan.bpm} BPM`, f.plan?.keyscale, f.seed != null && `seed ${f.seed}`].filter(Boolean).join(' · ');
    const words = f.lyrics ? h('div', { style: 'white-space:pre-wrap;font-size:13px;line-height:1.6' }, f.lyrics) : null;
    body.replaceChildren(...[player, buttons, act, facts ? h('div', { style: `font-family:${MONO};font-size:11.5px;color:var(--mut,#8A94A6)` }, facts) : null, words].filter(Boolean));
  }

  /** A small form under a song; `go` runs on Start. */
  function form(into, title, fields, go, note) {
    const ok = ui.button('Start', async () => { ok.disabled = true; try { await go(); } catch (e) { if (!e.cancelled) ctx.toast(errText(e), 'error'); } ok.disabled = false; }, { kind: 'primary', small: true });
    const p = panel(header(title), note ? ui.text(note(), { muted: true }) : null, ...fields, ui.row(ok, ui.button('Close', () => into.replaceChildren(), { small: true, kind: 'ghost' })));
    p.style.background = 'var(--inset,#131926)';
    into.replaceChildren(p);
  }
  async function start(path, json) {
    await callRoom(ctx, 'POST', path, { json });
    ctx.toast('Started: it’s at the top of the list', 'success');
    open = null; await load();
  }
  async function remove(s) {
    if (!await ctx.confirm({ title: `Delete “${s.title}”?`, body: 'The song and its file are deleted. This can’t be undone.', danger: true })) return;
    try { await ctx.call('DELETE', `/v1/songs/${s.id}`); open = null; await load(); } catch (e) { ctx.toast(errText(e), 'error'); }
  }

  function coverForm(ready) {
    if (!ready) {
      form(cover, 'Cover a recording', [ui.text('This needs an optional download of 2.8 GB, for non-commercial use only. Run: gaifa setup music-covers', { muted: true })], async () => cover.replaceChildren());
      cover.querySelector('button').remove();
      return;
    }
    const file = h('input', { type: 'file', accept: 'audio/*', 'aria-label': 'Recording' });
    const d = ui.textarea({ rows: 2, placeholder: 'The style of the cover' }), l = ui.textarea({ rows: 5, placeholder: 'The words to sing (they aren’t taken from the recording); empty for an instrumental' });
    const n = ui.input({ placeholder: 'A name' });
    form(cover, 'Cover a recording', [field(ui, 'Recording', file), field(ui, 'Style', d), field(ui, 'Lyrics', l), field(ui, 'Title', n)], async () => {
      if (!file.files[0]) throw new Error('Choose a recording first');
      const fd = new FormData(); fd.append('file', file.files[0]);
      const up = (await ctx.call('POST', '/v1/recordings', { form: fd })).json;
      await start('/v1/covers', { recording: up.recording, description: d.value.trim(), lyrics: l.value.trim(), title: n.value.trim() || file.files[0].name.replace(/\.[^.]+$/, '').slice(0, 70) + ' (cover)' });
      cover.replaceChildren();
    }, () => 'Its melody and chords in another style. For non-commercial use only, and only with recordings you may use.');
  }
  let covers = false;
  ctx.call('GET', '/v1/status').then(r => { covers = !!r.json.covers; }).catch(() => {});

  el.append(h('div', { style: 'display:flex;flex-direction:column;gap:12px' },
    h('div', { style: 'display:flex;gap:8px;align-items:center;flex-wrap:wrap' }, h('div', { style: 'flex:1;min-width:200px' }, q), ui.button('Cover a recording', () => coverForm(covers), { small: true })),
    cover, list, ui.row(more)));
  load();
}
