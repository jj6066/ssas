import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "@/api/client";

export default function useSystemResources(active) {
  const [resources, setResources] = useState(null);
  const [draft, setDraft] = useState({ concurrency_limit: "", time_acquisition_mode: "" });
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [readError, setReadError] = useState("");
  const [denied, setDenied] = useState(false);
  const dirty = useRef(false);
  const savingRef = useRef(false);
  const generation = useRef(0);
  const alive = useRef(true);
  const getBusy = useRef(false);
  const toDraft = (data) => ({ concurrency_limit: String(data.concurrency_limit), time_acquisition_mode: data.time_acquisition_mode });
  const refresh = useCallback(async () => {
    if (getBusy.current || savingRef.current) return;
    getBusy.current = true;
    const version = generation.current;
    try {
      const result = await api.request("/api/system/resources");
      if (!alive.current || version !== generation.current) return;
      setResources(result); setReadError("");
      if (!dirty.current) setDraft(toDraft(result));
    } catch (err) {
      if (alive.current && version === generation.current) setReadError(err.message);
    } finally {
      getBusy.current = false;
      if (alive.current) setLoading(false);
    }
  }, []);
  useEffect(() => {
    alive.current = true;
    return () => { alive.current = false; generation.current += 1; };
  }, []);
  useEffect(() => {
    if (!active) return;
    void refresh();
    const poll = () => { if (!document.hidden) void refresh(); };
    const timer = window.setInterval(poll, 5000);
    window.addEventListener("focus", poll);
    return () => { window.clearInterval(timer); window.removeEventListener("focus", poll); };
  }, [active, refresh]);
  const edit = (patch) => { dirty.current = true; setDraft((value) => ({ ...value, ...patch })); setNotice(""); setError(""); };
  const reset = () => { if (resources) { dirty.current = false; setDraft(toDraft(resources)); setNotice(""); setError(""); } };
  const save = async () => {
    if (savingRef.current || denied) return;
    savingRef.current = true; setSaving(true); setError(""); setNotice(""); generation.current += 1;
    try {
      const saved = await api.request("/api/system/resources", { method: "PUT", body: JSON.stringify({ concurrency_limit: Number(draft.concurrency_limit), time_acquisition_mode: resources.time_acquisition_mode }) });
      if (!alive.current) return;
      setResources((value) => ({ ...value, ...saved })); setDraft(toDraft(saved)); dirty.current = false;
      setNotice("設定已儲存");
    } catch (err) {
      if (!alive.current) return;
      if (err.status === 403 || err.status === 401) setDenied(true);
      setError(err.message);
    } finally {
      savingRef.current = false;
      if (alive.current) { setSaving(false); void refresh(); }
    }
  };
  const changed = resources && (String(resources.concurrency_limit) !== draft.concurrency_limit);
  return { resources, draft, loading, saving, error, readError, notice, denied, changed, edit, reset, save, refresh };
}
