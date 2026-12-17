import React from 'react';
import {createRoot} from 'react-dom/client';
import SiteGeographicMap from '../../frontend/src/components/sites/SiteGeographicMap';
import data from './site-response.json';
window.fetch=async(url)=>{
 if(url!==`/api/sites/${data.site_id}/geographic-map`)throw new Error('Unexpected request '+url);
 return new Response(JSON.stringify(data),{status:200,headers:{'Content-Type':'application/json'}});
};
function Test(){const[open,setOpen]=React.useState(false);return <><button onClick={()=>setOpen(true)}>地理位置</button><SiteGeographicMap site={{id:data.site_id,name:data.site_name}} open={open} onOpenChange={setOpen}/></>;}
createRoot(document.getElementById('root')).render(<Test/>);
