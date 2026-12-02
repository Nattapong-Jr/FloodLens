# Report: HTTP routing fixes, HTTP-layer tests and CI/README test coverage

- **Date:** 2026-12-02
- **Overall status:** Partially complete (CI workflow change could not be applied; see Problem 1)

## 1. Summary
A review of the running project found two small HTTP bugs in `app.py`, no tests for the HTTP layer, and a CI workflow and README that did not run or list every JS test. The two bugs were fixed, an HTTP-layer test file was added, and the README commands were corrected. The CI workflow edit is prepared but was blocked by tool protection on `.github/`, so it still needs to be applied by hand.

## 2. What Was Done
| # | Subtask | Commit | Status |
|---|---------|--------|--------|
| 1 | Serve `/`, `/csv`, `/dashboard.js` when the URL has a query string (was 404) | `c833c94` | ✅ Done |
| 2 | Return 400 (not 413) for an empty POST body | `40698c9` | ✅ Done |
| 3 | Add `tests/test_http.py` (8 tests: routing, 400/413/415, Origin check, coordinator key, history validation) | `7c3d7ff` | ✅ Done |
| 4 | Make CI run every JS test and syntax-check every `web/*.js` | none | ⚠️ Not applied (protected path) |
| 5 | README: list `tests/*.test.cjs` and mention the HTTP tests | `c6ebfa1` | ✅ Done |

Work is on branch `fix/http-routing-and-ci`, not `main`.

## 3. Problems Encountered and Resolutions
### Problem 1: CI workflow could not be edited
- **Symptom:** `device_commit_files` rejected `.github/workflows/tests.yml` as "a protected file and cannot be written via remote tools".
- **Cause:** The remote tools protect `.github/`.
- **Resolution:** Not worked around. The intended change is below for the user to apply.
- **Status:** Unresolved (needs a manual edit).

Replace the last two steps of `.github/workflows/tests.yml`:
```yaml
      - run: for f in web/*.js; do node --check "$f"; done
      - run: node --test tests/*.cjs
```
(previously `node --check web/dashboard.js` and `node --test tests/dashboard.test.cjs`). Both commands were run locally and passed (16 JS tests).

### Problem 2: Line endings
- **Symptom:** A first edit rewrote `app.py` with LF and showed a whole-file diff.
- **Cause:** The working tree is CRLF while the repository index stores LF (Windows `core.autocrlf`); the Linux shell has no such setting.
- **Resolution:** Redid the edit preserving CRLF and committed with `core.autocrlf=true` so history only contains the real changes. `git -c core.autocrlf=true status` is clean. Plain `git status` in a Linux shell will list many files as modified purely because of CRLF; that is not real change.
- **Status:** Resolved.

### Problem 3: Git lock files left behind
- **Symptom:** The first commit left `.git/HEAD.lock`, `.git/objects/maintenance.lock` and three `tmp_obj_*` files because deletion was blocked in the connected folder.
- **Resolution:** Deletion permission was requested and granted; with no git process running, only those five files were removed. `git fsck` printed nothing.
- **Status:** Resolved.

## 4. Remaining Work / Limitations
- CI change (Problem 1) is not applied.
- Commits use the author identity already present in the repository history (`Nattapong-Jr`), passed with `-c`, because no git identity is configured in the shell used. No config was changed.
- Live ThaiWater/Open-Meteo feeds were **not** verified: the execution environment blocks the network, so all four feeds reported `error`. The new tests use an offline fetcher.
- Tests were run on Python 3.13 (cloud copy and the device shell); CI targets 3.12.
- Not addressed (reported earlier as suggestions): Host-header check, rate limiting, retention, EXIF stripping, CSP, `HEAD`/favicon handling.

## 5. Recommendations / Next Steps
- Apply the CI edit above, then push the branch and confirm the workflow passes.
- Merge `fix/http-routing-and-ci` into `main` after review.
- Run `python app.py --check-live` from a normal terminal to confirm live feeds.

## 6. How to Verify
```powershell
git log --oneline -6
python -m unittest discover -s tests -v   # 38 tests
node --test tests/*.test.cjs              # 16 tests
python app.py   # then open http://127.0.0.1:8000/?x=1 and /dashboard.js?v=2 (both should return 200)
```
