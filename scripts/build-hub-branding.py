#!/usr/bin/env python3
"""Build BlackorangeHUB artwork and its shared palette from local sources."""
import argparse
import base64
import io
import json
from pathlib import Path
import re

from fontTools import subset
from fontTools.pens.svgPathPen import SVGPathPen
from fontTools.ttLib import TTFont
from fontTools.varLib.instancer import instantiateVariableFont
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
ANDROID = ROOT / "android/app/src/main"
FONTS = ANDROID / "assets/fonts"
TOKENS = json.loads((ROOT / "branding/tokens.json").read_text(encoding="utf-8"))
COLORS = TOKENS["colors"]
ORANGE = COLORS["brandOrange"]
INK = COLORS["background"]
WHITE = "#FFFFFF"
NODES = [(54, 18), (85, 36), (85, 72), (54, 90), (23, 72), (23, 36)]
CENTER = (54, 54)
SPOKES = " ".join(f"M54 54L{x} {y}" for x, y in NODES)
OUTLINE = "M" + "L".join(f"{x} {y}" for x, y in NODES) + "Z"


def circles_svg(color):
    nodes = "".join(f'<circle cx="{x}" cy="{y}" r="6"/>' for x, y in NODES)
    return f'<g fill="{color}">{nodes}<circle cx="54" cy="54" r="10"/></g>'


def mark_svg(color):
    return (f'<path d="{OUTLINE} {SPOKES}" fill="none" stroke="{color}" '
            f'stroke-width="3.6" stroke-linejoin="round"/>{circles_svg(color)}')


def icon_svg(color, background=None):
    tile = f'<rect width="108" height="108" rx="24" fill="{background}"/>' if background else ""
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 108 108">'
            f'{tile}{mark_svg(color)}</svg>\n')


def wordmark_svg():
    font = TTFont(FONTS / "Inter.ttf", recalcTimestamp=False)
    font = instantiateVariableFont(font, {"wght":700, "opsz":32}, inplace=True)
    glyphs = font.getGlyphSet()
    cmap = font.getBestCmap()
    units = font["head"].unitsPerEm
    blocks = [mark_svg(ORANGE)]
    for y, size, groups, tracking in [
        (61, 43, [("Blackorange", WHITE), ("HUB", ORANGE)], -0.75),
        (87, 14, [("NETWORK CONTROL CENTER", COLORS["textPrimary"])], 3.2),
    ]:
        cursor = 119
        factor = size / units
        for word, color in groups:
            for character in word:
                glyph = glyphs[cmap[ord(character)]]
                pen = SVGPathPen(glyphs)
                glyph.draw(pen)
                if outline := pen.getCommands():
                    blocks.append(f'<path fill="{color}" transform="translate({cursor:.3f} {y}) scale({factor:.7f} {-factor:.7f})" d="{outline}"/>')
                cursor += glyph.width * factor + tracking
    return ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 496 108" role="img">'
            '<title>BlackorangeHUB — Network Control Center</title>' + "".join(blocks) + '</svg>\n')


def draw_mark(draw, x, y, size, color=ORANGE, stroke_boost=1.0, node_boost=1.0):
    def point(p):
        return x + size * p[0] / 108, y + size * p[1] / 108
    width = max(1, round(3.6 * size / 108 * stroke_boost))
    perimeter = [point(p) for p in NODES]
    draw.line(perimeter + perimeter[:1], fill=color, width=width, joint="curve")
    for p in NODES:
        draw.line((point(CENTER), point(p)), fill=color, width=width)
    for p in [*NODES, CENTER]:
        cx, cy = point(p)
        radius = size * (10 if p == CENTER else 6) / 108 * node_boost
        draw.ellipse((cx-radius, cy-radius, cx+radius, cy+radius), fill=color)


