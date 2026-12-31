"""Builds the commercials list from Internet Archive collections of individually cut TV spots.

Writes commercials/commercials.json (what the app reads) and commercials/downloads.tsv
(address <tab> file path, used by tools/fetch-commercials.sh on the home server). Downloads nothing itself.
To add a collection, add its Internet Archive identifier to SOURCES and run this again.
"""
import hashlib, json, os, re, sys, urllib.parse, urllib.request

# identifier -> year used when a file name has no year in it (None: unknown, treated as the 80s)
SOURCES = {
    "1989wrgbbigmoneymoviepromo": 1989,
    "1989VariousCommercialsFull": 1989,
    "commercialpack1": None,
    "1993variouscommercials": 1993,
    "1994variouscommercials": 1994,
    "earlyjan1995commercials": 1995,
    "1996VariousCommercials": 1996,
    "1997variouscommercials": 1997,
    "1998variouscommercials": 1998,
    "1999variouscommercials": 1999,
    "2000VariousCommercials": 2000,
    "2001VariousCommercials": 2001,
    "2002variouscommercials": 2002,
    "2003variouscomercials": 2003,
    "2005variouscommercials": 2005,
}
DECADES = ("80s", "90s", "00s")
MIN_SECONDS, MAX_SECONDS = 10, 125
SKIP = re.compile(r"\b(dup|credits|clip|intro|outro)\b", re.I)

def year_of(name, fallback):
    """The year a spot aired: the year its name starts with, else the collection's year."""
    m = re.match(r"\s*(19[89]\d|200\d)\b", name)
    return int(m.group(1)) if m else fallback

def decade_of(year):
    if year is None or year < 1990: return "80s"
    return "90s" if year < 2000 else "00s"

def main():
    here = os.path.dirname(os.path.abspath(__file__))
    out = os.path.join(here, "..", "commercials")
    items, downloads = [], []
    for ident, fallback in SOURCES.items():
        with urllib.request.urlopen(f"https://archive.org/metadata/{ident}", timeout=60) as r:
            meta = json.load(r)
        best = {}
        for f in meta.get("files", []):
            name = f["name"]
            if not name.lower().endswith(".mp4") or f.get("format") not in ("h.264", "h.264 IA"): continue
            try: length = float(f.get("length", 0))
            except ValueError: continue
            if not (MIN_SECONDS <= length <= MAX_SECONDS): continue
            base = re.sub(r"(\.ia)?\.mp4$", "", name, flags=re.I)
            title = os.path.basename(base)
            if SKIP.search(title): continue
            size = int(f.get("size", 0))
            if base not in best or size < best[base][0]: best[base] = (size, name, length, title)
        for base, (size, name, length, title) in sorted(best.items()):
            year = year_of(title, fallback)
            decade = decade_of(year)
            key = hashlib.sha1(f"{ident}/{name}".encode()).hexdigest()[:12]
            path = f"{decade}/{key}.mp4"
            items.append({"id": key, "file": path, "duration": round(length, 1), "decade": decade,
                          "year": year, "title": title, "source": ident})
            downloads.append((f"https://archive.org/download/{ident}/{urllib.parse.quote(name)}", path, size))
        print(ident, len(best), "spots", file=sys.stderr)
    with open(os.path.join(out, "commercials.json"), "w", encoding="utf-8", newline="\n") as fh:
        json.dump({"commercials": items}, fh, ensure_ascii=False, indent=0)
    with open(os.path.join(out, "downloads.tsv"), "w", encoding="utf-8", newline="\n") as fh:
        for url, path, _ in downloads: fh.write(f"{url}\t{path}\n")
    for d in DECADES:
        sel = [i for i in items if i["decade"] == d]
        print(d, len(sel), "spots,", round(sum(i["duration"] for i in sel) / 3600, 1), "hours", file=sys.stderr)
    print("total download:", round(sum(s for _, _, s in downloads) / 1e9, 2), "GB", file=sys.stderr)

main()
