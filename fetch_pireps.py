#!/usr/bin/env python3
"""Fetch recent turbulence PIREPs, G-AIRMETs and International SIGMETs from
NOAA AWC and write site/pirep.json, site/gairmet.json and site/isigmet.json,
plus winds over North America, the North Atlantic and Europe (winds.json) and NOAA's turbulence forecast for the flight
profile view (gtg.json, see gtg_profile.py).

Run by the GitHub Actions workflow every few minutes. AWC returns at most
400 reports per request, so the US area is split into boxes and merged.
"""
import json, sys, time, urllib.request, urllib.error, urllib.parse
from datetime import datetime, timezone
from pathlib import Path

AWC = "https://aviationweather.gov/api/data/pirep"
UA = "turbulence-map/1.0 (github pages snapshot)"
AGE_HOURS = 6
LIMIT = 400
# minLat,minLon,maxLat,maxLon covering CONUS, Alaska, Hawaii and nearby oceanic airspace
BOXES = [
    (15, -180, 72, -130),  # Alaska, Hawaii, Pacific
    (15, -130, 40, -105),  # SW
    (40, -130, 60, -105),  # NW
    (15, -105, 40, -90),   # S central
    (40, -105, 60, -90),   # N central
    (15, -90, 36, -50),    # SE + Atlantic
    (36, -90, 60, -50),    # NE + Atlantic
]


def get(box):
    q = f"format=json&type=turb&age={AGE_HOURS}&bbox={','.join(map(str, box))}"
    req = urllib.request.Request(f"{AWC}?{q}", headers={"User-Agent": UA})
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=40) as r:
                body = r.read()
                return json.loads(body) if body.strip() else []
        except urllib.error.HTTPError as e:
            if e.code == 204:
                return []
            print(f"box {box}: HTTP {e.code}", file=sys.stderr)
        except Exception as e:
            print(f"box {box}: {e}", file=sys.stderr)
        time.sleep(3 * (attempt + 1))
    raise RuntimeError(f"failed to fetch box {box}")


def get_geojson(product):
    """Fetch a GeoJSON product (gairmet, isigmet). Returns None on failure."""
    req = urllib.request.Request(f"https://aviationweather.gov/api/data/{product}?format=geojson",
                                 headers={"User-Agent": UA})
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=40) as r:
                body = r.read()
                return json.loads(body) if body.strip() else {"type": "FeatureCollection", "features": []}
        except urllib.error.HTTPError as e:
            if e.code == 204:
                return {"type": "FeatureCollection", "features": []}
            print(f"{product}: HTTP {e.code}", file=sys.stderr)
        except Exception as e:
            print(f"{product}: {e}", file=sys.stderr)
        time.sleep(3 * (attempt + 1))
    return None


def write_overlays(site):
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    for product in ("gairmet", "isigmet"):
        fc = get_geojson(product)
        if fc is None:
            # Still publish an empty file so the page can say the layer is unavailable.
            fc = {"type": "FeatureCollection", "features": [], "error": "fetch failed"}
        fc["fetchedAt"] = now
        (site / f"{product}.json").write_text(json.dumps(fc, separators=(",", ":")))
        print(f"wrote {len(fc.get('features', []))} {product} features")
        time.sleep(1)


WINDS_MAX_AGE_H = 3
LIVE_WINDS = "https://dtrnr001.github.io/turbulence-map/winds.json"


# Wind levels: key in winds.json -> Open-Meteo variable suffix
WIND_LEVELS = {"250": "250hPa", "700": "700hPa", "sfc": "10m"}


