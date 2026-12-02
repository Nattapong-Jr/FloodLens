# Report: More prominent theme switch

- **Date:** 2026-12-02
- **Overall status:** Complete

## 1. Summary
The small floating theme button was easy to miss. It was replaced by a labelled switch in a bar at the top of every page with three options: light, dark and follow-device. The selected option is highlighted.

## 2. What Was Done
| # | Subtask | Commit | Status |
|---|---------|--------|--------|
| 1 | Replace the floating toggle with a top-bar radio switch (light / dark / follow device) with SVG icons; update styles and unit tests (6 tests) | `71995bf` | ✅ Done |

## 3. Problems Encountered and Resolutions
### Problem 1: Icon glyph rendered wrongly
- **Symptom:** The Unicode half-circle used for "follow device" showed as a small arrow in headless Chromium.
- **Resolution:** All three icons are now inline SVG built with `createElementNS` (no `innerHTML`).
- **Status:** Resolved.

## 4. Remaining Work / Limitations
- Checked with headless Chromium screenshots (1280px and 390px, both themes, index and help pages) and by clicking each option; persistence across pages was checked. Not checked on a real phone or with a screen reader, although the control uses `role=radiogroup` / `radio` and `aria-checked`.
- The bar adds about 62px above the content on every page.
- Saved choices from the earlier toggle (`light` or `dark`) keep working.
- The CI workflow edit from an earlier report is still pending, so theme tests run in CI only after it is applied.

## 5. Recommendations / Next Steps
- No server restart is needed for this change because static files are read on each request, but do a hard refresh (Ctrl+F5).

## 6. How to Verify
```powershell
node --test tests/*.test.cjs   # 22 tests including theme.test.cjs
python app.py                  # open any page: the switch is at the top
```
