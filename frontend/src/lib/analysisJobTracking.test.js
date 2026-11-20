import assert from 'node:assert/strict';
import test from 'node:test';
import { rememberAnalysisJob, resolveAnalysisJob } from './analysisJobTracking.js';
import { analysisViewStatus } from './analysisStatus.js';

test('submitted job failure survives cleared Project Run pointers', async () => {
  rememberAnalysisJob('project-a', 'submitted-job');
  const calls = [];
  const resolved = await resolveAnalysisJob({ project: { project_id: 'project-a', calibration_status: 'active' }, run: null }, async (path) => {
    calls.push(path);
    return { id: 'submitted-job', project_id: 'project-a', status: 'failed', error_summary: 'Missing input' };
  });
  assert.deepEqual(calls, ['/api/analysis-jobs/submitted-job']);
  assert.equal(analysisViewStatus(resolved), 'failed');
  assert.equal(resolved.latest_analysis_job.error_summary, 'Missing input');
});

test('new retry supersedes old failed calibration job', async () => {
  rememberAnalysisJob('project-b', 'retry');
  const result = { project: { project_id: 'project-b' }, calibration_job: { analysis_job_id: 'old' } };
  const resolved = await resolveAnalysisJob(result, async (path) => path.endsWith('/retry')
    ? { id: 'retry', project_id: 'project-b', status: 'queued', queued_at: '2026-11-04T11:00:00Z' }
    : { id: 'old', project_id: 'project-b', status: 'failed', queued_at: '2026-11-04T10:00:00Z' });
  assert.equal(analysisViewStatus(resolved), 'queued');
});

test('job status network failures are visible to the caller', async () => {
  rememberAnalysisJob('project-c', 'unavailable');
  await assert.rejects(resolveAnalysisJob({ project: { project_id: 'project-c' } }, async () => { throw new Error('Network unavailable'); }), /Network unavailable/);
});

test('rejects another Project calibration job', async () => {
  const result = { project: { project_id: 'project-d' }, calibration_job: { analysis_job_id: 'foreign' } };
  assert.equal(await resolveAnalysisJob(result, async () => ({ id: 'foreign', project_id: 'another-project', status: 'running' })), result);
});

test('missing job identity does not masquerade as a running analysis', () => {
  assert.equal(analysisViewStatus({ project: { calibration_status: 'active' }, run: null }), 'unavailable');
});
