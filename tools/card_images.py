#!/usr/bin/env python3
"""Pick better photos for the Oren image cards (Unsplash; Pexels paused new API keys in Dec 2026).

  python3 tools/card_images.py sheet SPEC.json OUT.html [--n 8] [--rows 1,6]
      For every image slot in SPEC.json, search Unsplash (portrait photos) and build a click sheet.
      Queries: an optional "queries" list in SPEC.json, one string per slot in time order
      (several searches for one slot: join them with " | "). Default: the image file name.
      "lib:people pitching" searches Cam's own footage library instead (free, local; clip_search.py);
      "lib[brazil-irex-2024,leon-2026]:..." limits it to those programs. Picks become a full-size video frame.
      "ov:QUERY" searches Openverse (Flickr, Wikimedia; Creative Commons, commercial use OK, no key, no Unsplash
      quota). Picks are saved with a credit line in img/credits.txt (CC BY needs one).
      The sheet hotlinks Unsplash thumbnails (as their API terms ask), so nothing is downloaded yet.
      Click ONE photo per row (green), then "Copy picks" and paste the line to Claude.

  python3 tools/card_images.py get SPEC.json "PICKS: 0=abc123, 1=def456" [OUT.json]
      OUT.json = the photo cache that `sheet` writes next to OUT.html (saves API calls; demo key = 50/hour).
      Downloads only the picked photos (1600 px) next to SPEC.json in img/ and writes them into SPEC.json.

Key: UNSPLASH_ACCESS_KEY in ~/.config/keys/.env (free demo key, 50 requests/hour: https://unsplash.com/developers).
"""
import csv, hashlib, html, json, os, re, subprocess, sys, tempfile, urllib.error, urllib.parse, urllib.request

LIB = os.path.expanduser("~/Claude-files/cam-footage-library")   # Cam's own footage (clip_search.py, free, local)

API = "https://api.unsplash.com"
ROWS = None                                    # sheet --rows: only these slots
LEFT = "?"                                     # API calls left this hour (from the last response)


def key():
    p = os.path.expanduser("~/.config/keys/.env")
    for ln in open(p):
        if ln.strip().startswith("UNSPLASH_ACCESS_KEY="):
            return ln.split("=", 1)[1].strip().strip('"').strip("'")
    raise SystemExit("UNSPLASH_ACCESS_KEY not found in ~/.config/keys/.env")


def call(path):
    req = urllib.request.Request(API + path, headers={"Authorization": "Client-ID " + key(), "Accept-Version": "v1", "User-Agent": "card-images/1.0"})
    with urllib.request.urlopen(req, timeout=30) as r:
        global LEFT
        LEFT = r.headers.get("X-Ratelimit-Remaining", LEFT)
        return json.load(r)


def search(q, n):
    search.last = call("/search/photos?" + urllib.parse.urlencode({"query": q, "per_page": n, "orientation": "portrait",
                                                                   "content_filter": "high"}))["results"]
    return search.last


def lib_search(q, n):
    """lib:QUERY or lib[prog1,prog2]:QUERY -> frames from Cam's footage library (no API calls)."""
    m = re.match(r"lib(?:\[([^\]]*)\])?:(.*)", q)
    progs, text = (m.group(1) or ""), m.group(2).strip()
    out = tempfile.mktemp(suffix=".csv")
    cmd = [os.path.join(LIB, ".venv-clip/bin/python"), os.path.join(LIB, "clip_search.py"), text, "--top", str(n), "--out", out]
    if progs:
        cmd += ["--programs", progs]
    subprocess.run(cmd, cwd=LIB, check=True, capture_output=True)
    rows = list(csv.DictReader(open(out)))
    os.remove(out)
    res = []
    for r in rows:
        pid = "L" + hashlib.md5(f"{r['path']}@{r['at_sec']}".encode()).hexdigest()[:10]
        res.append({"id": pid, "thumb": "file://" + urllib.parse.quote(r["frame"]), "by": f"{r['program']} / {r['file']}",
                    "alt": r["file"], "lib": os.path.join(os.path.expanduser("~"), r["path"]), "at": float(r["at_sec"])})
    return res


