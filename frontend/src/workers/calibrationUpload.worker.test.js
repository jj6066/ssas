import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import vm from "node:vm";

const source = readFileSync(new URL('./calibrationUpload.worker.js', import.meta.url), 'utf8');
function uploadResponse(status, body) {
  const messages = [], headers = {};
  class XMLHttpRequest {
    upload = {};
    open() {}
    setRequestHeader(key, value) { headers[key] = value; }
    send() { this.status = status; this.responseText = JSON.stringify(body); this.onload(); }
  }
  const self = { postMessage: (message) => messages.push(message) };
  vm.runInNewContext(source, { self, XMLHttpRequest, encodeURIComponent });
  self.onmessage({ data: { file: { name: 'fixture.3gp', size: 4, type: 'video/3gpp' }, siteId: 'test-site' } });
  return { messages, headers };
}
test('upload declares original size and accepts only an asynchronous receipt', () => {
  const { messages, headers } = uploadResponse(202, { upload_id: 'receipt' });
  assert.equal(headers['X-Upload-Size'], '4');
  assert.equal(messages[0].type, 'done');
  assert.equal(uploadResponse(201, { artifact_id: 'legacy' }).messages[0].type, 'error');
});
test('structured API errors become text rather than React children objects', () => {
  for (const detail of [{ code: 'upload_size_required', message: '缺少影片大小', fields: {} }, '登入已過期', [{ msg: 'invalid' }]]) {
    const message = uploadResponse(422, { detail }).messages[0];
    assert.equal(message.type, 'error');
    assert.equal(typeof message.message, 'string');
    assert(message.message.length > 0);
  }
});
