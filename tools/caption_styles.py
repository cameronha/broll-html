#!/usr/bin/env python3
"""Compare subtitle styles on one clip. Renders one MP4 per style, plus a 2x2 grid.

usage: python3 tools/caption_styles.py WORDS.srt IN.mp4 OUTDIR [style ...]
WORDS.srt = whisper-cli -osrt -ml 1 on IN's audio. Phrase splitting is borrowed from captions.py.

styles:
  oren    one phrase, white bold, soft dark shadow, low in the frame (over the image card)
  karaoke the same, and the word being spoken turns orange
  box     the phrase in white on a navy rounded box, low in the frame
  punch   1 to 3 words at a time, large, centered low, each chunk pops in
"""
import os, subprocess, sys
from PIL import Image, ImageDraw, ImageFilter, ImageFont

HERE = os.path.dirname(os.path.abspath(__file__))
_src = open(os.path.join(HERE, "captions.py")).read().rsplit("main()", 1)[0]
cap = {}
exec(_src, cap)
cap["MAXC"] = 28                                   # Oren's lines run longer than Cam's top-strip captions

S = 1080
BOLD = "/Library/Fonts/LibreFranklin-Bold.ttf"
BLACK = "/Library/Fonts/LibreFranklin-ExtraBold.ttf"
NAVY, ORANGE, WHITE = (24, 42, 70, 255), (255, 86, 0, 255), (255, 255, 255, 255)
BASE_Y = 880                                       # baseline area for the low styles


def shadowed(layer, draw_fn, blur=6, alpha=170, off=(0, 3)):
    """Draw text into a mask, blur it for a soft shadow, then draw the text on top."""
    sh = Image.new("RGBA", layer.size, (0, 0, 0, 0))
    draw_fn(ImageDraw.Draw(sh), lambda c: (0, 0, 0, alpha), off)
    sh = sh.filter(ImageFilter.GaussianBlur(blur))
    layer.alpha_composite(sh)
    draw_fn(ImageDraw.Draw(layer), lambda c: c, (0, 0))


def line_words(ws, t0, t1):
    return [w for w in ws if w[0] >= t0 - 0.05 and w[0] < t1]


def render_oren(t, ph, ws, karaoke=False):
    layer = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    cur = next((p for p in ph if p[0] <= t < p[1]), None)
    if not cur:
        return layer
    f = ImageFont.truetype(BOLD, 50)
    words = cur[2].split(" ")
    spoken = [w for w in line_words(ws, cur[0], cur[1])]
    active = sum(1 for w in spoken if w[0] <= t) - 1
    sp = f.getlength(" ")
    widths = [f.getlength(w) for w in words]
    x = (S - (sum(widths) + sp * (len(words) - 1))) / 2

    def draw(d, col, off):
        xx = x
        for i, w in enumerate(words):
            c = ORANGE if (karaoke and i == active) else WHITE
            d.text((xx + off[0], BASE_Y + off[1]), w, font=f, fill=col(c), anchor="ls")
            xx += widths[i] + sp
    shadowed(layer, draw)
    return layer


SFNS = "/System/Library/Fonts/SFNS.ttf"


def sf(size, weight="Bold"):
    f = ImageFont.truetype(SFNS, size)
    try:
        f.set_variation_by_name(weight)
    except Exception:
        pass
    return f


def tight(d, xy, text, f, fill, track, **kw):
    """Draw text with negative tracking; keeps the font's kerning inside each prefix."""
    x, y = xy
    n = 0                                          # tracking only between letters, never around a space
    for i, ch in enumerate(text):
        if i and text[i - 1] != " " and ch != " ":
            n += 1
        d.text((x + f.getlength(text[:i]) - track * n, y), ch, font=f, fill=fill, anchor="ls", **kw)


def render_oren2(t, ph, ws):
    """Oren's real look: heavy SF, tight tracking, white, thin black edge + hard black shadow down-right."""
    layer = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    cur = next((p for p in ph if p[0] <= t < p[1]), None)
    if not cur:
        return layer
    f = sf(66)
    track = 66 * 0.035
    text = cur[2]
    w = f.getlength(text) - track * sum(1 for i in range(1, len(text)) if text[i] != " " and text[i - 1] != " ")
    x, y = (S - w) / 2, 905
    sh = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(sh)
    for k in range(0, 7):                         # solid extrusion from the letter to (4, 6)
        tight(d, (x + k * 4 / 6, y + k), text, f, (0, 0, 0, 255), track, stroke_width=3, stroke_fill=(0, 0, 0, 255))
    sh = sh.filter(ImageFilter.GaussianBlur(0.8))
    layer.alpha_composite(sh)
    tight(ImageDraw.Draw(layer), (x, y), text, f, WHITE, track)
    return layer


def render_box(t, ph, ws):
    layer = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    cur = next((p for p in ph if p[0] <= t < p[1]), None)
    if not cur:
        return layer
    f = ImageFont.truetype(BOLD, 44)
    w = f.getlength(cur[2])
    px, py = 26, 16
    x0, y1 = (S - w) / 2 - px, BASE_Y + py + 4
    y0 = BASE_Y - 44 - py + 6
    d = ImageDraw.Draw(layer)
    d.rounded_rectangle((x0, y0, x0 + w + 2 * px, y1), 14, fill=NAVY)
    d.text((S / 2, BASE_Y), cur[2], font=f, fill=WHITE, anchor="ms")
    return layer


