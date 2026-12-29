// Run from the site root: node scripts/test_behavior.mjs
import fs from 'node:fs';
import assert from 'node:assert/strict';
const read = p => fs.readFileSync(p, 'utf8');
const load = name => JSON.parse(read(`data/${name}.json`));
const src = read('assets/rl.js');
const make = new Function('document', 'location', 'matchMedia', 'fetch', 'innerWidth',
  src.slice(0, src.indexOf('/* ----', src.indexOf('async function missingPage')))
    .replaceAll('import.meta.url', JSON.stringify('https://example.org/assets/rl.js')) +
  `;return { behaviorPage, suitesPage, coverOf, mediaOf, useSeeds(x) { SEEDS = x; } };`);
const nodes = {};
const node = k => nodes[k] ??= {value: '', dataset: {}, addEventListener(event, fn) { this[event] = fn; },
  querySelector: node, querySelectorAll: () => [], removeAttribute() {}, classList: {toggle() {}}};
const doc = {body: {dataset: {page: 'suite'}}, querySelector: node, querySelectorAll: () => []};
const snapshot = load('readiness-tasks');
const lib = make(doc, new URL('https://example.org/suite/?id=behavior-1k'), () => ({matches: false}), async path => {
  assert.equal(path, '/data/readiness-tasks.json');
  return {ok: true, json: async () => snapshot};
}, 390);
const B = 'behavior-1k';
const activities = snapshot.tasks.filter(t => t.suite === 'BEHAVIOR-1K').map(t => t.task);
assert.equal(activities.length, new Set(activities).size);
assert.equal(activities.length, snapshot.summary['BEHAVIOR-1K'].tasks);
const manifest = load('hf_media'), covers = load('covers');
for (const bucket of ['train','dev','test']) {
  assert(!covers.covers[bucket]?.[B] && !manifest.covers[bucket]?.[B]);
  for (const t of load(`tasks-${bucket}`).filter(t => t.bench === B)) {
    assert(activities.includes(t.family));
    assert(!t.media && !t.detail && !t.has_log && !manifest.tasks[bucket]?.[t.id]);
    assert(!fs.existsSync(`data/detail/${bucket}/${t.id}.json.gz`));
  }
}
lib.useSeeds(load('seeds'));
lib.suitesPage(load('site'), covers);
await lib.behaviorPage();
const home = node('#suites').innerHTML, suite = node('#app').innerHTML;
for (const html of [home, suite]) {
  assert.match(html, /href="\/readiness\/"/);
  assert.doesNotMatch(html, /37\/72|1\/72|scripted pass|59 with video|behavior-status/);
}
assert.match(home, /Dec 28, 2026/);
assert.doesNotMatch(suite, /<img|<video|huggingface|\.json\.gz|tasks\/\?task=/i);
assert.equal((node('#activity-names').innerHTML.match(/<li>/g) || []).length, activities.length);
node('#activity-search').value = 'wash dog toys';
node('#activity-search').input();
assert.equal(node('#activity-names').innerHTML, '<li>Wash dog toys</li>');
console.log(`Verified ${activities.length} activity names, historical catalog, readiness links, search and media exclusion.`);
