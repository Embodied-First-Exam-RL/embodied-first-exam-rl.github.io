# Neon visual review, round 1 (site rebuilt on the EFE site's pages and stylesheet)

Model: gemini-4-neon (mm exec). Input: small JPEG screenshots of our suites page (desktop, mobile), a suite page and a task page, and the EFE suites / suite pages for comparison. Verbatim critique, then what was changed.

## Critique

Overall, the site reproduces the reference's clean editorial foundation well, but **10 significant visual, accessibility, and layout polish issues** remain before it matches the Embodied First Exam reference:

1. **Broken mobile navbar alignment (`home_m.jpg`)**  
   In the top floating pill, the brand (`EFE-RL Splits`), hamburger menu, and theme toggle are clustered on the left, leaving the right ~45% of the pill empty.  
   **Fix:** Wrap the menu and theme buttons in a right-aligned group (`margin-left: auto`) or apply `justify-content: space-between` on the header container below `768px`.

2. **WCAG AA contrast failures on badges, table keys, and placeholders (`suite_test_d.jpg`, `task2_d.jpg`, `home_d.jpg`, `home_m.jpg`)**  
   Multiple small-text elements fall well below the 4.5:1 AA ratio:
   - `.rel-tag` / mode & status chips (`standard`, `privileged`, `realtime`, `log`, `variant`, `probe video`, `test_cpu_variant`) use pale cyan/coral/grey text on white (~2.5–3.2:1).
   - The `▶ probe` badge on `.task-card .media` sets white text on bright amber (~2.8:1).
   - `.facts-table` uppercase labels (`SPLIT`, `SIMULATOR`, `TASK ID`, etc.) and breadcrumbs use faint grey on `#f6f7f9` (~2.9:1).
   - `.placeholder-art` `NO VIDEO YET` text (~2.2:1 on grey stripes) and `.name-tag` (`+ task builder`, `+ MuJoCo 4 port`) amber-on-cream text.  
   **Fix:** Darken foreground tokens to ≥4.5:1 (e.g., `.rel-tag` teal `#0f5f6e` on `#e6f4f7`, coral `#9f3218` on `#fdece7`, neutral `#475569` on `#eef2f6`; `.task-card` probe pill `#9a4e00` bg or `#1f1600` ink on `#f5b841`; `.facts-table th`/`.placeholder-art` subtitle `#525c6b`; `.name-tag` `#8a4700`).

3. **Inconsistent cover framing, split-screen seams, white bleed, and video pillarboxing (`home_d.jpg`, `suite_test_d.jpg`, `task2_d.jpg`)**  
   Compared to the reference's uniform single-camera renders (`efe_suites_d.jpg`, `efe_suite_d.jpg`):
   - `home_d.jpg`: *RoboWits* shows a multi-pane split-screen; *VLABench* is cropped onto an empty desk with a rotated `"CORN OIL"` label and no robot; *MuJoCo Playground* is nearly pure white and bleeds into `.body` with no edge.
   - `suite_test_d.jpg`: Both the `.suite-hero` cover and `.task-card .media` thumbnails show a sharp vertical split-screen seam down the middle.
   - `task2_d.jpg`: The video player renders thick black pillarboxes on both sides inside a wider fixed-ratio black frame.  
   **Fix:** Use single-camera hero/poster stills; add `border-bottom: 1px solid rgba(15, 23, 42, 0.08)` on `.suite-card .media` and `.task-card .media` so light scenes separate cleanly from `.body`; on `task2_d.jpg`, size the video container to the media's natural aspect ratio (`aspect-ratio: auto; width: fit-content; max-width: 100%; margin-inline: auto;`).

