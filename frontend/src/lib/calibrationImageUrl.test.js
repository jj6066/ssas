import assert from "node:assert/strict";
import test from "node:test";
import { calibrationImageUrl } from "./calibrationImageUrl.js";

test("replacement image reloads even when its artifact ID stays the same", () => {
  const previous = calibrationImageUrl({ id: "shared-image", checksum_sha256: "night" });
  const current = calibrationImageUrl({ id: "shared-image", checksum_sha256: "day" });
  assert.notEqual(previous, current);
  assert.equal(current, "/api/artifacts/shared-image/content?revision=day");
});

test("polling unchanged content keeps the same URL despite calibration metadata changes", () => {
  const artifact = { id: "shared-image", checksum_sha256: "same-content" };
  assert.equal(calibrationImageUrl(artifact, "old"), calibrationImageUrl(artifact, "new"));
});

test("missing images stay empty and available revision metadata is encoded", () => {
  assert.equal(calibrationImageUrl(null), "");
  assert.equal(calibrationImageUrl({ id: "image", updated_at: "2026-12-15T12:40:00+08:00" }),
    "/api/artifacts/image/content?revision=2026-12-15T12%3A40%3A00%2B08%3A00");
  assert.equal(calibrationImageUrl({ id: "image" }, "etag"), "/api/artifacts/image/content?revision=etag");
  assert.equal(calibrationImageUrl({ id: "image" }), "/api/artifacts/image/content");
});
