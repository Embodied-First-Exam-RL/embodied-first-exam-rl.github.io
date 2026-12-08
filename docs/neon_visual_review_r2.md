# Neon visual review, round 2

Model: gemini-4-neon (mm exec). Input: small JPEG screenshots after the round-1 fixes (suites page desktop and mobile, a suite page desktop and mobile, a task page) and the EFE suites / suite pages. Verbatim critique, then what was changed.

## Critique

### Round 1 Fixes — Verification

All 9 round-1 items are fixed:
- **Card media borders**: Subtle bottom borders cleanly separate light/white covers (e.g., `MuJoCo Playground` in `home_d.jpg`) and `NO VIDEO YET` placeholders from card bodies.
- **Task tiles with bottom-pinned pills**: Pills align to the bottom edge across every row in `suite_test_d.jpg`.
- **Shorter suite-card meta**: Compact 1–2 line summaries (`home_d.jpg`, `home_m.jpg`).
- **No duplicate suite code on video-less task tiles**: Only the top-left `BG2` pill and centered `NO VIDEO YET` remain (`suite_test_d.jpg`).
- **Darker table keys / placeholders / name tags / probe badge**: All are legible, with high-contrast amber `▶ probe` badges and dark muted uppercase keys (`suite_test_d.jpg`, `task2_d.jpg`, `home_d.jpg`).
- **More space under suite header**: Generous separation before the `Tasks` band (`suite_test_d.jpg`).
- **Shorter filter bar**: Reduced to two rows on desktop (`suite_test_d.jpg`), though layout/width issues remain (below).
- **Right-aligned mobile menu button**: Hamburger and theme toggle sit grouped on the right (`home_m.jpg`, `suite_m.jpg`).
- **Smaller mobile lead**: Well-proportioned under the display title (`home_m.jpg`, `suite_m.jpg`).

---

### Remaining Significant Visual Issues (7)

1. **Mobile metadata table and mode filter bar overflow the right page gutter** (`suite_m.jpg`)
   - `MuJoCo 3.8 + NVIDIA GR00T-WBC` in `SIMULATOR` and the `All · 40 … realtime · 10` segmented bar both extend past the card/image right edge to the 390px viewport edge.
   - **CSS fix**: Under `@media (max-width: 640px)`, narrow the metadata key column and enable wrapping (`grid-template-columns: 88px minmax(0, 1fr)` or `table-layout: fixed` with `th { width: 88px; }`, plus `td, dd { min-width: 0; overflow-wrap: anywhere; }`), and constrain the segmented control (`max-width: 100%; flex-wrap: wrap;` or `overflow-x: auto; scrollbar-width: none;`).

2. **Search placeholder is truncated on desktop and mobile; mobile filter controls have ragged partial widths** (`suite_test_d.jpg`, `suite_m.jpg`)
   - Both views clip the search placeholder mid-word (`Search 40 tasks: title, instruc`). On `suite_m.jpg`, the search input (~70% width) and `All subsets` select (~78% width) stop short of the full column width, producing uneven right edges.
   - **CSS fix**: Widen the desktop search input (`flex: 1 1 250px; min-width: 240px;`) into the unused right space of row 1; under `@media (max-width: 640px)`, set `width: 100%; max-width: none;` on both the search input and the subset `<select>`.

3. **Desktop filter bar leaves a sparse second row with a stranded task count** (`suite_test_d.jpg`)
   - Row 1 has ~18% blank space on the right while `All subsets` drops to row 2 and `40 of 40 tasks.` sits far across the right edge, visually detached from the controls (unlike `efe_suite_d.jpg`).
   - **CSS fix**: Tighten filter control spacing (`gap: 8px;`) so all controls fit cleanly, or when wrapped keep the count adjacent to the dropdown (`margin-left: 8px; align-self: center;`) rather than pushing it to the opposite edge with `margin-left: auto`.

4. **Task tile pills wrap onto two rows on `variant` cards and `variant` lacks matching pill styling** (`suite_test_d.jpg`)
   - In the narrow 6-column grid, `standard` + `log` + `variant` wraps `variant` onto a second line, and `variant` renders as bare/nearly borderless text compared to the outlined pills—creating cramped footers and uneven bottom density.
   - **CSS fix**: Tighten tile pill padding/size (`font-size: 10px; padding: 1px 6px; gap: 4px;`)—or move to a 5-column desktop grid (`grid-template-columns: repeat(auto-fill, minmax(175px, 1fr))`)—so all three fit on one row, and style `variant` as a matching pill (`border: 1px solid var(--border); background: var(--surface-muted); border-radius: 999px;`).

5. **Instruction `<pre>` block double-wraps hard-wrapped lines into ragged orphan fragments** (`task2_d.jpg`)
   - Pre-wrapped ~95-character markdown lines wrap again inside the code block (`...onto` / `the main sheet in` / `at most 390 strokes.`), making the instruction hard to scan.
   - **CSS fix**: Slightly widen the task column (`max-width: 820px;`) and reduce `<pre>` font size (`font-size: 12px; line-height: 1.5;`), or on desktop (`@media (min-width: 768px)`) use `white-space: pre; overflow-x: auto;` so authored line breaks stay intact.

6. **Video overlay pill straddles the black pillarbox edge** (`task2_d.jpg`)
   - Because the multi-camera video is pillarboxed inside a wider black box, the top-left `probe · sped up 2.9×` badge sits half on the black bar and half over the white robot arm, looking cut off and misaligned.
   - **CSS fix**: Shrink-wrap the video frame to its intrinsic aspect ratio (`display: inline-flex; position: relative; max-width: 100%;` centered via `margin-inline: auto;`, with `video, img { display: block; width: auto; max-width: 100%; max-height: 520px; }`), or move the `probe · sped up 2.9×` text out of the overlay into the caption line.

7. **Mobile `UNOFFICIAL` banner squeezes text into a narrow middle column** (`home_m.jpg`)
   - Keeping the badge, 3-line message, and `→` in a single top-aligned flex row leaves dead vertical space under both the badge and arrow.
   - **CSS fix**: Under `@media (max-width: 640px)`, switch to `flex-wrap: wrap; align-items: center; gap: 6px 10px;` (or a two-column grid placing the badge on row 1 and the text + centered `→` across the full width on row 2).

*(Minor polish noted on `task2_d.jpg`: the `About the task` key column leaves ~100px of excess whitespace past `REFERENCE SOLUTION`—narrowing it to `width: 165px`—and darkening the faint `test_cpu_variant` chip border/text in `EVAL LISTS` would tighten that table.)*

## Changes made (verified against new screenshots)

- 1 mobile overflow: the facts table is fixed-layout with a 96px key column on phones; the filter segments scroll inside the column.
- 2 search: wider on desktop (300-420px); full width, like the subset select, on phones.
- 3 filter bar: tighter gaps; the task count sits next to the controls.
- 4 tile pills: smaller; `variant` is a dashed pill like the others.
- 5 instructions: a smaller monospace size in a wider column; kept verbatim (`pre-wrap`), as the agent reads them.
- 6 video overlay: the kind / verifier / speed-up note moved out of the video into the caption under it.
- 7 mobile notice: wraps with the badge on its own line.
- Minor: facts-table key column 170px on desktop.

Round 2 confirmed all round-1 items fixed; the remaining items above were the only significant ones it listed.
