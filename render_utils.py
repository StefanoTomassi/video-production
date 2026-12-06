"""Rendering grafico per il video dimostrativo di HIVE.

Genera cartelli di apertura e chiusura, miniatura YouTube e sovrimpressioni
testuali in stile scuro tecnico. Richiede Pillow:

    pip install -r requirements.txt
"""
from __future__ import annotations

from pathlib import Path

try:
    from PIL import Image, ImageDraw, ImageFont
except ImportError as exc:  # pragma: no cover
    raise SystemExit(
        "Pillow non e' installato. Eseguire: pip install -r requirements.txt"
    ) from exc


def find_font(candidates, size: int):
    """Restituisce il primo font TrueType utilizzabile tra i candidati."""
    for path in candidates:
        try:
            return ImageFont.truetype(path, size)
        except OSError:
            continue
    # Fallback: font DejaVu incluso con matplotlib, se presente.
    try:
        import matplotlib

        dejavu = Path(matplotlib.get_data_path()) / "fonts" / "ttf" / "DejaVuSans.ttf"
        return ImageFont.truetype(str(dejavu), size)
    except Exception:
        pass
    # Fallback: percorsi comuni su Linux.
    for path in (
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    ):
        try:
            return ImageFont.truetype(path, size)
        except OSError:
            continue
    raise SystemExit(f"Nessun font utilizzabile tra: {candidates}")


def _wrap(draw, text, font, max_width):
    words = text.split()
    lines, current = [], ""
    for word in words:
        candidate = (current + " " + word).strip()
        if not current or draw.textlength(candidate, font=font) <= max_width:
            current = candidate
        else:
            lines.append(current)
            current = word
    if current:
        lines.append(current)
    return lines


def _gradient(size, top, bottom):
    """Sfumatura verticale dal colore top al colore bottom."""
    w, h = size
    column = Image.new("RGB", (1, h))
    for y in range(h):
        t = y / max(h - 1, 1)
        column.putpixel(
            (0, y),
            tuple(int(a + (b - a) * t) for a, b in zip(top, bottom)),
        )
    return column.resize((w, h))


def _grid(size, style):
    """Griglia tecnica tenue sopra uno sfondo trasparente."""
    w, h = size
    layer = Image.new("RGBA", size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer)
    step = 90
    alpha = int(style.get("grid_alpha", 14))
    color = tuple(style["fg"]) + (alpha,)
    for x in range(0, w, step):
        draw.line([(x, 0), (x, h)], fill=color, width=1)
    for y in range(0, h, step):
        draw.line([(0, y), (w, y)], fill=color, width=1)
    return layer


def render_card(path, card, style, size=(1920, 1080)):
    """Cartello a schermo intero: titolo, sottotitolo, riga accento, footer."""
    w, h = size
    img = _gradient(size, style["bg_top"], style["bg_bottom"]).convert("RGBA")
    img.alpha_composite(_grid(size, style))
    draw = ImageDraw.Draw(img)

    ratio = style.get("card", {})
    title_size = max(24, int(w * ratio.get("title_font_ratio", 0.050)))
    sub_size = max(14, int(w * ratio.get("subtitle_font_ratio", 0.026)))
    foot_size = max(12, int(w * ratio.get("footer_font_ratio", 0.018)))

    title_font = find_font(style["font_candidates"], title_size)
    sub_font = find_font(style["font_candidates"], sub_size)
    foot_font = find_font(style["font_candidates"], foot_size)

    title_lines = _wrap(draw, card["title"], title_font, int(w * 0.82))
    sub_lines = _wrap(draw, card.get("subtitle", ""), sub_font, int(w * 0.72))
    title_h = len(title_lines) * int(title_size * 1.15)
    sub_h = len(sub_lines) * int(sub_size * 1.3)
    gap1, gap2, gap3 = int(h * 0.030), int(h * 0.018), int(h * 0.055)
    block = title_h + gap1 + 6 + gap2 + sub_h
    y = int(h * 0.46) - block // 2
    cx = w // 2

    fg = tuple(style["fg"])
    muted = tuple(style.get("muted", [150, 160, 175]))
    accent = tuple(style["accent"])

    for line in title_lines:
        lw = draw.textlength(line, font=title_font)
        draw.text(((cx - lw / 2), y), line, font=title_font, fill=fg)
        y += int(title_size * 1.15)

    y += gap1
    bar_w = int(w * 0.085)
    draw.rounded_rectangle(
        [(cx - bar_w / 2, y), (cx + bar_w / 2, y + 6)], radius=3, fill=accent
    )
    y += 6 + gap2

    for line in sub_lines:
        lw = draw.textlength(line, font=sub_font)
        draw.text(((cx - lw / 2), y), line, font=sub_font, fill=fg)
        y += int(sub_size * 1.3)

    footer = card.get("footer", "")
    if footer:
        fy = h - int(h * 0.085)
        flines = _wrap(draw, footer, foot_font, int(w * 0.8))
        for line in flines:
            lw = draw.textlength(line, font=foot_font)
            draw.text(((cx - lw / 2), fy), line, font=foot_font, fill=muted)
            fy += int(foot_size * 1.35)

    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    img.convert("RGB").save(path, "PNG")
    return size


def render_overlay(path, text, style):
    """Pannello testuale in basso a sinistra, con barra accento e sfondo semitrasparente.

    Le dissolvenze del pannello sono gestite da ffmpeg (fade alpha), non dal PNG.
    """
    cfg = style["overlay"]
    font_size = int(cfg["font_size"])
    font = find_font(style["font_candidates"], font_size)
    probe = ImageDraw.Draw(Image.new("RGB", (8, 8)))
    lines = _wrap(probe, text, font, int(cfg["max_text_width"]))
    line_h = int(font_size * 1.32)
    text_w = max(probe.textlength(line, font=font) for line in lines)
    text_h = line_h * len(lines)

    pad = int(font_size * 0.48)
    bar_w = max(6, font_size // 7)
    bar_gap = int(font_size * 0.45)
    panel_w = pad + bar_w + bar_gap + int(text_w) + pad
    panel_h = text_h + 2 * pad
    radius = int(font_size * 0.30)
    panel_alpha = int(cfg.get("panel_alpha", 205))
    panel_bg = (8, 12, 18, panel_alpha)
    fg = tuple(style["fg"]) + (255,)
    accent = tuple(style["accent"]) + (255,)

    img = Image.new("RGBA", (panel_w, panel_h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    draw.rounded_rectangle([(0, 0), (panel_w - 1, panel_h - 1)], radius=radius, fill=panel_bg)
    draw.rounded_rectangle(
        [(pad, pad), (pad + bar_w, panel_h - pad - 1)], radius=max(3, bar_w // 2), fill=accent
    )
    x = pad + bar_w + bar_gap
    y = pad
    for line in lines:
        draw.text((x, y), line, font=font, fill=fg)
        y += line_h

    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    img.save(path, "PNG")
    return (panel_w, panel_h)


def render_thumbnail(path, thumb, style, size=(1280, 720)):
    """Miniatura YouTube 1280x720 con lo stesso stile dei cartelli."""
    return render_card(path, thumb, style, size=size)
