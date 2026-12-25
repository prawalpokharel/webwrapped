"""Draw each slide as a 1080x1920 PNG card, the size of a phone story."""

from __future__ import annotations

import sys
import unicodedata
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

WIDTH, HEIGHT = 1080, 1920
MARGIN = 90
INNER = WIDTH - 2 * MARGIN

# (top colour, bottom colour, accent colour) per slide
THEMES = {
    "intro": ((88, 28, 135), (15, 23, 42), (250, 204, 21)),
    "top-sites": ((6, 78, 59), (2, 6, 23), (110, 231, 183)),
    "rhythm": ((154, 52, 18), (30, 10, 40), (253, 186, 116)),
    "night": ((30, 27, 75), (2, 6, 23), (165, 180, 252)),
    "rabbit-hole": ((131, 24, 67), (24, 9, 40), (249, 168, 212)),
    "searches": ((12, 74, 110), (3, 7, 30), (125, 211, 252)),
    "replay": ((113, 63, 18), (28, 12, 8), (253, 224, 71)),
    "personality": ((134, 25, 143), (30, 16, 78), (240, 171, 252)),
    "recap": ((17, 24, 39), (76, 29, 149), (250, 204, 21)),
}
DEFAULT_THEME = THEMES["intro"]

# ---------------------------------------------------------------------------
# Fonts. The first font that exists is the main one. The fallbacks are tried,
# in order, for any character the main font cannot draw.
# ---------------------------------------------------------------------------

_MAC = "/System/Library/Fonts/"
_WIN = "C:/Windows/Fonts/"
_LINUX = "/usr/share/fonts/"

_BOLD_FONTS = {
    "darwin": [_MAC + "Supplemental/Arial Bold.ttf", "/Library/Fonts/Arial Bold.ttf"],
    "win32": [_WIN + "segoeuib.ttf", _WIN + "arialbd.ttf"],
    "linux": [
        _LINUX + "truetype/dejavu/DejaVuSans-Bold.ttf",
        _LINUX + "truetype/liberation/LiberationSans-Bold.ttf",
        _LINUX + "dejavu/DejaVuSans-Bold.ttf",
        _LINUX + "TTF/DejaVuSans-Bold.ttf",
    ],
}
_REGULAR_FONTS = {
    "darwin": [_MAC + "Supplemental/Arial.ttf", "/Library/Fonts/Arial.ttf"],
    "win32": [_WIN + "segoeui.ttf", _WIN + "arial.ttf"],
    "linux": [
        _LINUX + "truetype/dejavu/DejaVuSans.ttf",
        _LINUX + "truetype/liberation/LiberationSans-Regular.ttf",
        _LINUX + "dejavu/DejaVuSans.ttf",
        _LINUX + "TTF/DejaVuSans.ttf",
    ],
}
_FALLBACK_FONTS = {
    "darwin": [
        _MAC + "Supplemental/Arial Unicode.ttf",
        "/Library/Fonts/Arial Unicode.ttf",
        _MAC + "PingFang.ttc",
        _MAC + "Hiragino Sans GB.ttc",
        _MAC + "STHeiti Medium.ttc",
        _MAC + "AppleSDGothicNeo.ttc",
        _MAC + "Kohinoor.ttc",
        _MAC + "Supplemental/Devanagari Sangam MN.ttc",
        _MAC + "GeezaPro.ttc",
        _MAC + "Thonburi.ttc",
        _MAC + "Apple Symbols.ttf",
    ],
    "win32": [
        _WIN + "segoeui.ttf",
        _WIN + "msyh.ttc",
        _WIN + "YuGothM.ttc",
        _WIN + "meiryo.ttc",
        _WIN + "malgun.ttf",
        _WIN + "Nirmala.ttc",
        _WIN + "Nirmala.ttf",
        _WIN + "leelawui.ttf",
        _WIN + "seguisym.ttf",
    ],
    "linux": [
        _LINUX + "truetype/dejavu/DejaVuSans.ttf",
        _LINUX + "truetype/noto/NotoSans-Regular.ttf",
        _LINUX + "opentype/noto/NotoSansCJK-Regular.ttc",
        _LINUX + "noto-cjk/NotoSansCJK-Regular.ttc",
        _LINUX + "truetype/noto/NotoSansDevanagari-Regular.ttf",
        _LINUX + "truetype/noto/NotoSansArabic-Regular.ttf",
        _LINUX + "truetype/noto/NotoSansThai-Regular.ttf",
        _LINUX + "truetype/freefont/FreeSans.ttf",
        _LINUX + "truetype/droid/DroidSansFallbackFull.ttf",
        _LINUX + "truetype/unifont/unifont.ttf",
    ],
}
# (path, pixel sizes to try). Bitmap emoji fonts only open at their own size.
_EMOJI_FONTS = {
    "darwin": [(_MAC + "Apple Color Emoji.ttc", (160, 96, 64))],
    "win32": [(_WIN + "seguiemj.ttf", (128,))],
    "linux": [
        (_LINUX + "truetype/noto/NotoColorEmoji.ttf", (109,)),
        (_LINUX + "noto/NotoColorEmoji.ttf", (109,)),
        (_LINUX + "google-noto-emoji/NotoColorEmoji.ttf", (109,)),
    ],
}


