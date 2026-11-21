# Plan: Gaussian splats in 3D Generate (Idol, and a splat → mesh converter you control)

**Asked for:** 2026-11-21 · **Status:** In progress: built and tested; the first real Idol job ran through the worker on 2026-11-21 with no ring timeout (1.2). Open: the page check with an Idol job (4.3), an Idol job from a chat, the timings of every preset

## 1. Introduction

3D Generate (`services/gen3d`, its own repository 3DGenerate, plan mod-repos) makes meshes from text or a picture with Cube3D, Hunyuan3D 2.1, TRELLIS.2 and SAM 3D. The user wants a different kind of engine: **Idol** (speridlabs, Apache-2.0), which turns one picture into a **3D Gaussian splat**: 32k–1M soft, coloured, see-through ellipsoids with no surface. A splat looks better than a mesh but Blender and games need triangles, so the second half of this plan is a **splat → mesh converter** whose every step is a setting on the page, a field in the API and an argument of the agent's tool. The point is to experiment: generate a splat once on the GPU, then convert it as often as you like on the CPU, compare the results and keep the one you like.

How the conversion works (the page explains the same in short help lines): a Gaussian has a position, a size along three axes, a rotation, an opacity and a colour. Summed over a grid, weighted by opacity, they make a **density field**; marching cubes cuts it at a level into a watertight surface, using every blob's size and direction (no renderer, so it runs on this machine where gsplat has no ROCm build). The flat blobs' short axes are surface normals, which feeds **screened Poisson**; **alpha wrapping** and **ball pivoting** use the centres as points. Then repair (pieces, holes, non-manifold parts, smoothing), topology (decimate, even triangles, quads with Instant Meshes), colour (per vertex, or a texture baked from the nearest Gaussians onto an xatlas unwrap) and export (GLB, OBJ with quads kept, PLY; up axis, origin, size).

Touches: architecture §4 (the mod's routes stay its own; no hub change), §4.7 (outputs: each conversion is a GLB of the job), §10 (gen3d), plan mod-repos (two commits per change: the mod, then GAIFA's pin), backend-plan Phase 17 (image engines), Phase 20 (`x-options`), Phase 45 (the chat card).

**Spike (2026-11-21, done before this plan):** Idol runs in the ROCm image (`docker.io/kyuz0/amd-strix-halo-comfyui`, torch 2.13 ROCm 7.14) from a new venv `runtime/idol/.venv` layered on the image's torch (diffusers 0.43, tensordict 0.15, timm 1.0, transformers 5.24, plyfile). Two changes are needed on ROCm: `optimize=False` (PyTorch reports ROCm as `cuda`, so Idol turns on torch.compile with cuDNN attention, which has no ROCm kernel) and `ATTN_BACKEND=sdpa`. A 262k-Gaussian chair splat came out faithful (wings, rolled arms, turned legs); the converter prototype turned it into a watertight 8k-triangle textured mesh in under 10 s.

## 2. Gaps & unanswered questions

