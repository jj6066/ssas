/** Browser contract tests against mocked API responses; no live data writes.
 * Start Vite first. Usage: node tests/frontend_video_intake.mjs --base-url URL
 * --playwright-module /path/to/playwright/index.mjs --browser /path/to/chrome
 * --screenshots /tmp/output-directory
 */
import assert from 'node:assert/strict';
import { mkdir } from 'node:fs/promises';
import { pathToFileURL } from 'node:url';
import { parseArgs } from 'node:util';
const { values: args } = parseArgs({ options: {
  'base-url': { type: 'string' }, 'playwright-module': { type: 'string' },
  browser: { type: 'string' }, screenshots: { type: 'string' },
} });
assert(args['base-url'] && args['playwright-module'] && args.browser && args.screenshots);
const { chromium } = await import(pathToFileURL(args['playwright-module']).href);
const browser = await chromium.launch({ executablePath: args.browser, headless: true });
const context = await browser.newContext({ timezoneId: 'America/Los_Angeles', viewport: { width: 1280, height: 900 } });
const site = { id: 'test-site', membership_role: 'owner', name: '介面驗證', timezone: 'Asia/Taipei' };
await context.addInitScript((value) => { window.intakeTestSite = value; }, site);
let rejectUpload = true;
let receipt = null, putMode = 'invalid', puts = [], analysisPosts = 0, uploadSize = null, referenceId = 'ref-one';
const time = () => ({ status: receipt?.status || 'input_required', source: receipt?.status === 'time_confirmed' ? 'manual' : null, timezone: site.timezone, reason: null });
const detail = () => ({ video_id: 'video-one', physical_time: time(), analysis: receipt.analysis,
  reference: { reference_id: referenceId, timezone: site.timezone, decoded_frame_count: 120,
    start: { frame_number: 0, image_url: '/api/test-frame/start' }, end: { frame_number: 119, image_url: '/api/test-frame/end' } } });
