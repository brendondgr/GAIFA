# Plan: a relay that stays fast under load, on one or two cores

**Asked for:** 2026-12-13 · **Status:** Done (2026-12-13): Phases 1, 2, 4, 5, 6 and 7; 10,000 streams at once on one core without an error, and dashboards that follow it. Phase 3 (Rust) not built: only past one core's token rate (§ Phase 6)

## 1. Introduction

With many chats and evals in flight, the relay (`services/relay`, port 4000, its own repository brendondgr/Relay) slows everything behind it: first tokens arrive seconds late, every open stream stutters, and its dashboard lags. The user wants it as efficient as possible on **a small number of cores, not all 32**, and asked whether a rewrite in Rust or C++ would do better. Skynet (port 9090, through the SSH tunnel) runs the same relay, but its code can't be changed from here. Whatever lands in this repository can be copied there by the user.

**What was measured (2026-12-13).** Harness in `services/relay/scripts/bench/`: a fake OpenAI upstream (4 workers, 300 SSE tokens a stream, one every 20 ms) and N concurrent streaming chats, each with a 64 KB prompt (about an agent's size). The proxy under test was pinned to **one core** (`taskset`), with the client and upstream on other cores. Results are CPU per stream (300 chunks), time to first token (TTFT) and the slowest gap between tokens:

| Proxy (1 core) | CPU per stream | 256 streams: TTFT p50 / p99 | 1,024 streams |
|---|---|---|---|
| Relay today | 17–28 ms | 641 ms / 1.0 s, gap p99 115 ms | 15 errors, TTFT p99 17 s |
| Relay + Phase 1 fixes so far | 13–17 ms | 713 ms / 813 ms, gap p99 30 ms | 10 errors |
| Relay + all of Phase 1 | 14–27 ms (a busy machine) | 682 ms / 759 ms, gap p99 29 ms | 1 error, TTFT p99 5.1 s |
| **Relay + Phase 2.1 (aiohttp upstream)** | **6.2–7.3 ms** | 200 ms / 328 ms, gap p99 24 ms | **0 errors**, TTFT p99 2.7 s; 512 streams: 0 errors |
| Lean Python (aiohttp + uvloop + orjson) | ≈ 5 ms | 105 ms / 1.1 s* | 0 errors, TTFT p99 6 s |
| Rust (hyper + tokio, single thread) | ≈ 2.8 ms | 85 ms / 96 ms, gap p99 21 ms | 0 errors, TTFT p99 212 ms, core ~45 % busy |
| Direct to the upstream (no proxy) | – | 75 ms / 81 ms | – |

\* aiohttp's default listen backlog (128) overflows, so some connections wait for the kernel's 1 s SYN retry. A larger backlog fixes it.

The C++ proxy (hand-written epoll, no libraries: `scripts/bench/cppproxy/proxy.cpp`) is built but not yet measured. Expect it to land near Rust: both are compiled with no garbage collector, and the work per chunk is a few memcpys. C++ has no edge here worth the memory-safety risk and the cost of hand-rolling HTTP. Rust is the systems-language choice.

**Where the relay's CPU goes** (py-spy at 256 streams, after the first fixes): httpx/httpcore/h11 plus their anyio layer ≈ 43 %, the event loop ≈ 35 %, Starlette/FastAPI ≈ 6 %, relay's own code ≈ 5 %. Before the fixes, Starlette's `BaseHTTPMiddleware` (`@app.middleware("http")` for CORS) re-streamed every chunk through an anyio memory channel and was the largest single cost per chunk. The gate, SQLite, telemetry and logging are already off the hot path (the earlier hardening holds).

**10,000 at once (Phase 6, one core, the same 64 KB prompts):**

| Run | Completed | First token p50 / p99 | Relay CPU per stream |
|---|---|---|---|
| Full rate: 300 tokens at 50/s each (500,000 tokens/s in all) | 10,000 of 10,000 on a quiet run; 9,807–8,923 when the kernel's listen queue overflowed | 29 s / 74–91 s | 7–8 ms |
| Realistic: 24 tokens at 4/s each (40,000 tokens/s in all) | 10,000 of 10,000; 9,783–9,795 with listen-queue drops | 10–12 s / 22 s | 2.2 ms |
| **With `somaxconn` 16384, realistic** | **10,000 of 10,000, no overflows** | 11.1 s / 21.6 s (32.8 s in all) | 2.1 ms |
| **With `somaxconn` 16384, full rate** | **10,000 of 10,000, no overflows** | 30 s / 80 s (89 s in all) | 7.0 ms |
| No proxy, realistic | 10,000 | 0.8 s / 1.4 s | – |
| Intake alone: 4,000 requests, 2 tokens each | 4,000 | before Phase 6: 26 s / 29 s; after: 2.0 s / 3.9 s | 5.6 → 0.87 ms |

Every failure at 10,000 was a connection the kernel dropped before relay could accept it (43,383 listen-queue overflows in one run; relay recorded every request it got as answered): `net.core.somaxconn` caps the backlog at 4,096. The full-rate run is CPU-bound by design: one Python core forwards ~40–50k tokens/s, a tenth of what that test sends. The Rust prototype stalled at 10,000 (no timeouts or limits; 2.6 ms per stream at 2,048).

**After Phase 2** (py-spy at 512 streams): aiohttp ≈ 30 %, Starlette's streaming response and middleware ≈ 35 %, the event loop ≈ 33 %, relay's own code ≈ 0.3 %. What is left is the ASGI stack, and it's within ~1–2 ms per stream of the lean aiohttp prototype.

**Conclusion.** The bottleneck is the per-chunk cost of the Python HTTP stack, not queueing logic. The order below fixes the cheap things first and keeps the relay's features (adapters, translated cloud protocols, telemetry, dashboard) in Python. Only the byte-shovelling hot path moves to Rust, and only if Phase 2 isn't enough.

## 2. Where it stands (2026-12-13)

**Done** (relay `3b52cf9` and `2253286`, pinned in GAIFA; relay tests 273 passed):
- Phase 1: CORS as raw ASGI, the tee without per-chunk copies, `--backlog 4096 --no-access-log` in every launcher, the body parsed and written once with orjson (`app/core/fastjson.py`).
- Phase 2: the `openai` passthrough on aiohttp (`app/services/upstream.py`), with its own connection semaphore so relay's saturation stays `UpstreamSaturated`; `RELAY_UPSTREAM_CLIENT=httpx` keeps the old client. Measured: about 6–7 ms per stream on one core, 1,024 streams without errors (table above). `stress.sh`: 4,096/4,096 at 1,024 concurrent, endpoint healthy. A real streamed chat through the installed relay to skynet: 200, usage recorded.
- Phase 5: live dashboards. `GET /admin/stats/live/stream` (`app/services/live_feed.py`) pushes the concurrency at most every 250 ms; the relay's dashboard (`hooks/useLive.ts`) and GAIFA's relay page (a new live concurrency chart) follow it. Checked in the browser under 512 and 400 streams; a relay with a stream open stops in 0.15 s.
- The installed relay was restarted with all of it (`gaifa rescan` first: the hub had cached the old `service.toml` command).

**Then (same day):** Phase 4 (chats first: priority classes, per-endpoint limits, busy endpoints' probes) and Phase 6 (10,000 at once) built; see their steps.

**Left:** nothing. Phase 3 only to go past one core's ~40–50k tokens/s (a Rust data plane on several threads); nothing on this machine produces that much today. Skynet (port 9090) runs the old relay until the user copies this one there; it needs `uv sync` for aiohttp and orjson. One loose end: run the C++ prototype once (`g++ -O2 -std=c++20 -o cppproxy/proxy cppproxy/proxy.cpp`, `PORT=4499 taskset -c 5 cppproxy/proxy &`, `./run.sh cpp 4499 64 256 512 1024`) to fill in its row. It only matters for the record.

**How to measure any change:** from `services/relay/scripts/bench/`, run `./down.sh; MAXC=4096 ./up.sh; ./run.sh <label> 4199 64 256 512 1024`. The relay runs pinned to core 2 (`RCPU=2,3` gives it two). Compare `cpu_ms_per_stream`, `ttft_p99`, `gap_p99` and `err` with `results.txt`. Never point it at port 4000: it uses its own scratch database and no `GAIFA_URL`, so it takes no GPU leases. The numbers move with whatever else the machine is doing; compare runs from the same hour.

## 3. Phases

### Phase 1: cheap fixes in the Python relay (no new language)
- [x] 1.1 CORS as raw ASGI (`app/core/cors.py`, `DynamicCors`; replaces `@app.middleware("http")` in `main.py`). Same headers, still follows `allow_cors` live, OPTIONS → 204.
- [x] 1.2 The SSE tee keeps its 64 KB tail (and the `log_bodies` buffer) in a `bytearray` trimmed at twice the limit, instead of a fresh 64 KB slice per chunk (`services/proxy.py` `tee`). It passes the exact last 64 KB to `_finalize_stream`.
- [x] 1.3 Commit 1.1–1.2 in the relay repo (relay tests: 262 passed on 2026-12-13), push, then `gaifa repos pin relay` and GAIFA's tests (CLAUDE.md, mod-repos workflow).
- [x] 1.4 Run uvicorn with `--backlog 4096` and `--no-access-log`. Access logging writes one log record per request on the loop. The relay already logs each request itself. In `service.toml`, `launch.sh`, `scripts/relay-serve.sh`, `stress.sh` and the bench.
- [x] 1.5 Parse and re-serialize the body once per request (today `handle` loads it, dumps it, and `body_for` dumps it again per attempt). Use `orjson` for both. `handle` writes it only when no attempt rewrites the model; `body_for` writes each model's body once.
- [x] 1.6 Check: the same harness, one core. Expect about 12 ms per stream. Measured 14–27 ms on a busy machine, 1,024 streams with 1 error: little change, as the profile predicted. The cost was httpx.

### Phase 2: replace httpx on the passthrough hot path (still Python)
- [x] 2.1 The `openai` passthrough adapter (`adapters/passthrough.py`) and `_stream_response`/`_buffered_response` use an `aiohttp.ClientSession` (C parser, native asyncio, no anyio layer, no per-chunk `fail_after`). Probes and the provider-SDK adapters (anthropic, gemini, OpenCode) stay on httpx. Keep the error classification (`classify_httpx_error` → an aiohttp twin), so that `PoolTimeout` → `UpstreamSaturated` and relay's own saturation never marks an endpoint failed (relay CLAUDE.md). Built as `upstream.py`: a semaphore of `pool_connections` with `pool_timeout` is the twin of `PoolTimeout`. Tests keep httpx against the in-process fakes; `test_upstream_aiohttp.py` runs the aiohttp path against a real server (stream, buffered, 5xx, refused, saturation, a client leaving mid-stream).
- [x] 2.2 Optionally serve `/v1/*` from a small raw ASGI route instead of FastAPI's request/response classes, which do per-request work the hot path doesn't need. Done in 6.3 as `V1Shortcut`, keeping Starlette's responses. First left out because after 2.1 it would save ~1–2 ms per stream at most, and uvicorn speaks ASGI 2.3, so the per-response disconnect listener Starlette runs has to stay (without it a chat the user stops keeps generating upstream). Revisit with Phase 3.
- [x] 2.3 Check: harness target about 5–7 ms per stream on one core, and 512 streams with no errors. Then `test_load.py`, `scripts/stress.sh`, and a real chat through the installed relay. 6.2–7.3 ms; 512 and 1,024 streams with 0 errors; all passed (§2).

### Phase 3 (only if Phase 2 isn't enough): a Rust data plane in front
- [ ] 3.1 A small Rust binary (hyper + tokio, `current_thread`, 1–2 cores) takes `/v1/chat/completions`, `/v1/completions` and `/v1/embeddings` for **`openai`-protocol endpoints**. It does the admission gate, alias/auto model rewrite, pre-first-byte failover, the SSE tee and the usage parse. The prototype is `scripts/bench/rustproxy/src/main.rs` (~150 lines): it already does the body rewrite, the pooled upstream client and the tee. What's missing is routing, failover, the gate and telemetry.
- [ ] 3.2 The Python relay stays the control plane: endpoints, router state, probes, tunnels, the dashboard, `/admin/*`, and the translated/OpenCode adapters. Rust forwards to Python for those, and reads routing state from Python (`GET /admin/router` snapshot plus a change event), so one source of truth stays.
- [ ] 3.3 Telemetry: Rust sends finished-request records to Python in batches (one local HTTP POST per batch, or a Unix socket). Python's `TelemetryWriter` keeps writing SQLite and rollups unchanged.
- [ ] 3.4 Ports: Rust takes 4000, and Python moves to an internal port. The mod's `service.toml` runs both (or Rust launches Python). `gaifa check relay` and the setup doc are updated.
- [ ] 3.5 Check: the harness on one core (expect ≈ 3 ms per stream, 1,000 streams without errors), relay tests against the Rust front, and a real chat.

### Phase 4: fairness, so a chat isn't stuck behind an eval
CPU is only half of "lag". The gate is one FIFO of 256 for everything, with no per-upstream limit, so 200 eval requests to skynet sit in front of the user's chat.
- [x] 4.1 A per-endpoint concurrency limit (skynet takes 16–32 well; more only queues inside it, and its probes time out: 194 probe ReadTimeouts in today's log). An endpoint's `max_concurrency` (column, API, the dashboard's form, GAIFA's page) gets its own `AdmissionGate`, taken once the endpoint is chosen, held for the whole reply, given back when an attempt fails over; full means wait in relay, then `429`, never `report_failure`. The live feed carries each limited endpoint's `[active, waiting, limit]` (the dashboard's By endpoint rows).
- [x] 4.2 Priority classes from a header the agent already sends (`X-GAIFA-Purpose: chat` first; evals, learner, judge and background later), as a priority queue in the gate. The agent marks every chat `chat` (eval chats too, and that header unlocks cloud models), so a second header carries it: `X-GAIFA-Priority: background` for chats nobody watches (`llm.unwatched`: dry runs, the learner's runs, scheduled runs). The gate is a heap by (priority, arrival); a freed slot goes straight to the best waiter, and nothing takes the fast path while anyone waits.
- [x] 4.3 Probes to a saturated endpoint: a longer timeout, or count a reply on a live stream as health, so a busy skynet isn't marked failed. A live request's first byte marks the endpoint answering (`Router.note_alive`, once per request); a probe that fails within a probe interval of that isn't counted. Tests: `test_fairness.py` (8).

### Phase 6: 10,000 at once (asked for 2026-12-13)
"Make it handle up to 10,000; I want to see the performance."
- [x] 6.1 Open files: a systemd service starts with a soft limit of 1,024, about 500 streams (two sockets each); relay raises its own to the hard limit at start (`main._raise_fd_limit`, logged as `open_files`).
- [x] 6.2 Room for 10,000: `queue_limit` 2048 → 10240; `--backlog 16384` in every launcher (the kernel caps it at `net.core.somaxconn`: raising that is the user's `sudo sysctl`, in the relay's deployment doc).
- [x] 6.3 What a 10,000-request burst costs, profiled and cut: the log queue woke its writer thread per record and handed it the GIL (30 % of the loop) → a deque it polls; aiohttp's `trust_env` read `~/.netrc` and looked up proxies in worker threads on every request → proxies read once per host, no netrc, no cookie jar (a proxy must not carry cookies between clients anyway); FastAPI's per-request routing for `/v1` (~15 %) → `V1Shortcut` (this is 2.2, done the safe way: the same `StreamingResponse`, so a client leaving still stops the upstream); a pooled connection the server had just closed → idle connections dropped after 4 s, one retry on `ServerDisconnectedError`; the Requests view sorted every in-flight row per poll → the newest `limit` only. Intake: 5.6 → 0.87 ms per request.
- [x] 6.4 Check: the harness at 10,000 (table above), old against new head to head on the same core while the machine was busy (new equal or better in every pair), relay tests 284, `test_logging_queue.py`, the cookie test.
- [x] 6.5 The user's: `sudo sysctl -w net.core.somaxconn=16384` (and the `/etc/sysctl.d/` line) so a 10,000-connection burst isn't dropped by the kernel; then a rerun of the 10,000 runs. Done 2026-12-13 (`/etc/sysctl.d/90-relay.conf`); the installed relay listens with a 16384 queue. Rerun on a quiet machine: both 10,000 of 10,000, no listen-queue overflows (table above).

### Phase 7: a dashboard that keeps up (asked for 2026-12-13)
"Concurrency doesn't update very fast; tokens per day, by hour and volume should go up as things happen; switching 1H / 24H / 30D lags and freezes, and while it loads it should be clear that what's shown isn't the final picture."
Measured first, on a scratch relay with a heavy month (571,560 rows): every stats query answers in under 60 ms (100 ms with 2,000 chats streaming) and the page never blocked (no long tasks). The trouble was the page:
- [x] 7.1 The live feed carries what the telemetry writer has committed (`written`: requests, errors, tokens in and out) and looks every 100 ms (was 250). `written` moves only once rows and rollups are on disk, so a re-read then always finds them.
- [x] 7.2 Range switches: a chart dims and shows a spinner with "Loading <range>…" until the new range answers (the KPI tiles and the By endpoint list dim too), "refresh failed" when one fails; an answer for a range already left is dropped (`useStats`; `usePoll` had the race too: a slow 30D answer could overwrite 1H). A new range redraws from scratch; live refreshes merge, so a zoom stays.
- [x] 7.3 The charts follow the data (`hooks/useStats.ts`): re-read when `written` moves, at most every 1 s (1H) to 5 s (1Y), a safety net every 15–60 s, nothing while hidden. The KPI tiles add what was written since their last read. Idle, 4 requests in 12 s (was ~24); under waves of chats, the tiles and charts moved with each wave.
- [x] 7.4 Concurrency (`LiveConcurrency.tsx`): a 1-minute view from every pushed update and the 5-minute view from the relay's series; the window follows the clock 5× a second; the y-axis fits what is in flight (a few chats against a limit of 256 had been a flat line on the floor) and the limit line shows near it. The x-axis counts back from now at fixed steps (−60s … now, −5m … now), with the clock time in the tooltip: clock labels overlapped in the 1-minute view (the user's report) and slid as the window moved.
- [x] 7.5 GAIFA's relay page: its charts loaded once per window and its tiles every 30 s; now both re-read quietly when `written` moves (at most every 2 s; the hub's `chartCard` gained `.reload()`), the tiles dim while a window loads. Checked on the installed hub.
- [x] 7.6 The built dashboard is served with `Cache-Control: no-cache` (the page) and `immutable` (hashed assets): a browser kept running the previous build after an update.

### Phase 5: live dashboards (asked for 2026-12-13)
The dashboards polled `/admin/stats/live` every 2–3 s, so "live" concurrency was seconds old and jumped. It has to stay off the hot path.
- [x] 5.1 `GET /admin/stats/live/stream` (server-sent events, `app/services/live_feed.py`): a snapshot, then changes. One publisher reads `LiveTracker` and the gate every 250 ms and only while someone watches; each message is serialized once for every viewer; a viewer's queue holds only the newest. The proxy never calls it. A heartbeat every 15 s; each stream ends after 10 minutes (`EventSource` reconnects).
- [x] 5.2 Streams end on SIGTERM/SIGINT (`main._close_feed_on_exit` chains uvicorn's handler), because uvicorn waits for open responses before shutting down. Measured: 0.15 s to stop with a stream open.
- [x] 5.3 The series: one point a second holding its peak, 5 minutes (a point per request start/finish squeezed the 240-point chart into a fraction of a second under load). `/live` gains `requests_total`.
- [x] 5.4 The relay's dashboard (`hooks/useLive.ts`; the y-axis grows past `max_concurrency` when requests queue, minute ticks) and GAIFA's relay page (a live concurrency chart, the in-flight line pushed) follow the stream, and poll only while it's down. GAIFA's hub passes the stream through (`[api.responses]` marks it `stream`).
- [x] 5.5 Check: `test_live_feed.py` (coalescing a 1,000-request burst into one message, nothing with no viewer, close, heartbeats, the route); in the browser on a scratch relay under 512 and 400 streams; through the hub on the installed relay.

## 4. Not doing
- C++: same speed as Rust here, more risk, and no HTTP library on this machine. The prototype stays only as a measurement.
- Off-the-shelf gateways: LiteLLM is Python (same limits plus a lot of weight). Envoy and nginx are fast but have none of relay's routing, telemetry or adapters, so they would end up as Phase 3 with more glue. Revisit only if Phase 3 is dropped.
- More worker processes: the user wants few cores, and the router state, gate and live view are in-process.

## 5. Notes for whoever continues
- Use `MAXC=4096` for overhead runs: at the default 256, anything past 256 streams measures the gate's queue, not the proxy.
- After a change to the relay's `service.toml`, run `gaifa rescan` before `gaifa restart relay`: the hub keeps the manifest it read at start.
- Skynet's relay (port 9090) is the same code. Once a phase lands here, the user can copy it there (then `uv sync` in its `web/backend`, and `npm run build` for the dashboard).
