// The vendored QR encoder and our wrapper (web/vendor/qrcode.js; plan phone-access 2.4).
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { fileURLToPath, pathToFileURL } from 'node:url';
import path from 'node:path';

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../../..');
const W = await import(pathToFileURL(path.join(root, 'web/vendor/qrcode.js')).href);
const { qrcode } = await import(pathToFileURL(path.join(root, 'web/vendor/qrcode/qrcode-generator.mjs')).href);

const LINK = 'https://box.tail1234.ts.net:7443/pair#Zm9vYmFyYmF6cXV4MTIzNDU2';

test('a pairing link becomes an SVG that fills its box', () => {
  const svg = W.qrSvg(LINK);
  assert.match(svg, /^<svg width="100%" height="100%" version="1.1"/);
  assert.match(svg, /viewBox="0 0 (\d+) \1"/);
  assert.match(svg, /<title id="qrcode-title">Pairing link<\/title>/);
  assert.match(svg, /<path d="M\d/);
  assert.ok(!svg.includes(LINK), 'the link is in the modules, not the markup');
});

test('the code is a real QR symbol: the smallest version that fits, finder patterns in three corners', () => {
  const qr = qrcode(0, 'M');
  qr.addData(LINK);
  qr.make();
  const n = qr.getModuleCount();
  assert.equal((n - 17) % 4, 0);
  assert.ok(n >= 33 && n <= 41, `version 4–6 for a ${LINK.length}-character link, got ${n} modules`);
  const finder = (r0, c0) => {
    for (let i = 0; i < 7; i++) {
      for (const [r, c] of [[r0, c0 + i], [r0 + 6, c0 + i], [r0 + i, c0], [r0 + i, c0 + 6]]) assert.ok(qr.isDark(r, c), `dark at ${r},${c}`);
    }
    assert.ok(!qr.isDark(r0 + 1, c0 + 1) && qr.isDark(r0 + 3, c0 + 3));
  };
  finder(0, 0); finder(0, n - 7); finder(n - 7, 0);
});

test('the viewBox carries a quiet zone of two modules on every side', () => {
  const qr = qrcode(0, 'M');
  qr.addData(LINK);
  qr.make();
  const size = Number(W.qrSvg(LINK).match(/viewBox="0 0 (\d+)/)[1]);
  assert.equal(size, qr.getModuleCount() * 4 + 16);
});