def _platform() -> str:
    return "linux" if sys.platform.startswith("linux") else sys.platform


@lru_cache(maxsize=None)
def _font_path(bold: bool) -> str | None:
    table = _BOLD_FONTS if bold else _REGULAR_FONTS
    for candidate in table.get(_platform(), []):
        if Path(candidate).is_file():
            return candidate
    return None


@lru_cache(maxsize=None)
def _fallback_paths() -> tuple[str, ...]:
    return tuple(p for p in _FALLBACK_FONTS.get(_platform(), []) if Path(p).is_file())


@lru_cache(maxsize=None)
def _load(path: str | None, size: int):
    """Open a font file at a size. `None` means the font that ships inside Pillow."""
    if path:
        try:
            return ImageFont.truetype(path, size)
        except OSError:
            pass
    return ImageFont.load_default(size=size)


def _font(size: int, bold: bool = True):
    return _load(_font_path(bold), size)


@lru_cache(maxsize=None)
def _emoji_font():
    for path, sizes in _EMOJI_FONTS.get(_platform(), []):
        if Path(path).is_file():
            for size in sizes:
                try:
                    return ImageFont.truetype(path, size), size
                except OSError:
                    continue
    return None, 0


_PROBE_SIZE = 32


def _glyph_signature(path: str | None, char: str):
    mask = _load(path, _PROBE_SIZE).getmask(char)
    return mask.size, bytes(mask)


@lru_cache(maxsize=None)
def _missing_signatures(path: str | None) -> frozenset:
    """What this font draws for characters it does not have (usually a box)."""
    return frozenset(_glyph_signature(path, probe) for probe in ("\uffff", "\U000f1234"))


@lru_cache(maxsize=20_000)
def _has_glyph(path: str | None, char: str) -> bool:
    try:
        signature = _glyph_signature(path, char)
    except (OSError, ValueError):
        return False
    if signature in _missing_signatures(path):
        return False
    return signature[0] != (0, 0)


def _is_emoji(char: str) -> bool:
    code = ord(char)
    return (
        0x1F000 <= code <= 0x1FAFF
        or 0x2600 <= code <= 0x27BF
        or 0x2B00 <= code <= 0x2BFF
        or code in (0x2764, 0x2B50, 0x203C, 0x2049, 0x00A9, 0x00AE, 0x2122)
    )


# Characters that only modify the one before them.
_ATTACHED = {0x200D, 0xFE0F, 0xFE0E} | set(range(0x1F3FB, 0x1F400))


@lru_cache(maxsize=20_000)
def _char_font(char: str, bold: bool):
    """Pick what draws one character: "emoji", or the path of a font file."""
    main = _font_path(bold)
    if _is_emoji(char) and _emoji_font()[0] is not None:
        return "emoji"
    if char.isspace() or _has_glyph(main, char):
        return main
    for path in _fallback_paths():
        if _has_glyph(path, char):
            return path
    return main


def _direction(char: str) -> str:
    kind = unicodedata.bidirectional(char)
    if kind in ("R", "AL"):
        return "R"
    if kind in ("L", "EN", "AN"):
        return "L"
    return "N"


def visual_order(text: str) -> str:
    """Reorder text that has right-to-left letters into the order it is drawn in.

    Text is drawn left to right, one character after another. Hebrew and
    Arabic read right to left, so their stretches are reversed here. This is a
    simple version of the Unicode rules: it handles words and sentences, not
    every nesting case.
    """
    kinds = [_direction(char) for char in text]
    if "R" not in kinds:
        return text
    base = next(kind for kind in kinds if kind != "N")
    # A space or mark takes the direction of its neighbours when they agree.
    resolved = list(kinds)
    for index, kind in enumerate(kinds):
        if kind != "N":
            continue
        before = next((k for k in reversed(kinds[:index]) if k != "N"), base)
        after = next((k for k in kinds[index + 1:] if k != "N"), base)
        resolved[index] = before if before == after else base
    runs: list[list] = []
    for char, kind in zip(text, resolved):
        if runs and runs[-1][0] == kind:
            runs[-1][1] += char
        else:
            runs.append([kind, char])
    pieces = [chunk[::-1] if kind == "R" else chunk for kind, chunk in runs]
    if base == "R":
        pieces.reverse()
    return "".join(pieces)


