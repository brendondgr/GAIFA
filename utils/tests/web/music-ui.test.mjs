// services/music/ui (plan music 3–4): the shared audio module, the card's song id, and what chat.js registers.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { loadMod, modSkip } from './mods.mjs';

const skip = modSkip('services/music/ui/chat.js');
const audio = await loadMod('services/music/ui/song-audio.js');
const chat = await loadMod('services/music/ui/chat.js');
const t = (name, fn) => test(name, { skip }, fn);

t('clock', () => {
  assert.equal(audio.clock(75), '1:15');
  assert.equal(audio.clock(9.6), '0:10');
  assert.equal(audio.clock(null), '');
});

t('bars: what is made so far, then nothing', () => {
  assert.deepEqual(audio.bars([50, 100], 4), [50, 100, 0, 0]);
  assert.deepEqual(audio.bars(null, 2), [0, 0]);
});

t('the status of a song in words', () => {
  assert.equal(audio.statusText({ state: 'queued' }), 'Waiting its turn');
  assert.equal(audio.statusText({ live: { stage: 'music', eta_s: 42 } }), 'Writing the music · about 42 s left');
  assert.equal(audio.statusText({ live: { stage: 'audio', eta_s: 130 } }), 'Making the sound · about 2 min left');
  assert.equal(audio.statusText({ live: { stage: 'waiting_gpu' }, ahead: [{ service: 'comfy', label: 'Image' }], eta_s: 240 }), 'Waiting for the GPU: comfy (Image), about 4 min');
});

t('stereo PCM splits into two channels', () => {
  const [l, r] = audio.split(new Int16Array([16384, -16384, 0, 32767]).buffer);
  assert.deepEqual([...l], [0.5, 0]);
  assert.equal(r[0], -0.5);
  assert.equal(audio.split(new ArrayBuffer(3))[0].length, 0);
});

t('playing while it is made queues each chunk after the last and ends by itself', async () => {
  const starts = [], asked = [], sources = [];
  const chunks = [new Int16Array(96000).buffer, new Int16Array(48000).buffer];
  class AudioContext {
    constructor() { this.currentTime = 0; }
    createBuffer(_, n, rate) { return { duration: n / rate, getChannelData: () => ({ set() {} }) }; }
    createBufferSource() { const s = { connect() {}, start: at => starts.push(at) }; sources.push(s); return s; }
    close() { return Promise.resolve(); }
  }
  const fetch = async url => {
    asked.push(url);
    const buf = chunks[asked.length - 1];
    return { ok: true, headers: new Map([['X-Done', asked.length === 2 ? '1' : '0'], ['X-Sample-Rate', '48000']]), arrayBuffer: async () => buf };
  };
  let why = null;
  audio.playWhileMade('/pcm', w => { why = w; }, { AudioContext, fetch });
  await new Promise(r => setTimeout(r, 20));
  assert.deepEqual(asked, ['/pcm?offset=0&wait=8', '/pcm?offset=192000&wait=8']);
  assert.equal(starts.length, 2);
  assert.ok(Math.abs(starts[1] - starts[0] - 1) < 1e-9);          // one second of sound later
  assert.equal(why, null);
});

t('waiting for more of the song does not move the playhead', async () => {
  let ctx, give;
  const more = new Promise(r => { give = r; });
  class AudioContext {
    constructor() { this.currentTime = 0; ctx = this; }
    createBuffer(_, n, rate) { return { duration: n / rate, getChannelData: () => ({ set() {} }) }; }
    createBufferSource() { return { connect() {}, start() {} }; }
    close() { return Promise.resolve(); }
  }
  let n = 0;
  const fetch = async () => {
    if (n++) await more;
    return { ok: true, headers: new Map([['X-Done', n > 1 ? '1' : '0'], ['X-Sample-Rate', '48000']]), arrayBuffer: async () => new Int16Array(192000).buffer };
  };
  const p = audio.playWhileMade('/pcm', () => {}, { AudioContext, fetch });
  const tick = () => new Promise(r => setTimeout(r, 10));
  await tick();
  ctx.currentTime = 1.05;
  assert.ok(Math.abs(p.time() - 1) < 1e-9);
  ctx.currentTime = 10;                                   // two seconds were made, eight passed waiting
  assert.equal(p.time(), 2);
  give(); await tick();
  ctx.currentTime = 11.05;
  assert.ok(Math.abs(p.time() - 3) < 1e-9);
});

t('no Web Audio: says so and plays nothing', () => {
  let why = null;
  audio.playWhileMade('/pcm', w => { why = w; }, {});
  assert.equal(why, 'unsupported');
});

t("the card finds its song's id", () => {
  assert.equal(chat.songId({ audio: '/api/s/music/v1/songs/m_12ab/pcm' }), 'm_12ab');
  assert.equal(chat.songId(null, '{"result":{"id":"m_0f","state":"done"}}'), 'm_0f');
  assert.equal(chat.songId(null, '{"id":"other"}'), null);
});

t('it registers a step and a live card for each tool that makes a song', () => {
  const cards = [], steps = [];
  chat.default({ ui: { h: () => null }, live: {}, parts: {}, registerCard: k => cards.push(k), registerStep: k => steps.push(k) });
  const tools = ['music_make_song', 'music_retake_song', 'music_restyle_song', 'music_cover_recording'];
  assert.deepEqual(steps, tools);
  assert.deepEqual(cards, tools.map(x => 'live:' + x));
});

t('the licence asks for the link', () => assert.deepEqual(audio.CREDIT, { text: 'Made with ACE Music', url: 'https://acemusic.ai' }));
