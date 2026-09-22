import assert from "node:assert/strict";
import test from "node:test";

import { runHlsUrl, runMediaUrls } from "./runStreams.js";

function setLocation({ protocol, hostname, origin }) {
  globalThis.window = { location: { protocol, hostname, origin } };
}

test("HTTPS uses the current origin for standard Run HLS", () => {
  setLocation({ protocol: "https:", hostname: "carboom.tw", origin: "https://carboom.tw" });
  assert.equal(
    runHlsUrl("songshan13", "run-1", "tracking"),
    "https://carboom.tw/hls/songshan13/run-1/tracking/index.m3u8",
  );
});

test("HTTPS preserves an API-provided HLS artifact stream path", () => {
  setLocation({ protocol: "https:", hostname: "carboom.tw", origin: "https://carboom.tw" });
  assert.deepEqual(
    runMediaUrls("songshan13", "run-1", "tracking", [
      {
        artifact_type: "tracking_overlay_hls",
        stream_path: "/hls/songshan13/songshan13-v4-track/index.m3u8",
        version: 1,
      },
    ]),
    [
      "https://carboom.tw/hls/songshan13/songshan13-v4-track/index.m3u8",
      "https://carboom.tw/hls/songshan13/run-1/tracking/index.m3u8",
    ],
  );
});

test("HTTP tracking artifacts retain the configured streaming origin", () => {
  setLocation({ protocol: "http:", hostname: "localhost", origin: "http://localhost" });
  assert.deepEqual(
    runMediaUrls("case-a", "run-1", "tracking", [
      {
        artifact_type: "tracking_overlay_hls",
        stream_path: "/hls/case-a/run-1/tracking/index.m3u8",
        version: 1,
      },
    ]),
    [
      "http://localhost:8088/hls/case-a/run-1/tracking/index.m3u8",
    ],
  );
});

test("aerial replay uses only its API-provided HLS artifact path", () => {
  setLocation({ protocol: "http:", hostname: "localhost", origin: "http://localhost:5173" });
  assert.deepEqual(
    runMediaUrls("case-a", "run-1", "aerial", [
      {
        artifact_type: "aerial_replay_hls",
        stream_path: "/hls/case-a/run-1/aerial/index.m3u8",
        version: 1,
      },
    ]),
    [
      "/hls/case-a/run-1/aerial/index.m3u8",
    ],
  );
});

test("missing aerial and removed SUMO network replay do not produce inferred URLs", () => {
  setLocation({ protocol: "http:", hostname: "localhost", origin: "http://localhost:5173" });
  assert.equal(runHlsUrl("case", "run", "aerial"), "");
  assert.deepEqual(runMediaUrls("case", "run", "aerial", []), []);
  assert.equal(runHlsUrl("case", "run", "network"), "");
});
