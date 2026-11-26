// web/settings/blocks-lan.js (plan lan-access 2.2): Settings → General → Network, its words and steps.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { fileURLToPath, pathToFileURL } from 'node:url';
import path from 'node:path';

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../../..');
const B = await import(pathToFileURL(path.join(root, 'web/settings/blocks-lan.js')).href).catch(e => ({ skip: e }));
const si = globalThis.setInterval;                 // the mock's 1 s ticker must not keep the test process alive
globalThis.setInterval = (...a) => { const t = si(...a); t.unref?.(); return t; };
const M = await import(pathToFileURL(path.join(root, 'web/mock.js')).href);

test('where it stands, and what is left to do', { skip: B.skip && 'needs the page modules' }, () => {
  const off = { enabled: false, has_password: false, listening: false, devices: [] };
  assert.equal(B.lanSummary(null), 'Other devices on your network');
  assert.equal(B.lanSummary(off), 'Off: GAIFA answers this machine only');
  assert.equal(B.lanSteps(off), 'password');
  assert.equal(B.lanSteps({ ...off, has_password: true }), 'switch');
  assert.equal(B.lanSteps({ ...off, has_password: true, enabled: true }), 'restart');
  assert.equal(B.lanSteps({ ...off, has_password: true, enabled: false, listening: true }), 'restart');     // turned off, still listening
  assert.equal(B.lanSummary({ ...off, listening: true }), 'Off: restart GAIFA to close it');
  const open = { enabled: true, has_password: true, listening: true, devices: [{ id: 'a' }], port: 7000, https: 'off' };
  assert.equal(B.lanSteps(open), null);
  assert.equal(B.lanSummary(open), 'Open to your network · 1 device signed in');
  assert.equal(B.lanSummary({ remote: true }), 'You are signed in from another device');
  assert.equal(B.firewallCommand(open), 'sudo firewall-cmd --permanent --add-port=7000/tcp && sudo firewall-cmd --reload');
  assert.match(B.firewallCommand({ ...open, https: 'also', https_port: 7443 }), /--add-port=7000\/tcp --add-port=7443\/tcp/);
});

test('the mock: a password first, then on, and a restart to open it', async () => {
  const api = M.createMockApi();
  let st = await api.getLan();
  assert.equal(st.enabled, false);
  await assert.rejects(api.saveLan({ enabled: true }), e => e.code === 'no_password');
  await assert.rejects(api.setLanPassword('short'));
  await api.setLanPassword('a long enough password');
  st = await api.saveLan({ enabled: true });
  assert.equal(st.restart_required, true);
  assert.deepEqual((await api.restartHub()), { restarting: true });
});

// plan phone-access 1.4: Your phone, from anywhere
const TS = await import(pathToFileURL(path.join(root, 'web/settings/blocks-tailscale.js')).href).catch(e => ({ skip: e }));

test('the tailnet: where it stands', { skip: TS.skip && 'needs the page modules' }, () => {
  const up = { up: true, name: 'box.tail1234.ts.net' };
  assert.equal(TS.tailscaleSummary(null), 'Reading Tailscale…');
  assert.equal(TS.tailscaleSummary({ tailnet: { up: false, problem: 'Tailscale isn’t installed on this machine' } }), 'Tailscale: Tailscale isn’t installed on this machine');
  assert.equal(TS.tailscaleSummary({ tailscale: false, tailnet: up }), 'Off: this machine is box.tail1234.ts.net on your tailnet');
  assert.equal(TS.tailscaleSummary({ tailscale: true, on: false, tailnet: up }), 'On: GAIFA isn’t listening on the network yet');
  assert.equal(TS.tailscaleSummary({ tailscale: true, on: true, tailnet: up, checks: [{ ok: true }, { ok: null }] }), 'On · reachable from anywhere on your tailnet');
  assert.equal(TS.tailscaleSummary({ tailscale: true, on: true, tailnet: up, checks: [{ ok: false }, { ok: false }] }), 'On · 2 things to fix');
  assert.deepEqual([true, false, null].map(TS.checkMark), ['✓', '!', '?']);
});

test('the mock answers the tailnet calls', async () => {
  const api = M.createMockApi();
  const r = await api.getLanTailscale();
  assert.equal(r.tailnet.name, 'box.tail1234.ts.net');
  assert.ok(Array.isArray(r.checks) && r.checks.every(c => 'ok' in c && 'title' in c));
  assert.deepEqual(Object.keys(await api.checkLanTailscale()).sort(), Object.keys(r).sort());
});

// plan phone-access 2.4: Add a phone
const PAIR = await import(pathToFileURL(path.join(root, 'web/settings/blocks-pair.js')).href).catch(e => ({ skip: e }));

test('a pairing link’s time left', { skip: PAIR.skip && 'needs the page modules' }, async () => {
  assert.equal(PAIR.pairLeft(1300, 1000), '5:00 left');
  assert.equal(PAIR.pairLeft(1009.5, 1000), '0:09 left');
  assert.equal(PAIR.pairLeft(1000, 1000), null);
  const c = await M.createMockApi().lanPairCode();
  assert.ok(c.url.endsWith('/pair#' + c.code) && c.expires > Date.now() / 1000);
});