def _runs(text: str, bold: bool) -> list[tuple[object, str]]:
    """Split text into stretches that one font can draw."""
    if text.isascii():
        return [(_font_path(bold), text)] if text else []
    text = visual_order(text)
    runs: list[list] = []
    for char in text:
        attached = ord(char) in _ATTACHED or unicodedata.combining(char)
        if attached and runs:
            if runs[-1][0] != "emoji":
                runs[-1][1] += char
            continue  # emoji joiners are dropped: they cannot be drawn alone
        font = _char_font(char, bold)
        if runs and runs[-1][0] == font:
            runs[-1][1] += char
        else:
            runs.append([font, char])
    return [(font, chunk) for font, chunk in runs]


def text_width(text: str, size: int, bold: bool = True) -> float:
    total = 0.0
    for font, chunk in _runs(text, bold):
        if font == "emoji":
            emoji, native = _emoji_font()
            total += emoji.getlength(chunk) * size / native
        else:
            total += _load(font, size).getlength(chunk)
    return total


def draw_text(sheet: Image.Image, xy, text: str, size: int, bold: bool, fill) -> None:
    """Draw one line of text on an RGBA image, switching fonts where needed."""
    draw = ImageDraw.Draw(sheet)
    x, y = xy
    for font, chunk in _runs(text, bold):
        if font == "emoji":
            emoji, native = _emoji_font()
            width = max(1, int(emoji.getlength(chunk)))
            tile = Image.new("RGBA", (width + native, int(native * 1.4)), (0, 0, 0, 0))
            ImageDraw.Draw(tile).text((0, 0), chunk, font=emoji, embedded_color=True)
            scale = size / native
            tile = tile.resize((max(1, int(tile.width * scale)), max(1, int(tile.height * scale))),
                               Image.LANCZOS)
            sheet.alpha_composite(tile, (int(x), int(y + size * 0.08)))
            x += width * scale
        else:
            face = _load(font, size)
            draw.text((x, y), chunk, font=face, fill=fill)
            x += face.getlength(chunk)


def _fit(text: str, max_width: int, size: int, bold: bool = True, smallest: int = 34) -> int:
    """Return the largest size, at most `size`, at which the text fits on one line."""
    while size > smallest and text_width(text, size, bold) > max_width:
        size -= 4
    return size


def _shorten(text: str, size: int, bold: bool, max_width: int) -> str:
    if text_width(text, size, bold) <= max_width:
        return text
    while len(text) > 1 and text_width(text + "\u2026", size, bold) > max_width:
        text = text[:-1]
    return text.rstrip() + "\u2026"


def _wrap(text: str, size: int, bold: bool, max_width: int) -> list[str]:
    lines: list[str] = []
    line = ""
    for word in text.split():
        trial = f"{line} {word}".strip()
        if line and text_width(trial, size, bold) > max_width:
            lines.append(line)
            line = word
        else:
            line = trial
    if line:
        lines.append(line)
    return [_shorten(ln, size, bold, max_width) for ln in lines]


def _background(top, bottom) -> Image.Image:
    mask = Image.linear_gradient("L").resize((WIDTH, HEIGHT))
    image = Image.composite(Image.new("RGB", (WIDTH, HEIGHT), bottom),
                            Image.new("RGB", (WIDTH, HEIGHT), top), mask).convert("RGBA")
    glow = Image.new("RGBA", (WIDTH, HEIGHT), (0, 0, 0, 0))
    draw = ImageDraw.Draw(glow)
    draw.ellipse((560, -260, 1340, 520), fill=(255, 255, 255, 22))
    draw.ellipse((-320, 1280, 420, 2020), fill=(255, 255, 255, 14))
    draw.ellipse((700, 1500, 1200, 2000), fill=(255, 255, 255, 10))
    return Image.alpha_composite(image, glow)


