import React, { useEffect, useMemo, useRef, useState } from "react";
import { AlertTriangle, Download, FileText, Loader2, Printer } from "lucide-react";
import { api } from "@/api/client";

function latestArtifact(artifacts, artifactType) {
  return [...(artifacts || [])]
    .filter((artifact) => artifact.artifact_type === artifactType && artifact.content_url)
    .sort((left, right) => Number(right.version || 0) - Number(left.version || 0))[0] || null;
}

function preparePreviewHtml(source, artifacts) {
  const parser = new DOMParser();
  const document = parser.parseFromString(source, "text/html");
  const urls = new Map(
    (artifacts || [])
      .filter((artifact) => artifact.filename && artifact.content_url)
      .map((artifact) => [artifact.filename, artifact.content_url])
  );

  document.querySelectorAll("img[src]").forEach((image) => {
    const filename = image.getAttribute("src")?.split("/").pop();
    if (filename && urls.has(filename)) image.setAttribute("src", urls.get(filename));
    const displayWidth = Number(image.getAttribute("width"));
    if (Number.isFinite(displayWidth) && displayWidth > 0) {
      image.style.width = `${displayWidth}px`;
      image.style.maxWidth = "100%";
      image.style.height = "auto";
    }
  });

  const viewport = document.createElement("meta");
  viewport.name = "viewport";
  viewport.content = "width=device-width, initial-scale=1";
  document.head.appendChild(viewport);

  const previewStyles = document.createElement("style");
  previewStyles.textContent = `
    @media screen {
      html { background:#e2e8f0; }
      body { padding:24px; box-sizing:border-box; }
      body > div[style*="page-break-before"] { display:none; }
      .report-page {
        box-sizing:border-box;
        width:min(8.5in, 100%);
        min-height:11in;
        margin:0 auto 24px;
        padding:.68in .72in .62in;
        background:#fff;
        box-shadow:0 10px 28px rgba(15,23,42,.16);
        page-break-before:avoid;
      }
      figure img { max-width:100%; height:auto; }
    }
    @media screen and (max-width:900px) {
      body { padding:10px; }
      .report-page { min-height:auto; padding:28px 24px; }
    }
  `;
  document.head.appendChild(previewStyles);
  return `<!doctype html>${document.documentElement.outerHTML}`;
}

export default function AnalysisReport({ project }) {
  const frameRef = useRef(null);
  const [state, setState] = useState({ loading: true, error: "", artifacts: [], html: "" });

  useEffect(() => {
    if (!project?.run) {
      setState({ loading: false, error: "這個專案尚無可用的分析報告。", artifacts: [], html: "" });
      return undefined;
    }
    let active = true;
    api.request(`/api/runs/${project.run}/artifacts`)
      .then(async (artifacts) => {
        const htmlArtifact = latestArtifact(artifacts, "analysis_report_html");
        if (!htmlArtifact) throw new Error("這個 Run 尚未產生網頁版分析報告。請重新執行報告產生階段。");
        const html = await api.request(htmlArtifact.content_url);
        if (active) setState({ loading: false, error: "", artifacts, html });
      })
      .catch((error) => {
        if (active) setState({ loading: false, error: error.message || "無法載入網頁版分析報告", artifacts: [], html: "" });
      });
    return () => { active = false; };
  }, [project?.run]);

  const reportDocx = latestArtifact(state.artifacts, "analysis_report_docx");
  const reportPdf = latestArtifact(state.artifacts, "analysis_report_pdf");
  const previewHtml = useMemo(
    () => state.html ? preparePreviewHtml(state.html, state.artifacts) : "",
    [state.artifacts, state.html]
  );

  if (state.loading) return <ReportState loading>正在載入正式分析報告…</ReportState>;
  if (state.error) return <ReportState>{state.error}</ReportState>;

  return <section className="overflow-hidden rounded-xl border border-border bg-card shadow-soft">
    <header className="flex flex-wrap items-center justify-between gap-3 border-b border-border bg-slate-950 px-4 py-3 text-white">
      <div className="flex min-w-0 items-center gap-3">
        <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg bg-cyan-400/15 text-cyan-300"><FileText className="h-4 w-4" /></span>
        <div className="min-w-0"><h2 className="truncate text-sm font-semibold">正式分析報告預覽</h2><p className="mt-0.5 text-[10px] text-white/50">網頁、Word 與 PDF 使用同一次報告產生結果</p></div>
      </div>
      <div className="flex flex-wrap items-center gap-2">
        <button type="button" onClick={() => frameRef.current?.contentWindow?.print()} className="inline-flex h-8 items-center gap-1.5 rounded-md border border-white/20 px-2.5 text-xs font-semibold hover:bg-white/10"><Printer className="h-3.5 w-3.5" />列印</button>
        {reportPdf && <a href={reportPdf.content_url} download className="inline-flex h-8 items-center gap-1.5 rounded-md border border-white/20 px-2.5 text-xs font-semibold hover:bg-white/10"><Download className="h-3.5 w-3.5" />PDF</a>}
        {reportDocx && <a href={reportDocx.content_url} download className="inline-flex h-8 items-center gap-1.5 rounded-md bg-white px-2.5 text-xs font-semibold text-slate-950 hover:bg-slate-100"><Download className="h-3.5 w-3.5" />Word</a>}
      </div>
    </header>
    <iframe
      ref={frameRef}
      title="交通運行與安全衝突分析報告"
      srcDoc={previewHtml}
      className="block h-[calc(100vh-250px)] min-h-[620px] w-full bg-slate-200"
      sandbox="allow-same-origin allow-modals"
    />
  </section>;
}

function ReportState({ children, loading = false }) {
  return <div className="flex min-h-[420px] flex-col items-center justify-center rounded-xl border border-border bg-card text-sm text-muted-foreground">
    {loading ? <Loader2 className="mb-3 h-7 w-7 animate-spin text-accent" /> : <AlertTriangle className="mb-3 h-7 w-7 text-amber-600" />}
    <p>{children}</p>
  </div>;
}
