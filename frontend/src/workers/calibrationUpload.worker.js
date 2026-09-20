self.onmessage = ({ data }) => {
  const { file, siteId } = data;
  const xhr = new XMLHttpRequest();
  const url = `/api/sites/${encodeURIComponent(siteId)}/project-video?filename=${encodeURIComponent(file.name)}`;
  xhr.open("PUT", url);
  xhr.withCredentials = true;
  xhr.setRequestHeader("Content-Type", file.type || "application/octet-stream");
  xhr.upload.onprogress = (event) => {
    if (event.lengthComputable) self.postMessage({ type: "progress", progress: Math.round((event.loaded / event.total) * 100) });
  };
  xhr.onload = () => {
    let payload = {};
    try { payload = JSON.parse(xhr.responseText || "{}"); } catch { payload = {}; }
    if (xhr.status >= 200 && xhr.status < 300) self.postMessage({ type: "done", payload });
    else self.postMessage({ type: "error", message: payload.detail || `上傳失敗（${xhr.status}）` });
  };
  xhr.onerror = () => self.postMessage({ type: "error", message: "影片上傳連線失敗" });
  xhr.onabort = () => self.postMessage({ type: "error", message: "影片上傳已取消" });
  xhr.send(file);
};
