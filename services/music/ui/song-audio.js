// What the Music page and the Music cards in Chat share: words for a song's stage, the waveform's bars, and playing a
// song while it is still being made (its PCM so far, queued chunk by chunk). No DOM or React at import.

export const CREDIT = { text: 'Made with ACE Music', url: 'https://acemusic.ai' };   // the model's licence asks for this link

const STAGES = { queued: 'Waiting its turn', waiting_gpu: 'Waiting for the GPU', listening: 'Writing down the recording’s tune', loading: 'Loading the model',
  plan: 'Planning', score: 'Writing the melody', music: 'Writing the music', audio: 'Making the sound', saving: 'Saving' };
export const stageText = s => STAGES[s] || 'Starting';

/** 75 → "1:15". */
export function clock(s) {
  if (s == null || !isFinite(s) || s < 0) return '';
  s = Math.round(s);
  return Math.floor(s / 60) + ':' + String(s % 60).padStart(2, '0');
}

/** 160 bar heights (0–100) from a song's `peaks`: while it's made only its share is there; the rest is 0. */
export function bars(peaks, n = 160) {
  const p = peaks || [];
  return Array.from({ length: n }, (_, i) => (i < p.length ? p[i] : 0));
}

/** "Waiting for the GPU: Images (about 4 min)" for a song in GAIFA's queue, else its stage with the time left. */
export function statusText(song) {
  const st = song.live?.stage || song.stage || 'queued';
  if (st === 'waiting_gpu') {
    const a = song.ahead?.[0];
    return stageText(st) + (a ? `: ${a.service}${a.label ? ` (${a.label})` : ''}` : '') + (song.eta_s ? `, about ${Math.max(1, Math.round(song.eta_s / 60))} min` : '');
  }
  const eta = song.live?.eta_s;
  return stageText(st) + (eta != null && st !== 'queued' ? ` · about ${eta < 60 ? `${Math.max(1, Math.round(eta))} s` : `${Math.round(eta / 60)} min`} left` : '');
}

/** Interleaved 16-bit stereo bytes → two Float32Arrays. */
export function split(buf) {
  const s = new Int16Array(buf, 0, Math.floor(buf.byteLength / 4) * 2), n = s.length / 2, l = new Float32Array(n), r = new Float32Array(n);
  for (let i = 0; i < n; i++) { l[i] = s[2 * i] / 32768; r[i] = s[2 * i + 1] / 32768; }
  return [l, r];
}

/** Play `url` (…/pcm) from its start while it grows. Returns { stop(), time() }; onEnd(reason) when it has all been played or stopped. */
export function playWhileMade(url, onEnd = () => {}, env = globalThis) {
  const AC = env.AudioContext || env.webkitAudioContext;
  if (!AC) { onEnd('unsupported'); return { stop() {}, time: () => 0 }; }
  const ctx = new AC();
  let next = 0, queued = 0, offset = 0, over = false;      // next: when the last chunk ends; queued: seconds handed over
  const finish = why => { if (over) return; over = true; ctx.close?.().catch?.(() => {}); onEnd(why); };
  (async () => {
    while (!over) {
      let r;
      try { r = await env.fetch(`${url}?offset=${offset}&wait=8`, { cache: 'no-store' }); } catch { break; }
      if (!r.ok || over) break;
      const done = r.headers.get('X-Done') === '1', rate = +r.headers.get('X-Sample-Rate') || 48000, buf = await r.arrayBuffer();
      const [l, rt] = split(buf);
      if (l.length && !over) {
        offset += l.length * 4;
        const b = ctx.createBuffer(2, l.length, rate);
        b.getChannelData(0).set(l); b.getChannelData(1).set(rt);
        const src = ctx.createBufferSource();
        src.buffer = b; src.connect(ctx.destination);
        const at = Math.max(ctx.currentTime + 0.05, next);
        src.start(at); next = at + b.duration; queued += b.duration;
        src.onended = () => { if (done && ctx.currentTime >= next - 0.1) finish('ended'); };
      }
      if (done) { if (!l.length) finish('ended'); return; }
    }
    finish('stopped');
  })();
  return { stop: () => finish('stopped'), time: () => Math.max(0, queued - Math.max(0, next - ctx.currentTime)) };   // waiting for more doesn't count
}