def bitmap(size, rounded=True):
    side = size * 4
    image = Image.new("RGBA", (side, side))
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((0, 0, side-1, side-1), radius=side * 24/108 if rounded else 0, fill=INK)
    # The hairline mark washes out at 16 px. Thicken the strokes and enlarge the
    # nodes for that resolution only; the approved geometry and palette stay fixed.
    stroke_boost = 2.0 if size == 16 else 1.0
    node_boost = 1.6 if size == 16 else 1.0
    draw_mark(draw, 0, 0, side, stroke_boost=stroke_boost, node_boost=node_boost)
    return image.resize((size, size), Image.Resampling.LANCZOS)


def vector(color, background=None, adaptive=False, dp=108):
    paths = []
    if background:
        paths.append(f'<path android:fillColor="{background}" android:pathData="M24,0H84Q108,0 108,24V84Q108,108 84,108H24Q0,108 0,84V24Q0,0 24,0Z"/>')
    mark = [f'<path android:fillColor="#00000000" android:strokeColor="{color}" android:strokeWidth="3.6" android:strokeLineJoin="round" android:pathData="{OUTLINE} {SPOKES}"/>']
    for x, y in [*NODES, CENTER]:
        r = 10 if (x, y) == CENTER else 6
        mark.append(f'<path android:fillColor="{color}" android:pathData="M{x-r},{y}a{r},{r} 0,1 0,{2*r},0a{r},{r} 0,1 0,{-2*r},0Z"/>')
    if adaptive:
        # Keep the entire mark inside the 66dp guaranteed adaptive safe zone.
        mark = ['<group android:pivotX="54" android:pivotY="54" android:scaleX="0.76" android:scaleY="0.76">', *mark, '</group>']
    paths.extend(mark)
    return (f'<vector xmlns:android="http://schemas.android.com/apk/res/android" android:width="{dp}dp" '
            f'android:height="{dp}dp" android:viewportWidth="108" android:viewportHeight="108">\n'
            + "\n".join(paths) + "\n</vector>\n").encode()


def font_data(name):
    font = TTFont(FONTS / name, recalcTimestamp=False)
    options = subset.Options()
    options.name_IDs = ["*"]
    options.flavor = "woff2"
    subsetter = subset.Subsetter(options=options)
    subsetter.populate(unicodes=[*range(0x20, 0x250), *range(0x400, 0x530), *range(0x2000, 0x2070)])
    subsetter.subset(font)
    font.flavor = "woff2"
    output = io.BytesIO()
    font.save(output)
    return base64.b64encode(output.getvalue()).decode()


def palette_css():
    c = COLORS
    ui = TOKENS["typography"]["interface"]
    technical = TOKENS["typography"]["technical"]
    wave = f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 760 118" preserveAspectRatio="none">
