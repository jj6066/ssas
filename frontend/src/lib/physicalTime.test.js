import test from "node:test";
import assert from "node:assert/strict";
import { zonedInputToIso, needsUploadPolling, timeStatusLabel } from "./physicalTime.js";

test("manual clocks use Site timezone independently of browser timezone", () => {
  assert.equal(zonedInputToIso("2026-03-25T11:03:19", "Asia/Taipei"), "2026-03-25T03:03:19.000Z");
  assert.equal(zonedInputToIso("2026-03-25T11:03:19.125", "Asia/Kolkata"), "2026-03-25T05:33:19.125Z");
  assert.equal(zonedInputToIso("2026-07-01T12:00", "America/New_York"), "2026-07-01T16:00:00.000Z");
});
test("invalid and ambiguous wall clocks cannot silently become physical time", () => {
  for (const input of ["2026-02-30T10:00", "2026-03-08T02:30", "2026-11-01T01:30"]) {
    assert.throws(() => zonedInputToIso(input, "America/New_York"));
  }
  assert.throws(() => zonedInputToIso("", "Asia/Taipei"));
});
test("poll OCR and backend scheduling, not terminal failures or manual waiting", () => {
  for (const status of ["validating", "recognizing_time"]) assert.equal(needsUploadPolling({ status }), true);
  for (const status of ["invalid", "failed", "input_required", "time_recognition_failed"]) assert.equal(needsUploadPolling({ status }), false);
  assert.equal(needsUploadPolling({ status: "time_confirmed", analysis: { status: "waiting" } }), true);
  assert.equal(needsUploadPolling({ status: "time_confirmed", analysis: { status: "queued" } }), false);
  assert.notEqual(timeStatusLabel({ status: "failed" }), timeStatusLabel({ status: "input_required" }));
});

test("OCR-only rejection has a distinct visible status", () => {
  assert.equal(timeStatusLabel({ status: "time_recognition_failed" }), "時間辨識未通過");
});
