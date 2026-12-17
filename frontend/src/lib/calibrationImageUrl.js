export function calibrationImageUrl(artifact, calibrationEtag) {
  if (!artifact?.id) return "";
  const path = `/api/artifacts/${artifact.id}/content`;
  const revision = artifact.checksum_sha256 || artifact.updated_at || calibrationEtag;
  return revision ? `${path}?revision=${encodeURIComponent(revision)}` : path;
}
