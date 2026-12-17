import React from 'react';
import {createRoot} from 'react-dom/client';
import SumoSimulation from '../../frontend/src/components/sites/project/SumoSimulation';
import data from './responses.json';
const params=new URLSearchParams(location.search), scenario=params.get('scenario')||'success';
let posted=false, failedOnce=false, cancelled=false, firstPost=null;
const json=(body,status=200)=>new Response(JSON.stringify(body),{status,headers:{'content-type':'application/json'}});
const record=[];
window.fetch=async(url,options={})=>{
 const u=new URL(url,location.href), method=options.method||'GET';record.push({path:u.pathname,method});document.getElementById('requests').textContent=`隔離請求 ${record.length} 次；POST ${record.filter(r=>r.method==='POST').length} 次`;
 if(scenario==='unavailable')return json({detail:'Not Found'},404);
 if(u.pathname.endsWith('/sumo-capabilities'))return json(data.capabilities);
 if(method==='POST'&&u.pathname.endsWith('/cancel')){cancelled=true;return json({...data.queued,status:'cancelling'});}
 if(method==='POST'){
  const fingerprint=options.headers.get('Idempotency-Key')+'|'+options.body;
  if(!firstPost)firstPost=fingerprint;else if(firstPost!==fingerprint)throw new Error('重試變更冪等鍵或請求');
  posted=true;if(scenario==='retry'&&!failedOnce){failedOnce=true;throw new TypeError('測試：回應中斷');}
  return json(data.queued,202);
 }
 if(u.pathname.endsWith('/sumo-simulations'))return json(scenario==='retry'&&!posted?{items:[],next_cursor:null}:data.history);
 const part=u.pathname.split('/').at(-1);
 if(part===data.detail.simulation_id)return json(cancelled?{...data.queued,status:'cancelled',phase:'cancelled',poll_after_ms:null}:scenario==='running'||posted?data.queued:data.detail);
 if(['scene','comparison','artifacts'].includes(part))return json(data[part]);
 if(part==='vehicles') { const page=Number(u.searchParams.get('cursor')||0);return json({items:data.vehicles.items.slice(page,page+1),next_cursor:page+1<data.vehicles.items.length?String(page+1):null}); }
 if(part==='trajectories'){
  const start=Number(u.searchParams.get('start_s')),end=Number(u.searchParams.get('end_s')),vid=u.searchParams.get('vehicle_id');
  const points=data.samples.filter(p=>p.time_s>=start&&p.time_s<end&&(!vid||p.vehicle_id===vid));
  const offset=Number(u.searchParams.get('cursor')||0),size=13,next=offset+size<points.length?String(offset+size):null;
  return json({simulation_id:data.detail.simulation_id,source:'both',start_s:start,end_s:end,samples:points.slice(offset,offset+size),next_cursor:next,complete:!next});
 }
 throw new Error('Unexpected isolated request '+url);
};
createRoot(document.getElementById('root')).render(<main className="mx-auto max-w-[1500px] space-y-4 p-5"><div className="rounded bg-amber-100 p-2 text-sm">隔離驗收：合成來源經原生 SUMO 執行，所有請求由測試頁攔截。<span id="requests" /></div><SumoSimulation project={{run:data.run_id,name:'SUMO 前臺隔離驗收'}}/></main>);
