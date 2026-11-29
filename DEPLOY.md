# Deploy — Wide Moat

Two ways to use the app. No accounts, no API keys, no paid services.
Data comes from yfinance (free) and `structural_ratings.json`.

## Option A — Hosted / local web app (easiest, works on both macOS and Windows 11)

The app is a static site in `app/` — it reads `app/data/scan.json`, which
you generate with the scanner. No backend, no build step.

### macOS

Prerequisites: Python 3.11 or newer. Check with `python3 --version`.
If missing, install it from https://www.python.org/downloads/ (or
`brew install python` if you use Homebrew).

```bash
# 1. Clone the repo
git clone https://github.com/Juan-Smith000/wide-moat.git
cd wide-moat

# 2. Create a virtual environment and install dependencies
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

# 3. Generate fresh scan data (takes ~1 minute for 6 tickers,
#    several minutes for the full top-100 universe)
python scripts/generate_app_data.py --tickers ASML,TSM,ADBE,INTU,V,NVDA

# 4. Serve the app and open it
cd app
python -m http.server 8000
# Open http://localhost:8000 in your browser
```

To refresh the data later, repeat step 3 from the repo root and reload
the page. For the full universe, run
`python scripts/generate_app_data.py` with no `--tickers` flag.

### Windows 11

Prerequisites: Python 3.11 or newer. Check with `py --version` in
PowerShell. If missing, install it from https://www.python.org/downloads/
— **tick the "Add python.exe to PATH" box during install**, then close
and reopen PowerShell.

```powershell
# 1. Clone the repo (install Git first if needed: https://git-scm.com/download/win)
git clone https://github.com/Juan-Smith000/wide-moat.git
cd wide-moat

# 2. Create a virtual environment and install dependencies
py -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt

# 3. Generate fresh scan data
python scripts\generate_app_data.py --tickers ASML,TSM,ADBE,INTU,V,NVDA

# 4. Serve the app and open it
cd app
python -m http.server 8000
# Open http://localhost:8000 in your browser
```

If PowerShell blocks the activation script, run this once (as your normal
user, not admin):
`Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`
then repeat the activation line.

For the full universe, run `python scripts\generate_app_data.py` with
no `--tickers` flag.

> Why `http.server` instead of opening `index.html` directly? Browsers
> block `fetch()` from `file://` pages in some cases, so the leaderboard
> would fail to load. The one-line server above avoids that.

## Option B — Command-line scanner only (no app)

```bash
# macOS
python3 -m venv .venv && source .venv/bin/activate && pip install -r requirements.txt
python main.py --tickers AAPL,MSFT,V,MA,NOW   # quick 5-ticker scan
python main.py                                 # full top-100 scan
python main.py --save results/                 # save JSON + Markdown + HTML reports

# Windows 11 (PowerShell)
py -m venv .venv; .\.venv\Scripts\Activate.ps1; pip install -r requirements.txt
python main.py --tickers AAPL,MSFT,V,MA,NOW
python main.py
```

Or use the shortcuts: `make test`, `make quick`, `make scan`
(macOS/Linux), or `bash run.sh test|scan|quick` (both).

## Option C — Docker (both OSes, needs Docker Desktop)

```bash
docker build -t wide-moat .
docker run --rm -v "$PWD/app/data:/app/app/data" wide-moat \
  python scripts/generate_app_data.py --tickers ASML,TSM,ADBE,INTU,V,NVDA
cd app && python -m http.server 8000
```

## Troubleshooting

| Problem | Fix |
|---|---|
| `python: command not found` (Windows) | Use `py` instead of `python`; reinstall Python with "Add to PATH" ticked |
| `pip: command not found` | `python -m pip install -r requirements.txt` |
| `ModuleNotFoundError: yfinance` | You are not in the venv — activate it (step 2) and reinstall |
| Scan is slow / a ticker fails | yfinance is a free, rate-limited endpoint; the scanner retries 3x per fetch and skips tickers it cannot fetch. Re-run later. |
| App shows "Could not load scan data" | Run step 3 (`generate_app_data.py`) first, and serve via `http.server` — do not open `index.html` directly |
| `Activate.ps1` blocked on Windows | `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`, then retry |

## What gets refreshed, and how often

`app/data/scan.json` is a snapshot — re-run `generate_app_data.py`
whenever you want fresh prices/fundamentals. The scanner caches nothing
to disk between runs.
