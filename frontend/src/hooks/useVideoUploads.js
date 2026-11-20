import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "@/api/client";
import { needsUploadPolling } from "@/lib/physicalTime";

export default function useVideoUploads(siteId, onProjectChanged) {
  const [receipts, setReceipts] = useState([]);
  const [transfers, setTransfers] = useState([]);
  const [error, setError] = useState("");
  const receiptsRef = useRef([]);
  const workers = useRef(new Map());
  const generation = useRef(0);
  const changed = useRef(onProjectChanged);
  changed.current = onProjectChanged;
  const merge = useCallback((rows) => {
    const byId = new Map(receiptsRef.current.map((row) => [row.upload_id, row]));
    let projectsChanged = false;
    for (const row of rows) {
      const old = byId.get(row.upload_id);
      if (row.project_id && (!old || JSON.stringify(old) !== JSON.stringify(row))) projectsChanged = true;
      byId.set(row.upload_id, row);
    }
    receiptsRef.current = [...byId.values()];
    setReceipts(receiptsRef.current);
    if (projectsChanged) changed.current();
  }, []);
  const refresh = useCallback(async () => {
    const current = generation.current;
    try {
      const all = [];
      let offset = 0;
      for (;;) {
        const page = await api.request(`/api/sites/${siteId}/video-uploads?limit=200&offset=${offset}`);
        if (current !== generation.current) return;
        all.push(...page.items);
        offset += page.items.length;
        if (offset >= page.total || !page.items.length) break;
      }
      merge(all); setError("");
    } catch (err) { if (current === generation.current) setError(err.message); }
  }, [siteId, merge]);
  useEffect(() => {
    generation.current += 1;
    receiptsRef.current = []; setReceipts([]); setTransfers([]); setError("");
    void refresh();
    let busy = false;
    const current = generation.current;
    const poll = async () => {
      if (busy) return;
      busy = true;
      try {
        for (const row of receiptsRef.current.filter(needsUploadPolling)) {
          const updated = await api.request(`/api/video-uploads/${row.upload_id}`);
          if (current !== generation.current) return;
          merge([updated]);
        }
        if (current === generation.current && receiptsRef.current.some(needsUploadPolling)) setError("");
      } catch (err) { if (current === generation.current) setError(err.message); }
      finally { busy = false; }
    };
    const timer = window.setInterval(poll, 3000);
    const focus = () => { void refresh(); };
    window.addEventListener("focus", focus);
    const activeWorkers = workers.current;
    return () => {
      generation.current += 1;
      window.clearInterval(timer); window.removeEventListener("focus", focus);
      // Let in-flight uploads finish server-side; receipts restore on next visit.
      activeWorkers.forEach((worker) => { worker.onmessage = ({ data }) => { if (["done", "error"].includes(data.type)) worker.terminate(); }; });
      activeWorkers.clear();
    };
  }, [refresh, merge]);
  const start = (file) => {
    const id = crypto.randomUUID();
    const current = generation.current;
    setTransfers((rows) => [...rows, { id, filename: file.name, status: "uploading", progress: 0 }]);
    const worker = new Worker(new URL("../workers/calibrationUpload.worker.js", import.meta.url), { type: "module" });
    workers.current.set(id, worker);
    const update = (patch) => setTransfers((rows) => rows.map((row) => row.id === id ? { ...row, ...patch } : row));
    worker.onmessage = ({ data }) => {
      if (current !== generation.current) return;
      if (data.type === "progress") update({ progress: data.progress, status: data.progress >= 100 ? "receiving" : "uploading" });
      if (data.type === "done") {
        merge([data.payload]); setTransfers((rows) => rows.filter((row) => row.id !== id));
      }
      if (data.type === "error") update({ status: "error", error: data.message });
      if (["done", "error"].includes(data.type)) { worker.terminate(); workers.current.delete(id); }
    };
    worker.onerror = () => { update({ status: "error", error: "上傳程式發生錯誤，請重新上傳。" }); worker.terminate(); workers.current.delete(id); };
    worker.postMessage({ file, siteId });
  };
  return { receipts, transfers, error, refresh, start };
}
