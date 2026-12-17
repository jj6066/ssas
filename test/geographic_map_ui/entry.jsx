import React from 'react';
import { createRoot } from 'react-dom/client';
import SiteGeographicMap from '../../frontend/src/components/sites/SiteGeographicMap';
import {validateGeographicSvg} from '../../frontend/src/api/geographicMap';
window.validateGeographicSvg=validateGeographicSvg;
window.testMode=new URLSearchParams(location.search).get('mode') || 'missing';
window.fetch=async(url)=>{
 const json=(value,status=200)=>new Response(JSON.stringify(value),{status,headers:{'Content-Type':'application/json'}});
 if(url.endsWith('project-videos'))return json([{project_id:'one',filename:'測試影片一.mp4'},{project_id:'two',filename:'測試影片二.mp4'}]);
 if(window.testMode==='missing')return json({detail:'Not Found'},404);
 const name=url.includes('/two/')?'第二個專案':'契約測試專案';
 return json({project_id:url.includes('/two/')?'two':'one',project_name:name,orientation:'north-up',warnings:['測試圖形，非正式地圖'],svg:`<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 800 500"><rect width="800" height="500" fill="white"/><text x="30" y="40">${name}</text><text x="740" y="40">N ↑</text><rect x="300" y="120" width="150" height="250" fill="none" stroke="blue"/></svg>`});
};
function Harness(){const[open,setOpen]=React.useState(false);return <><button onClick={()=>setOpen(true)}>地理位置</button><SiteGeographicMap site={{id:'test-site'}} open={open} onOpenChange={setOpen}/></>;}
createRoot(document.getElementById('root')).render(<Harness/>);

const safe=`<svg xmlns="http://www.w3.org/2000/svg"><path fill="url('#road')"/></svg>`;
const unsafe=['<svg>', '<html/>', '<svg xmlns="http://www.w3.org/2000/svg"><script/></svg>', '<svg xmlns="http://www.w3.org/2000/svg"><image href="https://example.com/a"/></svg>', '<svg xmlns="http://www.w3.org/2000/svg" onload="x()"/>'];
let count=0;validateGeographicSvg(safe);for(const svg of unsafe){try{validateGeographicSvg(svg);}catch{count++;}}
const proof=document.createElement('p');proof.textContent=`SVG validation ${count===unsafe.length?'PASS':'FAIL'} (${count}/${unsafe.length})`;document.body.append(proof);
