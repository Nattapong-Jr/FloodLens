# Report: Light and dark themes with a toggle

- **Date:** 2026-12-02
- **Overall status:** Complete

## 1. Summary
The user asked to change the theme and chose "light/dark following the device setting, plus a toggle". Page colours were moved into CSS variables, a light palette was added, and a small script follows the device setting and offers a toggle that remembers the choice. The default dark look is unchanged apart from a few merged near-duplicate shades.

## 2. What Was Done
| # | Subtask | Commit | Status |
|---|---------|--------|--------|
| 1 | `web/theme.js` (follows `prefers-color-scheme`, saved choice overrides, floating toggle, works without localStorage), `/theme.js` route, 5 unit tests | `e2e5cac` | ✅ Done |
| 2 | Variables for all page colours and chart strokes, dark and light palettes in `ui.css`, theme.js linked from all six pages, fixes for unreadable text in light mode | `ea9a1c2` | ✅ Done |

## 3. Problems Encountered and Resolutions
### Problem 1: Unreadable text in the light palette
- **Symptom:** Contrast check found CSV buttons with white text on a light background (ratio 1.1) and the map-failed message at 1.6; some small accent text was below 4.5.
- **Resolution:** CSV button text now uses a theme variable, map placeholder text has a fixed dark colour (the map area is light in both themes), and the light accent was darkened. After the fix no sampled text on any page was below 4.5:1 in either theme.
- **Status:** Resolved.

## 4. Remaining Work / Limitations
- Verified with headless Chromium (six pages, 1280px and 390px, both themes) using synthetic data in a temporary database. The contrast check samples visible text only.
- Map tiles and Leaflet could not load in that environment, so maps were not checked with real tiles. Map tiles are light in both themes by design.
- Not checked in real mobile browsers, with a screen reader, or the chart colours in light mode beyond the screenshots.
- A few dark-theme shades were merged into shared variables (for example the CSV page's cyan is now the same cyan as other pages), so dark is very slightly different from before.
- Without JavaScript the pages stay dark.
- `tests/theme.test.cjs` runs locally with `node --test tests/*.test.cjs`; CI will run it only once the workflow edit from the earlier report is applied.

## 5. Recommendations / Next Steps
- Open the pages on a phone in both modes and report anything that looks off.
- Apply the pending CI edit so theme tests run on push.

## 6. How to Verify
```powershell
python -m unittest discover -s tests -v   # 38 tests
node --test tests/*.test.cjs              # 21 tests
python app.py   # switch your OS to light/dark, or press the toggle at the bottom right
```
