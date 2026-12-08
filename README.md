# EFE-RL splits

The train / dev / test task splits of EFE-RL (formerly sirua), shown for expert review of task quality: every task's instruction,
benchmark, embodiment, mode, subset and variant, with a short video and, where an oracle run exists, its condensed logs.
**Not** the official Embodied First Exam site (that is <https://www.embodied-first-exam.ai/>); it is built on that site's
pages and stylesheet.

No model results or rollouts are shown (the public build drops them). Dev is the registry's `val`.

Static site, served by GitHub Pages from `main`; no build step on the server.

```
index.html, suites/                    every suite, in three groups (train / dev / test); a benchmark in several splits is one suite per split
suite/<split>-<bench>/                 one suite and its tasks (stubs written by scripts/pages.py)
tasks/?task=<split>-<bench>/<task>     one task: video, instruction, facts, run logs
assets/exam.css                        the Embodied First Exam site's stylesheet (this site is built on that site, with permission)
assets/rl.css, assets/rl.js            this site's additions and script
data/site.json, data/tasks-<split>.json   splits, suites, one row per task          (scripts/build_data.py)
data/detail/<split>/<task>.json.gz     per task: instruction, toml facts, condensed run logs
data/covers.json                       one cover per split and suite (scripts/covers.py)
data/hf_media.json                     where each video / poster / cover is on the public HF dataset (scripts/hf_media.py)
```
Videos and posters are not in this repository: they are served from the public Hugging Face dataset
[Embodied-First-Exam-RL/efe-rl-site-media](https://huggingface.co/datasets/Embodied-First-Exam-RL/efe-rl-site-media)
(`site/<split>/<suite>/<task>.mp4|.jpg`, `site/covers/<split>/<suite>.jpg`), staged from the public build only, metadata stripped.

Regenerate (on d16; reads the efe-rl checkout, never writes to it):

```bash
make refs                  # read-only shallow clones of the EFE site (official demos) and efe-rsi (suite lists) into /tmp
make index                 # index existing oracle / no-op / train-only model runs -> ~/.cache/efe-rl-site/runs_index.json
make data [LIMIT=10]       # data/ from the signed split registry (LIMIT: a prototype with N tasks per split)
make media                 # transcode what data/ names (nice, at most 2 ffmpeg jobs)
make public                # public-safe in place (no RT-core-only tasks, no model rollouts), then covers, HF staging, page stubs
make hf-upload UPLOAD_HOST=... UPLOAD_DIR=...   # upload the staged media from the upload host (its own HF login)
make serve                 # http://127.0.0.1:8871/
```
