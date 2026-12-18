// node tests/frontend_sumo_simulation.mjs — mocked HTTP only; no production mutations.
import assert from 'node:assert/strict';
import {createRequire} from 'node:module';
const require=createRequire(new URL('../frontend/package.json',import.meta.url));
const {build}=require('esbuild');
async function module(path){const b=await build({entryPoints:[path],bundle:true,write:false,format:'esm',platform:'node'});return import(`data:text/javascript;base64,${Buffer.from(b.outputFiles[0].text).toString('base64')}`);}
const {trajectoryWindows,positionAt,indexTracks,sortVehicles,chartSegments,formatNumber,afterTime,vehicleLabel,sceneLabelKeys}=await module('frontend/src/lib/sumoPlayback.js');
const {collectPages,getTrajectoryWindow,sumoApi,artifactLink}=await module('frontend/src/api/sumoSimulation.js');
const policy={max_observed_gap_s:1,max_simulated_gap_s:.5};
const point=(time,x,extra={})=>({source:'observed',vehicle_id:'1',segment_id:'a',time_s:time,x_m:x,y_m:0,heading_rad:0,speed_mps:4,...extra});
assert.equal(positionAt([point(0,0),point(1,10)],.5,true,policy).x_m,5);
assert.equal(positionAt([point(0,0),point(1,10)],.5,false,policy).x_m,0);
for(const points of [[point(0,0),point(2,10)],[point(0,0),point(1,10,{segment_id:'b'})]])assert.equal(positionAt(points,.5,true,policy),null);
assert.equal(positionAt([point(1,0)],0,true,policy),null);
assert.equal(positionAt([point(1,0)],2,true,policy),null);
assert.equal(positionAt([point(0,0,{speed_mps:null}),point(1,10)],.5,true,policy).speed_mps,null);
assert.equal(positionAt([point(0,0,{speed_mps:0}),point(1,10,{speed_mps:0})],.5,true,policy).speed_mps,0);
const wrapped=positionAt([point(0,0,{heading_rad:Math.PI-.1}),point(1,10,{heading_rad:-Math.PI+.1})],.5,true,policy);
assert.ok(Math.abs(wrapped.heading_rad-Math.PI)<1e-12);
assert.equal(chartSegments([point(0,0),point(1,1,{segment_id:'b'})]).length,2);
assert.equal(indexTracks([point(1,1),point(0,0)]).get('observed:1')[0].time_s,0);
assert.equal(vehicleLabel('V0042'),'42'); assert.equal(vehicleLabel('0000'),'0');
const labels=[point(0,0),point(0,1,{source:'simulated'}),point(0,2,{source:'simulated',vehicle_id:'2'})];
assert.deepEqual([...sceneLabelKeys(labels,'overlay')],['observed:1','simulated:2']);
assert.deepEqual([...sceneLabelKeys(labels,'simulated')],['simulated:1','simulated:2']);
assert.deepEqual([...sceneLabelKeys(labels,'observed')],['observed:1']);
assert.equal(formatNumber(null),'—');assert.equal(formatNumber(0),'0');assert.ok(afterTime(900)>900);
const rows=[{vehicle_id:'2',speed:null},{vehicle_id:'10',speed:1},{vehicle_id:'1',speed:0}];
assert.deepEqual(sortVehicles(rows,'speed',true).map(v=>v.vehicle_id),['10','1','2']);
assert.deepEqual(sortVehicles(rows,'vehicle_id',false).map(v=>v.vehicle_id),['1','2','10']);
let calls=[], handler;
globalThis.fetch=async(url,options)=>{calls.push({url,options});return handler(url,options);};
const json=(d,status=200)=>new Response(JSON.stringify(d),{status,headers:{'content-type':'application/json'}});
handler=url=>{const u=new URL(url,'http://test');const cursor=u.searchParams.get('cursor');return json({simulation_id:'sim',source:'both',start_s:0,end_s:1,samples:[point(cursor?1:0,cursor?1:0)],complete:!!cursor,next_cursor:cursor?null:'p2'});};
const samples=await getTrajectoryWindow('sim',0,1,new AbortController().signal);
assert.equal(samples.length,2);assert.equal(calls.length,2);assert.ok(calls[1].url.endsWith('cursor=p2'));assert.equal(calls[0].options.credentials,'same-origin');
handler=()=>json({items:[{vehicle_id:'1'}],next_cursor:null});assert.equal((await collectPages('/api/sumo-simulations/sim/vehicles',{},'items')).length,1);
handler=()=>json({simulation_id:'other',source:'both',start_s:0,end_s:1,samples:[],complete:true,next_cursor:null});await assert.rejects(getTrajectoryWindow('sim',0,1),/所屬/);
handler=()=>json({items:[],next_cursor:'again'});await assert.rejects(collectPages('/api/sumo-simulations/sim/vehicles',{},'items'),/重複/);
const ac=new AbortController();handler=()=>{ac.abort();return json({items:[],next_cursor:null});};await assert.rejects(collectPages('/api/sumo-simulations/sim/vehicles',{},'items',ac.signal),e=>e.name==='AbortError');
const payload={source_token:'original',seed:42};handler=()=>json({simulation_id:'sim'},202);await sumoApi.create('run',payload,'key-1');const c=calls.at(-1);assert.equal(c.options.method,'POST');assert.equal(c.options.headers.get('Idempotency-Key'),'key-1');assert.deepEqual(JSON.parse(c.options.body),payload);
const n=calls.length;handler=()=>json({detail:{code:'source_not_ready',message:'尚未檢查'}},409);await assert.rejects(sumoApi.create('run',payload,'key-1'),/尚未檢查/);assert.equal(calls.length,n+1);
assert.equal(artifactLink({content_url:'https://other/file'}),null);assert.equal(artifactLink({content_url:'/api/artifacts/abc/content'}),'/api/artifacts/abc/content');
console.log('SUMO playback and mocked HTTP contract checks passed.');

// Regression: decimal origins can exceed an exact 60-second API cap on subtraction.
assert.ok(120.4 - 60.4 > 60);
for (const [start, end, cap] of [[0.4, afterTime(438), 60], [60.4,120.4,60], [0.400032,afterTime(416),60], [1,afterTime(1),60], [0,afterTime(120),60]]) {
 const windows=[...trajectoryWindows(start,end,cap)];
 assert.equal(windows[0][0],start); assert.equal(windows.at(-1)[1],end);
 windows.forEach(([a,b],i)=>{assert.ok(b>a && b-a<=cap);if(i)assert.equal(a,windows[i-1][1]);});
 const samples=[start,end-Number.EPSILON*Math.max(1,Math.abs(end)),...windows.slice(1).map(w=>w[0])];
 for(const t of samples) assert.equal(windows.filter(([a,b])=>t>=a&&t<b).length,1);
}
console.log('Decimal time-window continuity and strict API limit checks passed.');
