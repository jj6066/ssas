import React, { useEffect, useId, useState } from "react";
import { api } from "@/api/client";

// User-approved default: mode 1 is the low-mounted camera mode.
const DEFAULT_TRACKING_MODE_ID = 1;

export function useSiteTrackingMode(siteId, active) {
  const [attempt, setAttempt] = useState(0);
  const [state, setState] = useState({ siteId: null, data: null, value: null, error: "" });
  useEffect(() => {
    if (!active) return;
    const controller = new AbortController();
    setState({ siteId, data: null, value: null, error: "" });
    api.request(`/api/sites/${encodeURIComponent(siteId)}/tracking-mode`, {
      cache: "no-store", signal: controller.signal,
    }).then((data) => {
      if (!data || !Array.isArray(data.modes)
        || !data.modes.every((mode) => Number.isInteger(mode.id) && typeof mode.name === "string")
        || new Set(data.modes.map((mode) => mode.id)).size !== data.modes.length
        || !data.modes.some((mode) => mode.id === (data.tracking_mode_id ?? DEFAULT_TRACKING_MODE_ID))) {
        throw new Error("跟蹤模式資料格式錯誤");
      }
      if (!controller.signal.aborted) setState({ siteId, data, value: data.tracking_mode_id ?? DEFAULT_TRACKING_MODE_ID, error: "" });
    }).catch((error) => {
      if (controller.signal.aborted) return;
      const message = error.status === 401 ? "登入已失效，請重新登入"
        : error.status === 404 ? "地點不存在、無存取權或服務尚未提供"
          : error.message || "無法讀取跟蹤模式";
      setState({ siteId, data: null, value: null, error: message });
    });
    return () => controller.abort();
  }, [siteId, active, attempt]);

  const current = active && state.siteId === siteId;
  const data = current ? state.data : null;
  const dirty = !!data && state.value !== data.tracking_mode_id;
  const save = async () => {
    if (!dirty) return;
    try {
      const result = await api.request(`/api/sites/${encodeURIComponent(siteId)}/tracking-mode`, {
        method: "PUT", body: JSON.stringify({ tracking_mode_id: state.value }),
      });
      if (!Number.isInteger(result?.tracking_mode_id) || !data.modes.some((mode) => mode.id === result.tracking_mode_id)) {
        throw new Error("無法確認跟蹤模式儲存結果");
      }
      setState((old) => ({ ...old, value: result.tracking_mode_id,
        data: { ...old.data, tracking_mode_id: result.tracking_mode_id }, error: "" }));
    } catch (error) {
      setState((old) => ({ ...old, error: error.message || "跟蹤模式儲存失敗" }));
      throw error;
    }
  };
  return { data, value: current ? state.value : null, dirty, save,
    error: current ? state.error : "",
    select: (value) => setState((old) => ({ ...old, value, error: "" })),
    reload: () => setAttempt((value) => value + 1) };
}

export default function SiteTrackingModeField({ mode, disabled }) {
  const id = useId();
  const { data, error } = mode;
  const placeholder = error ? "讀取失敗" : "讀取中…";
  return <div className="space-y-2 sm:col-span-2">
    <label htmlFor={id} className="text-sm font-medium">跟蹤模式</label>
    <select id={id} value={mode.value ?? ""} disabled={disabled || !data} aria-describedby={`${id}-status`}
      onChange={(event) => mode.select(Number(event.target.value))}
      className="h-10 w-full rounded-md border border-input bg-card px-3 text-sm disabled:cursor-not-allowed disabled:opacity-75">
      {!data && <option value="" disabled>{placeholder}</option>}
      {[...(data?.modes || [])].sort((a, b) => a.id - b.id).map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}
    </select>
    <div id={`${id}-status`} className="text-xs text-muted-foreground" aria-live="polite">
      {error && <><span role="alert" className="text-destructive">{error}</span>{!data && <> <button type="button" disabled={disabled} className="underline" onClick={mode.reload}>重新讀取</button></>}</>}
    </div>
  </div>;
}
