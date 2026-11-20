import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "@/api/client";

export function useVoiceInput(enabled, onTranscript) {
  const [status, setStatus] = useState("idle");
  const [error, setError] = useState("");
  const work = useRef({ generation: 0 });
  const receive = useRef(onTranscript);
  useEffect(() => { receive.current = onTranscript; }, [onTranscript]);

  const cancel = useCallback(() => {
    const current = work.current;
    current.generation += 1;
    window.clearTimeout(current.timer);
    current.abort?.abort();
    if (current.recorder) {
      current.recorder.onstop = null;
      current.recorder.onerror = null;
      if (current.recorder.state !== "inactive") current.recorder.stop();
    }
    current.stream?.getTracks().forEach((track) => track.stop());
    work.current = { generation: current.generation };
    setStatus("idle");
  }, []);

  useEffect(() => {
    if (!enabled) cancel();
    return cancel;
  }, [enabled, cancel]);

  const stop = useCallback(() => {
    const current = work.current;
    if (current.recorder?.state === "recording") {
      setStatus("transcribing");
      window.clearTimeout(current.timer);
      current.recorder.stop();
      current.stream?.getTracks().forEach((track) => track.stop());
    }
  }, []);

  const start = useCallback(async () => {
    if (!enabled || work.current.busy) return;
    setError("");
    if (!navigator.mediaDevices?.getUserMedia || !window.MediaRecorder) {
      setError("此瀏覽器無法錄音，請使用支援麥克風的瀏覽器，並以 HTTPS 或本機網址開啟。");
      return;
    }
    const generation = ++work.current.generation;
    work.current.busy = true;
    setStatus("permission");
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      if (work.current.generation !== generation) {
        stream.getTracks().forEach((track) => track.stop());
        return;
      }
      work.current.stream = stream;
      const mimeType = ["audio/webm;codecs=opus", "audio/webm", "audio/ogg;codecs=opus", "audio/mp4"]
        .find((type) => MediaRecorder.isTypeSupported(type));
      const recorder = new MediaRecorder(stream, mimeType ? { mimeType } : undefined);
      work.current.recorder = recorder;
      const chunks = [];
      recorder.ondataavailable = (event) => { if (event.data.size) chunks.push(event.data); };
      recorder.onerror = () => {
        if (work.current.generation !== generation) return;
        cancel();
        setError("錄音中斷，請確認麥克風後再試。");
      };
      recorder.onstop = async () => {
        stream.getTracks().forEach((track) => track.stop());
        if (work.current.generation !== generation) return;
        window.clearTimeout(work.current.timer);
        setStatus("transcribing");
        const abort = new AbortController();
        work.current.abort = abort;
        // A bounded wait also covers cold model loading; cancellation never sends chat.
        work.current.timer = window.setTimeout(() => abort.abort(), 300000);
        try {
          const blob = new Blob(chunks, { type: recorder.mimeType || chunks[0]?.type || "audio/webm" });
          if (!blob.size) throw new Error("沒有錄到聲音，請重新錄製。");
          const text = await api.chat.transcribe(blob, abort.signal);
          if (work.current.generation === generation) receive.current(text);
        } catch (failure) {
          if (work.current.generation === generation) {
            setError(failure.name === "AbortError" ? "辨識等待逾時，請稍後再試。" : failure.message);
          }
        } finally {
          if (work.current.generation === generation) cancel();
        }
      };
      recorder.start();
      setStatus("recording");
    } catch (failure) {
      if (work.current.generation !== generation) return;
      cancel();
      setError(failure.name === "NotAllowedError"
        ? "麥克風權限未開啟，請在瀏覽器允許使用麥克風。"
        : "無法開始錄音，請確認麥克風已連接且可使用。");
    }
  }, [enabled, cancel]);

  return { status, error, start, stop, cancel, busy: status !== "idle" };
}
