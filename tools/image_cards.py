#!/usr/bin/env python3
"""Image cards over a talking-head clip (the "Oren John" move).

A portrait card with rounded corners and a white border slides up from below
the frame into the left third (about 5 frames, ease-out; the image inside
settles from a small zoom). On the same curve the shot punches in and anchors
left, so the speaker moves right and the card has room. "entry": "pop" gives
the rev1 pop-in with a hard punch-in instead. Inside one card window the image can swap
on each named word (hard cuts). The card leaves on a hard cut.

usage: python3 tools/image_cards.py SPEC.json OUT.mp4

SPEC = {
  "src": "clip.mov", "start": 491.9, "dur": 24.5,      # seconds in src
  "zoom": 1.25, "oy": 55,                               # punch-in while a card shows
  "card": {"x": 48, "y": 250, "w": 400, "h": 533, "border": 7, "radius": 30},
  "cards": [ {"t0": 2.9, "t1": 6.2, "images": [[2.9, "a.jpg"]]},
             {"t0": 14.6, "t1": 21.2, "images": [[14.6, "b.jpg"], [16.3, "c.jpg"]]} ]
}
Times in "cards" are seconds from the clip start.
"""
import json, subprocess, sys
import numpy as np
from PIL import Image, ImageDraw, ImageFilter

spec = json.load(open(sys.argv[1]))
out = sys.argv[2]
src, start, dur = spec["src"], spec["start"], spec["dur"]
S = 1080
k, oy = spec.get("zoom", 1.25), spec.get("oy", 0)
C = spec["card"]
fps_s = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                        "stream=r_frame_rate", "-of", "csv=p=0", src],
                       capture_output=True, text=True).stdout.strip()
num, den = map(int, fps_s.split("/"))
fps = num / den


def make_card(path, z=1.0):
    """Cover-crop the image into the card (z > 1 zooms the image inside), white border, rounded corners, soft shadow."""
    w, h, b, r = C["w"], C["h"], C["border"], C["radius"]
    im = Image.open(path).convert("RGB")
    iw, ih = w - 2 * b, h - 2 * b
    s = max(iw / im.width, ih / im.height) * z
    im = im.resize((round(im.width * s), round(im.height * s)), Image.LANCZOS)
    l, t = (im.width - iw) // 2, (im.height - ih) // 2
    im = im.crop((l, t, l + iw, t + ih))
    pad = 40
    card = Image.new("RGBA", (w + 2 * pad, h + 2 * pad), (0, 0, 0, 0))
    sh = Image.new("L", card.size, 0)
    ImageDraw.Draw(sh).rounded_rectangle((pad, pad + 10, pad + w, pad + h + 10), r, fill=110)
    sh = sh.filter(ImageFilter.GaussianBlur(16))
    card.paste((0, 0, 0, 255), (0, 0), sh)
    frame = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    m = Image.new("L", (w, h), 0)
    ImageDraw.Draw(m).rounded_rectangle((0, 0, w - 1, h - 1), r, fill=255)
    frame.paste((255, 255, 255, 255), (0, 0), m)
    mi = Image.new("L", (iw, ih), 0)
    ImageDraw.Draw(mi).rounded_rectangle((0, 0, iw - 1, ih - 1), max(r - b, 4), fill=255)
    frame.paste(im, (b, b), mi)
    card.alpha_composite(frame, (pad, pad))
    return card, pad


ENTRY = spec.get("entry", "slide")          # slide (Oren) or pop (rev1)
SLIDE = spec.get("slide_s", 0.22)           # entry length; Oren: about 5 frames
INNER = spec.get("inner_zoom", 1.08)        # the image settles from this zoom inside the card

cards = []
for c in spec["cards"]:
    imgs = [(t, p, *make_card(p)) for t, p in c["images"]]
    cards.append((c["t0"], c["t1"], imgs))


def ease_back(u):  # overshoot then settle
    u = min(max(u, 0), 1)
    c1 = 1.70158
    return 1 + (c1 + 1) * (u - 1) ** 3 + c1 * (u - 1) ** 2


def ease_out(u):   # fast start, soft landing
    u = min(max(u, 0), 1)
    return 1 - (1 - u) ** 3


rd = subprocess.Popen(["ffmpeg", "-v", "error", "-ss", str(start), "-t", str(dur), "-i", src,
                       "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], stdout=subprocess.PIPE)
wr = subprocess.Popen(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24",
                       "-s", f"{S}x{S}", "-r", fps_s, "-i", "-",
                       "-ss", str(start), "-t", str(dur), "-i", src,
                       "-map", "0:v", "-map", "1:a", "-c:v", "libx264", "-crf", "17",
                       "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k", "-shortest", out],
                      stdin=subprocess.PIPE)
n = 0
while True:
    buf = rd.stdout.read(S * S * 3)
    if len(buf) < S * S * 3:
        break
    t = n / fps
    img = Image.frombuffer("RGB", (S, S), buf)
    on = next((c for c in cards if c[0] <= t < c[1]), None)
    if on:
        t0, _, imgs = on
        u = ease_out((t - t0) / SLIDE) if ENTRY == "slide" else 1.0
        kk = 1 + (k - 1) * u                     # the punch-in rides the same curve as the card
        big = img.resize((round(S * kk), round(S * kk)), Image.LANCZOS)
        yy = round(oy * u)
        img = big.crop((0, yy, S, yy + S)).convert("RGBA")
        cur = [x for x in imgs if x[0] <= t]
        ti, path, card, pad = cur[-1] if cur else imgs[0]
        if ENTRY == "slide":
            if u < 1 and ti == t0:
                card, pad = make_card(path, 1 + (INNER - 1) * (1 - u))
            cy = C["y"] - pad + round((S - C["y"] + 20) * (1 - u))   # from just below the frame
            img.alpha_composite(card, (C["x"] - pad, cy))
        else:
            uu = (t - t0) / 0.28
            sc = 0.9 + 0.1 * ease_back(uu)
            a = min(1.0, (t - t0) / 0.1)
            cw, ch = round(card.width * sc), round(card.height * sc)
            cc = card.resize((cw, ch), Image.LANCZOS)
            if a < 1:
                cc.putalpha(cc.getchannel("A").point(lambda v: int(v * a)))
            img.alpha_composite(cc, (C["x"] - pad + (card.width - cw) // 2, C["y"] - pad + (card.height - ch) // 2))
        img = img.convert("RGB")
    wr.stdin.write(img.tobytes())
    n += 1
wr.stdin.close()
wr.wait()
print(f"{n} frames, {n / fps:.2f} s -> {out}")
