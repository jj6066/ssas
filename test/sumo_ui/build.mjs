import {createRequire} from 'node:module';
import {copyFileSync,writeFileSync,readdirSync} from 'node:fs';
const require=createRequire(new URL('../../frontend/package.json',import.meta.url));
await require('esbuild').build({entryPoints:['test/sumo_ui/entry.jsx'],bundle:true,outfile:'test/sumo_ui/bundle.js',format:'esm',alias:{'@':'./frontend/src',react:'./frontend/node_modules/react','react-dom':'./frontend/node_modules/react-dom','@radix-ui/react-dialog':'./frontend/node_modules/@radix-ui/react-dialog'},define:{'process.env.NODE_ENV':'"development"'}});
const css=readdirSync('/tmp/ssas-speed-label-candidate/assets').find(f=>f.endsWith('.css')&&f.startsWith('index-'));
copyFileSync('/tmp/ssas-speed-label-candidate/assets/'+css,'test/sumo_ui/style.css');
writeFileSync('test/sumo_ui/index.html','<!doctype html><html lang="zh-Hant"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>SUMO 隔離前臺驗收</title><link rel="stylesheet" href="style.css"><body><div id="root"></div><script type="module" src="bundle.js"></script></body></html>');