<defs><linearGradient id="wave"><stop stop-color="{ORANGE}" stop-opacity="0"/>
<stop offset=".44" stop-color="{ORANGE}" stop-opacity=".85"/><stop offset="1" stop-color="{ORANGE}" stop-opacity="0"/></linearGradient></defs>
<path d="M0 94C125 60 167 72 220 84S330 118 440 65 615 16 760 50" fill="none" stroke="url(#wave)" stroke-width="2"/>
<path d="M0 100C130 42 167 62 234 81S347 101 445 73 615 26 760 49" fill="none" stroke="url(#wave)" stroke-width="1" opacity=".65"/></svg>'''
    wave_data = base64.b64encode(wave.encode()).decode()
    return f"""/* Generated by scripts/build-hub-branding.py from branding/tokens.json. */
@font-face{{font-family:'{ui}';src:url(data:font/woff2;base64,{font_data('Inter.ttf')}) format('woff2');font-weight:100 900;font-display:swap}}
@font-face{{font-family:'{technical}';src:url(data:font/woff2;base64,{font_data('JetBrainsMono-Regular.ttf')}) format('woff2');font-display:swap}}
:root{{--brand-orange:{c['brandOrange']};--on-brand:{c['background']};--font-ui:'{ui}',system-ui,sans-serif;--font-technical:'{technical}',monospace;--red:{c['offline']}}}
:root[data-hub-design]{{--red:{c['offline']}}}
:root[data-hub-design="default"],:root[data-hub-design="lite"]{{
 --bg:{c['background']};--panel:{c['surface']};--panel2:{c['surface']};--text:{c['textPrimary']};--muted:{c['textSecondary']};
 --line:{c['border']};--cyan:var(--brand-orange);--blue:#73b6ff;--green:{c['online']};--red:{c['offline']};
 --amber:{c['warning']};--purple:#ac94eb;--teal:{c['online']};--code:{c['surface']};
 --term-selection:#523418;--scroll-thumb:#555c67;--grid:transparent;
}}
html body,html button,html input,html select,html textarea{{font-family:var(--font-ui)}}
html pre,html code,html kbd,html samp,html .xterm,html .mono,html .routerIp,html input[name$="_ip"]{{font-family:var(--font-technical)}}
.brandSeal,html .hubDashboard .hubBrandMark,html .routerBrandMark{{background:none!important;border:0!important;box-shadow:none!important}}
.brandSeal:before,.brandSeal:after{{display:none!important}}
.brandSeal svg{{width:56px!important;height:56px!important;filter:none!important}}
.hubBrandMark svg,.routerBrandMark img{{width:100%;height:100%;display:block}}
.blackorangeWordmark{{white-space:nowrap;color:var(--text);font-weight:750}}
.blackorangeWordmark b,html .hubDashboard .hubSidebarBrand .blackorangeWordmark b{{color:var(--brand-orange)}}
html:is([data-hub-design="default"],[data-hub-design="lite"]) :is(.primaryBtn,.btn.primary,.routerQuickActions .btn.good){{background:var(--brand-orange);color:var(--on-brand);border-color:var(--brand-orange)}}
html[data-hub-design="default"] :is(.desktopHeader,.hubShellControlsRow){{
 background-image:url(data:image/svg+xml;base64,{wave_data}),radial-gradient(ellipse at 68% 115%,#ff790043,transparent 58%)!important;
 background-repeat:no-repeat; background-position:right bottom; background-size:min(78%,760px) 100%,100% 100%;
}}
html[data-hub-design="lite"] :is(.appBanner,.desktopHeader,.hubShellControlsRow,.hubBrandMark,.routerBrandMark,.routerConnectionStage){{background-image:none!important;box-shadow:none!important;filter:none!important}}
html[data-hub-design="lite"] .routerFlow{{display:none}}
@media(prefers-reduced-motion:reduce){{.routerFlow{{display:none}}}}
"""


def android_colors():
    items = {
        "hub_brand_background": "background", "hub_brand_accent": "brandOrange",
        "hub_surface": "surface", "hub_border": "border", "hub_text": "textPrimary",
        "hub_muted": "textSecondary", "hub_online": "online", "hub_offline": "offline",
        "hub_warning": "warning",
    }
    return ("<resources>\n" + "".join(f'    <color name="{name}">{COLORS[key]}</color>\n' for name, key in items.items()) + "</resources>\n").encode()


def android_splash():
    image = Image.new("RGBA", (880, 560))
    draw = ImageDraw.Draw(image)
    draw_mark(draw, 304, 10, 272)
    font = ImageFont.truetype(str(FONTS / "Inter.ttf"), 82)
    font.set_variation_by_axes([32, 800])
    lead, suffix = "Blackorange", "HUB"
    left = (880-font.getlength(lead+suffix))/2
    draw.text((left, 307), lead, font=font, fill=WHITE)
    draw.text((left+font.getlength(lead), 307), suffix, font=font, fill=ORANGE)
    caption = "N E T W O R K   C O N T R O L   C E N T E R"
    font = ImageFont.truetype(str(FONTS / "Inter.ttf"), 30)
    draw.text(((880-font.getlength(caption))/2, 444), caption, font=font, fill=COLORS["textPrimary"])
    return image


def preview(output):
    output.mkdir(parents=True, exist_ok=True)
    card = Image.new("RGB", (1100, 560), INK)
    draw = ImageDraw.Draw(card)
    inter = FONTS / "Inter.ttf"
    def text(x, y, label, size, color=WHITE):
        font = ImageFont.truetype(str(inter), size)
        if size == 48:
            font.set_variation_by_axes([32, 800])
        draw.text((x, y), label, font=font, fill=color)
    draw_mark(draw, 28, 29, 100)
    text(138, 42, "Blackorange", 48)
    brand_font = ImageFont.truetype(str(inter), 48)
    brand_font.set_variation_by_axes([32, 800])
    lead = brand_font.getlength("Blackorange")
    text(138 + lead, 42, "HUB", 48, ORANGE)
    text(140, 101, "N E T W O R K   C O N T R O L   C E N T E R", 14)
    text(45, 193, "Favicon", 22)
    for offset, size in enumerate((16, 32, 48)):
        tile = bitmap(size)
        x = 45 + offset * 82
        card.paste(tile, (x, 240), tile)
        text(x, 301, f"{size} px", 14, COLORS["textSecondary"])
    text(338, 193, "Android adaptive icon", 22)
    for x, shape in ((343, "circle"), (485, "round")):
        tile = Image.new("RGBA", (122, 122), COLORS["surface"])
        draw_mark(ImageDraw.Draw(tile), 15, 15, 92)
        mask = Image.new("L", tile.size)
        if shape == "circle":
            ImageDraw.Draw(mask).ellipse((0, 0, 121, 121), fill=255)
        else:
            ImageDraw.Draw(mask).rounded_rectangle((0, 0, 121, 121), 27, fill=255)
        card.paste(tile, (x, 236), mask)
    text(724, 193, "Android splash", 22)
    draw.rounded_rectangle((722, 224, 893, 521), radius=20, fill="#080A0C", outline=COLORS["border"])
    splash = android_splash().resize((154, 98), Image.Resampling.LANCZOS)
    card.paste(splash, (730, 327), splash)
    text(903, 311, "Android 12+", 14, COLORS["textSecondary"])
    draw.rounded_rectangle((909, 343, 1060, 521), radius=16, fill=INK, outline=COLORS["border"])
    draw_mark(draw, 959, 381, 52)
    strip = android_splash().crop((0, 288, 880, 560)).resize((124, 38), Image.Resampling.LANCZOS)
    card.paste(strip, (922, 466), strip)
    draw.text((20, 542), "Static snapshot of generated brand assets — scripts/build-hub-branding.py / branding/tokens.json", font=ImageFont.truetype(str(inter), 11), fill=COLORS["textSecondary"])
    card.save(output / "BlackorangeHUB-brand-core-preview.png")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--check', action='store_true')
    parser.add_argument("--preview", type=Path)
    args = parser.parse_args()
    svg = icon_svg(ORANGE, INK)
    outputs = {
        ROOT / "vps/static/hub-logo.svg": svg.encode(),
        ROOT / "vps/static/favicon.svg": svg.encode(),
        ROOT / "vps/static/blackorangehub-wordmark.svg": wordmark_svg().encode(),
        ROOT / "vps/static/blackorangehub-mark.svg": icon_svg(ORANGE).encode(),
        ROOT / "vps/static/blackorangehub-monochrome.svg": icon_svg(WHITE).encode(),
        ROOT / "vps/hub-palette.css": palette_css().encode(),
        ANDROID / "res/values/colors.xml": android_colors(),
    }
    assets = {}
    for name, size in [('favicon-16.png', 16), ('favicon-32.png', 32), ('favicon-48.png', 48), ('favicon-192.png', 192), ('favicon-512.png', 512), ('apple-touch-icon.png', 180)]:
        data = io.BytesIO()
        bitmap(size, rounded=name != 'apple-touch-icon.png').save(data, format='PNG', optimize=True)
        assets[name] = data.getvalue()
    ico_sizes = [16, 32, 48, 64, 128, 256]
    ico_frames = [bitmap(size) for size in ico_sizes]
    data = io.BytesIO()
    ico_frames[-1].save(data, format='ICO', sizes=[(size, size) for size in ico_sizes], append_images=ico_frames[:-1])
    assets['favicon.ico'] = data.getvalue()
    for name, data in assets.items():
        outputs[ROOT / 'vps/static' / name] = data
    encoded = {name: base64.b64encode(data).decode() for name, data in assets.items()}
    hub = ROOT / 'vps/owrt-remote-hub.py'
    text = hub.read_text('utf-8')
    block = '# BEGIN SHARED HUB BRAND\nHUB_BRAND_SVG = ' + repr(svg) + '\nHUB_BRAND_ASSETS = ' + repr(encoded) + '\n# END SHARED HUB BRAND'
    if '# BEGIN SHARED HUB BRAND' in text:
        text = re.sub(r'# BEGIN SHARED HUB BRAND.*?# END SHARED HUB BRAND', lambda _: block, text, flags=re.S)
    else:
        text = text.replace('def favicon_svg():', block + '\n\n\ndef favicon_svg():', 1)
    outputs[hub] = text.encode()
    router = ROOT / 'files/www/cgi-bin/owrt-remote'
    text = router.read_text('utf-8')
    favicon = base64.b64encode(svg.encode()).decode()
    tags = f'''<!-- BEGIN SHARED HUB BRAND ICONS -->
