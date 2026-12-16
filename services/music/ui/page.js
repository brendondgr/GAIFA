// Music inside GAIFA: Create (describe a song, watch and hear it being made) and Songs (songs.js). Calls the mod's own
// API through ctx.call; a finished song plays from the hub's proxy, so seeking works.
import { requireRunning, callRoom, header, panel, columns, store, segmented, MONO } from '/mod-kit.js';
import { chartCard, charts, rh } from '/mod-charts.js';
import { statusText, clock } from './song-audio.js';
import { songPlayer, creditLink, errText, field as labelled } from './player.js';
import { songsTab } from './songs.js';

const EXAMPLES = [
  { label: 'Lo-fi', description: 'Warm lo-fi hip hop instrumental, dusty drums, mellow electric piano, vinyl crackle, 78 BPM' },
  { label: 'Indie folk', description: 'Bright indie folk, fingerpicked acoustic guitar, hand claps, warm female vocal, 104 BPM',
    lyrics: '[Verse]\nBoats are coming home tonight\nEvery window holds a light\n\n[Chorus]\nHarbour lights, carry me in\nLet the quiet days begin' },
  { label: 'Film score', description: 'Slow cinematic orchestral instrumental, low strings, solo cello, soft piano, hopeful ending' },
  { label: 'Synth pop', description: 'Energetic synth pop, gated drums, shimmering arpeggios, clear male vocal, 120 BPM',
    lyrics: '[Verse]\nNeon rain on the avenue\nEvery sign is spelling you\n\n[Chorus]\nStay a little longer\nMake the signal stronger' },
  { label: 'K-pop Christmas', language: 'ko', description: 'K-pop Christmas song, sparkling synths, sleigh bells, punchy dance drums, layered girl group vocals, bright catchy chorus, joyful, 122 BPM',
    lyrics: "[Verse]\n첫눈이 내려와 창문 위로\n반짝이는 불빛 우리 둘이\n\n[Chorus]\nRing ring, it's Christmas tonight\n내 맘에 별이 켜져\nRing ring, hold my hand tight\n하얀 거리를 달려" },
  { label: 'Metal', description: 'Heavy metal, fast palm-muted distorted guitars, double bass drums, powerful gritty male vocal, epic and tongue-in-cheek, 160 BPM',
    lyrics: '[Verse]\nStreetlight burning, midnight black\nFour paws marching down the track\n\n[Chorus]\nCat on the street!\nHear the thunder of his feet\nCat on the street!\nEvery dog bows in defeat' },
  { label: 'Funk jazz', description: 'Funk jazz instrumental, slap bass groove, wah guitar, tight syncopated drums, Rhodes electric piano, punchy horn section, playful saxophone solo, no vocals, 108 BPM' },
];
const LANGS = [['', 'From the lyrics'], ['en', 'English'], ['es', 'Spanish'], ['fr', 'French'], ['de', 'German'], ['it', 'Italian'], ['pt', 'Portuguese'], ['ja', 'Japanese'],
  ['ko', 'Korean'], ['zh', 'Chinese'], ['hi', 'Hindi'], ['ru', 'Russian'], ['pl', 'Polish'], ['nl', 'Dutch'], ['sv', 'Swedish'], ['tr', 'Turkish'], ['vi', 'Vietnamese'], ['uk', 'Ukrainian']];
const MAX = 4096;

export default {
  tabs: [{ id: 'create', label: 'Create', icon: 'wave' }, { id: 'songs', label: 'Songs', icon: 'list' }],
  mount(el, ctx) {
    if (!requireRunning(el, ctx, 'Music')) return undefined;
    const cleanups = [];
    (ctx.tab === 'songs' ? songsTab : createTab)(el, ctx, cleanups);
    el.append(creditLink(ctx.ui));
    return () => cleanups.forEach(f => { try { f(); } catch { /* already gone */ } });
  },
};