await context.route('**/api/**', async (route) => {
  const request = route.request(), url = new URL(request.url()), path = url.pathname;
  if (!path.startsWith('/api/')) return route.continue();
  const respond = (data, status = 200) => route.fulfill({ status, contentType: 'application/json', body: JSON.stringify(data) });
  if (path.endsWith('/analysis') && request.method() === 'POST') { analysisPosts++; return respond({}); }
  if (path.endsWith('/project-video') && request.method() === 'PUT') {
    uploadSize = request.headers()['x-upload-size'];
    if (rejectUpload) return respond({ detail: { code: 'upload_size_required', message: '測試上傳錯誤：缺少大小', fields: {} } }, 422);
    receipt = { upload_id: 'receipt-one', site_id: site.id, artifact_id: 'artifact-one', filename: 'fixture.3gp', status: 'validating', project_id: null, video_id: null, physical_time: null, analysis: null, error: null };
    return respond(receipt, 202);
  }
  if (path.endsWith('/video-uploads')) return respond({ items: receipt ? [receipt] : [], total: receipt ? 1 : 0, limit: 200, offset: 0 });
  if (path.startsWith('/api/video-uploads/')) return respond(receipt);
  if (path.endsWith('/project-videos')) return respond(receipt?.project_id ? [{ artifact_id: 'artifact-one', project_id: 'project-one', video_id: 'video-one', filename: 'fixture.3gp', calibration_status: 'draft', physical_time: time(), thumbnail_artifact_id: 'thumbnail', size_bytes: 4 }] : []);
  if (path.includes('/project-results/')) return respond({ project: { project_id: 'project-one', video_asset_id: 'video-one', calibration_status: 'draft' }, physical_time: time(), stages: [], run: null });
  if (path.endsWith('/physical-time')) {
    if (request.method() === 'PUT') {
      puts.push(request.postDataJSON());
      if (putMode === 'invalid') return respond({ detail: { code: 'invalid_physical_time', message: '測試：請核對實際時間', fields: { actual_end_at: 'must_be_after_start' } } }, 422);
      if (putMode === 'reference') { referenceId = 'ref-two'; return respond({ detail: { code: 'reference_changed', message: '參考影格已更新' } }, 409); }
      await new Promise((resolve) => setTimeout(resolve, 400));
      receipt = { ...receipt, status: 'time_confirmed', physical_time: { ...time(), status: 'time_confirmed', source: 'manual' }, analysis: { status: 'waiting', missing_requirements: ['calibration'] } };
    }
    return respond(detail());
  }
  if (path.startsWith('/api/test-frame/') || path.includes('/artifacts/thumbnail/')) return route.fulfill({ contentType: 'image/svg+xml', body: '<svg xmlns="http://www.w3.org/2000/svg" width="480" height="270"><rect width="480" height="270" fill="#233447"/><text x="24" y="60" fill="white" font-size="24">Reference frame</text></svg>' });
  return respond({ detail: 'Unexpected test request: ' + path }, 404);
});
const page = await context.newPage();
page.setDefaultTimeout(10000);
const errors = [];
page.on('console', (msg) => { if (msg.type() === 'error') console.error('browser-console', msg.text()); });
page.on('requestfailed', (req) => console.error('request-failed', req.url(), req.failure()));
page.on('pageerror', (error) => errors.push(error.message));
await mkdir(args.screenshots, { recursive: true });
try {
  await page.goto(args['base-url'] + '/tests/video-intake.html');
  await page.getByRole('button', { name: '新增 Project', exact: true }).click();
  await page.locator('input[type=file]').setInputFiles({ name: 'fixture.3gp', mimeType: 'video/3gpp', buffer: Buffer.from('test') });
  await page.getByText('測試上傳錯誤：缺少大小', { exact: true }).waitFor();
  assert.equal(await page.locator('article').count(), 0); assert.deepEqual(errors, []);
  rejectUpload = false;
  await page.getByRole('button', { name: '重新上傳', exact: true }).click();
  await page.locator('input[type=file]').setInputFiles({ name: 'fixture.3gp', mimeType: 'video/3gpp', buffer: Buffer.from('test') });
  await page.getByText('驗證影片中', { exact: true }).waitFor();
  assert.equal(uploadSize, '4'); assert.equal(await page.locator('article').count(), 0);
  await page.reload(); await page.getByText('驗證影片中', { exact: true }).waitFor();
  assert.equal(await page.locator('article').count(), 0);
  receipt = { ...receipt, status: 'invalid', error: { message: '影片無法完整解碼' } };
  await page.getByText('影片無法完整解碼', { exact: true }).waitFor();
  assert.equal(await page.locator('article').count(), 0);
  await page.getByRole('button', { name: '重新上傳', exact: true }).waitFor();
  // Simulate a separate valid receipt after a fresh upload, then restore from server.
  receipt = { ...receipt, status: 'recognizing_time', project_id: 'project-one', video_id: 'video-one', error: null, physical_time: { status: 'recognizing_time' }, analysis: { status: 'waiting', missing_requirements: ['physical_time', 'calibration'] } };
  await page.reload(); await page.getByText('辨識時間中', { exact: true }).waitFor();
  assert.equal(await page.locator('article').count(), 1); assert.equal(await page.getByRole('button', { name: '輸入時間', exact: true }).count(), 0);
  receipt = { ...receipt, status: 'input_required', physical_time: { status: 'input_required', timezone: site.timezone } };
  await page.getByRole('button', { name: '輸入時間', exact: true }).waitFor();
  await page.reload(); await page.getByRole('button', { name: '輸入時間', exact: true }).click();
  await page.getByLabel('實際開始時間').fill('2026-03-25T11:03:19');
  await page.getByLabel('實際結束時間').fill('2026-03-25T11:05:03');
  const submit = page.getByRole('button', { name: '儲存物理時間並繼續', exact: true });
  await submit.click(); await page.getByText('測試：請核對實際時間', { exact: true }).waitFor();
  assert.equal(await page.getByLabel('實際開始時間').inputValue(), '2026-03-25T11:03:19');
  assert.equal(puts[0].actual_start_at, '2026-03-25T03:03:19.000Z');
  assert.deepEqual(Object.keys(puts[0]).sort(), ['actual_end_at', 'actual_start_at', 'reference_id']);
  putMode = 'reference'; await submit.click();
  const review = page.getByRole('button', { name: '已重新核對影格與輸入時間', exact: true }); await review.waitFor();
  assert.equal(await submit.isDisabled(), true);
  await review.click();
  await page.screenshot({ path: args.screenshots + '/manual-time.png', fullPage: true });
  console.log('reference rechecked; submitting success');
  putMode = 'success'; await submit.click();
  assert.equal(await page.getByRole('button', { name: '儲存中…' }).isDisabled(), true);
  await page.getByText('時間已確認（人工輸入）', { exact: true }).waitFor();
  assert.equal(puts.at(-1).reference_id, 'ref-two');
  assert.equal(analysisPosts, 0); assert.equal(await page.locator('article').count(), 1);
  receipt = { ...receipt, status: 'failed', physical_time: { status: 'failed' }, error: { message: 'OCR 執行環境故障' } };
  await page.reload(); await page.getByText('OCR 執行環境故障', { exact: true }).waitFor();
  assert.equal(await page.getByRole('button', { name: '輸入時間', exact: true }).count(), 0);
  await page.setViewportSize({ width: 390, height: 844 });
  await page.screenshot({ path: args.screenshots + '/failure-mobile.png', fullPage: true });
  receipt = { ...receipt, status: "time_recognition_failed", physical_time: { status: "time_recognition_failed", acquisition_mode: "ocr_only" }, error: null };
  await page.reload(); await page.getByText("時間辨識未通過", { exact: true }).waitFor();
  assert.equal(await page.getByRole("button", { name: "輸入時間", exact: true }).count(), 0);
  assert.deepEqual(errors, []);
  console.log(JSON.stringify({ passed: true, uploadSize, analysisPosts, submissions: puts.length, checks: ['structured_upload_error_no_white_screen','202_no_card','restore_receipt','invalid_no_card','ocr_no_manual','valid_single_card','manual_restore','site_timezone','422_preserves_input','409_reconfirm','pending_disabled','no_analysis_post','failure_not_manual'] }));
} catch (error) { console.error(JSON.stringify({ browserErrors: errors, text: await page.locator("body").innerText() })); throw error; } finally { await browser.close(); }
