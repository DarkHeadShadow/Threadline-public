/** "3 nappal a küldés előtt" – how long before (or after) sending the picture was taken. */
export function deltaText(ms: number): string {
  const after = ms < 0;
  const abs = Math.abs(ms);
  const minutes = Math.round(abs / 60_000);
  const text = abs < 60_000 ? 'kevesebb mint 1 perccel'
    : minutes < 90 ? `${minutes} perccel`
    : minutes < 48 * 60 ? `${Math.round(minutes / 60)} órával`
    : minutes < 60 * 24 * 60 ? `${Math.round(minutes / 1440)} nappal`
    : `${(minutes / 1440 / 365.25).toLocaleString('hu-HU', { maximumFractionDigits: 1 })} évvel`;
  return `${text} a küldés ${after ? 'után' : 'előtt'}`;
}
