// A song's player for the Music page: its waveform, Play (also while it is still being made), seeking, and the time.
import { bars, clock, playWhileMade, CREDIT } from './song-audio.js';

const NS = 'http://www.w3.org/2000/svg';
export const errText = e => e.detail || e.message || 'Request failed';
export const audioUrl = (id, q = '') => `/api/s/music/v1/songs/${id}/audio${q}`;

export function creditLink(ui) {
  return ui.h('p', { style: 'margin:14px 0 0;font-size:12px;color:var(--mut,#8A94A6)' }, 'Made with ',
    ui.h('a', { href: CREDIT.url, target: '_blank', rel: 'noopener', style: 'color:var(--acct,#FFB224)' }, 'ACE Music'));
}

/** A labelled control that keeps its height in a column (ui.field's basis is meant for rows). */
export const field = (ui, label, control, hint) => { const f = ui.field(label, control, hint); f.style.flex = '0 0 auto'; return f; };

/** A DOM player: .update(song) as it changes, .time() the playhead in seconds, .stop(); `onTime(seconds)` as it moves. */
export function songPlayer(ctx, song, { onTime } = {}) {
  const { ui } = ctx, h = ui.h, W = 640, H = 52, N = 160;
  const svg = document.createElementNS(NS, 'svg');
  svg.setAttribute('viewBox', `0 0 ${W} ${H}`); svg.setAttribute('preserveAspectRatio', 'none'); svg.setAttribute('aria-hidden', 'true');
  svg.style.cssText = `width:100%;height:${H}px;display:block`;
  const rects = Array.from({ length: N }, (_, i) => {
    const r = document.createElementNS(NS, 'rect');
    r.setAttribute('x', String(i * (W / N) + 0.5)); r.setAttribute('width', String(W / N - 1.5)); r.setAttribute('rx', '1');
    svg.append(r); return r;
  });
  let s = song, live = null, at = 0, audio = null, raf = 0;
  const total = () => audio?.duration || s.audio_s || s.plan?.duration || s.duration_s || 0;
  const whole = () => (s.audio ? s.audio_s : s.plan?.duration || s.duration_s) || 0;
  const draw = () => {
    const b = bars(s.peaks, N), p = whole() ? at / whole() : 0;
    rects.forEach((r, i) => {
      const bh = b[i] ? Math.max(3, b[i] / 100 * (H - 6)) : 2;
      r.setAttribute('y', String((H - bh) / 2)); r.setAttribute('height', String(bh));
      r.setAttribute('fill', at && i / N < p ? 'var(--acc,#FFB224)' : b[i] ? 'var(--mut,#8A94A6)' : 'var(--bds,#2A3547)');
    });
    time.textContent = `${clock(at)} / ${clock(total())}`;
    onTime?.(at);
  };
  const time = h('span', { style: "font-family:'JetBrains Mono',ui-monospace,monospace;font-size:12px;color:var(--mut,#8A94A6);white-space:nowrap" });
  const wave = h('div', { role: 'slider', tabindex: '0', 'aria-label': 'Position in the song', style: 'flex:1;min-width:120px;cursor:pointer;border-radius:6px;background:var(--inset,#131926);padding:4px 6px' }, svg);
  const btn = ui.button('Play', () => toggle(), { small: true, kind: 'primary' });
  const loop = () => { cancelAnimationFrame(raf); const f = () => { if (live) at = live.time(); else if (audio && !audio.paused) at = audio.currentTime; else return; draw(); raf = requestAnimationFrame(f); }; raf = requestAnimationFrame(f); };
  const label = () => { btn.textContent = live || (audio && !audio.paused) ? 'Pause' : s.audio ? 'Play' : 'Play so far'; btn.style.display = s.audio || s.live?.audio || live ? '' : 'none'; };
  function ensure() {
    if (audio) return;
    audio = new Audio(audioUrl(s.id)); audio.preload = 'metadata';
    ['play', 'pause', 'ended'].forEach(e => audio.addEventListener(e, () => { if (e === 'ended') { at = 0; draw(); } label(); loop(); }));
    audio.addEventListener('loadedmetadata', draw);
    audio.addEventListener('error', () => { ctx.toast('That file couldn’t be played; it may have been deleted', 'error'); label(); });
  }
  function toggle() {
    if (live) { live.stop(); return; }
    if (s.audio) { ensure(); if (audio.paused) { if (at && Math.abs(audio.currentTime - at) > 0.5) audio.currentTime = at; audio.play().catch(() => {}); } else audio.pause(); return; }
    if (s.live?.audio) { live = playWhileMade(`/api/s/music/v1/songs/${s.id}/pcm`, () => { live = null; label(); draw(); }); label(); loop(); }
  }
  const seek = to => { if (!s.audio) return; ensure(); at = Math.max(0, Math.min(total(), to)); audio.currentTime = at; draw(); };
  wave.addEventListener('click', e => { const r = wave.getBoundingClientRect(); seek((e.clientX - r.left) / r.width * total()); });
  wave.addEventListener('keydown', e => { const d = { ArrowLeft: -5, ArrowRight: 5 }[e.key]; if (d) { e.preventDefault(); seek(at + d); } else if (e.key === ' ') { e.preventDefault(); toggle(); } });
  const el = h('div', { style: 'display:flex;gap:10px;align-items:center;min-width:0' }, btn, wave, time);
  el.update = x => { s = x; label(); draw(); };
  el.time = () => at;
  el.stop = () => { live?.stop(); audio?.pause(); cancelAnimationFrame(raf); };
  el.update(song);
  return el;
}
