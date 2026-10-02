import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import { calibrationReferenceVideo, siteCalibrationSnapshot } from "./siteCalibrationEntry.js";

test("Site entry selects only a Project referencing the Site's shared calibration", () => {
  const videos = [
    { project_id: "other-project", calibration_id: "other-calibration" },
    { project_id: "current-project", calibration_id: "site-calibration" },
  ];
  assert.equal(calibrationReferenceVideo({ calibration_id: "site-calibration" }, videos), videos[1]);
});

test("Site with no matching Project must not open a different camera's calibration", () => {
  assert.equal(calibrationReferenceVideo({ calibration_id: "site-calibration" }, [
    { project_id: "other-project", calibration_id: "other-calibration" },
  ]), null);
});

test("No-Project and first-video states are honest", () => {
  assert.equal(calibrationReferenceVideo({}, []), null);
  const first = { project_id: "first-project", calibration_id: "draft" };
  assert.equal(calibrationReferenceVideo({}, [first]), first);
  assert.equal(calibrationReferenceVideo({}, [{ calibration_id: "orphan" }]), null);
});

test("Existing Site data remains visible without a Project", () => {
  const snapshot = siteCalibrationSnapshot({
    calibration_id: "shared", calibration_status: "active",
    lt_image_x: 835, lt_image_y: 190, lte_latitude: 25.048875, lte_longitude: 121.577624,
    calibration_aerialmap_artifact_id: "aerial", reference_video_artifact_id: "video",
  });
  assert.equal(snapshot.project_id, null);
  assert.equal(snapshot.calibration_id, "shared");
  assert.deepEqual(snapshot.image_control_points.lt, { x: 835, y: 190 });
  assert.deepEqual(snapshot.geographic_control_points.lte, { latitude: 25.048875, longitude: 121.577624 });
  assert.deepEqual(snapshot.aerialmap_artifact, { id: "aerial" });
  assert.equal(snapshot.source_video_artifact_id, "video");
  assert.deepEqual(snapshot.image_control_points.rb, { x: null, y: null });
});

test("Empty Site data does not invent media or control points", () => {
  const snapshot = siteCalibrationSnapshot({});
  assert.equal(snapshot.aerialmap_artifact, null);
  assert.equal(snapshot.source_video_artifact_id, null);
  assert.deepEqual(snapshot.geographic_control_points.rbe, { latitude: null, longitude: null });
});

test("Site URL and overview card both open calibration rather than redirect to Projects", () => {
  const detail = readFileSync(new URL("../pages/SiteDetail.jsx", import.meta.url), "utf8");
  const overview = readFileSync(new URL("../components/sites/SiteOverviewTab.jsx", import.meta.url), "utf8");
  assert.match(detail, /key: "calibration"/);
  assert.match(detail, /tab === "calibration" && <SiteCalibrationEntry/);
  assert.doesNotMatch(detail, /requestedTab === "calibration"\) return "projects"/);
  assert.match(overview, /onNavigate\?\.\("calibration"\)/);
});

test("Opening the Site entry cannot auto-enqueue Project analysis or call an undefined Project", () => {
  const entry = readFileSync(new URL("../components/sites/SiteCalibrationEntry.jsx", import.meta.url), "utf8");
  const editor = readFileSync(new URL("../components/sites/SiteCalibrationTab.jsx", import.meta.url), "utf8");
  assert.match(entry, /autoRequestAnalysis=\{false\}/);
  assert.match(editor, /!autoRequestAnalysis\s*\|\| !currentCalibration.project_id/);
  assert.match(editor, /if \(!calibration.project_id\) return undefined/);
  assert.doesNotMatch(entry, /method:\s*"(?:POST|PUT|PATCH|DELETE)"/);
});
