import os, sys, re, time
from pathlib import Path
from urllib.request import urlopen, Request
from urllib.error import URLError, HTTPError
from concurrent.futures import ThreadPoolExecutor, as_completed
from threading import Lock

# ╔══════════════════════════════════════════════════════════════════╗
# ║                        C O N F I G                               ║
# ╠══════════════════════════════════════════════════════════════════╣

URL_TEMPLATE  = "https://example-url.com"

X_START       = 0      # First x tile index
X_END         = 999      # Last  x tile index (inclusive)

Y_START       = 0       # First y tile index
Y_END         = 999      # Last  y tile index (inclusive)

OUTPUT_DIR    = "./tiles/"   # Where to save downloaded tiles
SKIP_EXISTING = True        # Skip tiles already on disk (safe to resume)

# ╚══════════════════════════════════════════════════════════════════╝

# ── Internal settings (DO NOT TOUCH) ────────────────────
_WORKERS = min(16, os.cpu_count() * 2)    # Normalized to CPU count, capped at 16
_DELAY   = 0.01                           # Tiny stagger between job submissions — invisible at scale
_TIMEOUT = 15                             # Seconds before a request is abandoned
_RETRIES = 3                              # Retry attempts on transient network errors

# ── Console colours ───────────────────────────────────────────────
GREEN  = "\033[92m"; YELLOW = "\033[93m"; RED = "\033[91m"
CYAN   = "\033[96m"; RESET  = "\033[0m";  BOLD = "\033[1m"
_lock  = Lock()

def _log(symbol, color, msg):
    with _lock:
        print(f"{color}{symbol}{RESET} {msg}")

def _normalize(url: str) -> str:
    """Accept (x)/(y), {x}/{y}, or :x/:y placeholders — normalise to {x}/{y}."""
    url = re.sub(r"\(x\)", "{x}", url)
    url = re.sub(r"\(y\)", "{y}", url)
    url = re.sub(r":x\b",  "{x}", url)
    url = re.sub(r":y\b",  "{y}", url)
    return url

def _dest(base: Path, x: int, y: int) -> Path:
    """Save to OUTPUT_DIR/{x}/{y}.png — only numeric subfolders, nothing else."""
    return base / str(x) / f"{y}.png"

def _download(url: str, dest: Path) -> tuple[bool, str]:
    """Download one tile. Returns (success, message)."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    headers = {"User-Agent": "Mozilla/5.0 (compatible; TileScraper/1.0)",
               "Accept": "image/png,image/*,*/*"}
    for attempt in range(1, _RETRIES + 1):
        try:
            with urlopen(Request(url, headers=headers), timeout=_TIMEOUT) as r:
                data = r.read()
                if data[:8] != b"\x89PNG\r\n\x1a\n":
                    return False, "Not a valid PNG"
                dest.write_bytes(data)
                return True, f"{len(data):,} bytes"
        except HTTPError as e:
            if e.code in (404, 403, 410):
                return False, f"HTTP {e.code}"
            if attempt == _RETRIES:
                return False, f"HTTP {e.code} after {_RETRIES} tries"
        except (URLError, Exception) as e:
            if attempt == _RETRIES:
                return False, str(e)
        time.sleep(0.5 * attempt)
    return False, "Unknown failure"

def main():
    template = _normalize(URL_TEMPLATE)
    if "{x}" not in template or "{y}" not in template:
        print(f"{RED}Error:{RESET} URL_TEMPLATE must contain {{x}} and {{y}} placeholders.")
        sys.exit(1)

    base    = Path(OUTPUT_DIR)
    x_range = range(X_START, X_END + 1)
    y_range = range(Y_START, Y_END + 1)
    total   = len(x_range) * len(y_range)

    print(f"\n{BOLD}{CYAN}Tile Scraper{RESET}")
    print(f"  URL      : {template}")
    print(f"  X        : {X_START} → {X_END}  ({len(x_range)} values)")
    print(f"  Y        : {Y_START} → {Y_END}  ({len(y_range)} values)")
    print(f"  Total    : {total} tiles")
    print(f"  Output   : {base.resolve()}")
    print(f"  Workers  : {_WORKERS}  (CPU cores × 2, max 16)")
    print()

    base.mkdir(parents=True, exist_ok=True)

    ok_count = fail_count = skip_count = done = 0

    with ThreadPoolExecutor(max_workers=_WORKERS) as pool:
        pending = {}
        for x in x_range:
            for y in y_range:
                url  = template.replace("{x}", str(x)).replace("{y}", str(y))
                dest = _dest(base, x, y)
                if SKIP_EXISTING and dest.exists():
                    skip_count += 1
                    done += 1
                    continue
                pending[pool.submit(_download, url, dest)] = (x, y, dest)
                time.sleep(_DELAY / _WORKERS)   # stagger submissions across workers

        for future in as_completed(pending):
            x, y, dest = pending[future]
            done += 1
            success, msg = future.result()
            pct = done / total * 100
            tag = f"[{done}/{total} {pct:5.1f}%]"
            if success:
                ok_count += 1
                _log("✔", GREEN, f"{tag} ({x},{y}) — {msg} → {dest}")
            else:
                fail_count += 1
                _log("✘", RED,   f"{tag} ({x},{y}) — {msg}")

    # Remove empty x-subfolders (tile range existed but server had no tiles there)
    cleaned = 0
    for sub in sorted(base.iterdir()):
        if sub.is_dir() and not any(sub.iterdir()):
            sub.rmdir()
            cleaned += 1
            _log("🗑", YELLOW, f"Removed empty folder: {sub}")

    print(f"\n{BOLD}Done{RESET}")
    print(f"  {GREEN}✔ Downloaded : {ok_count}{RESET}")
    print(f"  {YELLOW}⊘ Skipped    : {skip_count}{RESET}")
    print(f"  {RED}✘ Failed     : {fail_count}{RESET}")
    if cleaned:
        print(f"  {YELLOW}🗑 Cleaned    : {cleaned} empty folder(s){RESET}")
    print()

if __name__ == "__main__":
    main()