- **DINOv3 is gated** (facebook/dinov3-vith16plus-pretrain-lvd1689m) and the user's Hugging Face account hasn't accepted its terms. *Assumption:* use the same weights from the timm organisation's open copy (`timm/vit_huge_plus_patch16_dinov3.lvd1689m`, DINOv3 License, in `data/models/3d/dinov3-vith16plus-timm/`) through a small adapter that gives Idol the `last_hidden_state` it reads (CLS + 4 registers + patches, normed). A transformers-format folder of the facebook repo, when present, is used instead. The setup doc names both and the licence.
- **FLUX.2-dev is gated.** *Assumption:* Idol's README allows any FLUX.2 repo with the same autoencoder under `vae/`; FLUX.2-klein-4B's (Apache-2.0, open) goes in `data/models/3d/flux2-vae/`.
- **Which way is up?** Idol writes its splat "y-up", but in glTF terms it comes out upside down (checked on the chair). *Assumption:* the Idol worker writes `splat.ply` the glTF way (y up, turned 180° about x from Idol's file); the converter's `export.up = flip` stays for other upside-down captures (COLMAP-style splats are y-down).
- **Where conversions run.** *Assumption:* on the CPU, in `runtime/splat/.venv` (numpy, scipy, scikit-image, numba, trimesh, pymeshlab, xatlas, fast-simplification, pynanoinstantmeshes, plyfile, pydantic), one at a time, outside the GPU queue (a conversion never waits behind a GPU job and never takes GAIFA's GPU slot). The first conversion of an Idol job runs as its `convert` stage, so the job ends with a mesh like every other engine's.
- **Splats from elsewhere.** *Assumption:* `POST /v1/jobs/upload` takes a 3DGS `.ply` (recognised by its header: `f_dc_*`, `opacity`, `scale_*`, `rot_*`) and makes a job with the `convert` and `preview` stages. A plain mesh `.ply` keeps going to parts and rig.
- **SAM 3D Objects' Gaussians** would also feed the converter, but its Gaussian decoder is off on this machine (gsplat stand-in). *Out of scope*; uploading any splat covers it.
- **Blender's QuadriFlow** is another quad remesher. *Assumption:* not in this plan (Instant Meshes covers quads without a Blender process); a later plan can add it as a fifth topology mode.

## Phase 1 — Idol as an engine (M)

- [x] **1.1 Runtime: `scripts/install-runtime.sh`, `locks/idol.txt`.**
  - **Code:** clone speridlabs/idol-sdk at `8db700349a5570aac390e4780fa32e3eed6b587a` into `runtime/idol-sdk`.
  - **Venv:** `runtime/idol/.venv` inside the ROCm image, layered on `/opt/venv` only (a `_layers.pth`), torch family pinned by `constraints.txt`; packages in `locks/idol.txt`. The cuda branch builds it on the host like the others.
  - **Weights** (under `data/models/3d/`): `idol/` (config.json, denoiser, decoder, decoder_gs, birefnet), `dinov3-vith16plus-timm/model.safetensors`, `flux2-vae/vae/`. Downloads are a setup step (`services/gen3d/setup/*.md`), never at job time (`HF_HUB_OFFLINE=1` in the worker).
  *Done when:* `install-runtime.sh` re-run is a no-op on this machine and `runtime/idol/.venv/bin/python -c "import idol, timm, tensordict"` works in the image.
- [x] **1.2 Worker: `workers/idol_worker.py`.** *Ran on 2026-11-21 with the user's go-ahead (job j_f9016a89a0, a tower mushroom from a concept sheet's 3/4 view, facebook's DINOv3 now accepted): 352 s in all with the worker's start and the model load, diffusion 139 s for 30 steps, 6.96 GB peak, 262,144 Gaussians; the kernel log showed no ring timeout and the desktop stayed usable. The sculpt conversion was one watertight piece of 100k faces; game 7,974 faces, quads 9,386 quads.* The spike's hand-run (outside this worker, unchunked attention, no AOTriton) froze the desktop on 2026-11-21: kwin's gfx ring timed out twice and the user had to restart the computer. The worker therefore runs Idol's attention in query chunks (`GEN3D_IDOL_ATTN_CHUNK`, 1024) with a sync between them; the first real job runs only with the user's go-ahead.
  - The worker protocol of `workers/proto.py` (JSON lines on stdin/stdout: `sub`, `progress`, `sub_done`, `log`, result). Loads once per container (`load.idol`), then per task: `IdolPipeline(..., optimize=False, image_encoders={dinov3: <timm adapter or folder>, flux2_vae: <folder>})`, `pipeline(image, mode, seed, steps, cfg_strength, rescale_t, num_gaussians, crop_margin)`.
  - Writes `splat.ply` (y up, see the gaps), `idol_input.png` (the cut-out it saw) and `idol_camera.json`; reports the Gaussian count.
  - `gen3d/worker.py` `specs()` gains the `idol` family (venv, script, PYTHONPATH = `runtime/idol-sdk` + `workers`, env `ATTN_BACKEND=sdpa`, `HF_HUB_OFFLINE=1`).
  *Done when:* `tests/test_idol_engine.py` (a fake worker stream: result keys, the y-up turn on a two-Gaussian PLY) passes, and one real job on this machine writes a splat.
- [x] **1.3 Engine and options: `gen3d/engines.py`, `gen3d/image_options.py`, `gen3d/options.py`.**
  - `Engine("idol", "Idol", "image", …, local=True, worker="idol", weights=…, code=("idol-sdk/idol",), venv="idol", memory_gb=14, output="splat")`; a new field `output` ("mesh" default, "splat").
  - `IdolOptions`: `mode` (synthetic | real), `seed`, `steps` (10–100, 50), `cfg_strength` (0–10, 3), `rescale_t` (0.5–10, 3), `num_gaussians` (32 768–1 048 576, 262 144, multiple of 32), `crop_margin` (null or 1.0–2.5); presets `fast` (25 steps, 131k), `base` (50 steps, 262k), `quality` (50 steps, 1M).
  - `JobRequest.splat` (a `Recipe` from `gen3d/splat_options.py`, preset `sculpt` by default) is the first conversion's recipe; `splat_preset` names a preset.
  - A splat engine's stages: `shape`, then `convert` (added by `parse_request` when missing), then the optional `preview`; `parts` and `rig` read the chosen conversion's GLB.
  *Done when:* `tests/test_options.py` covers the new engine, its presets, `x-options` for `engine` and the automatic `convert` stage.

## Phase 2 — The converter (M)

- [x] **2.1 Recipe: `gen3d/splat_options.py`.** Pydantic only (the host and the converter both import it). Groups `clean`, `surface`, `repair`, `topology`, `color`, `export` with every setting's limits and help; `SURFACE_METHODS`, `TOPOLOGY_MODES`; presets `sculpt` (default), `rough`, `game`, `quads`, `detail`, `poisson`, `wrap`; `build(preset, recipe, base)`, `merge`, `catalog()`.
  *Done when:* `tests/test_splat_options.py` (defaults valid, every preset builds, unknown keys and bad crops refused, GLB always exported).
- [x] **2.2 Package: `workers/splatmesh/`.** `gsply.py` (read/write 3DGS PLY), `clean.py`, `field.py` (numba density and colour grid), `surface.py` (density, poisson, alpha_wrap, ball_pivot), `meshops.py` (repair, topology, tidy, stats), `color.py` (numba colour sampler, xatlas bake), `export.py` (place, GLB/OBJ/PLY with quads kept in OBJ), `pipeline.py`, `__main__.py` (`python -m splatmesh job.json` or `splat.ply out/ --preset P --recipe JSON`; events on stdout, library noise on stderr; exit 0 / 1 failed / 2 bad request).
  *Done when:* `tests/splat/test_convert.py` (runs in `runtime/splat/.venv`, skipped elsewhere) converts the synthetic sphere (`tests/splat_fixture.py`) with every preset and every surface and topology mode: watertight where promised, outward faces, the floaters and faint ones dropped, quads written as quads in OBJ, the texture filled, `up`/`origin`/`size` applied.
- [x] **2.3 Runtime: `runtime/splat/.venv` from `scripts/install-runtime.sh`** (host, uv, Python 3.13, `locks/splat.txt`), on every accel (CPU only). `gen3d doctor` and `missing()` report it.
  *Done when:* re-running the script is a no-op; `tests/test_gaifa.py` sees the converter as ready or names what's missing.

## Phase 3 — Conversions in the API (M)

- [x] **3.1 Lane: `gen3d/convert.py`.** `ConvertLane`: one conversion at a time (asyncio lock), a subprocess of `runtime/splat/.venv/bin/python -m splatmesh`, events relayed as `conversion` on `/v1/events`, cancel kills the process. A conversion lives in `<job>/conversions/<cid>/` (`recipe.json`, `stats.json`, `mesh.glb`, `mesh.obj` …); `<job>/conversions.json` lists them with state, preset, label, seconds, final stats and which one is **chosen**.
  *Done when:* `tests/test_convert_api.py` with a fake converter script (no numpy): queued → running → done, a failure's message, cancel.
- [x] **3.2 Routes: `gen3d/server.py` (or `gen3d/routes_splat.py` to keep server.py under 500 lines).**
  - `GET /v1/splat/options` → `catalog()`.
  - `GET /v1/jobs/{jid}/conversions`, `POST /v1/jobs/{jid}/conversions` `{preset?, recipe?, base?: cid, label?}` → 202 with the conversion, `GET …/{cid}`, `POST …/{cid}/use` (the job's mesh becomes this GLB: `result.shape.mesh`, its preview re-rendered, the outputs index updated), `POST …/{cid}/cancel`, `DELETE …/{cid}` (not the chosen one).
  - `GET /v1/splat/recipes`, `PUT /v1/splat/recipes/{name}`, `DELETE /v1/splat/recipes/{name}`: your own recipes in `GEN3D_STATE_DIR/splat_recipes.json` (in `gaifa backup`).
  - The `convert` stage in `gen3d/queue.py` runs the job's first conversion through the lane (inside the job, after the shape stage frees the GPU worker) and marks it chosen.
  - `POST /v1/jobs/upload` recognises a 3DGS `.ply` (`splatmesh.gsply.is_splat` reads the header only; a copy in `gen3d/splat_header.py` so the host needs no numpy).
  *Done when:* `tests/test_convert_api.py` covers each route, the 409 for deleting the chosen one, the upload path and the outputs written for a chosen conversion.

## Phase 4 — The page (M)

- [x] **4.1 Splat viewer: `ui/splat-view.js`.** three.js (the hub's `/vendor/three/`), a binary-PLY reader, instanced quads with the 3DGS projection of each Gaussian's covariance, back-to-front order re-sorted when the camera turns; orbit, a point budget slider, Show: splat / cleaned splat.
  *Done when:* the browser check below shows the chair splat on the job page.
- [x] **4.2 Convert panel: `ui/splat.js`.** On a splat job: the presets row, your recipes, six collapsible groups built from `/v1/splat/options` (every field with its help; methods' own fields shown only for that method), **Convert**, the conversions list (state, time, faces, watertight, pieces, Use, Delete, Download), the viewer comparing the splat with a chosen conversion's GLB side by side, **Save as recipe**.
- [ ] **4.3 Create tab: `ui/image.js`.** *Built (Idol in the engine menu, its options, the first mesh's preset); the browser check with a real Idol job waits for 1.2. Checked on 2026-11-21 with uploaded splats instead (a character splat made from an earlier mesh): the splat viewer, the Convert panel, a quads conversion started from the page, View, Use and the texture in the mesh viewer.* Idol in the engine menu with its options; the first conversion's preset under it.
  *Done when (4.1–4.3):* a browser check against the installed hub: make an Idol job from a picture, see the splat, convert with two presets, compare, Use one, download the OBJ (screenshots in `docs/reference/gen3d-splats-2026-11/`, gitignored if large).

## Phase 5 — The agent (S)

- [x] **5.1 Tools: `service.toml` `[tools]`.** `make_3d` names Idol (a splat, then a mesh with `splat_preset`/`splat`); `convert_splat` (`POST /v1/jobs/{jid}/conversions`, `job = true`, status `GET /v1/jobs/{jid}/conversions/{cid}`), `list_conversions`, `use_conversion` (`confirm` false: it only picks), and `splat_options` for the settings. Risk `generate` like `make_3d`.
- [x] **5.2 Skill: `skills/making-3d/SKILL.md`.** When to pick Idol, the presets, which settings fix what (holes → lower `level` or `close_holes`; blobby → raise `resolution`, lower `smooth_steps`; Blender → `quads`, OBJ), and to report the conversion's faces and watertightness.
  *Done when:* the hub's catalogue lists the new tools (`/api/tools?view=model`), `utils/tests` stays green, and a real chat on the installed hub asks for "a splat of this picture, then a low-poly quad mesh" and gets both (the chat's id noted in the plan).

## Phase 6 — Docs and checks (S)

- [x] **6.1 Docs.** gen3d `README.md` (Idol, the converter, the routes), `setup/*.md` (the Idol weights with licences, the two venvs, Check and When it fails), GAIFA's `docs/structure.md`, `docs/plans/README.md`, CLAUDE.md's status line.
- [ ] **6.2 Commit and pin.** (the gen3d commit and GAIFA's pin land with this plan's CPU side; ticked when the real Idol run is in) gen3d's tests (`pytest` in its venv, `tests/splat` in the splat venv), commit in the mod and push, `gaifa repos pin gen3d`, `uv run pytest`, GAIFA commit.

**Wire:** the gen3d page's Create tab (Idol) and job page (splat viewer, Convert panel); Chat's 3D card shows the chosen conversion's GLB as before.

**Checks & deliverables**
- [ ] An Idol job end to end on the installed hub, from the page and from a chat.
- [ ] Every preset on a real Idol splat, timings recorded in the README.
- [ ] Delivered: the files in the table below.

## Changes from the plan while building (2026-11-21)

- **Alpha wrap** runs on one small triangle per Gaussian (in its own plane, its two longest axes): MeshLab's alpha wrap crashes on bare points.
- **Quads:** Instant Meshes leaves holes of more than six sides; the converter fills them (n-gons in OBJ, triangle fans in GLB), runs Instant Meshes with `extrinsic=False` (half the holes, one piece), and a quad mesh's `faces` counts its polygons (`triangles` is the GLB's count).
- **Decimation** goes most of the way with fast-simplification, then MeshLab's quadric collapse (one piece at low counts), then a tidy pass (non-manifold repair, small holes, small pieces).
- **Routes:** `GET /v1/conversions/{cid}` and `POST /v1/conversions/{cid}/cancel` (the hub follows a tool's job through a one-id path); a conversion names its job `job`, not `job_id`, because the hub takes the first of `job_id`/`id` as the job to follow (the first live chat got a 404 from exactly this). Live events keep `job_id` for the page.
- **The hub's viewer** (`web/viewer3d.js`) keeps a GLB's base-colour texture, so baked conversions show their colours.
- **Live chats** on the installed hub: `t_74164447bcc0` (quads, found the 404 above) and `t_be2bb68ad123` (the game preset, made the job's mesh, reported 7,928 faces and watertight) on the uploaded splat job `j_fe2db1af71`.

## 4. Deliverables

| Deliverable | Description | Location |
| --- | --- | --- |
| Idol worker | Picture → 3DGS splat on ROCm (optimize off, SDPA, timm DINOv3 adapter) | `services/gen3d/workers/idol_worker.py` |
| Recipe | Every converter setting, presets, catalogue | `services/gen3d/gen3d/splat_options.py` |
| Converter | Splat → mesh in six steps, CPU | `services/gen3d/workers/splatmesh/` |
| Lane and routes | Conversions per job, recipes, upload of splats | `services/gen3d/gen3d/convert.py`, `routes_splat.py` |
| Page | Splat viewer, Convert panel, Idol on Create | `services/gen3d/ui/splat-view.js`, `ui/splat.js`, `ui/image.js` |
| Agent | `convert_splat` and friends; the skill | `services/gen3d/service.toml`, `skills/making-3d/SKILL.md` |
| Tests | Options, the converter on a synthetic splat, the lane and routes with a fake converter, the Idol stream | `services/gen3d/tests/test_splat_options.py`, `tests/splat/test_convert.py`, `tests/test_convert_api.py`, `tests/test_idol_engine.py` |
