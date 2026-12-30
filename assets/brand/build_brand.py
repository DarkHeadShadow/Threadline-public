"""Build the Threadline brand pack (concept B: Idővonal-T with chat-app coloured dots)."""
import io
import os
import subprocess
from fontTools.ttLib import TTFont
from fontTools.pens.svgPathPen import SVGPathPen
from fontTools.pens.transformPen import TransformPen
from PIL import Image

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)))
FONTS = os.environ.get("GEIST_DIR", "fonts/geist-sans")  # Geist TTF files (npm: geist)
os.makedirs(f"{OUT}/png", exist_ok=True)

GRAD = ('<defs><linearGradient id="tl-msgr" x1="0" y1="1" x2="1" y2="0">'
        '<stop offset="0" stop-color="#0099FF"/><stop offset="0.6" stop-color="#A033FF"/>'
        '<stop offset="1" stop-color="#FF5280"/></linearGradient></defs>')
DARK = {"line": "#ECEEF2", "msgr": "url(#tl-msgr)", "wa": "#25D366", "tg": "#2AABEE", "vb": "#7360F2"}
LIGHT = {"line": "#1C1E23", "msgr": "url(#tl-msgr)", "wa": "#128C7E", "tg": "#1F8FCA", "vb": "#665CAC"}
MONO_W = {k: "#FFFFFF" for k in DARK}
MONO_B = {k: "#000000" for k in DARK}


def mark(c, small=False):
    """The mark on a 64x64 grid. small=True: simplified, heavier version for 16-32 px."""
    grad = GRAD if c["msgr"].startswith("url") else ""
    if small:
        return (f'{grad}<g fill="none" stroke="{c["line"]}" stroke-width="8" stroke-linecap="round">'
                f'<path d="M12 18 H52"/><path d="M32 18 V50"/></g>'
                f'<circle cx="11" cy="18" r="8" fill="{c["msgr"]}"/><circle cx="32" cy="18" r="8" fill="{c["wa"]}"/>'
                f'<circle cx="53" cy="18" r="8" fill="{c["tg"]}"/><circle cx="32" cy="52" r="8" fill="{c["vb"]}"/>')
    return (f'{grad}<g fill="none" stroke="{c["line"]}" stroke-width="5" stroke-linecap="round" stroke-linejoin="round">'
            f'<path d="M12 18 H52"/><path d="M32 18 V44 C32 51 36 55 44 55"/></g>'
            f'<circle cx="12" cy="18" r="5.5" fill="{c["msgr"]}"/><circle cx="32" cy="18" r="5.5" fill="{c["wa"]}"/>'
            f'<circle cx="52" cy="18" r="5.5" fill="{c["tg"]}"/><circle cx="50" cy="55" r="5.5" fill="{c["vb"]}"/>')


def svg(body, w, h, label="Threadline"):
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="{w}" height="{h}" '
            f'role="img" aria-label="{label}">{body}</svg>\n')


def icon(small=False, bg="#1C1D22"):
    # 64-unit tile, ~22% corner radius, mark scaled to 68% and centred.
    s = 0.68 if not small else 0.80
    off = 32 * (1 - s)
    return svg(f'<rect width="64" height="64" rx="14" fill="{bg}"/>'
               f'<g transform="translate({off:.2f} {off + (1.5 if not small else 0):.2f}) scale({s})">{mark(DARK, small)}</g>', 64, 64)


def text_paths(parts, size, x0, baseline, tracking=-0.01):
    """parts: [(text, weight_file, colour)] -> (svg paths, end x). Glyph outlines, so no font is needed to view it."""
    out, x = [], x0
    for text, fontfile, colour in parts:
        font = TTFont(f"{FONTS}/{fontfile}")
        gs, cmap, hmtx = font.getGlyphSet(), font.getBestCmap(), font["hmtx"]
        scale = size / font["head"].unitsPerEm
        for ch in text:
            g = cmap[ord(ch)]
            pen = SVGPathPen(gs)
            gs[g].draw(TransformPen(pen, (scale, 0, 0, -scale, x, baseline)))
            out.append(f'<path fill="{colour}" d="{pen.getCommands()}"/>')
            x += hmtx[g][0] * scale + tracking * size
    return "".join(out), x


def cap_height(fontfile):
    f = TTFont(f"{FONTS}/{fontfile}")
    return f["OS/2"].sCapHeight / f["head"].unitsPerEm


def lockup(c, text_colour):
    size = 40
    base = 32 + cap_height("Geist-Bold.ttf") * size / 2
    paths, end = text_paths([("Thread", "Geist-Bold.ttf", text_colour), ("line", "Geist-Light.ttf", text_colour)],
                            size, 72, base)
    w = int(end + 4)
    return svg(f'{mark(c)}{paths}', w, 64), w


def write(name, data):
    with open(f"{OUT}/{name}", "w", encoding="utf-8") as f:
        f.write(data)


def png(svg_path, px, out):
    subprocess.run(["rsvg-convert", "-w", str(px), "-h", str(px) if px else "", svg_path, "-o", out], check=True)


# --- vector files ---
write("threadline-mark.svg", svg(mark(DARK), 64, 64))
write("threadline-mark-light.svg", svg(mark(LIGHT), 64, 64))
write("threadline-mark-mono-white.svg", svg(mark(MONO_W), 64, 64))
write("threadline-mark-mono-black.svg", svg(mark(MONO_B), 64, 64))
write("threadline-mark-small.svg", svg(mark(DARK, True), 64, 64))
write("threadline-icon.svg", icon())
write("threadline-icon-small.svg", icon(True))
dark_logo, wd = lockup(DARK, "#ECEEF2")
light_logo, wl = lockup(LIGHT, "#1C1E23")
write("threadline-logo-dark.svg", dark_logo)
write("threadline-logo-light.svg", light_logo)
write("threadline-logo-mono-white.svg", lockup(MONO_W, "#FFFFFF")[0])
write("threadline-logo-mono-black.svg", lockup(MONO_B, "#000000")[0])

# --- raster: small sizes use the simplified mark ---
sizes = [16, 24, 32, 48, 64, 128, 256, 512, 1024]
for px in sizes:
    src = f"{OUT}/threadline-icon-small.svg" if px <= 32 else f"{OUT}/threadline-icon.svg"
    subprocess.run(["rsvg-convert", "-w", str(px), "-h", str(px), src, "-o", f"{OUT}/png/icon-{px}.png"], check=True)
for name, w in (("logo-dark", wd), ("logo-light", wl)):
    for k in (1, 2):
        subprocess.run(["rsvg-convert", "-w", str(w * 4 * k), f"{OUT}/threadline-{name}.svg",
                        "-o", f"{OUT}/png/{name}@{k}x.png"], check=True)


def ico(path, px_list):
    imgs = [Image.open(f"{OUT}/png/icon-{p}.png").convert("RGBA") for p in px_list]
    imgs[-1].save(path, format="ICO", sizes=[(p, p) for p in px_list], append_images=imgs[:-1])


ico(f"{OUT}/favicon.ico", [16, 32, 48])
ico(f"{OUT}/threadline.ico", [16, 24, 32, 48, 64, 128, 256])
print(sorted(os.listdir(OUT)), sorted(os.listdir(f"{OUT}/png")), wd)
