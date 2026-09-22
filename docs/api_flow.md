# SSAS Run Artifact API flow

Status: 2026-09-22. This is the current, minimal HLS contract. It does not
define a video-rendering, HLS-transcoding, file-copy, or Pipeline feature.

## API source of truth

The browser obtains Run media only through:

```text
GET /api/runs/{run_id}/artifacts
```

The route is workspace-authorized and lists available `storage.artifact` rows.
It does not scan the filesystem or derive a legacy HLS path from a Run ID.

## Bird's-eye HLS Artifact

An available physical bird's-eye record has this material contract:

```json
{
  "run_id": "<selected processing run UUID>",
  "artifact_type": "aerial_replay_hls",
  "version": 1,
  "available": true,
  "storage_key": "<existing legacy HLS storage key>",
  "metadata": {
    "path_url": "/hls/<registered playlist path>/index.m3u8"
  }
}
```

`metadata.path_url` is the authoritative public HLS location. The storage key
identifies the existing payload. Neither value is inferred from a browser
filename.

`backend/ssas_api/run_artifacts.py` whitelists `aerial_replay_hls`. For a
listed available row, it validates that `metadata.path_url` is a traversal-free
`/hls/.../index.m3u8` path and returns:

```json
{
  "artifact_type": "aerial_replay_hls",
  "stream_path": "/hls/<registered playlist path>/index.m3u8"
}
```

HLS is served directly by Nginx; `content_url` is null for HLS Artifact rows.

## Browser rule

```text
selected run_id
  → authenticated Artifact API request
  → available aerial_replay_hls item
  → non-null stream_path
  → HLS player
```

If the item or path is absent, aerial replay is unpublished. The browser must
not construct a fallback path, guess a legacy directory, substitute MP4, or
embed a casename, Run ID, or playlist name.

## Existing Artifact repair

This is a database-data repair, not a media-processing feature.

1. Read the specified Artifact UUID and inspect `run_id`, `artifact_type`,
   `version`, `available`, `storage_key`, and `metadata.path_url`.
2. If it exists, repair that same row in place: assign the selected Run,
   preserve its storage key, set type `aerial_replay_hls`, version `1`,
   `available=true`, and the verified existing `path_url`.
3. If it does not exist, create exactly one version-1 row for the selected Run.
   The verified playlist path is an operation parameter, never shared source.
4. Read the authenticated API response immediately after commit. Investigate
   API activation only if the available row exists but `stream_path` is null.

## Diagnostic boundary

| Layer | Required observation |
| --- | --- |
| PostgreSQL | Exactly one available `aerial_replay_hls` row for the Run, with valid `metadata.path_url`. |
| API | The authenticated Artifact response returns that row with the same non-null `stream_path`. |

If the database row is absent, repair Artifact data. If it exists but the API
omits/nulls the path, diagnose the API process or whitelist. Neither finding
authorizes a frontend or HLS-file change.

## Constraints

- Do not add an aerial replay Pipeline stage.
- Do not render, transcode, copy, move, or scan HLS media for this repair.
- Do not infer a legacy path from a Run ID.
- Do not modify frontend, Nginx, migrations, Workers, or analysis results.