# Areas with their own grid and model. North America uses NOAA's GFS; Europe
# uses DWD's ICON-EU (a 7 km European model), falling back to ECMWF's IFS.
# The North Atlantic (and eastern Canada) fills the gap between them with
# GFS too, so the seam with North America is the same model. All grids sit on
# the same 3-degree lattice. The Atlantic grid shares the -66 column with North
# America and overlaps Europe from 21W to 12W so the page can blend the two
# models smoothly there instead of showing a hard edge.
WIND_REGIONS = {
    "us": {
        "grid": [(lat, lon) for lat in range(24, 52, 3) for lon in range(-126, -64, 3)],
        "tries": [("https://api.open-meteo.com/v1/gfs", {}, "GFS")],
    },
    "eu": {
        # Canaries/North Africa edge to North Cape, Iceland to the Black Sea
        "grid": [(lat, lon) for lat in range(33, 72, 3) for lon in range(-21, 43, 3)],
        "tries": [("https://api.open-meteo.com/v1/forecast", {"models": "icon_eu"}, "ICON-EU"),
                  ("https://api.open-meteo.com/v1/forecast", {"models": "ecmwf_ifs025"}, "ECMWF IFS")],
    },
    "atl": {
        # Florida Straits to Greenland/Iceland, Nova Scotia to the Bay of Biscay,
        # plus Quebec, Labrador and Hudson Bay north of the US grid (51N up)
        "grid": [(lat, lon) for lat in range(24, 72, 3) for lon in range(-84, -9, 3)
                 if lon >= -66 or lat >= 51],
        "tries": [("https://api.open-meteo.com/v1/gfs", {}, "GFS"),
                  ("https://api.open-meteo.com/v1/forecast", {"models": "ecmwf_ifs025"}, "ECMWF IFS")],
    },
}
WINDS_KEEP_STALE_H = 12  # if a fetch fails, keep showing an older copy for this long


def fetch_wind_region(grid, url, extra):
    """One model on one grid via Open-Meteo. Returns (times, levels) or None."""
    hourly = ",".join(f"wind_{v}_{suf}" for suf in WIND_LEVELS.values() for v in ("speed", "direction"))
    levels, times = {k: [] for k in WIND_LEVELS}, None
    rnd = lambda a: [None if x is None else round(x) for x in a]  # whole knots and degrees keep the file small
    for i in range(0, len(grid), 60):
        chunk = grid[i:i + 60]
        q = urllib.parse.urlencode({
            "latitude": ",".join(str(a) for a, _ in chunk), "longitude": ",".join(str(b) for _, b in chunk),
            "hourly": hourly, "wind_speed_unit": "kn",
            "forecast_days": 2, "timezone": "UTC", **extra,
        })
        try:
            req = urllib.request.Request(f"{url}?{q}", headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=40) as r:
                rows = json.loads(r.read())
        except Exception as e:
            print(f"winds chunk failed ({url} {extra}): {e}", file=sys.stderr)
            return None  # never publish a partial grid
        rows = rows if isinstance(rows, list) else [rows]
        for (lat, lon), row in zip(chunk, rows):
            h = row["hourly"]
            times = times or h["time"]
            for k, suf in WIND_LEVELS.items():
                levels[k].append([lat, lon, rnd(h[f"wind_speed_{suf}"]), rnd(h[f"wind_direction_{suf}"])])
        time.sleep(6)  # stay under Open-Meteo's 600 locations a minute when all areas refresh together
    # a model with no data at some level (all nulls) is no good; try the next one
    for k, pts in levels.items():
        if not any(x is not None for p in pts for x in p[2]):
            print(f"winds: {extra or url} has no {k} data", file=sys.stderr)
            return None
    # drop hours with no data anywhere (a 3-hourly model shows up as gaps between its steps)
    keep = [i for i in range(len(times)) if any(p[2][i] is not None for pts in levels.values() for p in pts)]
    if len(keep) < len(times):
        times = [times[i] for i in keep]
        for pts in levels.values():
            for p in pts:
                p[2], p[3] = [p[2][i] for i in keep], [p[3][i] for i in keep]
    return times, levels


