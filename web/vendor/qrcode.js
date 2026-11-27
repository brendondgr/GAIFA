// The QR encoder Settings → Network → Add a phone draws the pairing link with (plan phone-access 2.4; blocks-pair.js
// imports this lazily). qrcode-generator 1.4.4 (MIT) is vendored in qrcode/ with one export line added; this wrapper is
// ours. `qrSvg(text)` → an SVG string that fills its box, with a quiet zone of two modules (the box's white padding adds
// the rest). Byte mode, error correction M, the smallest version that fits.

import { qrcode } from './qrcode/qrcode-generator.mjs';

export function qrSvg(text) {
  const qr = qrcode(0, 'M');
  qr.addData(String(text));
  qr.make();
  return qr.createSvgTag({ cellSize: 4, margin: 8, scalable: true, title: 'Pairing link' })
    .replace('<svg ', '<svg width="100%" height="100%" ');
}
