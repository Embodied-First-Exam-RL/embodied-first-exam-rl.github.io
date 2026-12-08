# Neon code review of the site rebuild

Model: gemini-4-neon (mm exec). Input: assets/rl.js, scripts/hf_media.py, scripts/pages.py, scripts/covers.py in full and the diff of Makefile and scripts/build_data.py. Verbatim findings (internal host and path names replaced by placeholders), then what was done.

## Findings

Ranked findings from highest to lowest impact:

1. **`Makefile:46-47` (`bug` / public-safety)** — Hardcodes internal host, username, and filesystem path (`UPLOAD_HOST ?= <upload-host>`, `UPLOAD_DIR ?= <upload-dir>`) plus `~/miniconda3/bin/hf` (`Makefile:63`) in a public repo.
   - **Fix:** Remove the hardcoded defaults, require `UPLOAD_HOST` and `UPLOAD_DIR` via environment or an untracked local config, fail fast in `hf-upload` when unset (`: "$${UPLOAD_HOST:?}"`), and make the `hf` binary configurable (`HF_BIN ?= hf`).

2. **`scripts/hf_media.py:83-109` (`bug` / public-safety)** — No check that `data/tasks-<sp>.json` and `data/covers.json` passed `scripts/public_filter.py`. Running `make hf-stage` standalone before `make public` silently skips `kind == 'model'` tasks, **still stages/publishes RT-core-only tasks** that have oracle/initial videos, and copies `covers.json` entries without checking `sp in ('train', 'dev', 'test')`, `c.get('kind')`, `c.get('model')`, or that `c['task']` is in the staged public tasks.
   - **Fix:** Have `public_filter.py` write a marker (e.g. in `site.json`) and assert it in `hf_media.py`, `covers.py`, and `pages.py`; also abort in `hf_media.py` if any task has `rollout`, `media.model`, or an disallowed `media.kind`, restrict `covers` to `('train', 'dev', 'test')`, and verify each cover's `task` exists in `out['tasks'][sp]` and has an allowed `kind`.

3. **`scripts/hf_media.py:94-97, 106-109` (`bug` / path containment + URL encoding)** — `dst = stage / rel` is never validated for path containment (`t['bench']`, `t['id']`, `sp`, and `b` are interpolated without `SLUG` or `is_relative_to((stage / 'site').resolve())`), allowing `..` traversal outside `stage/site`. Additionally, `entry[key]` / `out['covers'][sp][b]` write raw `rel` without percent-encoding segments, so any task ID containing `#`, `?`, `%`, or spaces produces a broken Hugging Face URL in `assets/rl.js:59, 65`.
   - **Fix:** Validate `sp`, `bench`, and each path segment of `t['id']` (or require `SLUG`), verify `(stage / rel).resolve().is_relative_to((stage / 'site').resolve())`, and store `f'{urllib.parse.quote(rel, safe="/")}?v={vhash(...)}'` in `data/hf_media.json`.

4. **`scripts/hf_media.py:33-34` (`bug` / stale-file cache)** — `clean_copy` skips recopying whenever `dst.stat().st_mtime >= src.stat().st_mtime`. If a suite's cover switches to an older task (e.g., after `public_filter.py` drops a newer task) or a source file is replaced with an older timestamp, `dst` silently keeps the **old** staged video/image—potentially a dropped/model/RTX-only asset.
   - **Fix:** Key the skip check on source content hash (e.g., store a tiny sidecar manifest of `{rel: src_sha1}` in `stage`) instead of mtime comparison.

5. **`Makefile:61-63` (`risk` / destructive upload & quoting)** — `hf-upload` runs `rsync -a --delete $(HF_STAGE)/ ...` and `hf upload ... --delete "site/**"` without checking that `$(HF_STAGE)` is populated or that the sensitive scan passed, and leaves `$(HF_STAGE)`, `$(UPLOAD_DIR)`, and `$(HF_REPO)` unquoted in the shell/SSH command. An empty/missing `HF_STAGE` wipes the live dataset.
   - **Fix:** Guard `hf-upload` with `test -f "$(HF_STAGE)/README.md" && test -d "$(HF_STAGE)/site"`, gate on the sensitive-scan check, and quote all paths/variables (using `shlex`/single-quote-safe passing to `ssh`).

