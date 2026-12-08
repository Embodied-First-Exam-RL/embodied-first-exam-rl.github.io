# EFE-RL splits

The train / dev / test task splits of EFE-RL (formerly sirua), shown for expert review of task quality: every task's instruction,
benchmark, embodiment, mode, subset and variant, with a short video and, where an oracle run exists, its condensed logs.
**Not** the official Embodied First Exam site (that is <https://www.embodied-first-exam.ai/>); its look is reused from it.

No model results are shown for dev (the registry's `val`) or test. A train task may show a model rollout, always labelled.

Static site, served by GitHub Pages from `main`; no build step on the server.

```
index.html, train/, dev/, test/        the pages
assets/exam.css                        the EFE site's stylesheet (its look); assets/rl.css, assets/rl.js: this site
data/site.json, data/tasks-<split>.json   splits, suites, one row per task          (scripts/build_data.py)
data/detail/<split>/<task>.json.gz     per task, fetched on open: instruction, toml facts, condensed run logs
data/media.json, media/<bench>/*.mp4|jpg  web videos (H.264, <=480p, <=20 s) and first-frame posters (scripts/media.py)
```

Regenerate (on d16; reads the efe-rl checkout (`sirua_all/sirua`), never writes to it):

```bash
make refs                  # read-only shallow clones of the EFE site (official demos) and efe-rsi (suite lists) into /tmp
make index                 # index existing oracle / no-op / train-only model runs -> ~/.cache/efe-rl-site/runs_index.json
make data [LIMIT=10]       # data/ from the signed split registry (LIMIT: a prototype with N tasks per split)
make media                 # transcode what data/ names (nice, at most 2 ffmpeg jobs)
make serve                 # http://127.0.0.1:8871/
```
