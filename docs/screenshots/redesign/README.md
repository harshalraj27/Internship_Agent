# Dashboard redesign screenshots

Taken from a sandbox copy of the database (`sandbox-api` on :8100), never the live API.

| Folder | What it shows |
| --- | --- |
| `step1/` … `step5/` | Before/after pairs for each redesign step (foundations, Today, Outreach, company page, other pages). |
| `final/` | Every page after step 6, light and dark, at 1440 px and 390 px: `<page>-<theme>-<width>.png`. |
| `final/before/` | The six core pages before the redesign began (1440 px only). |
| `step7/` | Today before/after the briefing, review mode (`today-review-*`), reply card, status dots and activity heatmap. SYNTHETIC demo data (test candidate, fake Gmail), not the real database. |
| `step8/` | Opportunity map (fit × reach, zones outlined) and two company pages with "Why it fits", the reachability ladder, the alumni badge (`browser-use`, a test mark on the sandbox copy) and the contact thread (`bolna-ai`). Sandbox copy. Before: `final/companies-*` (the map page is new). |
| `step9/` | Weekly Wrapped (new page, no before). `demo/`: SYNTHETIC demo data with enough replies, so rates show (Email still below the 10-contact guard). `real/`: sandbox copy of the real database, 0 replies, so it shows "Not enough data yet". |
| `step10/demo/` | SYNTHETIC demo data. `companies-acme`: the company's own favicon (a generated test icon, not fetched) and a snooze with follow-ups paused. `outreach-2`: an edited draft with the word diff and "Save as style example". `map`: unchanged layout, icons appear in the company list. Before: `step8/` (letter instead of icon, no snooze) and `final/outreach-*` (no diff). The snooze dialog and the Ctrl K queue confirmation were checked in the browser pane; they are not in the image set. |

## The 390 px images in step1–step5 are wrong

They were taken with `msedge --headless --window-size=390,…`. Headless Edge on Windows has a
minimum window width of 518 px, so those pages were laid out at 518 px and cropped to 390: the
right edge is cut off. The pages themselves were checked at 375 and 390 px in the browser pane
(no sideways scroll), so the bug was in the screenshots, not the layout.

From step 6 on, `frontend/scripts/shots.mjs` drives Edge over the DevTools protocol and uses
device emulation, which gives a true 390 px layout (and logs `OVERFLOW` if a page is wider than
the screen). Use `final/*-390.png` for phone layouts. The pre-redesign phone shots had the same
problem, so `final/before/` keeps only the 1440 px ones.

Re-shoot: `bash frontend/scripts/shots.sh <out-dir> http://localhost:3100 / /pipeline …`
(or `node scripts/shots.mjs` from `frontend/` in PowerShell).
