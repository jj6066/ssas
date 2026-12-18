import assert from 'node:assert/strict';
import { readFileSync, mkdtempSync, writeFileSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { pathToFileURL } from 'node:url';
import { webcrypto } from 'node:crypto';
import { verifyToolkit } from '../frontend/build/sumoToolkit.js';
import { fetchToolkit } from '../frontend/src/lib/sumoToolkitDownload.js';
const directory = new URL('../frontend/src/assets/sumo-toolkit/', import.meta.url);
const meta = verifyToolkit(directory);
const bytes = readFileSync(new URL(meta.filename, directory));
const toolkit = { ...meta, url: '/assets/test-toolkit.zip' };
let requests = 0, redirected = '';
globalThis.window = { location: { origin: 'http://localhost', pathname: '/projects', assign: value => { redirected = value; } }, dispatchEvent() {} };
Object.defineProperty(globalThis, 'crypto', { configurable: true, value: webcrypto });
function respond(body, status = 200, type = 'application/zip') {
  globalThis.fetch = async (url, options) => { requests++; assert.equal(url, 'http://localhost/assets/test-toolkit.zip'); assert.equal(options.redirect, 'error'); return new Response(body, { status, headers: { 'content-type': type } }); };
}
respond(bytes);
assert.equal((await fetchToolkit(toolkit)).size, bytes.length); assert.equal(requests, 1);
for (const [body, status, type] of [['missing',404,'text/plain'],['<html>fallback</html>',200,'text/html'],['',200,'application/zip'],[bytes.subarray(1),200,'application/zip'],[Buffer.alloc(bytes.length),200,'application/zip']]) {
 respond(body,status,type); await assert.rejects(fetchToolkit(toolkit));
}
const corrupt = Buffer.from(bytes); corrupt[corrupt.length - 1] ^= 1;
respond(corrupt); await assert.rejects(fetchToolkit(toolkit), /SHA-256/);
respond(bytes); await assert.rejects(fetchToolkit({ ...toolkit, url: 'https://example.org/file.zip' }));
respond('{}',401,'application/json'); await assert.rejects(fetchToolkit(toolkit)); assert.match(redirected,/login/);
respond('{}',403,'application/json'); await assert.rejects(fetchToolkit(toolkit));
globalThis.fetch = async () => { throw new TypeError('offline'); }; await assert.rejects(fetchToolkit(toolkit));
Object.defineProperty(globalThis, 'crypto', { configurable: true, value: undefined });
respond(bytes); assert.equal((await fetchToolkit(toolkit)).size, bytes.length);
const dir = mkdtempSync(`${tmpdir()}/ssas-toolkit-validation-`); const url = pathToFileURL(`${dir}/`);
try {
 assert.equal(verifyToolkit(url), null);
 writeFileSync(new URL('toolkit.json',url), JSON.stringify(meta)); assert.throws(() => verifyToolkit(url));
 writeFileSync(new URL(meta.filename,url),corrupt); assert.throws(() => verifyToolkit(url));
 writeFileSync(new URL(meta.filename,url),bytes); assert.equal(verifyToolkit(url).version,meta.version);
} finally { rmSync(dir,{recursive:true}); }
console.log('Toolkit download: valid ZIP, HTTP fallback, truncation, signature/hash, auth, offline, HTTP without crypto and build gate passed.');
