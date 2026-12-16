// Music in Chat: the live card for a song being made (new, written again, restyled or a cover): its stage and time
// left, the waveform growing, the words, and Play from the first sound; when done, a player you can seek, with the
// output's buttons. The ACE Music link is on it because the model's licence asks for one where songs are played.
import { bars, clock, stageText, playWhileMade, CREDIT } from './song-audio.js';

const TOOLS = { music_make_song: ['Making a song', 'Made a song'], music_retake_song: ['Writing the song again', 'Wrote the song again'],
  music_restyle_song: ['Restyling the song', 'Restyled the song'], music_cover_recording: ['Making a cover', 'Made a cover'] };

/** The song's id, from the live audio path or the tool's result. */
export function songId(live, content) {
  const m = /\/v1\/songs\/([^/]+)\/pcm/.exec(live?.audio || '');
  if (m) return m[1];
  const r = /"(?:id|job_id)"\s*:\s*"(m_[0-9a-f]+)"/.exec(content || '');
  return r ? r[1] : null;
}

export default function setup(chat) {
  const { h } = chat.ui, kit = chat.live, { ActionBar } = chat.parts || {};
  const R = () => globalThis.React;
  for (const [name, [running, done]] of Object.entries(TOOLS)) chat.registerStep(name, { running, done, icon: 'audio' });

  function SongCard({ ctx, tool }) {
    const React = R(), { row, live, note, status, outputs } = ctx.liveCard;
    const args = row.item.call?.arguments || {}, out = outputs[0], done = status === 'done', failed = status === 'failed' || status === 'error';
    const over = done || failed || status === 'cancelled';
    const id = songId(live, row.item.result?.content);
    const known = React.useRef(null);
    if (id) known.current = id;
    const [song, setSong] = React.useState(null), [playing, setPlaying] = React.useState(false), [t, setT] = React.useState(0);
    const audio = React.useRef(null), going = React.useRef(null);
    const sid = known.current;
    React.useEffect(() => {           // the bars and the words: every 2 s while it's made, once more when it ends
      if (!sid) return undefined;
      let alive = true, timer = 0;
      const get = async () => {
        try { const r = await fetch(`/api/s/music/v1/songs/${sid}`, { cache: 'no-store' }); if (r.ok && alive) setSong(await r.json()); } catch { /* the next one */ }
        if (alive && !over) timer = setTimeout(get, 2000);
      };
      get();
      return () => { alive = false; clearTimeout(timer); };
    }, [sid, over]);
    React.useEffect(() => () => { going.current?.stop(); }, []);
    React.useEffect(() => {           // the playhead
      if (!playing) return undefined;
      let raf = 0;
      const tick = () => { setT(going.current ? going.current.time() : audio.current?.currentTime || 0); raf = requestAnimationFrame(tick); };
      raf = requestAnimationFrame(tick);
      return () => cancelAnimationFrame(raf);
    }, [playing]);

    const whole = (done ? audio.current?.duration || out?.duration_s || song?.audio_s : song?.plan?.duration || song?.duration_s) || args.duration_s || 1;
    const b = React.useMemo(() => bars(song?.peaks), [song?.peaks]);
    const at = playing || t ? Math.min(1, t / whole) : 0;
    const playLive = () => {
      if (going.current) { going.current.stop(); return; }
      setT(0); setPlaying(true);
      going.current = playWhileMade(`/api/s/music/v1/songs/${sid}/pcm`, () => { going.current = null; setPlaying(false); setT(0); });
    };
    const playFile = () => { const a = audio.current; if (!a) return; going.current?.stop(); if (a.paused) a.play().catch(() => {}); else a.pause(); };
    const seek = e => { const a = audio.current; if (!a || !done) return; const r = e.currentTarget.getBoundingClientRect(); a.currentTime = Math.max(0, (e.clientX - r.left) / r.width) * (a.duration || whole); setT(a.currentTime); };

    const btn = (label, onClick, pri) => h('button', { type: 'button', onClick, style: { border: pri ? 0 : '1px solid var(--bd,#1D2430)', borderRadius: 6, padding: '3px 10px', fontSize: 12,
      background: pri ? 'var(--acc,#FFB224)' : 'transparent', color: pri ? '#1A1200' : 'var(--tx,#E6EAF2)', fontWeight: pri ? 600 : 400, cursor: 'pointer' } }, label);
    const credit = h('a', { key: 'c', href: CREDIT.url, target: '_blank', rel: 'noopener', style: { fontSize: 11.5, color: 'var(--mut,#8A94A6)', textDecoration: 'underline' } }, CREDIT.text);
    const title = song?.title || args.title || (done ? TOOLS[tool][1] : TOOLS[tool][0]);
    const heard = !!live?.audio && !over;
    const stage = live?.stage, eta = live?.eta_s != null ? kit.fmtLeft(live.eta_s) : null;
    const meta = done ? [clock(out?.duration_s || song?.audio_s), song?.seconds ? `made in ${clock(song.seconds)}` : null].filter(Boolean).join(' · ')
      : failed ? '' : [note && /GPU/.test(note) ? note : stageText(stage), eta].filter(Boolean).join(' · ');
    const words = song?.lyrics || args.lyrics;
    const foot = [
      done && out ? h('span', { key: 'p' }, btn(playing ? '❚❚ Pause' : '▶ Play', playFile, true)) : heard ? h('span', { key: 'p' }, btn(playing ? '■ Stop' : '▶ Play so far', playLive)) : null,
      done && out?.n ? h('span', { key: 'n', style: { fontFamily: kit.MONO, fontSize: 11, fontWeight: 600, color: 'var(--pu,#BC8CFF)' } }, '#' + out.n) : null, credit,
      done && out && ActionBar ? h('span', { key: 'a', style: { marginLeft: 'auto' } }, h(ActionBar, { output: out, ctx })) : null].filter(Boolean);

    return h(kit.LiveCard, { icon: 'audio', title, meta, pct: row.progress?.progress, done, failed, foot },
      h('div', { onClick: done ? seek : undefined, role: done ? 'slider' : undefined, 'aria-label': done ? 'Position in the song' : undefined, 'aria-valuenow': done ? Math.round(t) : undefined,
        style: { position: 'relative', display: 'flex', alignItems: 'center', gap: 1, height: 56, margin: '0 12px', cursor: done ? 'pointer' : 'default' } },
        b.map((v, i) => h('span', { key: i, style: { flex: 1, minWidth: 0, borderRadius: 1, height: v ? Math.max(3, v / 100 * 48) : 2, transition: 'height .25s',
          background: at && i / b.length < at ? 'var(--acc,#FFB224)' : v ? 'var(--mut,#8A94A6)' : 'rgba(138,148,166,.22)' } }))),
      words ? h('div', { style: { maxHeight: 150, overflow: 'auto', padding: '6px 12px 8px', fontSize: 13, lineHeight: 1.55, whiteSpace: 'pre-wrap' } }, words) : null,
      done && out?.url ? h('audio', { ref: audio, src: out.url, preload: 'metadata', onPlay: () => setPlaying(true), onPause: () => setPlaying(false), onEnded: () => { setPlaying(false); setT(0); }, style: { display: 'none' } }) : null);
  }
  for (const tool of Object.keys(TOOLS)) chat.registerCard('live:' + tool, ({ ctx }) => h(SongCard, { ctx, tool }));
}
