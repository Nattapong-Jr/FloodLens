# Report: Security hardening, photo privacy, maintenance tools, report exports and moderation

- **Date:** 2026-12-02
- **Overall status:** Complete (two items deliberately not done, see section 4)

## 1. Summary
The user asked for "everything the project needs" and left the choice of work to Claude. The work followed the open items from the earlier review: security of the local server, privacy of uploaded photos, maintenance of a database that only grows, and two features the coordinator workflow lacked (removing spam, getting reports out). Everything stays standard-library only. Each feature is its own commit, and every commit passes all tests on its own.

## 2. What Was Done
| # | Subtask | Commit | Status |
|---|---------|--------|--------|
| 1 | Host header check (DNS rebinding), CSP and other security headers, HEAD support, favicon, one static-file table, CSV page script moved to `csv.js` | `1f0fa0b` | ✅ Done |
| 2 | Server-wide rate limit on `POST /api/reports` and `POST /api/help` (30 per 10 min each, 429 + Retry-After) | `a965120` | ✅ Done |
| 3 | Remove EXIF/GPS/XMP/IPTC/comments/PNG text and appended images from uploads; keep Orientation and ICC; reject unparseable images | `eaee319` | ✅ Done |
| 4 | `database.bytes` in `/api/health`, `--prune-days`, `--scrub-photos`, `--coordinator-key-file` used by `start.ps1` | `a21c152` | ✅ Done |
| 5 | Coordinator hide/show of reports with a review list; public CSV and GeoJSON export on `/report` | `abd6aed` | ✅ Done |
| 6 | Remove "← back" links that duplicate the nav bar | `8d7119a` | ✅ Done |
| 7 | README updates for all of the above | `99fc3cc` | ✅ Done |

Tests: Python 39 → 63, JS 24 (unchanged). New files: `floodlens/images.py`, `floodlens/ratelimit.py`, `tests/test_images.py`, `tests/test_ratelimit.py`, `tests/test_ops.py`, `web/csv.js`, `web/favicon.svg`.

## 3. Problems Encountered and Resolutions
### Problem 1: Test fixtures were not real images
- **Symptom:** After uploads were parsed, two tests failed: the JPEG fixture was `FF D8 FF "fixture" FF D9`, and the PNG fixture had an IEND chunk one byte short (Pillow tolerates it).
- **Resolution:** Replaced both with real minimal images. Image tests build their EXIF, GPS, XMP and PNG text fixtures by hand, so CI needs no Pillow.
- **Status:** Resolved.

### Problem 2: Socket-less handler test
- **Symptom:** `test_http_contract_without_socket` builds the handler without a server, so `self.server`, `self.command` and `self.client_address` were missing.
- **Resolution:** The Host check falls back to the configured port when no server object exists; the test now sets `command` and `client_address` like a real request.
- **Status:** Resolved.

### Problem 3: Shared files touched by several features
- **Resolution:** Intermediate versions of `app.py`, `incidents.py`, the tests and the pages were rebuilt for each commit and the full test suite was run on each before committing. The final commit is byte-identical to the verified working copy.
- **Status:** Resolved.

## 4. Remaining Work / Limitations
- **Not done on purpose:** water-level alerts (need real thresholds and gate/pump data from the site first, as the README already says) and the CI workflow (`.github/` cannot be written with the tools used; the edit from the first report is still pending).
- **Host check:** opening the app through a tunnel, reverse proxy or LAN name now returns 400 until `allowed_hosts` is changed.
- **Rate limit:** because every browser comes from 127.0.0.1 it is one shared budget per route; 30 per 10 minutes may need raising for a busy event (`SUBMISSION_LIMITS` in `app.py`).
- **Photos:** only JPEG and PNG are accepted, as before. Hidden reports' photos are not viewable from the coordinator page either. Photos already in the database keep their metadata until `python app.py --scrub-photos` is run.
- **Compacting:** `--prune-days` compacts the file only when no other process is writing; with the server running it reports that and still deletes the rows.
- **Key file:** on Windows the owner-only file mode is not enforced the way it is on Linux; the file is inside `data/private/`, which git ignores. `start.ps1` was not run (no PowerShell available); `--coordinator-key-file` itself is tested.
- **Verification:** headless Chromium on all six pages showed no CSP violations; Leaflet 1.9.4 (checked against the SRI hash in `index.html`) and stand-in tiles were served in place of unpkg/OpenStreetMap to confirm the map works under the CSP. The TMD storm iframe could not be loaded (network). Real phones and screen readers were not tested.

## 5. Recommendations / Next Steps
- Restart the server (new routes and headers live in `app.py`), then run `python app.py --scrub-photos` once.
- Open the dashboard and the storm panel once to confirm nothing is blocked by the CSP in a real browser.
- Apply the pending CI edit so `tests/*.test.cjs` and all `web/*.js` are checked.

## 6. How to Verify
```powershell
python -m unittest discover -s tests -v   # 63 tests
node --test tests/*.test.cjs              # 24 tests
.\start.ps1                               # creates data/private/coordinator-key.txt on first run
python app.py --scrub-photos
```