6. **`assets/rl.js:25` (`bug` / URL parsing crash)** — Top-level `location.pathname.slice(BASE.length).split('/').filter(Boolean).map(decodeURIComponent)` throws `URIError` on any malformed percent-encoding in the URL (e.g. `/suite/%E0%A4%A`), aborting module execution before `chrome()` or `missingPage()` runs and leaving a blank page. Also `.slice(BASE.length)` assumes `location.pathname.startsWith(BASE)`.
   - **Fix:** Check `location.pathname.startsWith(BASE)` and wrap `decodeURIComponent` in a helper that returns the raw segment on `URIError`.

7. **`assets/rl.js:240` (`bug` / hash selector crash)** — `if (location.hash) $(location.hash)?.scrollIntoView()` passes untrusted `location.hash` into `document.querySelector()`, which throws `DOMException` on invalid CSS selectors (e.g., `#123`, `#a/b`, `#foo:bar`), triggering the top-level `catch` at `assets/rl.js:450-452` and displaying a false `"The data could not be loaded"` banner.
   - **Fix:** Replace with `document.getElementById(safeDecode(location.hash.slice(1)))?.scrollIntoView()`.

8. **`assets/rl.js:38-42` (`bug` / missing HTTP error check)** — `getGz()` never checks `r.ok`. A 404/500 HTML response (or missing `t.detail`) is decoded as text and fails in `JSON.parse` with `Unexpected token '<'` instead of an HTTP status error.
   - **Fix:** Mirror `getJSON`: reject with `new Error(\`${p}: HTTP ${r.status}\`)` when `!r.ok`, guard `!p`, and check `buf.length >= 2` before inspecting gzip magic bytes.

9. **`scripts/hf_media.py:36-43` (`bug` / ffmpeg flags & temp cleanup)** — Three issues in `clean_copy`:
   - Re-encoding a single JPEG omits `-frames:v 1 -update 1` (present in `scripts/covers.py:72`), which fails on ffmpeg 7+.
   - MP4 copy omits `-map 0:v:0 -an -sn -dn` (so non-video/data/timecode tracks that can carry metadata are copied through) and compares `src.suffix == '.mp4'` case-sensitively. Note also that `-c copy` preserves H.264 SEI user-data NAL units (consider `-bsf:v filter_units=remove_types=6` if source encoders embed paths/flags in SEI).
   - If `ffmpeg` fails, the `.part` file (`tmp`) is left behind in `stage/site`.
   - **Fix:** Add `-frames:v 1 -update 1` for images, `-map 0:v:0 -an -sn -dn` for `.mp4` (using `.lower()`), and clean up `tmp` in a `try/except`.

10. **`scripts/covers.py:71-74` (`bug` / metadata stripping & determinism)** — `frame()` does not pass `-map_metadata -1 -fflags +bitexact -flags +bitexact`, so EXIF/comments/encoder strings from source media can leak into repo-committed `media/covers/*.jpg`, and output bytes are not guaranteed deterministic. Also `scale='min(640,iw)':-2` can emit an odd width when `iw < 640` and odd (problematic for 4:2:0 JPEG).
    - **Fix:** Add `-map_metadata -1 -fflags +bitexact -flags +bitexact` and use `scale='trunc(min(640,iw)/2)*2':-2`.

11. **`assets/rl.js:189-198` (`bug` / headWall column math)** — `per = Math.ceil(pool.length / n)` with `pool.slice(i * per, i * per + per)` starves the last column whenever `pool.length % 6` is small (e.g., 31 covers gives `per = 6` → columns 0–4 get 6 tiles, column 5 gets **1 tile**), leaving a visibly sparse/broken column.
    - **Fix:** Distribute round-robin (`pool.filter((_, idx) => idx % n === i)`) so columns differ by at most 1 tile.

