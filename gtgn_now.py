"""NOAA Graphical Turbulence Guidance Nowcast (GTGN) for the "right now" turbulence.

GTGN takes a 1 to 2 hour GTG forecast and corrects it with pilot reports,
automated aircraft sensors, radar, lightning and surface observations. NCEP
posts a new file every 15 minutes, 2 to 4 minutes after its valid time. Each is
about 33 MB, so this script shrinks the newest one exactly the way
gtg_profile.py shrinks the forecast (same boxes, percentile, levels and
categories), writes site/gtgn.json (about 20 KB gzipped) and keeps nothing else.

It runs as its own workflow step, after the pilot reports are already written,
with a time limit and with failures ignored, so it can never hold them up.
If there's nothing recent enough to call "now", no file is published and the
page falls back to the GTG forecast.
"""
import gzip, json, re, sys, time, urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

from gtg_profile import (AGG, CAT_NAMES, CATS, D, LAT0, LAT1, LEVEL_STEP_FT, LON0, LON1, TOP_FT, UA,
                         Shrinker, _get, categories, nearest_level)

NOMADS = "https://nomads.ncep.noaa.gov/pub/data/nccf/com/gtgn/prod/"
LIVE = "https://dtrnr001.github.io/turbulence-map/gtgn.json"
MAX_AGE = timedelta(minutes=60)  # older than this isn't "now" (the page applies the same limit, GTGN_MAX_MIN)
FMT = "%Y-%m-%dT%H:%MZ"


def _parse(valid):
    return datetime.strptime(valid, FMT).replace(tzinfo=timezone.utc)


def _live():
    """The copy already on the site, or None. A cache-busting query skips GitHub's 10-minute cache."""
    try:
        req = urllib.request.Request(f"{LIVE}?t={int(time.time())}", headers={"User-Agent": UA})
        with urllib.request.urlopen(req, timeout=20) as r:
            doc = json.loads(r.read())
        _parse(doc["valid"])
        return doc
    except Exception as e:
        print(f"GTGN: no live copy to reuse ({e})")
        return None


def _newest(now, want=2):
    """The newest files that are recent enough, newest first: [(valid, url), ...]"""
    found = []
    # the hour before too: just after the hour (or midnight UTC) the newest file is in the previous folder
    for h in (now, now - timedelta(hours=1)):
        folder = f"{NOMADS}gtgn.{h:%Y%m%d}/{h:%H}/"
        try:
            listing = _get(folder, tries=1).decode()
        except Exception as e:  # normal for the first few minutes of an hour: the folder isn't there yet
            print(f"GTGN: nothing in {folder[len(NOMADS):]} ({e})")
            continue
        for hhmm in set(re.findall(r'href="gtgn\.t(\d{4})z\.3km\.grib2"', listing)):
            valid = datetime.strptime(f"{h:%Y%m%d}{hhmm}", "%Y%m%d%H%M").replace(tzinfo=timezone.utc)
            if now - MAX_AGE <= valid <= now + timedelta(minutes=5):
                found.append((valid, f"{folder}gtgn.t{hhmm}z.3km.grib2"))
    return sorted(found, reverse=True)[:want]


def _messages(blob):
    """Split a GRIB2 file into messages: bytes 8-15 of each hold its length. There's no .idx to go by."""
    out, at = [], 0
    while at < len(blob):
        n = int.from_bytes(blob[at + 8:at + 16], "big")
        if blob[at:at + 4] != b"GRIB" or n < 16 or blob[at + n - 4:at + n] != b"7777":
            raise RuntimeError("file is incomplete or damaged")
        out.append(blob[at:at + n])
        at += n
    return out


def build(blob, valid):
    """GRIB2 file -> the gtgn.json document."""
    import numpy as np, pygrib

    recs = {}
    for msg in _messages(blob):
        g = pygrib.fromstring(msg)
        # EDPARM (turbulence strength as EDR) on heights above sea level; pygrib has no name for it
        if [int(g[k]) for k in ("discipline", "parameterCategory", "parameterNumber", "typeOfFirstFixedSurface")] == [0, 19, 30, 102]:
            if g.validDate.replace(tzinfo=timezone.utc) != valid:
                raise RuntimeError(f"file says it's valid {g.validDate}, expected {valid}")
            recs[g.level] = g
    if not recs:
        raise RuntimeError("no turbulence fields in the file")
    levels = list(range(0, TOP_FT + 1, LEVEL_STEP_FT))
    pick = [recs[nearest_level(recs, ft)] for ft in levels]
    shrinker = Shrinker(pick[0])
    cols = np.stack([shrinker.level(g) for g in pick])
    # an all-empty cruise level would read as "no data everywhere": treat it as a bad file instead
    if (cols[30] >= 0).mean() < 0.3:
        raise RuntimeError("the file is mostly empty")
    return {
        "source": "NOAA/NWS NCEP Graphical Turbulence Guidance Nowcast (GTGN), 3 km CONUS",
        "valid": valid.strftime(FMT),
        "fetchedAt": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "field": "EDPARM: eddy dissipation rate, all turbulence sources (m^2/3 s^-1)",
        "boxValue": "strongest 3 km point" if AGG == "max" else f"{round(AGG * 100)}th percentile of the 3 km points",
        "altitude": "feet above mean sea level",
        "grid": {"lat0": LAT0, "lon0": LON0, "d": D, "nlat": round((LAT1 - LAT0) / D), "nlon": round((LON1 - LON0) / D)},
        "levelsFt": levels, "categories": CAT_NAMES, "edrFrom": CATS, "aircraft": "medium (airliner-size)", "missing": ".",
        "cat": categories(cols),
    }


def _save(out, doc):
    """Write in one step, so a time limit hitting mid-write can't publish half a file."""
    txt = json.dumps(doc, separators=(",", ":"))
    tmp = out.parent.parent / (out.name + ".tmp")  # outside the published folder
    tmp.write_text(txt)
    tmp.replace(out)
    return txt


def write_gtgn(site):
    out, now, t0 = Path(site).resolve() / "gtgn.json", datetime.now(timezone.utc), time.time()
    live = _live()
    have = _parse(live["valid"]) if live else None
    if have and now - have <= MAX_AGE:
        _save(out, live)  # first, so the site keeps this one whatever happens below
        print(f"GTGN: live copy is valid {live['valid']}")
    else:
        have = None
    for valid, url in _newest(now):
        if have and valid <= have:
            print("GTGN: nothing newer yet, reused the live copy")
            return
        try:
            blob = _get(url, tries=2)
            txt = _save(out, build(blob, valid))
            print(f"GTGN: wrote {valid.strftime(FMT)}: {len(blob)/1e6:.0f} MB in, {len(txt)/1e3:.0f} KB out, "
                  f"{len(gzip.compress(txt.encode()))/1e3:.0f} KB gzipped ({time.time()-t0:.0f}s)")
            return
        except Exception as e:  # maybe still uploading: try the one before it
            print(f"GTGN: couldn't use {url[-23:]}: {e}", file=sys.stderr)
    print("GTGN: no new file" + ("; kept the live copy" if have else "; the page will use the GTG forecast"))


if __name__ == "__main__":
    write_gtgn(sys.argv[1] if len(sys.argv) > 1 else "site")