def ov_search(q, n):
    """ov:QUERY -> Openverse (Flickr, Wikimedia and others; Creative Commons, commercial use allowed; no key)."""
    url = "https://api.openverse.org/v1/images/?" + urllib.parse.urlencode(
        {"q": q[3:].strip(), "page_size": min(n, 20), "license_type": "commercial", "mature": "false"})
    req = urllib.request.Request(url, headers={"User-Agent": "card-images/1.0"})
    with urllib.request.urlopen(req, timeout=30) as r:
        res = json.load(r)["results"]
    out = []
    for x in res:
        if (x.get("height") or 0) < 600 and (x.get("width") or 0) < 600:   # too small for a 400 px card
            continue
        by = f'{x.get("creator") or "?"} ({x["license"].upper()} {x.get("license_version") or ""}, {x["source"]})'
        out.append({"id": "ov" + x["id"].replace("-", "")[:16], "thumb": x.get("thumbnail") or x["url"], "by": by,
                    "alt": x.get("title") or "", "ov": x["url"], "page": x.get("foreign_landing_url") or ""})
    return out


def slots(spec):
    out = []
    for ci, c in enumerate(spec["cards"]):
        for ii, (t, p) in enumerate(c["images"]):
            out.append({"card": ci, "img": ii, "t": t, "path": p})
    qs = spec.get("queries", [])
    for i, s in enumerate(out):
        s["q"] = qs[i] if i < len(qs) else os.path.splitext(os.path.basename(s["path"]))[0]
    return out


def sheet(spec_path, out, n):
    spec = json.load(open(spec_path))
    rows, cache = [], {}
    for i, s in enumerate(slots(spec)):
        if ROWS and i not in ROWS:
            continue
        cells, seen = [], set()
        for q in s["q"].split("|"):
            q = q.strip()
            if q.startswith("ov:"):
                hits = ov_search(q, n)
                for h in hits:
                    cache[h["id"]] = {"ov": h["ov"], "by": h["by"], "page": h["page"]}
            elif q.startswith("lib"):
                hits = lib_search(q, n)
                for h in hits:
                    cache[h["id"]] = {"lib": h["lib"], "at": h["at"], "by": h["by"]}
            else:
                hits = [{"id": ph["id"], "thumb": ph["urls"]["small"], "by": ph["user"]["name"],
                         "alt": ph.get("alt_description") or ""} for ph in search(q, n)]
                for ph, h in zip(search.last, hits):
                    cache[h["id"]] = {"raw": ph["urls"]["raw"], "dl": ph["links"]["download_location"], "by": ph["user"]["name"]}
            for h in hits:
                if h["id"] in seen:
                    continue
                seen.add(h["id"])
                tag = " class=mine" if "lib" in h else ""
                cells.append(f'<div class=c data-slot={i} data-id={h["id"]} title="{html.escape(h["alt"])}">'
                             f'<img loading=lazy src="{h["thumb"]}"{tag}><small>{html.escape(h["by"])}</small></div>')
        rows.append(f'<h2>{i}. {s["t"]:.2f} s: <i>{html.escape(s["q"])}</i> '
                    f'<span class=cur>(now: {html.escape(os.path.basename(s["path"]))})</span></h2><div class=r>{"".join(cells)}</div>')
    page = """<!doctype html><meta charset=utf-8><title>Card images</title><style>
body{font:14px -apple-system,sans-serif;background:#151515;color:#eee;margin:0;padding:70px 20px 40px}
#bar{position:fixed;top:0;left:0;right:0;background:#000;padding:12px 20px;display:flex;gap:16px;align-items:center;z-index:9}
button{font-size:14px;padding:6px 14px}h2{font-size:16px;margin:26px 0 8px}.cur{color:#888;font-weight:normal}
.r{display:flex;gap:10px;overflow-x:auto;padding-bottom:6px}.c{flex:0 0 auto;width:170px;cursor:pointer;border:4px solid transparent;border-radius:8px}
.c img{width:100%;height:227px;object-fit:cover;border-radius:4px;display:block}.c img.mine{outline:3px solid #f80}.c small{color:#999}.c.y{border-color:#2ecc40}
</style><div id=bar><b>Click ONE photo per row (green). Click again to undo. Orange edge = your own footage.</b><span id=n></span>
<button onclick=cp()>Copy picks</button><span id=msg></span></div>ROWS<script>
const K='card-picks-'+location.pathname,P=JSON.parse(localStorage[K]||'{}');
function upd(){document.querySelectorAll('.c').forEach(c=>c.classList.toggle('y',P[c.dataset.slot]==c.dataset.id));
n.textContent=Object.keys(P).length+' of NROWS picked';localStorage[K]=JSON.stringify(P)}
document.querySelectorAll('.c').forEach(c=>c.onclick=()=>{const s=c.dataset.slot;P[s]==c.dataset.id?delete P[s]:P[s]=c.dataset.id;upd()});
function cp(){navigator.clipboard.writeText('PICKS: '+Object.entries(P).map(([s,i])=>s+'='+i).join(', ')).then(()=>msg.textContent='Copied. Paste it to Claude.')}
upd()</script><p style="color:#777">Photos from <a style="color:#aaa" href="https://unsplash.com">Unsplash</a>.</p>"""
    open(out, "w").write(page.replace("NROWS", str(len(rows))).replace("ROWS", "".join(rows)))
    json.dump(cache, open(os.path.splitext(out)[0] + ".json", "w"))   # used by get: saves API calls
    print(f"{len(rows)} slots -> {out}  ({LEFT} API calls left this hour)")


