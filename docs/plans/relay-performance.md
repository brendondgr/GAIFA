# Plan: a relay that stays fast under load, on one or two cores

**Asked for:** 2026-12-13 · **Status:** Phases 1, 2 and 5 built (2026-12-13; relay `2253286`); Phase 3 not needed for now; Phase 4 open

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

**After Phase 2** (py-spy at 512 streams): aiohttp ≈ 30 %, Starlette's streaming response and middleware ≈ 35 %, the event loop ≈ 33 %, relay's own code ≈ 0.3 %. What is left is the ASGI stack, and it's within ~1–2 ms per stream of the lean aiohttp prototype.

**Conclusion.** The bottleneck is the per-chunk cost of the Python HTTP stack, not queueing logic. The order below fixes the cheap things first and keeps the relay's features (adapters, translated cloud protocols, telemetry, dashboard) in Python. Only the byte-shovelling hot path moves to Rust, and only if Phase 2 isn't enough.

## 2. Where it stands (2026-12-13)

**Done** (relay `3b52cf9` and `2253286`, pinned in GAIFA; relay tests 273 passed):
- Phase 1: CORS as raw ASGI, the tee without per-chunk copies, `--backlog 4096 --no-access-log` in every launcher, the body parsed and written once with orjson (`app/core/fastjson.py`).
- Phase 2: the `openai` passthrough on aiohttp (`app/services/upstream.py`), with its own connection semaphore so relay's saturation stays `UpstreamSaturated`; `RELAY_UPSTREAM_CLIENT=httpx` keeps the old client. Measured: about 6–7 ms per stream on one core, 1,024 streams without errors (table above). `stress.sh`: 4,096/4,096 at 1,024 concurrent, endpoint healthy. A real streamed chat through the installed relay to skynet: 200, usage recorded.
- Phase 5: live dashboards. `GET /admin/stats/live/stream` (`app/services/live_feed.py`) pushes the concurrency at most every 250 ms; the relay's dashboard (`hooks/useLive.ts`) and GAIFA's relay page (a new live concurrency chart) follow it. Checked in the browser under 512 and 400 streams; a relay with a stream open stops in 0.15 s.
- The installed relay was restarted with all of it (`gaifa rescan` first: the hub had cached the old `service.toml` command).

**Left:** Phase 4 (fairness) is independent and is the next thing that helps a chat behind an eval. Phase 3 only if 6–7 ms per stream on one core turns out not to be enough. Skynet (port 9090) runs the old relay until the user copies this one there; it needs `uv sync` for aiohttp and orjson. One loose end: run the C++ prototype once (`g++ -O2 -std=c++20 -o cppproxy/proxy cppproxy/proxy.cpp`, `PORT=4499 taskset -c 5 cppproxy/proxy &`, `./run.sh cpp 4499 64 256 512 1024`) to fill in its row. It only matters for the record.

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
- [x] 2.2 Optionally serve `/v1/*` from a small raw ASGI route instead of FastAPI's request/response classes, which do per-request work the hot path doesn't need. **Not done, on purpose:** after 2.1 it would save ~1–2 ms per stream at most, and uvicorn speaks ASGI 2.3, so the per-response disconnect listener Starlette runs has to stay (without it a chat the user stops keeps generating upstream). Revisit with Phase 3.
- [x] 2.3 Check: harness target about 5–7 ms per stream on one core, and 512 streams with no errors. Then `test_load.py`, `scripts/stress.sh`, and a real chat through the installed relay. 6.2–7.3 ms; 512 and 1,024 streams with 0 errors; all passed (§2).

### Phase 3 (only if Phase 2 isn't enough): a Rust data plane in front
- [ ] 3.1 A small Rust binary (hyper + tokio, `current_thread`, 1–2 cores) takes `/v1/chat/completions`, `/v1/completions` and `/v1/embeddings` for **`openai`-protocol endpoints**. It does the admission gate, alias/auto model rewrite, pre-first-byte failover, the SSE tee and the usage parse. The prototype is `scripts/bench/rustproxy/src/main.rs` (~150 lines): it already does the body rewrite, the pooled upstream client and the tee. What's missing is routing, failover, the gate and telemetry.
- [ ] 3.2 The Python relay stays the control plane: endpoints, router state, probes, tunnels, the dashboard, `/admin/*`, and the translated/OpenCode adapters. Rust forwards to Python for those, and reads routing state from Python (`GET /admin/router` snapshot plus a change event), so one source of truth stays.
- [ ] 3.3 Telemetry: Rust sends finished-request records to Python in batches (one local HTTP POST per batch, or a Unix socket). Python's `TelemetryWriter` keeps writing SQLite and rollups unchanged.
- [ ] 3.4 Ports: Rust takes 4000, and Python moves to an internal port. The mod's `service.toml` runs both (or Rust launches Python). `gaifa check relay` and the setup doc are updated.
- [ ] 3.5 Check: the harness on one core (expect ≈ 3 ms per stream, 1,000 streams without errors), relay tests against the Rust front, and a real chat.

### Phase 4: fairness, so a chat isn't stuck behind an eval
CPU is only half of "lag". The gate is one FIFO of 256 for everything, with no per-upstream limit, so 200 eval requests to skynet sit in front of the user's chat.
- [ ] 4.1 A per-endpoint concurrency limit (skynet takes 16–32 well; more only queues inside it, and its probes time out: 194 probe ReadTimeouts in today's log).
- [ ] 4.2 Priority classes from a header the agent already sends (`X-GAIFA-Purpose: chat` first; evals, learner, judge and background later), as a priority queue in the gate.
- [ ] 4.3 Probes to a saturated endpoint: a longer timeout, or count a reply on a live stream as health, so a busy skynet isn't marked failed.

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
