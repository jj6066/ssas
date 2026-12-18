import React from 'react';
import {createRoot} from 'react-dom/client';
import ProjectWorkspace from '../../frontend/src/components/sites/ProjectWorkspace';
import {api} from '../../frontend/src/api/client';
api.request=async(path)=>{
 if(path.endsWith('/calibration'))return {calibration_id:'fixture-calibration',image_control_points:{lt:{x:0,y:0},rt:{x:100,y:0},rb:{x:100,y:100},lb:{x:0,y:100}}};
 if(path.includes('traffic-analysis'))return {intervals:[]};
 if(path.includes('/conflicts?'))return {items:[]};
 throw new Error('隔離驗收：未提供此頁資料');
};
const project={name:'版面驗收專案',projectId:'fixture-project',calibrationId:'fixture-calibration',run:'fixture-run',streams:{tracking:[],aerial:[]},birdEyeBackgrounds:{aerial:{key:'aerial',label:'模擬空拍圖',imageUrl:'test-aerial',streams:[]},sumo:{key:'sumo',label:'SUMO style 路網圖',imageUrl:'test-sumo',streams:[]}}};
createRoot(document.getElementById('root')).render(<main style={{padding:16}}><ProjectWorkspace site={{}} project={project} onEditCalibration={()=>{}}/></main>);