def get(spec_path, picks, cache_path=None):
    spec = json.load(open(spec_path))
    cache = json.load(open(cache_path)) if cache_path and os.path.exists(cache_path) else {}
    sl = slots(spec)
    d = os.path.join(os.path.dirname(os.path.abspath(spec_path)), "img")
    os.makedirs(d, exist_ok=True)
    pend_path = os.path.expanduser("~/.config/keys/unsplash-pending.json")   # download reports not sent yet (rate limit)
    pending = json.load(open(pend_path)) if os.path.exists(pend_path) else []
    for s, pid in re.findall(r"(\d+)=([\w-]+)", picks):
        s = sl[int(s)]
        ph = cache.get(pid)
        if ph and "lib" in ph:                            # Cam's own footage: full-size frame, no API
            dst = os.path.join(d, f"lib-{pid}.jpg")
            if os.path.splitext(ph["lib"])[1].lower() in (".jpg", ".jpeg", ".png", ".heic"):   # still photo (ffmpeg -ss fails)
                subprocess.run(["sips", "-s", "format", "jpeg", "-Z", "1600", ph["lib"], "--out", dst], check=True, capture_output=True)
            else:
                subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", str(ph["at"]), "-i", ph["lib"], "-frames:v", "1",
                                "-q:v", "2", dst], check=True)
            spec["cards"][s["card"]]["images"][s["img"]][1] = dst
            print(f"slot {sl.index(s)} -> {dst} ({ph['by']})")
            continue
        if ph and "ov" in ph:                             # Openverse: CC photo, keep the credit line
            dst = os.path.join(d, f"{pid}.jpg")
            req = urllib.request.Request(ph["ov"], headers={"User-Agent": "card-images/1.0"})
            with urllib.request.urlopen(req, timeout=60) as r, open(dst + ".tmp", "wb") as f:
                f.write(r.read())
            subprocess.run(["sips", "-s", "format", "jpeg", "-Z", "1600", dst + ".tmp", "--out", dst], check=True, capture_output=True)
            os.remove(dst + ".tmp")
            with open(os.path.join(d, "credits.txt"), "a") as f:
                f.write(f"{os.path.basename(dst)}: {ph['by']} {ph['page']}\n")
            spec["cards"][s["card"]]["images"][s["img"]][1] = dst
            print(f"slot {sl.index(s)} -> {dst} ({ph['by']})")
            continue
        if not ph:
            p = call(f"/photos/{pid}")
            ph = {"raw": p["urls"]["raw"], "dl": p["links"]["download_location"], "by": p["user"]["name"]}
        u = urllib.parse.urlparse(ph["dl"])
        pending.append(u.path + "?" + u.query)         # Unsplash API terms: report the download (sent below)
        dst = os.path.join(d, f"unsplash-{pid}.jpg")
        req = urllib.request.Request(ph["raw"] + "&w=1600&q=85&fm=jpg", headers={"User-Agent": "card-images/1.0"})
        with urllib.request.urlopen(req, timeout=60) as r, open(dst, "wb") as f:
            f.write(r.read())
        spec["cards"][s["card"]]["images"][s["img"]][1] = dst
        print(f"slot {sl.index(s)} -> {dst} ({ph['by']})")
    json.dump(spec, open(spec_path, "w"), indent=1)
    left = []
    for path in pending:
        try:
            call(path)
        except urllib.error.HTTPError as e:
            if e.code not in (403, 429):
                raise
            left.append(path)
    json.dump(left, open(pend_path, "w"))
    if left:
        print(f"{len(left)} Unsplash download reports wait for the rate limit; the next `get` sends them")
    print(f"({LEFT} API calls left this hour)")


if __name__ == "__main__":
    a = sys.argv[1:]
    if not a or a[0] not in ("sheet", "get"):
        raise SystemExit(__doc__)
    if a[0] == "sheet":
        n = int(a[a.index("--n") + 1]) if "--n" in a else 8
        if "--rows" in a:                          # remake only some rows, e.g. --rows 1,6
            ROWS = {int(x) for x in a[a.index("--rows") + 1].split(",")}
        sheet(a[1], a[2], n)
    else:
        get(a[1], a[2], a[3] if len(a) > 3 else None)
