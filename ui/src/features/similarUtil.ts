/** The difference hash of a 9×8 grey image (72 values, row by row): one bit per neighbouring pair, left brighter = 1,
 *  as 16 hex digits; "flat" when the picture has almost no detail (its hash would match every other flat picture). */
export function dhash(grey: ArrayLike<number>): string {
  if (grey.length !== 72) throw new Error('9×8 pixels expected');
  let min = 255;
  let max = 0;
  for (let i = 0; i < 72; i++) { min = Math.min(min, grey[i]); max = Math.max(max, grey[i]); }
  if (max - min < 10) return 'flat';
  let hex = '';
  let nibble = 0;
  let bits = 0;
  for (let y = 0; y < 8; y++) {
    for (let x = 0; x < 8; x++) {
      nibble = (nibble << 1) | (grey[y * 9 + x] > grey[y * 9 + x + 1] ? 1 : 0);
      if (++bits === 4) { hex += nibble.toString(16); nibble = 0; bits = 0; }
    }
  }
  return hex;
}

/** The average colour of RGBA pixels as 6 hex digits (rrggbb). */
export function meanColour(rgba: ArrayLike<number>): string {
  let r = 0, g = 0, b = 0;
  const count = rgba.length / 4;
  for (let i = 0; i < rgba.length; i += 4) { r += rgba[i]; g += rgba[i + 1]; b += rgba[i + 2]; }
  return [r, g, b].map((v) => Math.round(v / count).toString(16).padStart(2, '0')).join('');
}

/** RGBA pixels (9×8) to grey, the usual luma weights. */
export function toGrey(rgba: ArrayLike<number>): number[] {
  const out: number[] = [];
  for (let i = 0; i < rgba.length; i += 4) out.push(0.299 * rgba[i] + 0.587 * rgba[i + 1] + 0.114 * rgba[i + 2]);
  return out;
}