4. **Indistinguishable task tiles and uneven card internals (`suite_test_d.jpg`)**  
   Tasks repeat in groups of 4 with identical titles (`Dishwasher Close`, `Pick Box`, etc.) and identical truncated 2-line descriptions—forcing readers to hunt tiny bottom chips to tell modes/variants apart. Internally, 2-line titles (`Dishwasher Load Plates`) and wrapped tag rows (`standard` + `log` + `variant`) push `variant` almost flush against the bottom card border while `privileged` cards have large empty bottoms.  
   **Fix:** Make `.task-card .body` a full-height flex column (`display: flex; flex-direction: column; flex: 1; padding: 12px 12px 14px;`) with the tag container pinned to the bottom (`margin-top: auto; padding-top: 8px; gap: 4px;`). Surface the distinguishing mode/variant prominently (or group variants per task like `efe_suite_d.jpg`'s compact mode squares).

5. **Overstuffed `.suite-card .meta` breaks grid rhythm (`home_d.jpg`, `home_m.jpg`)**  
   Whereas `efe_suites_d.jpg` keeps `.meta` to 1–2 crisp lines, `home_d.jpg` packs 5 verbose fields—including long parenthetical simulator notes (*MuJoCo Playground*) and raw snake/kebab IDs (`franka_panda`, `mujoco-4.0.1`, `i2rt-yam-bimanual`). This wraps `.meta` to 3–4 lines (orphaning `"more"` on *RoboDynamicExam*) and leaves large empty white voids inside shorter sibling cards (*RoboUniverse*, *MetaWorld+*).  
   **Fix:** Shorten `.suite-card .meta` to concise human-formatted values (`26 tasks · 16 videos · Spot + 2 more`), move verbose simulator caveats to the suite's `.facts-table`, and cap `.meta` to 2 lines (`-webkit-line-clamp: 2`).

6. **`.suite-hero` `.facts-table` crowds the bottom section divider (`suite_test_d.jpg`, `task2_d.jpg`)**  
   In `suite_test_d.jpg`, the 7-row `.facts-table` runs nearly flush against the grey `Tasks` band below `.suite-hero` (compare the generous bottom padding in `efe_suite_d.jpg`), and the eyebrow duplicates the suite code (`[BG2]` badge + `… · BIGYM2`). On `task2_d.jpg`, the 11-row `.facts-table` uses an overly wide label column (~35%) leaving awkward whitespace next to short keys (`SPLIT`, `MODE`).  
   **Fix:** Add `padding-bottom: clamp(36px, 5vw, 56px)` to `.suite-hero`; drop the redundant trailing slug from the eyebrow; set `.facts-table` key column width to `minmax(110px, 160px)`.

7. **Redundant `BG2` watermark and visually heavy grey placeholders (`suite_test_d.jpg`, `home_d.jpg`)**  
   Every placeholder `.task-card` in `suite_test_d.jpg` repeats `BG2` twice in the same small box (black corner pill + huge centered `.placeholder-art` watermark), and the prominent grey diagonal hatching makes half the grid (and the bottom rows of `home_d.jpg`) read as broken/missing assets.  
   **Fix:** Remove the duplicate suite code from `.placeholder-art` inside `.task-card` (keep only the corner pill or swap the center mark for a subtle mode icon/label), soften the background stripes (`opacity` / ~3% tint) so placeholders recede cleanly, and prefer static initial-scene stills where available.

8. **Task filter toolbar wraps onto an awkward orphan second row (`suite_test_d.jpg`)**  
   Unlike `efe_suite_d.jpg`'s single-row control bar, the search box plus two wide segmented controls overflow, stranding `[All subsets ▾]` and `40 of 40 tasks.` on a sparse second line.  
   **Fix:** Tighten segmented labels (`All · 40`, `Video · 20`, `None · 20`) and cap search width (`max-width: 220px`) so controls fit one row on desktop; if a second row is still needed at narrower widths, right-align the result count (`margin-left: auto`).

9. **Sawtooth double-wrapped Markdown in `Instruction` and awkward task-page wraps (`task2_d.jpg`)**  
   Because `instruction.md` contains source hard line breaks inside a narrow (~660px) centered `<pre>`, lines alternate wildly between full width and 2–3 word stubs (`in / at most 390 strokes.`, `the / loaded / brush.`). Above it, the caption splits the link across lines (`View on Hugging` / `Face ↗`), and the H1 exposes an unspaced raw slug (`Acrylic · Applesoranges`).  
   **Fix:** Render `instruction.md` as formatted Markdown HTML (with an optional raw toggle) or widen the task column (`max-width: 860px`) with `white-space: pre; overflow-x: auto;` on `<pre>`; add `white-space: nowrap` to the Hugging Face link; humanize the display title from metadata.

10. **Redundant jump chips, sparse desktop hero collage, and cramped mobile hero (`home_d.jpg`, `home_m.jpg`)**  
    On `home_d.jpg`, the chip row (`Train · 22`, `Dev · 18`, `Test · 27`, `About`) mimics the reference's filter bar without an active state while duplicating the top navbar, and the right-side hero mosaic starts much further right than `efe_suites_d.jpg`, leaving an empty grid gap in the middle. On `home_m.jpg`, the `.page-head` lead paragraph is oversized (6 lines), the `UNOFFICIAL` banner wraps to 3 dense lines inside a full pill radius (with white text losing contrast over the light teal portion of the gradient badge), and spacing above `Train suites` is tight.  
    **Fix:** Either turn the chips into true split filters with an active `All · 67` dark pill (removing `About`) or remove the duplicate row; widen the hero collage fade on desktop; on mobile (`@media (max-width: 640px)`), dial `.page-head .lead` down to `1rem / 1.5`, give the notice banner `border-radius: 14px; align-items: flex-start;` with a higher-contrast solid badge (`#b45309` or `#1f2937`), and add `margin-top: 24px` before the first section heading.

## Changes made (verified against the screenshots)

- 1 mobile bar: menu and theme buttons pushed right (`.nav .menu-btn { margin-left: auto }` under 760px).
- 2 contrast: darker table keys, breadcrumbs, placeholder captions, name tags and the probe badge (rl.css). The mode pills are the EFE stylesheet's own and were left as they are.
- 3 covers: a 1px divider under every card picture so white scenes no longer merge into the card body. Multi-camera covers are frames of the real videos; the cover picker already prefers single bright frames and rejects black and noisy ones (scripts/covers.py). Not re-rendered.
- 4 tiles: `.task-card` is a flex column; the pills sit at the bottom of every tile.
- 5 suite-card meta: the simulator was dropped from the card (it stays on the suite page); tasks, videos, logs and robots remain.
- 6 suite header: more space under the hero; the trailing simulator slug in the kicker was dropped (kept only for MuJoCo 4 ports).
- 7 placeholders: a video-less task tile no longer repeats the suite code in the middle; the hatching is lighter.
- 8 toolbar: shorter filter labels, a narrower search box, the count right-aligned.
- 9 task page: wider column (880px); the Hugging Face link does not wrap; the task title is the page's h1. Instructions stay verbatim (`pre-wrap`), as the agent reads them.
- 10 mobile head: smaller lead, the notice pill with a 14px radius. The jump chips stay (they are links to the three groups, as the brief asks for a Train / Dev / Test grouping on one page).