<link rel="icon" type="image/svg+xml" href="data:image/svg+xml;base64,{favicon}">
<link rel="apple-touch-icon" sizes="180x180" href="data:image/png;base64,{encoded['apple-touch-icon.png']}">
<meta name="apple-mobile-web-app-title" content="BlackorangeHUB">
<!-- END SHARED HUB BRAND ICONS -->'''
    if '<!-- BEGIN SHARED HUB BRAND ICONS -->' in text:
        text = re.sub(r'<!-- BEGIN SHARED HUB BRAND ICONS -->.*?<!-- END SHARED HUB BRAND ICONS -->', lambda _: tags, text, flags=re.S)
    else:
        text = text.replace('<meta name="viewport" content="width=device-width, initial-scale=1">', '<meta name="viewport" content="width=device-width, initial-scale=1">\n' + tags)
    mark = f'<span class="routerBrandMark" aria-hidden="true"><img src="data:image/svg+xml;base64,{favicon}" alt=""></span>'
    text = re.sub(r'<span class="routerBrandMark" aria-hidden="true">.*?</span>', lambda _: mark, text, count=1)
    outputs[router] = text.encode()
    directory = ANDROID / "res/drawable"
    outputs[directory / "ic_launcher.xml"] = vector(ORANGE, INK)
    outputs[directory / "ic_launcher_foreground.xml"] = vector(ORANGE, adaptive=True)
    outputs[directory / "ic_notification.xml"] = vector(WHITE, dp=24)
    data = io.BytesIO()
    splash = android_splash()
    splash.save(data, format="PNG", optimize=True)
    outputs[ANDROID / "res/drawable-xxxhdpi/blackorange_splash_brand.png"] = data.getvalue()
    data = io.BytesIO()
    splash.crop((0, 272, 880, 560)).resize((800, 320), Image.Resampling.LANCZOS).save(data, format="PNG", optimize=True)
    outputs[ANDROID / "res/drawable-xxxhdpi/blackorange_splash_wordmark.png"] = data.getvalue()
    for path, data in outputs.items():
        if args.check:
            current = path.read_bytes() if path.exists() else None
            if current is not None and path.suffix not in {".png", ".ico"}:
                current = current.replace(b"\r\n", b"\n")
            if current != data:
                raise SystemExit('Brand asset is stale: ' + str(path.relative_to(ROOT)))
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
    if args.preview:
        preview(args.preview)
    print('Shared Hub brand:', len(outputs), 'files', 'checked' if args.check else 'updated')


if __name__ == '__main__':
    main()