12. **`assets/rl.js:91-96, 291, 394` (`bug` / failed media fallback)** — The global `error` handler only handles `<img>`, not `<video>`. On `suitePage` (`assets/rl.js:291`, no `controls`) and `taskPage` (`assets/rl.js:394`), a failed video/poster shows a blank/broken video element instead of falling back to `placeholder(...)`. Also `mediaOf`/`coverOf` (`assets/rl.js:59, 65`) return `url(undefined)` (`BASE`) if `m.video`/`m.poster`/`c.video` is absent.
    - **Fix:** Attach an `error` listener to hero/task `<video>` elements that swaps to the `<img>` (with `data-ph`) or `placeholder(...)`, and guard empty `m.video`/`m.poster`/`c.video` before calling `url()`.

13. **`assets/rl.js:244-254, 430-435` (`bug` / legacy redirect & 404 edge cases)** —
    - In `missingPage` (`assets/rl.js:431`), any 404 URL carrying `?task=` or `?suite=` without `split` (e.g., `/bad/path?task=train-robocasa365/foo` or `/suite/bad?task=x`) enters `legacyRedirect`, finds `sp === ''`, and silently redirects to `suites/` instead of resolving `splitId(task.split('/')[0])` or showing 404.
    - In `legacyRedirect` (`assets/rl.js:246`), `SEGS[2]` truncates task IDs containing `/` (compare `assets/rl.js:30` which uses `.slice(1).join('/')`).
    - In `taskPage` (`assets/rl.js:361-366`), `/tasks/?task=train-robocasa365` (no `/<id>`) fetches `tasks-train.json` before rendering an empty `<code></code>` in the 404 message.
    - **Fix:** In `legacyRedirect`, use `SEGS.slice(2).join('/')` for path tasks, infer `[sp, id]` from `splitId(task.split('/')[0])` when `split` is missing, validate `id` exists in `sp.suites` (or fall back to `notFound`), and in `taskPage` check `if (!TASK)` before fetching.

14. **`assets/rl.js:230, 395` (`risk` / unescaped values in `innerHTML`)** —
    - `assets/rl.js:230`: `href="#${s.id}"` omits `esc()` (unlike `id="${esc(sp.id)}"` on line 234).
    - `assets/rl.js:395`: `info.src_s` and `info.s` from `data/media.json` are interpolated raw into `innerHTML` without `esc()` or `Number()`.
    - `assets/rl.js:154`: unused `suiteGrid` interpolates `${title}` unescaped.
    - **Fix:** Wrap `s.id`, `info.src_s`, and `info.s` with `esc(...)` (or `Number(...)` for durations), and delete dead `suiteGrid`.

15. **`assets/rl.js:61-66, 413-426` (`risk` / public-safety defense in depth)** — `mediaOf` (`assets/rl.js:57`) enforces `!KIND[m.kind] || m.model`, but `coverOf` (`assets/rl.js:61-66`) performs no check on `c.kind` or `c.model`, and `runBlock` (`assets/rl.js:413-426`) renders any `d.run` even if `run.model` / `run.rollout` were present.
    - **Fix:** Add `if (!c || !KIND[c.kind] || c.model) return null;` in `coverOf` (and drop unused `tasksById` param), and reject `run.model || run.rollout` in `runBlock`.

16. **`scripts/covers.py:33-37, 117` (`bug` / path containment bypass & incomplete guard)** —
    - `public_path()` checks `rel.startswith('media/covers/')` on the *raw* string, which is bypassed by `media/./covers/...` or `media/x/../covers/...`.
    - Line 117 checks `t.get('rollout') or (t.get('media') or {}).get('kind') == 'model'`, missing `(t.get('media') or {}).get('model')` or unknown media kinds.
    - **Fix:** Check `not p.is_relative_to((root / 'media/covers').resolve())` after `.resolve()`, and check `(m.get('model') or m.get('kind') not in RANK)` in the line 117 guard.

