// A Project ID is only the existing API transport for the Site-camera record.
// Never select a different calibration when this Site declares its current ID.
export function calibrationReferenceVideo(site, videos) {
  return videos.find((video) => video.project_id && (
    !site.calibration_id || video.calibration_id === site.calibration_id
  )) || null;
}

export function siteCalibrationSnapshot(site) {
  const imagePoints = {};
  const geographicPoints = {};
  for (const [image, earth] of [["lt", "lte"], ["rt", "rte"], ["lb", "lbe"], ["rb", "rbe"]]) {
    imagePoints[image] = { x: site[`${image}_image_x`] ?? null, y: site[`${image}_image_y`] ?? null };
    geographicPoints[earth] = {
      latitude: site[`${earth}_latitude`] ?? null,
      longitude: site[`${earth}_longitude`] ?? null,
    };
  }
  return {
    project_id: null,
    calibration_id: site.calibration_id || null,
    status: site.calibration_status,
    source_video_artifact_id: site.reference_video_artifact_id || null,
    image_control_points: imagePoints,
    geographic_control_points: geographicPoints,
    aerialmap_artifact: site.calibration_aerialmap_artifact_id
      ? { id: site.calibration_aerialmap_artifact_id }
      : null,
    latest_job: null,
  };
}