def write_winds(site):
    """Winds at three altitudes on 3-degree grids over North America, the
    North Atlantic and Europe from Open-Meteo (free, non-commercial, CC BY 4.0): 250 hPa (about
    34,000 ft), 700 hPa (about 10,000 ft) and 10 m above the ground. Each area
    is refetched only every few hours to stay well inside the free daily
    limit; otherwise the live copy is reused.

    winds.json keeps North America at the top level (as before) and adds
    Europe under "eu" and the North Atlantic under "atl", each with its own
    model, times and levels."""
    out = site / "winds.json"
    prev = {}
    try:
        with urllib.request.urlopen(urllib.request.Request(LIVE_WINDS, headers={"User-Agent": UA}), timeout=20) as r:
            prev = json.loads(r.read())
    except Exception as e:
        print(f"no live winds to reuse ({e})")
    now = datetime.now(timezone.utc)
    prev_regions = {"us": prev, "eu": prev.get("eu") or {}, "atl": prev.get("atl") or {}}
    regions = {}
    for name, cfg in WIND_REGIONS.items():
        old = prev_regions[name]
        try:
            age_h = (now - datetime.fromisoformat(old["fetchedAt"])).total_seconds() / 3600
        except Exception:
            age_h = None
        usable = (age_h is not None and set(old.get("levels", {})) == set(WIND_LEVELS)
                  and len(old["levels"]["250"]) == len(cfg["grid"]))  # a grid change means refetch
        if usable and age_h < WINDS_MAX_AGE_H:
            regions[name] = {k: old[k] for k in ("fetchedAt", "model", "times", "levels") if k in old}
            print(f"reused {name} winds from {age_h:.1f} h ago")
            continue
        got = None
        for url, extra, model in cfg["tries"]:
            got = fetch_wind_region(cfg["grid"], url, extra)
            if got:
                times, levels = got
                regions[name] = {"fetchedAt": now.isoformat(timespec="seconds"),
                                 "model": f"{model} via Open-Meteo", "times": times, "levels": levels}
                print(f"wrote {name} winds ({model}) at {len(levels)} levels for {len(cfg['grid'])} grid points")
                break
        if not got and usable and age_h < WINDS_KEEP_STALE_H:
            regions[name] = {k: old[k] for k in ("fetchedAt", "model", "times", "levels") if k in old}
            print(f"kept {name} winds from {age_h:.1f} h ago after a failed fetch")
    if not regions:
        return  # keep the site working without winds
    us = regions.get("us", {})
    doc = {**us, "fetchedAt": us.get("fetchedAt") or now.isoformat(timespec="seconds"),
           "levelNames": {"250": "250 hPa (about 34,000 ft)", "700": "700 hPa (about 10,000 ft)", "sfc": "10 m above ground"}}
    for name in ("eu", "atl"):
        if name in regions:
            doc[name] = regions[name]
    out.write_text(json.dumps(doc, separators=(",", ":")))


def main(out):
    seen, reports, truncated, failures = set(), [], False, 0
    for box in BOXES:
        try:
            rows = get(box)
        except RuntimeError:
            failures += 1
            continue
        if len(rows) >= LIMIT:
            truncated = True
        for p in rows:
            key = (p.get("rawOb"), p.get("obsTime"), p.get("lat"), p.get("lon"))
            if key in seen:
                continue
            seen.add(key)
            reports.append(p)
        time.sleep(1)
    if failures == len(BOXES):
        sys.exit("every AWC request failed; keeping the previous snapshot")
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({
        "fetchedAt": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "ageHours": AGE_HOURS,
        "truncated": truncated,
        "count": len(reports),
        "reports": reports,
    }, separators=(",", ":")))
    if reports:
        print("sample report:", json.dumps(reports[0])[:1500])
    print(f"wrote {len(reports)} reports to {out} (truncated={truncated}, failed boxes={failures})")
    write_overlays(out.parent)
    write_winds(out.parent)
    try:
        from gtg_profile import write_gtg
        write_gtg(out.parent)
    except Exception as e:  # never let the forecast hold up the pilot reports
        print(f"GTG turbulence forecast skipped: {e}", file=sys.stderr)


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "site/pirep.json")
