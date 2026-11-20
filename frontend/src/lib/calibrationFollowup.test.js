import assert from 'node:assert/strict';
import test from 'node:test';
import { mayFollowCalibration } from './calibrationFollowup.js';

test('opening an already calibrated Project never submits analysis', () => {
  assert.equal(mayFollowCalibration({ latest_job: { id: 'old', status: 'completed' } }, null), false);
});
test('only completion of the calibration submitted here triggers follow-up', () => {
  assert.equal(mayFollowCalibration({ latest_job: { id: 'old', status: 'completed' } }, 'new'), false);
  assert.equal(mayFollowCalibration({ latest_job: { id: 'new', status: 'processing' } }, 'new'), false);
  assert.equal(mayFollowCalibration({ latest_job: { id: 'new', status: 'failed' } }, 'new'), false);
  assert.equal(mayFollowCalibration({ latest_job: { id: 'new', status: 'completed' } }, 'new'), true);
});
