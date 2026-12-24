# Live turbulence PIREP map

A Leaflet map of recent US pilot reports (PIREPs) of turbulence from NOAA's
[Aviation Weather Center data API](https://aviationweather.gov/data/api/),
colored by intensity, with altitude/time details and filters.

AWC doesn't allow cross-origin browser requests, so a GitHub Actions job
(`.github/workflows/update.yml`) fetches the last 6 hours of turbulence reports
every ~5 minutes (`fetch_pireps.py`), writes `site/pirep.json`, and deploys
`site/` to GitHub Pages. The page re-reads that file every 2 minutes.

Turbulence estimates for the side view and the "Turbulence now" layer come from
NOAA's NOMADS server, shrunk by the same job so the page only loads a small file:

- `gtg_profile.py` writes `site/gtg.json`: the hourly GTG forecast, 10 hours.
- `gtgn_now.py` writes `site/gtgn.json`: the newest GTGN nowcast (every 15
  minutes, 33 MB in, about 20 KB gzipped out). The side view uses it for spots
  reached within the next hour. Past 60 minutes old it isn't published or shown,
  and the page falls back to GTG. It runs as a separate step that can't fail the job.

Run locally instead: `python3 serve.py`, then open http://localhost:8765
(serves `site/` and proxies `/api/pirep` to AWC).

Scheduled workflows in a public repo pause after 60 days without repository
activity; re-enable from the Actions tab if that happens.