17. **`scripts/pages.py:47-56` (`bug` / destructive cleanup before validation)** — `shutil.rmtree(sub)` wipes all existing `suite/*` directories before reading `data/tasks-<sp>.json` or validating `SLUG.match(b)`. Any read or slug error leaves `suite/` empty or half-built. Also skips removing stale symlinks.
    - **Fix:** Load and validate all splits/benches (and the `public_filter` guard) first, then write/replace directories and remove only stale entries not in the generated set.

18. **`assets/rl.js:291, 394` (`bug` / accessibility — reduced motion)** — Unlike `hoverPlay` and `headWall`, `suitePage` and `taskPage` hardcode `autoplay` on `<video>` even when `prefers-reduced-motion: reduce` is set, and `suitePage`'s cover video has no `controls` to pause it.
    - **Fix:** Omit `autoplay` when `matchMedia('(prefers-reduced-motion: reduce)').matches`, and provide `controls` (or a play/pause toggle) on `suitePage`.

19. **`assets/rl.js:11, 75, 105` (`bug` / accessibility — duplicate SVG ID)** — `MARK` defines `<mask id="efe-holes">` and is rendered twice on every page (navbar and footer), producing duplicate `id="efe-holes"` in the DOM (invalid HTML and a known WebKit/Safari mask-rendering hazard).
    - **Fix:** Make `mark(id)` take a unique mask ID (`efe-holes-nav`, `efe-holes-foot`) or remove the `<mask>` in favor of a compound path.

20. **`assets/rl.js:343-348` (`bug` / accessibility + performance — full re-render on "Show more")** — Clicking "Show more" rebuilds `#tasks` `innerHTML` from scratch, re-creating all prior cards, re-running `hoverPlay` on all of them, and destroying the focused button (dropping keyboard/screen-reader focus to `<body>`).
    - **Fix:** Append only `hits.slice(prevLimit, state.limit)` to `.task-grid`, bind `hoverPlay` only to the new cards, and update the button in place (moving focus to the first newly appended card when the button is removed).

21. **`assets/rl.js:157-176` (`bug` / hover video races & resource usage)** —
    - `pointerenter` does not call `clearTimeout(timer)` before scheduling a new timeout.
    - An in-flight `v.play()` promise from an earlier hover can race with a subsequent hover (`over` is a single boolean rather than a generation token).
    - Setting `v.src` and only calling `v.pause()` on `pointerleave` lets the browser continue downloading the full MP4 in the background across every hovered card and leaves errored `<video>` elements stuck without retry.
    - **Fix:** Track a hover generation counter (`++gen`), clear `timer` on `pointerenter`, pause on `visibilitychange`, and on `pointerleave` reset `v.removeAttribute('src'); v.load()` if the video hasn't buffered/played yet (or on `error`).

22. **`assets/rl.js:329, 311, 322-328` (`bug` / filter & search edge cases)** —
    - Line 329 interpolates optional fields (`t.family`, `t.robot`, `t.subset_label`) directly into `HAY`, so missing fields add literal `"undefined"` / `"null"` to searchable text.
    - Line 311 renders `<option>${esc(x)}</option>` without an explicit `value="${esc(x)}"`, risking mismatch if a subset label has leading/trailing whitespace.
    - Line 322 (`click` handler on `.seg`) doesn't `clearTimeout(typing)`, allowing a pending search debounce to trigger a redundant `draw()`.
    - **Fix:** Build `HAY` with `[...].filter(Boolean).join(' ').toLowerCase()`, add `value="${esc(x)}"` to `<option>`, and `clearTimeout(typing)` on segment clicks.

23. **`scripts/hf_media.py:111-115` (`risk` / stale cleanup & determinism)** —
    - Stale cleanup (`f.is_file()`) misses broken symlinks (`f.is_symlink()`) and leaves behind empty suite directories under `stage/site`.
    - `data/hf_media.json` is written without `sort_keys=True` (and without sorting tasks by `t['id']`), risking noisy diffs.
    - **Fix:** Unlink `f.is_file() or f.is_symlink()`, prune empty directories bottom-up, and serialize with `sort_keys=True`.

