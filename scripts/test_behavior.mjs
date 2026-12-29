// Check the rendered home, suite and task summaries against per-mode data.
// Run with `node scripts/test_behavior.mjs` at the site root.
import fs from 'node:fs';
import assert from 'node:assert/strict';
const read = p => fs.readFileSync(p, 'utf8');
const load = f => JSON.parse(read(`data/${f}.json`));
const src = read('assets/rl.js');
const make = new Function('document', 'location', 'matchMedia', 'fetch', 'innerWidth',
  src.slice(0, src.indexOf('/* ----', src.indexOf('async function missingPage'))).replaceAll('import.meta.url', JSON.stringify('https://example.org/assets/rl.js?v=20261228b1')) +
  `;return {groupModes, readyPills, suitePage, suitesPage, useSeeds(x) { SEEDS=x }};`);
const nodes = {};
const node = k => nodes[k] ??= {dataset:{},addEventListener(){},querySelector:node,querySelectorAll:()=>[],removeAttribute(){},classList:{toggle(){}}};
const doc = {body:{dataset:{page:'suite'}},querySelector:node,querySelectorAll:()=>[]};
const lib = make(doc, new URL('https://example.org/suite/?id=behavior-1k'),()=>({matches:false}),async path=>{
  assert.match(path,/^\/data\/tasks-(dev|test)\.json\?v=20261228b1$/);
  return {ok:true,json:async()=>JSON.parse(read(path.slice(1).split('?')[0]))};
},390);
const seed=load('seeds'),site=load('site'),covers=load('covers');lib.useSeeds(seed);
const tasks=['dev','test'].flatMap(b=>load(`tasks-${b}`)).filter(t=>t.bench==='behavior-1k');
const g=lib.groupModes(tasks);assert.equal(g.length,72);
for(const x of g){const m=Object.values(x.rep.readiness.modes);assert.equal(x.rep.readiness.task_ready,m.some(v=>v.ready));assert.equal(x.rep.readiness.oracle_ready,m.some(v=>v.ready && v.oracle));}
const count=s=>g.filter(x=>lib.readyPills(x.rep).includes(s)).length;
assert.equal(count('task ready ✓'),37);assert.equal(count('oracle ready ✓'),1);assert.equal(count('1 seed ready'),1);assert.equal(count('smoke-tested'),37);assert.equal(count('on hold'),14);
assert.equal(g.find(x=>x.family==='can_meat').rep.mode,'privileged');
assert.equal(g.find(x=>x.family==='assembling_gift_baskets').rep.mode,'standard');
lib.suitesPage(site,covers);await lib.suitePage(site,covers);
for (const k of ['#suites','#app']) {
 const html=node(k).innerHTML;
 for(const value of ['Task ready</dt><dd>37/72','Oracle ready</dt><dd>1/72','Seed ready</dt><dd>1','37 default starts','33 activities'])assert.ok(html.includes(value),k+' missing '+value);
}
assert.ok(node('#suites').innerHTML.includes('href="/suite/?id=behavior-1k"'));
assert.ok(node('#app').innerHTML.includes('27 activities are ready in both modes, 4 in Standard only and 6 in Privileged only'));
assert.ok(node('#app').innerHTML.includes('picking-up-trash-i00-newton-privileged'));
console.log('Home, suite, 72 activities, readiness evidence and mode preference passed.');
