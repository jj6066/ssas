import assert from 'node:assert/strict';
import { parseArgs } from 'node:util';
import { mkdir } from 'node:fs/promises';
import { pathToFileURL } from 'node:url';
const { values } = parseArgs({ options: { 'base-url': { type: 'string' }, 'playwright-module': { type: 'string' }, browser: { type: 'string' }, screenshots: { type: 'string' } } });
for (const key of ['base-url', 'playwright-module', 'browser', 'screenshots']) assert(values[key], `Missing --${key}`);
const { chromium } = await import(pathToFileURL(values['playwright-module']).href);
await mkdir(values.screenshots, { recursive: true });
const browser = await chromium.launch({ executablePath: values.browser, headless: true });
try {
 const page=await browser.newPage({viewport:{width:1440,height:900}});
 const errors=[]; const writes=[]; let saved=true, failGet=false, failPut=false, release;
 const site={id:'time-setting-test',name:'測試地點',membership_role:'analyst'};
 await page.addInitScript(id=>{window.timeTestSiteId=id;},site.id);
 page.on('pageerror',error=>errors.push(error.message));
 await page.route('**/api/**',async route=>{
  const path=new URL(route.request().url()).pathname;
  if(!path.startsWith('/api/')) return route.continue();
  if(path.endsWith('/video-time-settings')) {
   if(route.request().method()==='PUT') {
    writes.push({path,body:route.request().postDataJSON()});
    await new Promise(resolve=>{release=resolve;});
    if(!failPut) saved=route.request().postDataJSON().auto_recognize_time;
    return route.fulfill({status:failPut?500:200,json:failPut?{detail:'測試保存失敗'}:{auto_recognize_time:saved}});
   }
   return route.fulfill({status:failGet?500:200,json:failGet?{detail:'測試讀取失敗'}:{auto_recognize_time:saved}});
  }
  if(path===`/api/sites/${site.id}`)return route.fulfill({json:site});
  if(path.endsWith('/video-uploads'))return route.fulfill({json:{items:[],total:0}});
  if(path.endsWith('/project-videos'))return route.fulfill({json:[]});
  throw new Error(`Unexpected API ${path}`);
 });
 const finish=async()=>{for(let n=0;!release&&n<500;n++)await new Promise(r=>setTimeout(r,10));assert(release);release();release=null;};
 await page.goto(new URL('/tests/site-time-settings.html',values['base-url']).href);
 const checkbox=page.getByRole('checkbox',{name:'自動辨識日期時間',exact:true});
 const upload=page.getByRole('button',{name:'新增 Project',exact:true});
 await page.waitForFunction(()=>document.querySelector('input[type="checkbox"]')?.checked===true);
 assert(await checkbox.isEnabled());assert(await upload.isEnabled());
 await checkbox.click();assert(await checkbox.isDisabled());assert(await upload.isDisabled());
 await finish();await page.waitForFunction(()=>!document.querySelector('input[type="checkbox"]').disabled);
 assert.equal(await checkbox.isChecked(),false);
 assert.deepEqual(writes,[{path:`/api/sites/${site.id}/video-time-settings`,body:{auto_recognize_time:false}}]);
 await page.reload();await page.waitForFunction(()=>document.querySelector('input[type="checkbox"]')?.disabled===false);
 assert.equal(await checkbox.isChecked(),false);
 failPut=true;await checkbox.click();await finish();await page.getByText('測試保存失敗',{exact:true}).waitFor();
 assert.equal(await checkbox.isChecked(),false);assert(await upload.isDisabled());
 failPut=false;await page.getByRole('button',{name:'重新讀取',exact:true}).click();
 await page.waitForFunction(()=>!document.querySelector('input[type="checkbox"]').disabled);
 await checkbox.click();await finish();await page.waitForFunction(()=>document.querySelector('input[type="checkbox"]').checked===true);
 await page.screenshot({path:`${values.screenshots}/site-time-desktop.png`,fullPage:true});
 failGet=true;await page.reload();await page.getByText('測試讀取失敗',{exact:true}).waitFor();assert(await checkbox.isDisabled());assert(await upload.isDisabled());
 failGet=false;await page.getByRole('button',{name:'重新讀取',exact:true}).click();await page.waitForFunction(()=>!document.querySelector('input[type="checkbox"]').disabled);
 await page.setViewportSize({width:390,height:844});await page.screenshot({path:`${values.screenshots}/site-time-mobile.png`,fullPage:true});
 assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
 assert.deepEqual(errors,[]);assert.equal(writes.length,3);
 console.log('PASS: ordinary member checkbox, GET state, exact PUT, save lock and upload gate, reload persistence, failed save/read, recovery, mobile; mocked API only');
} finally {await browser.close();}