24. **`assets/rl.js:442, 358` (`nit` / performance — request waterfall & unused fetch)** — `taskPage` takes unused `cov` (`assets/rl.js:358`) yet `start` (`assets/rl.js:442`) blocks rendering on `data/covers.json` for every page; on `suite` and `tasks` pages `SPLIT` is already known at load time, so `data/tasks-${SPLIT}.json` (and `data/media.json` on `tasks`) waits an extra round trip behind `site.json`.
    - **Fix:** Fetch `data/covers.json` only on `home`/`suites`/`suite`, and kick off `data/tasks-${SPLIT}.json` (and `data/media.json` on `tasks`) in the initial `Promise.all` when `SPLIT` is non-empty.

25. **`assets/rl.js:392, 77-83, 398` (`nit` / accessibility)** —
    - `taskPage` renders the task title as `<h2>` with no `<h1>` on the page (`assets/rl.js:392`).
    - `#menu-toggle` lacks `aria-controls` and never closes on `Escape` or anchor-link click (`assets/rl.js:77-83`).
    - `<span class="spin"></span>` (`assets/rl.js:398`) and decorative arrows `→` / `↗` lack `aria-hidden="true"`.
    - **Fix:** Use `<h1>` for the task title (styled to match), wire `aria-controls` + `Escape`/link close on the nav menu, and add `aria-hidden="true"` to decorative icons/arrows.

26. **`scripts/covers.py:82, 126` (`nit` / candidate cap & inconsistent slug handling)** —
    - `for t in cands[:6]:` counts candidates whose files are missing on disk against the 6-candidate cap, which can yield no cover even when candidate #7 has valid media.
    - `if not SLUG.match(b): continue` silently skips invalid slugs for `covers` while still emitting them into `sims[sp]` (`scripts/covers.py:123`), unlike `pages.py:54` which raises `SystemExit`.
    - **Fix:** Filter `cands` to tasks with an existing `public_path` before slicing `[:6]`, and raise `SystemExit` on invalid slugs consistently with `pages.py`.

## Disposition

Fixed: 1 (no host / path defaults in the Makefile; `HF_BIN`; the target fails when they are unset), 2 (`public_filter.py` marks `site.json`
`public_filtered`; covers.py and hf_media.py refuse unfiltered data and any rollout / model / unknown video kind; covers are only staged
for staged public tasks), 3 (slug check, containment of every staged path, percent-encoded paths in the manifest), 4 (the staging skip
is keyed on the source's sha1, not mtimes), 5 (guards against an empty stage; quoting), 6 (safe URL decoding), 7 (`getElementById`
for the hash), 8 (`getGz` checks the HTTP status), 9 (video stream only, `-frames:v 1 -update 1`, temp cleanup), 10 (covers without
metadata, bitexact, even width), 11 (round-robin wall columns), 12 (a failed video becomes the placeholder; guards on missing paths),
13 (legacy redirect: multi-segment task ids, unknown suites, no fetch for an empty task), 14 (escaping / `Number()`; dead code
removed), 15 (`coverOf` and `runBlock` reject model runs), 16 (containment checked after `resolve()`; stronger guard), 17 (pages.py
validates before it removes anything and removes only stale stubs), 18 (no autoplay under reduced motion; controls on the cover
video then), 19 (unique mask id per logo copy), 22 (search text without `undefined`; option values; debounce cleared), 23 (symlinks,
empty dirs, `sort_keys`), 25 (task title is an h1; spinner aria-hidden), 26 (candidates without files are skipped before the cap;
bad slugs fail).

Not changed: 20 ("Show more" re-renders the grid; at most a few hundred tiles, kept simple), 21 (hover video: a 150 ms intent delay
already avoids most downloads), 24 (request waterfall: the pages are small; left for later).
