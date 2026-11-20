import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "@/api/client";

export default function useSiteVideoTimeSettings(siteId, active) {
  const [state, setState] = useState({ siteId: null, value: null, busy: false, error: "" });
  const generation = useRef(0);
  const locked = useRef(false);
  const load = useCallback(async () => {
    if (!siteId || locked.current) return;
    const version = ++generation.current;
    setState((old) => ({ ...old, siteId, busy: true, error: "" }));
    try {
      const data = await api.request(`/api/sites/${siteId}/video-time-settings`);
      if (typeof data.auto_recognize_time !== "boolean") throw new Error("無法讀取日期時間設定");
      if (version === generation.current) setState({ siteId, value: data.auto_recognize_time, busy: false, error: "" });
    } catch (err) {
      if (version === generation.current) setState({ siteId, value: null, busy: false, error: err.message });
    }
  }, [siteId]);
  useEffect(() => {
    if (active) void load();
    return () => { generation.current += 1; locked.current = false; };
  }, [active, load]);
  const save = async (value) => {
    if (locked.current || state.busy || state.siteId !== siteId) return;
    locked.current = true;
    const version = ++generation.current;
    setState((old) => ({ ...old, busy: true, error: "" }));
    try {
      const data = await api.request(`/api/sites/${siteId}/video-time-settings`, { method: "PUT", body: JSON.stringify({ auto_recognize_time: value }) });
      if (typeof data.auto_recognize_time !== "boolean") throw new Error("無法確認日期時間設定，請重新讀取");
      if (version === generation.current) setState({ siteId, value: data.auto_recognize_time, busy: false, error: "" });
    } catch (err) {
      if (version === generation.current) setState((old) => ({ ...old, busy: false, error: err.message }));
    } finally { if (version === generation.current) locked.current = false; }
  };
  const current = state.siteId === siteId;
  return { checked: current && state.value === true, busy: !current || state.busy,
    error: current ? state.error : "", ready: current && state.value !== null && !state.busy && !state.error, load, save };
}
