# Report: Sticky top bar

- **Date:** 2026-12-02
- **Overall status:** Complete

## 1. Summary
The top bar with the theme switch now stays at the top of the window while the page scrolls. It is the only bar on the site; there are no navigation links in it.

## 2. What Was Done
| # | Subtask | Commit | Status |
|---|---------|--------|--------|
| 1 | `position: sticky` for the bar, `scroll-padding-top` so anchors and focused fields are not hidden under it, `body { margin: 0 }` so the bar is flush on the help, track and coordinator pages | `25850c6` | ✅ Done |

## 3. Problems Encountered and Resolutions
No problems encountered. The help, track and coordinator pages had the default 8px body margin, which left the bar inset; removing it shifts those pages by 8px.

## 4. Remaining Work / Limitations
- Checked with headless Chromium at 1280px and 390px on five pages: after scrolling, the bar stays at the top and is the element on top at that point.
- Not checked on a real phone, where the browser's own address bar can change the viewport height while scrolling.
- The bar is about 63px tall and takes that space from the visible area on small screens.

## 5. Recommendations / Next Steps
- If you want navigation links (home, report, help) in the bar so it earns its space, they can be added to `theme.js` or the pages.

## 6. How to Verify
Open any long page (for example `/`), scroll down: the bar with the theme switch stays at the top. Hard refresh with Ctrl+F5 first.
