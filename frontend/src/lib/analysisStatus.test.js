import assert from "node:assert/strict";
import test from "node:test";

import { analysisIsReady, analysisViewStatus } from "./analysisStatus.js";

test("keeps an existing result open while a dependent recalculation is queued", () => {
  const result = {
    run: { status: "processing" },
    analysis_job: { status: "queued" },
    track_count: 475,
  };

  const status = analysisViewStatus(result);
  assert.equal(status, "recalculating_ready");
  assert.equal(analysisIsReady(status), true);
});

test("keeps an existing result open while a dependent recalculation is running", () => {
  const result = {
    run: { status: "processing" },
    analysis_job: { status: "running" },
    track_count: 475,
  };

  assert.equal(analysisViewStatus(result), "recalculating_ready");
});

test("still shows initial-analysis progress before any result exists", () => {
  const result = {
    run: { status: "processing" },
    analysis_job: { status: "running" },
    track_count: 0,
  };

  assert.equal(analysisViewStatus(result), "running");
  assert.equal(analysisIsReady(analysisViewStatus(result)), false);
});

test("keeps the last successful result accessible after recalculation failure", () => {
  const result = {
    run: { status: "processing" },
    analysis_job: { status: "failed" },
    track_count: 475,
  };

  const status = analysisViewStatus(result);
  assert.equal(status, "recalculation_failed_ready");
  assert.equal(analysisIsReady(status), true);
});

test("requires Project Calibration before the first analysis", () => {
  const result = {
    project: { calibration_status: "draft" },
    run: null,
    analysis_job: null,
    calibration_job: null,
    track_count: 0,
  };

  assert.equal(analysisViewStatus(result), "calibration_required");
  assert.equal(analysisIsReady(analysisViewStatus(result)), false);
});

test("shows initial Project Calibration processing", () => {
  const result = {
    project: { calibration_status: "draft" },
    calibration_job: { status: "processing" },
    track_count: 0,
  };

  assert.equal(analysisViewStatus(result), "calibration_processing");
});

test("uses the pending replacement analysis job while retaining current results", () => {
  const result = {
    project: { calibration_status: "active" },
    run: { status: "qa_required" },
    analysis_job: { status: "succeeded" },
    pending_run: { status: "processing" },
    pending_analysis_job: { status: "running" },
    track_count: 475,
  };

  assert.equal(analysisViewStatus(result), "recalculating_ready");
});

test("keeps a current result visible while Calibration itself is replacing", () => {
  const result = {
    project: { calibration_status: "active" },
    run: { status: "qa_required" },
    calibration_job: { status: "queued" },
    track_count: 475,
  };

  const status = analysisViewStatus(result);
  assert.equal(status, "calibration_processing_ready");
  assert.equal(analysisIsReady(status), true);
});

test("keeps a current result visible when a replacement Calibration fails", () => {
  const result = {
    project: { calibration_status: "active" },
    run: { status: "qa_required" },
    calibration_job: { status: "failed" },
    track_count: 475,
  };

  const status = analysisViewStatus(result);
  assert.equal(status, "calibration_failed_ready");
  assert.equal(analysisIsReady(status), true);
});
