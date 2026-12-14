// Contract checks with mocked HTTP only; never connects to a database or service.
// Run: node tests/frontend_database_maintenance.mjs
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';
const require = createRequire(new URL('../frontend/package.json', import.meta.url));
const { build } = require('esbuild');
const result = await build({ entryPoints: ['frontend/src/api/databaseMaintenance.js'], bundle: true, write: false, format: 'esm', platform: 'node' });
const { databaseMaintenance, isMaintenanceActive } = await import(`data:text/javascript;base64,${Buffer.from(result.outputFiles[0].text).toString('base64')}`);
const calls = [];
let response = { status: 'idle' };
let status = 200;
globalThis.fetch = async (url, options) => {
  calls.push({ url, options });
  return new Response(JSON.stringify(response), { status, headers: { 'Content-Type': 'application/json' } });
};
assert.deepEqual(await databaseMaintenance.get(), { status: 'idle' });
assert.equal(calls.at(-1).url, '/api/admin/database-maintenance');
assert.equal(calls.at(-1).options.cache, 'no-store');
assert.equal(calls.at(-1).options.credentials, 'same-origin');
for (const operation of ['check', 'reindex', 'vacuum_full']) {
  status = 202;
  response = { job_id: 'test-job', status: 'queued', operation };
  assert.deepEqual(await databaseMaintenance.create(operation), response);
  assert.equal(calls.at(-1).options.method, 'POST');
  assert.deepEqual(JSON.parse(calls.at(-1).options.body), { operation });
}
status = 200;
for (const state of ['queued', 'running', 'succeeded', 'failed']) {
  response = { job_id: 'test-job', status: state, error: state === 'failed' ? '鎖定失敗' : null };
  assert.deepEqual(await databaseMaintenance.get('test-job'), response);
  assert.equal(calls.at(-1).url, '/api/admin/database-maintenance?job_id=test-job');
  assert.equal(isMaintenanceActive(response), ['queued', 'running'].includes(state));
}
status = 409;
response = { detail: '其他工作執行中' };
const before = calls.length;
await assert.rejects(databaseMaintenance.create('reindex'), /其他工作執行中/);
assert.equal(calls.length, before + 1, 'Failed POST must not retry');
status = 200;
response = '<html>not an API response</html>';
await assert.rejects(databaseMaintenance.get(), /無法讀取重整狀態/);
console.log('Database maintenance frontend contract checks passed (mocked HTTP; no real jobs).');
