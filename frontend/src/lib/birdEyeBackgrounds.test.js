import assert from "node:assert/strict";
import test from "node:test";
import { buildBirdEyeBackgrounds, selectBirdEyeBackground } from "./birdEyeBackgrounds.js";

globalThis.window = { location: { protocol: "http:", hostname: "localhost", origin: "http://localhost" } };

test("backgrounds only use the selected Run's published image and streams", () => {
  const backgrounds = buildBirdEyeBackgrounds("case", "run", "calibration", [
    { run_id: "other", artifact_type: "sumo_network_image", content_url: "/wrong.png", version: 99 },
    { run_id: "other", artifact_type: "sumo_replay_hls", stream_path: "/wrong.m3u8" },
    { run_id: "run", artifact_type: "sumo_network_image", content_url: "/network.png" },
    { run_id: "run", artifact_type: "sumo_replay_hls", stream_path: "/hls/case/run/sumo/index.m3u8" },
    { run_id: "run", artifact_type: "aerial_replay_hls", stream_path: "/hls/case/run/aerial/index.m3u8" },
  ]);
  assert.equal(backgrounds.aerial.imageUrl, "/api/artifacts/calibration/content");
  assert.equal(backgrounds.sumo.imageUrl, "/network.png");
  assert.deepEqual(backgrounds.sumo.streams, ["/hls/case/run/sumo/index.m3u8"]);
  assert.deepEqual(backgrounds.aerial.streams, ["/hls/case/run/aerial/index.m3u8"]);
  assert.equal(selectBirdEyeBackground({ birdEyeBackgrounds: backgrounds }, "sumo"), backgrounds.sumo);
});

test("old Runs have no invented SUMO URLs; missing HLS never substitutes the other style", () => {
  const backgrounds = buildBirdEyeBackgrounds("case", "run", "calibration");
  assert.equal(backgrounds.sumo.imageUrl, "");
  assert.deepEqual(backgrounds.sumo.streams, []);
  assert.equal(selectBirdEyeBackground({ birdEyeBackgrounds: backgrounds }, "sumo"), backgrounds.aerial);
  backgrounds.sumo.imageUrl = "/network.png";
  assert.deepEqual(selectBirdEyeBackground({ birdEyeBackgrounds: backgrounds }, "sumo").streams, []);
});
