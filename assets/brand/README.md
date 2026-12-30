# Threadline – arculati csomag

Koncepció: **Idővonal-T**. A vízszintes vonal az idővonal, a szár a beszélgetés szála. A négy pont a csevegőalkalmazások színe: **Messenger** (bal), **WhatsApp** (közép), **Telegram** (jobb), **Viber** (a szál végén).

## Fájlok

| Fájl | Mire |
|---|---|
| `threadline-mark.svg` | Jel sötét háttérre (alapváltozat) |
| `threadline-mark-light.svg` | Jel világos háttérre (mélyebb színek) |
| `threadline-mark-mono-white.svg` / `-mono-black.svg` | Egyszínű jel (nyomtatás, pecsét, vízjel) |
| `threadline-mark-small.svg` | Egyszerűsített, vastagabb jel **32 px és kisebb** méretre |
| `threadline-icon.svg` / `threadline-icon-small.svg` | Alkalmazásikon kerettel (Grafit csempe) |
| `threadline-logo-dark.svg` / `-light.svg` / `-mono-*.svg` | Jel + felirat. A betűk körvonalak, nem kell hozzá telepített betűtípus. |
| `threadline.ico` | Windows-ikon (16–256 px), pl. pywebview-ablakhoz és parancsikonhoz |
| `favicon.ico` | Böngésző-favicon (16, 32, 48 px) |
| `png/icon-*.png` | Ikon 16–1024 px; 32 px-ig az egyszerűsített jellel |
| `png/logo-*@1x.png`, `@2x.png` | Logó raszteresen (dokumentumokhoz, exportfejléchez) |

## Színek

| Elem | Sötét alapon | Világos alapon |
|---|---|---|
| Vonal, felirat | `#ECEEF2` | `#1C1E23` |
| Messenger | színátmenet `#0099FF → #A033FF → #FF5280` | ugyanaz |
| WhatsApp | `#25D366` | `#128C7E` |
| Telegram | `#2AABEE` | `#1F8FCA` |
| Viber | `#7360F2` | `#665CAC` |
| Ikoncsempe | `#1C1D22` | – |

Felirat: Geist Bold („Thread”) + Geist Light („line”).

## Használat

- 32 px alatt mindig a `-small` változatot használd; a részletes jel ott elmosódik.
- A jel körül hagyj legalább egy pontnyi (a jel szélességének ~1/6-a) szabad helyet.
- A pontok színét ne cseréld fel és ne színezd át: azok az alkalmazásokat jelölik. Ha csak egy szín használható, az egyszínű változat jön.
- A felület kódjában a `favicon.ico`-t és a `threadline-mark.svg`-t a `ui/` buildbe kell másolni; a `threadline.ico` a pywebview-ablak ikonja.
- **Beépítve (2026-11-26):** `ui/public/` → `favicon.ico`, `favicon.svg` (= `threadline-icon-small.svg` metaadat nélkül), `apple-touch-icon.png` (= `icon-256.png`). A jel a felületen inline SVG-ként él (`ui/src/kit/BrandMark.tsx`, a régi appban `src/ui/start.ts`), a pontszínek a téma világos/sötét jellegét követik. A régi egyfájlos app faviconja base64-ként a `threadline.html`-ben van. Ha a jel változik, ezeket is frissíteni kell.