def _draw_content(slide: dict, accent) -> Image.Image:
    """Draw the slide's text on a transparent sheet, to be centred on the card."""
    sheet = Image.new("RGBA", (WIDTH, 2600), (0, 0, 0, 0))
    draw = ImageDraw.Draw(sheet)
    white = (255, 255, 255, 255)
    soft = (255, 255, 255, 190)
    y = 0

    for line in _wrap(slide["title"], 74, True, INNER):
        draw_text(sheet, (MARGIN, y), line, 74, True, white)
        y += 90
    y += 50

    if slide.get("big"):
        big = slide["big"]
        if text_width(big, 150) > INNER and " " in big:
            longest = max(big.split(), key=lambda word: text_width(word, 150))
            size = _fit(longest, INNER, 150)
            for line in _wrap(big, size, True, INNER):
                draw_text(sheet, (MARGIN, y), line, size, True, accent)
                y += int(size * 1.12)
        else:
            size = _fit(big, INNER, 250)
            draw_text(sheet, (MARGIN, y), big, size, True, accent)
            y += int(size * 1.15)
        if slide.get("unit"):
            draw_text(sheet, (MARGIN, y), slide["unit"], 60, True, white)
            y += 84
        y += 50

    for text in slide.get("lines", []):
        for line in _wrap(text, 50, False, INNER):
            draw_text(sheet, (MARGIN, y), line, 50, False, soft)
            y += 66
        y += 18

    hours = slide.get("hours")
    if hours:
        y += 50
        chart_height = 330
        tallest = max(hours) or 1
        step = INNER / 24
        for hour, count in enumerate(hours):
            height = max(10, int(chart_height * count / tallest))
            x = MARGIN + hour * step
            colour = accent if hour == slide.get("peak") else (255, 255, 255, 80)
            draw.rounded_rectangle(
                (x + 4, y + chart_height - height, x + step - 4, y + chart_height),
                radius=9, fill=colour,
            )
        y += chart_height + 16
        for hour, name in ((0, "12 am"), (6, "6 am"), (12, "12 pm"), (18, "6 pm")):
            draw_text(sheet, (MARGIN + hour * step + 4, y), name, 34, False, soft)
        y += 50

    items = slide.get("items") or []
    if items:
        y += 30
        ranked = items[0].get("frac") is not None
        for index, item in enumerate(items, start=1):
            value_size = _fit(item["value"], INNER // 2, 58 if ranked else 54)
            value_width = text_width(item["value"], value_size)
            if ranked:
                draw_text(sheet, (MARGIN, y), f"{index}", 58, True, accent)
                left = MARGIN + 76
                label = _shorten(item["label"], 58, True, INNER - 76 - value_width - 40)
                draw_text(sheet, (left, y), label, 58, True, white)
                draw_text(sheet, (WIDTH - MARGIN - value_width, y), item["value"],
                          value_size, True, soft)
                y += 86
                bar = max(14, int((INNER - 76) * item["frac"]))
                draw.rounded_rectangle((left, y, left + INNER - 76, y + 14), radius=7,
                                       fill=(255, 255, 255, 40))
                draw.rounded_rectangle((left, y, left + bar, y + 14), radius=7, fill=accent)
                y += 64
            else:
                draw_text(sheet, (MARGIN, y + 8), item["label"], 46, False, soft)
                draw_text(sheet, (WIDTH - MARGIN - value_width, y), item["value"],
                          value_size, True, white)
                y += 84
                draw.line((MARGIN, y, WIDTH - MARGIN, y), fill=(255, 255, 255, 50), width=2)
                y += 34
    if slide.get("note"):
        draw_text(sheet, (MARGIN, y + 6), slide["note"], 44, False, soft)
    return sheet


def render_card(slide: dict) -> Image.Image:
    top, bottom, accent = THEMES.get(slide["key"], DEFAULT_THEME)
    card = _background(top, bottom)

    draw_text(card, (MARGIN, 130), slide["eyebrow"].upper(), 38, True, accent + (255,))
    draw_text(card, (MARGIN, HEIGHT - 150), "webwrapped", 38, True, (255, 255, 255, 255))
    draw_text(card, (MARGIN, HEIGHT - 100), slide["footer"], 34, False, (255, 255, 255, 170))

    sheet = _draw_content(slide, accent + (255,))
    box = sheet.getbbox()
    if box:
        content = sheet.crop((0, box[1], WIDTH, box[3]))
        space_top, space_bottom = 230, HEIGHT - 210
        free = space_bottom - space_top - content.height
        offset = space_top + max(0, int(free * 0.42))
        card.alpha_composite(content, (0, offset))
    return card.convert("RGB")


def save_cards(slides: list[dict], folder: Path) -> list[Path]:
    """Write one PNG per slide into `folder` and return the paths."""
    folder.mkdir(parents=True, exist_ok=True)
    paths = []
    for number, slide in enumerate(slides, start=1):
        path = folder / f"{number:02d}-{slide['key']}.png"
        render_card(slide).save(path, optimize=True)
        paths.append(path)
    return paths
