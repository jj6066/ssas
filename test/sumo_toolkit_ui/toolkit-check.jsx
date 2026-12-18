import React from 'react';
import {createRoot} from 'react-dom/client';
import SumoSimulation from './src/components/sites/project/SumoSimulation';
import './src/index.css';
const params = new URLSearchParams(location.search);
const original=window.fetch;
window.fetch=async (url,options)=>{
 if(String(url).includes('/api/')) {
  document.querySelector('#requests').textContent += String(url)+'\n';
  if(String(url).includes('capabilities')) return new Response(JSON.stringify({run_id:'test-run',available:true,permissions:{can_cancel:true},warnings:[],blockers:[]}),{headers:{'content-type':'application/json'}});
  if(String(url).includes('simulations')) return new Response(JSON.stringify({items:[],next_cursor:null}),{headers:{'content-type':'application/json'}});
  if(String(url).endsWith('/artifacts')) return new Response('[]',{headers:{'content-type':'application/json'}});
  throw new Error('Unexpected API');
 }
 if(String(url).includes('.zip')&&params.has('failure')) return new Response('<html>fallback</html>',{headers:{'content-type':'text/html'}});
 return original(url,options);
};
createRoot(document.getElementById('root')).render(<main style={{padding:16, maxWidth:params.has("narrow")?320:undefined}}><SumoSimulation project={{run:params.has('no-run')?null:'test-run'}}/><pre id="requests" hidden /></main>);
