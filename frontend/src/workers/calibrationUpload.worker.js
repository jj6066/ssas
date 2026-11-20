self.onmessage = ({ data }) => {
  const { file, siteId } = data;
  const xhr = new XMLHttpRequest();
  const url = `/api/sites/${encodeURIComponent(siteId)}/project-video?filename=${encodeURIComponent(file.name)}`;
  xhr.open("PUT", url);
  xhr.withCredentials = true;
  xhr.setRequestHeader("X-Upload-Size", String(file.size));
  xhr.setRequestHeader("Content-Type", file.type || "application/octet-stream");
  xhr.upload.onprogress = (event) => {
    if (event.lengthComputable) self.postMessage({ type: "progress", progress: Math.round((event.loaded / event.total) * 100) });
  };
  xhr.onload = () => {
    let payload = {};
    try { payload = JSON.parse(xhr.responseText || "{}"); } catch { payload = {}; }
    if (xhr.status === 202 && payload.upload_id) self.postMessage({ type: "done", payload });
    else self.postMessage({ type: "error", message: (typeof payload.detail === "string" ? payload.detail : payload.detail?.message) || `上傳回應無效或失敗（${xhr.status}）` });
  };
  xhr.onerror = () => self.postMessage({ type: "error", message: "影片上傳連線失敗" });
  xhr.onabort = () => self.postMessage({ type: "error", message: "影片上傳已取消" });
  xhr.send(file);
};