function createTab(el, ctx, cleanups) {
  const { ui } = ctx, h = ui.h;
  const st = { sing: false, duration: 60, language: '', bpm: '', key: '', seed: '', score: true, more: false, ...store.get('music.create', {}) };
  const save = () => store.set('music.create', st);

  const desc = ui.textarea({ rows: 3, placeholder: 'Genre, instruments, mood, voice, tempo…', value: store.get('music.description.draft', '') });
  desc.setAttribute('aria-label', 'Describe the song');
  const lyrics = ui.textarea({ rows: 9, placeholder: '[Verse]\n…\n\n[Chorus]\n…', value: store.get('music.lyrics.draft', '') });
  lyrics.setAttribute('aria-label', 'Lyrics');
  const title = ui.input({ placeholder: 'A name (optional)', value: store.get('music.title.draft', '') });
  const count = h('span', { style: `font-family:${MONO};font-size:11.5px;color:var(--mut,#8A94A6)` });
  const length = () => desc.value.length + (st.sing ? lyrics.value.length : 0);
  const typed = () => {
    store.set('music.description.draft', desc.value); store.set('music.lyrics.draft', lyrics.value); store.set('music.title.draft', title.value);
    count.textContent = `${length().toLocaleString()} / ${MAX.toLocaleString()}`;
    count.style.color = length() > MAX ? 'var(--rd,#F85149)' : 'var(--mut,#8A94A6)';
  };
  [desc, lyrics, title].forEach(x => x.addEventListener('input', typed));

  const tag = t => ui.button(`[${t}]`, () => {
    const at = lyrics.selectionStart ?? lyrics.value.length, before = lyrics.value.slice(0, at), gap = before && !before.endsWith('\n\n') ? (before.endsWith('\n') ? '\n' : '\n\n') : '';
    lyrics.value = before + gap + `[${t}]\n` + lyrics.value.slice(at);
    lyrics.focus(); lyrics.selectionStart = lyrics.selectionEnd = at + gap.length + t.length + 3; typed();
  }, { small: true, kind: 'ghost' });
  const words = h('div', { style: 'display:flex;flex-direction:column;gap:6px' }, lyrics,
    h('div', { style: 'display:flex;gap:4px;flex-wrap:wrap' }, ...['Verse', 'Chorus', 'Bridge', 'Outro'].map(tag)));
  const kind = segmented([{ value: 'inst', label: 'Instrumental' }, { value: 'sing', label: 'With lyrics' }], st.sing ? 'sing' : 'inst', v => { st.sing = v === 'sing'; save(); fit(); }, 'Kind of song');

  const dur = h('input', { type: 'range', min: '10', max: '300', step: '5', value: String(st.duration), style: 'width:100%', 'aria-label': 'Length' });
  const durOut = h('span', { style: `font-family:${MONO};font-size:12px;min-width:40px;text-align:right` });
  const onDur = () => { st.duration = Number(dur.value); durOut.textContent = clock(st.duration); save(); about(); };
  dur.addEventListener('input', onDur);
  const est = ui.text('', { muted: true });
  let speed = null;
  const about = () => { const s = speed && st.duration * speed.music + (st.score ? speed.score : 0) + 8;
    est.textContent = !s ? '' : s < 90 ? `About ${Math.round(s / 10) * 10} s to make on this computer` : `About ${Math.round(s / 60)} min to make on this computer`; };

  const lang = ui.select(LANGS.map(([value, label]) => ({ value, label })), { value: st.language, onchange: () => { st.language = lang.value; save(); } });
  const field = (k, o) => { const i = ui.input({ value: st[k], ...o }); if (o.min) i.min = o.min; if (o.max) i.max = o.max; i.addEventListener('input', () => { st[k] = i.value.trim(); save(); }); return i; };
  const bpm = field('bpm', { type: 'number', min: '40', max: '240', placeholder: 'auto' });
  const key = field('key', { placeholder: 'auto, or A minor' });
  const seed = field('seed', { type: 'number', min: '0', placeholder: 'random' });
  const score = h('input', { type: 'checkbox', checked: st.score, onchange: () => { st.score = score.checked; save(); about(); } });
  const more = h('details', { open: st.more, ontoggle: () => { st.more = more.open; save(); } }, h('summary', { style: 'cursor:pointer;font-size:12px;color:var(--mut,#8A94A6)' }, 'More'),
    h('div', { style: 'display:flex;gap:10px;flex-wrap:wrap;margin-top:8px' }, ui.field('Language', lang), ui.field('Tempo (BPM)', bpm), ui.field('Key', key), ui.field('Seed', seed)),
    h('label', { style: 'display:flex;gap:6px;align-items:center;font-size:12px;margin-top:8px' }, score, 'Write the melody first (clearer words; the song can be restyled later)'));
  const go = ui.button('Make the song', () => make(), { kind: 'primary' });

  function fit() { words.style.display = st.sing ? 'flex' : 'none'; lang.parentElement.style.display = st.sing ? '' : 'none'; typed(); }

  const running = h('div', { style: 'display:flex;flex-direction:column;gap:12px' });
  const shown = new Map();

  async function make() {
    if (desc.value.trim().length < 3) return ctx.toast('Describe the song first', 'info');
    if (length() > MAX) return ctx.toast(`The description and lyrics together must fit ${MAX} characters`, 'error');
    if (st.sing && !lyrics.value.trim()) return ctx.toast('Write some lyrics, or choose Instrumental', 'info');
    const body = { description: desc.value.trim(), duration_s: st.duration, write_score: st.score, title: title.value.trim() };
    if (st.sing) { body.lyrics = lyrics.value.trim(); if (st.language) body.language = st.language; }
    if (st.bpm) body.bpm = Number(st.bpm);
    if (st.key) body.key = st.key;
    if (st.seed) body.seed = Number(st.seed);
    go.disabled = true;
    try { follow((await callRoom(ctx, 'POST', '/v1/songs', { json: body })).json); } catch (e) { if (!e.cancelled) ctx.toast(errText(e), 'error'); } finally { go.disabled = false; }
    return undefined;
  }

  /** One song's card, followed until it ends. */
  function follow(song) {
    if (shown.has(song.id)) return;
    const box = h('div');
    const player = songPlayer(ctx, song);
    const state = ui.text(statusText(song), { muted: true });
    const stop = ui.button('Stop', async () => { stop.disabled = true; try { await ctx.call('POST', `/v1/songs/${song.id}/cancel`); } catch (e) { ctx.toast(errText(e), 'error'); } tick(); }, { small: true });
    box.append(panel(header(song.title, stop), player, state));
    running.prepend(box);
    let timer = 0, alive = true;
    const tick = async () => {
      clearTimeout(timer);
      let s;
      try { s = (await ctx.call('GET', `/v1/songs/${song.id}`)).json; } catch { if (alive) timer = setTimeout(tick, 3000); return; }
      if (!alive) return;
      player.update(s);
      if (s.state === 'queued' || s.state === 'running') { state.textContent = statusText(s); timer = setTimeout(tick, 1200); return; }
      stop.remove();
      state.textContent = s.state === 'done' ? `Made in ${clock(s.seconds)} · saved to Outputs` : s.state === 'cancelled' ? (s.audio ? 'Stopped: what was made is saved' : 'Stopped') : s.error || 'It failed';
      state.style.color = s.state === 'failed' ? 'var(--rd,#F85149)' : '';
      if (s.audio) box.firstChild.append(ui.row(ui.button('Open in Songs', () => ctx.navigate('#/s/music/songs'), { small: true })));
    };
    shown.set(song.id, () => { alive = false; clearTimeout(timer); player.stop(); });
    tick();
  }
  cleanups.push(() => shown.forEach(f => f()));

  const form = panel(
    h('div', { style: 'display:flex;gap:8px;align-items:center;flex-wrap:wrap' }, kind, h('span', { style: 'flex:1' }), count),
    labelled(ui, 'Describe it', desc), words, labelled(ui, 'Title', title),
    labelled(ui, 'Length', h('div', { style: 'display:flex;gap:8px;align-items:center' }, dur, durOut)), more,
    h('div', { style: 'display:flex;gap:10px;align-items:center;flex-wrap:wrap' }, go, est));
  const samples = panel(header('Try one'), h('div', { style: 'display:flex;gap:6px;flex-wrap:wrap' }, ...EXAMPLES.map(x => ui.button(x.label, () => {
    desc.value = x.description; st.language = lang.value = x.language || ''; st.sing = !!x.lyrics; if (x.lyrics) lyrics.value = x.lyrics; kind.set(st.sing ? 'sing' : 'inst'); save(); fit();
  }, { small: true }))));
  const chart = chartCard({ title: 'Songs per day', ranges: ['7d', '30d'], height: 130,
    load: range => ctx.call('GET', '/v1/widgets/songs', { query: { range } }).then(r => r.json),
    draw: (d, o) => rh(charts.BarChart, { categories: d.categories, series: d.series.map(s => ({ label: s.name, values: s.values })), unit: 'count', ...o }) });
  cleanups.push(chart.unmount);
  const col = (...k) => h('div', { style: 'display:flex;flex-direction:column;gap:12px;min-width:0' }, ...k);
  const grid = columns(col(form, running), col(samples, chart));
  cleanups.push(grid.cleanup);
  el.append(grid);
  fit(); onDur();
  ctx.call('GET', '/v1/status').then(r => {
    speed = r.json.speed; about();
    if (r.json.missing?.length) el.prepend(panel(ui.text(`The model isn’t downloaded yet. Run: gaifa setup music`)));
    (r.json.jobs || []).filter(j => j.state === 'queued' || j.state === 'running').reverse().forEach(j => ctx.call('GET', `/v1/songs/${j.id}`).then(x => follow(x.json)).catch(() => {}));
  }).catch(() => {});
}
