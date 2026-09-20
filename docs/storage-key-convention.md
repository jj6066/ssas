# AI-SSAS Artifact and storage path convention

Version: 2; updated 2026-09-10.

The current deployment uses local files plus PostgreSQL `storage.artifact`.
`relative_path` is relative to the database-configured `root_path`; it is never
an absolute path, public URL, signed URL, or secret. `storage_key` remains the
provider-neutral identifier if local storage is later replaced intentionally.

## Current rules

1. Server-generated UUIDs identify Site, Project, Run and Artifact versions.
2. Paths use `/`, have no leading slash, and contain no `.` or `..` segments.
3. Every analysis output lives below its immutable `run_id`; a rerun creates a
   new Run and never overwrites a prior Run directory or database version.
4. Every `storage.artifact` row records checksum, size, MIME, stage, version,
   availability and ownership links. Download authorization is evaluated on
   every request; a URL is not persisted as the storage identity.
5. Uploads are streamed to a temporary `.part` file, verified, then atomically
   renamed before their Artifact row is committed.
6. HLS is a separate streaming projection. It is not returned through the
   Artifact content API and must not be treated as an authoritative result.

## Local path shapes

```text
trans/{casename}/calibration/{calibration_id}/{filename}
trans/{casename}/projects/uploads/{artifact_id}-{safe_filename}
trans/{casename}/projects/runs/{run_id}/{stage-or-output-path}

/var/lib/nginx/hls/{casename}/{run_id}/tracking/index.m3u8
/var/lib/nginx/hls/{casename}/{run_id}/aerial/index.m3u8
/var/lib/nginx/hls/{casename}/{run_id}/network/index.m3u8
```

The first three values are stored relative to `root_path`. The HLS paths are
runtime filesystem paths and become
`/hls/{casename}/{run_id}/{kind}/index.m3u8` on the streaming origin.

## API use

- List authorized Run outputs with `GET /api/runs/{run_id}/artifacts`.
- Use only a returned `content_url` to download a whitelisted local Artifact.
- Build HLS URLs through `frontend/src/lib/runStreams.js`; HTTPS builds provide
  `VITE_STREAM_ORIGIN`.
- Never construct a server absolute path in browser code.

## Future object storage shape

If an S3-compatible backend is intentionally introduced, preserve immutable
IDs and version segments:

```text
sites/{site_id}/projects/{project_id}/runs/{run_id}/{stage}/{artifact_id}/v{version}/{filename}
```

Do not create a mutable `latest` key. Bucket, retention class and signed URL
policy remain deployment configuration, not part of the Run manifest identity.