def punch_chunks(ws):
    """1 to 3 words per chunk; break at punctuation, a pause, or 14 characters."""
    out, cur = [], []
    weak = {"a", "an", "the", "to", "with", "of", "and", "but", "or", "is", "in", "on", "at", "for",
            "that", "this", "your", "my", "it", "it's", "be", "so", "what", "from", "much"}
    for s, e, w in ws:
        hard = cur and (cur[-1][2][-1] in ".,?!" or s - cur[-1][1] > 0.45)
        soft = cur and (len(cur) == 3 or len(" ".join(x[2] for x in cur + [(s, e, w)])) > 16)
        if hard or soft:
            carry = []
            while soft and not hard and len(cur) > 1 and cur[-1][2].lower() in weak:
                carry.insert(0, cur.pop())     # never end a chunk on "with", "an", "the"...
            out.append(cur); cur = carry
        cur.append((s, e, w))
    out.append(cur)
    merged = []                                    # a lone word joins the next chunk when it fits
    for c in out:
        if merged and len(merged[-1]) == 1 and merged[-1][0][2][-1] not in ".,?!" \
                and c[0][0] - merged[-1][-1][1] <= 0.45 and len(" ".join(x[2] for x in merged[-1] + c)) <= 16:
            merged[-1] = merged[-1] + c
        else:
            merged.append(c)
    out = merged
    res = []
    for i, c in enumerate(out):
        end = out[i + 1][0][0] if i + 1 < len(out) and out[i + 1][0][0] - c[-1][1] < 0.6 else c[-1][1] + 0.25
        res.append((c[0][0], end, " ".join(x[2] for x in c).rstrip(".,").upper()))
    return res


def render_punch(t, chunks):
    layer = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    cur = next((p for p in chunks if p[0] <= t < p[1]), None)
    if not cur:
        return layer
    u = min(1, (t - cur[0]) / 0.12)
    size = int(78 * (0.85 + 0.15 * u))
    f = ImageFont.truetype(BLACK, size)

    def draw(d, col, off):
        d.text((S / 2 + off[0], 860 + off[1]), cur[2], font=f, fill=col(WHITE), anchor="ms",
               stroke_width=5, stroke_fill=col(NAVY))
    shadowed(layer, draw, blur=8, alpha=150, off=(0, 5))
    return layer


def main():
    srt, vin, od = sys.argv[1:4]
    styles = sys.argv[4:] or ["oren", "karaoke", "box", "punch"]
    os.makedirs(od, exist_ok=True)
    ws = [w for w in cap["words"](srt) if not w[2].startswith("[")]
    ph = cap["phrases"](ws)
    chunks = punch_chunks(ws)
    fps_s = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                            "stream=r_frame_rate", "-of", "csv=p=0", vin], capture_output=True, text=True).stdout.strip()
    a, b = map(int, fps_s.split("/"))
    fps = a / b
    rd = subprocess.Popen(["ffmpeg", "-v", "error", "-i", vin, "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
                          stdout=subprocess.PIPE)
    outs = {}
    for st in styles:
        outs[st] = subprocess.Popen(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24",
                                     "-s", f"{S}x{S}", "-r", fps_s, "-i", "-", "-i", vin, "-map", "0:v", "-map", "1:a",
                                     "-c:v", "libx264", "-crf", "18", "-pix_fmt", "yuv420p", "-c:a", "copy",
                                     "-shortest", os.path.join(od, f"subs-{st}.mp4")], stdin=subprocess.PIPE)
    n = 0
    while True:
        buf = rd.stdout.read(S * S * 3)
        if len(buf) < S * S * 3:
            break
        t = n / fps
        base = Image.frombuffer("RGB", (S, S), buf).convert("RGBA")
        for st in styles:
            if st == "oren2":
                lay = render_oren2(t, ph, ws)
            elif st == "oren":
                lay = render_oren(t, ph, ws)
            elif st == "karaoke":
                lay = render_oren(t, ph, ws, karaoke=True)
            elif st == "box":
                lay = render_box(t, ph, ws)
            else:
                lay = render_punch(t, chunks)
            outs[st].stdin.write(Image.alpha_composite(base, lay).convert("RGB").tobytes())
        n += 1
    for p in outs.values():
        p.stdin.close(); p.wait()
    if len(styles) == 4:
        fs = [os.path.join(od, f"subs-{st}.mp4") for st in styles]
        subprocess.run(["ffmpeg", "-v", "error", "-y", *sum([["-i", f] for f in fs], []), "-filter_complex",
                        "[0:v]scale=540:540[a];[1:v]scale=540:540[b];[2:v]scale=540:540[c];[3:v]scale=540:540[d];"
                        "[a][b]hstack[top];[c][d]hstack[bot];[top][bot]vstack[v]",
                        "-map", "[v]", "-map", "0:a", "-c:v", "libx264", "-crf", "18", "-pix_fmt", "yuv420p",
                        "-c:a", "copy", os.path.join(od, "subs-compare.mp4")], check=True)
    print(f"{n} frames -> {od}")


if __name__ == "__main__":
    main()
