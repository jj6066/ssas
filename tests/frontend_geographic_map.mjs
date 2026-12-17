// Mocked HTTP contract tests. No production requests or database mutations.
// Run: node tests/frontend_geographic_map.mjs
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';
import { readFileSync } from 'node:fs';
const require = createRequire(new URL('../frontend/package.json', import.meta.url));
const { build } = require('esbuild');
const bundle = await build({entryPoints:['frontend/src/api/geographicMap.js'], bundle:true, write:false, format:'esm', platform:'node'});
const {getGeographicMap, svgFilename, geographicMapError} = await import(`data:text/javascript;base64,${Buffer.from(bundle.outputFiles[0].text).toString('base64')}`);
const calls=[];
let status=200;
const valid={site_id:'site-id',site_name:'地點 & 北向',calibration_id:null,svg:'<svg xmlns="http://www.w3.org/2000/svg"/>',orientation:'north-up',warnings:[]};
let data=valid;
globalThis.fetch=async (url,options)=>{calls.push({url,options});return new Response(JSON.stringify(data),{status,headers:{'Content-Type':'application/json'}});};
assert.deepEqual(await getGeographicMap('site-id'),valid);
assert.equal(calls[0].url,'/api/sites/site-id/geographic-map');
assert.equal(calls[0].options.credentials,'same-origin');
assert.equal(calls[0].options.cache,'no-store');
assert.equal(svgFilename('專案 & 北向'),'專案 & 北向.svg');
assert.equal(svgFilename('a/b:c.mp4'),'a_b_c.mp4.svg');
for(const change of [{site_id:'other'},{site_name:''},{calibration_id:undefined},{svg:null},{orientation:'camera-up'},{warnings:null},{warnings:[42]}]){
 data={...valid,...change};await assert.rejects(getGeographicMap('site-id'),/格式不完整/);
}
for(const code of [401,403,404,422,500,501]){
 status=code;data={detail:'test failure'};const before=calls.length;
 await assert.rejects(getGeographicMap('site-id'),error=>{
  assert.equal(error.status,code);
  assert.equal(geographicMapError(error),'test failure');return true;
 });assert.equal(calls.length,before+1);
}
const source=readFileSync('frontend/src/components/sites/SiteOverviewTab.jsx','utf8');
assert.ok(!source.includes('label="影片"'));
assert.ok(source.indexOf('>地理位置</p>')<source.indexOf('label="分析專案"'));
console.log('Frontend geographic map contract checks passed (mocked HTTP).');

const dialog=readFileSync('frontend/src/components/sites/SiteGeographicMap.jsx','utf8');
assert.ok(!dialog.includes('project-videos'));
assert.ok(!dialog.includes('<select'));
assert.ok(dialog.includes('getGeographicMap(site.id,'));
assert.ok(dialog.includes('svgFilename(state.result.site_name)'));
assert.ok(dialog.includes('max-w-[86.4rem]') && dialog.includes('h-[72vh]'));
