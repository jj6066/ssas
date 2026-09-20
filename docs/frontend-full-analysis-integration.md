# 前臺串接：影片上傳後完整分析

版本：`full-analysis-v2-fhwa-video-obb`  
更新日期：2026-09-10  
適用前臺：本機 SSAS React/Vite

## 重要行為

上傳專案影片成功，只代表「影片已保存，而且分析工作已排入佇列」，不代表分析完成。

前臺必須以 `analysis_job.status` 作為主要狀態。自動分析完成時會同時符合以下兩個條件：

```text
analysis_job.status === "succeeded"
run.status === "qa_required"
```

`qa_required` 表示所有自動計算與輸出已完成，正在等待人工 QA；不能顯示為 `approved`。

人工 QA 後 Run 可以變成 `approved`。因此完整結果的實際解鎖條件是 Job=`succeeded` 且 Run 為 `qa_required` 或 `approved`；兩種 Run 狀態必須顯示不同文字。

> 2026-09-14：本文件的舊「上傳後立即分析」畫面流程尚待前端整合。
> 後端現行契約是上傳後先建立 Project 專屬 Calibration v1；前端必須先以
> `GET/PUT /api/projects/{project_id}/calibration`（含 ETag／If-Match）完成校正，
> 後端才會自動排入完整分析。後端限制期間不得直接依本文件修改前端。

前臺不需要、也不可以另外呼叫 YOLO、SUMO 或任何分析入口。Calibration 成功後，後臺會自動啟動持久化背景 Job。

## 1. 上傳影片

### Request

```http
PUT /api/sites/{site_id}/project-video?filename={encodeURIComponent(file.name)}
Content-Type: video/mp4
Cookie: ssas_session=...

<raw video bytes>
```

注意：

- Body 是影片原始 bytes，不是 `multipart/form-data`。
- 瀏覽器 request 必須攜帶登入 Cookie：XHR 使用 `withCredentials = true`，fetch 使用 `credentials: "include"`。
- 可接受副檔名：`.mp4`、`.mov`、`.m4v`、`.webm`、`.avi`、`.mkv`。
- `Content-Type` 可使用實際 `video/*`；瀏覽器無法判定時可用 `application/octet-stream`。
- XHR upload progress 到 100% 時，伺服器可能仍在執行 FFprobe、縮圖與資料庫交易；必須等到 HTTP 201 才算上傳流程成功。

### HTTP 201 Response

```json
{
  "artifact_id": "4de7ec71-a608-4fa8-b8be-f6ac5c273c85",
  "filename": "survey.mp4",
  "relative_path": "trans/site/projects/uploads/4de7ec71-...-survey.mp4",
  "size_bytes": 104857600,
  "checksum_sha256": "...",
  "thumbnail_artifact_id": "af2cfa7d-4fb1-42d3-a9a4-3c223c44ddc9",
  "thumbnail_error": null,
  "project_id": "46c0be7f-105e-4c06-b53c-e089fd84c21f",
  "video_asset_id": "833d8d81-b81b-4d23-b9ef-508bcd4374e2",
  "run_id": "6ecef6bd-9b32-408b-8b94-442dc824685e",
  "analysis_job_id": "87f0f6e2-27b3-472c-b582-67384cae9bef",
  "analysis_status": "queued"
}
```

前臺收到 201 後應保存至少這些欄位：

```js
{
  artifactId: payload.artifact_id,
  projectId: payload.project_id,
  runId: payload.run_id,
  analysisJobId: payload.analysis_job_id,
  analysisStatus: payload.analysis_status
}
```

此時卡片文字應為「已上傳，等待分析」，不能顯示「分析完成」。

## 2. 取得 Job 狀態

只需要 Job 狀態時使用：

```http
GET /api/analysis-jobs/{analysis_job_id}
```

Response：

```json
{
  "id": "87f0f6e2-27b3-472c-b582-67384cae9bef",
  "run_id": "6ecef6bd-9b32-408b-8b94-442dc824685e",
  "source_video_artifact_id": "4de7ec71-a608-4fa8-b8be-f6ac5c273c85",
  "status": "running",
  "attempt": 1,
  "max_attempts": 3,
  "queued_at": "2026-09-09T01:30:00+08:00",
  "started_at": "2026-09-09T01:30:02+08:00",
  "finished_at": null,
  "heartbeat_at": "2026-09-09T01:31:42+08:00",
  "error_summary": null,
  "result_summary": {},
  "run_status": "processing",
  "project_id": "46c0be7f-105e-4c06-b53c-e089fd84c21f",
  "project_name": "survey-46c0be7f"
}
```

Job 狀態只有：

| `analysis_job.status` | 前臺顯示 | 行為 |
|---|---|---|
| `queued` | 已上傳，等待分析 | 保持輪詢 |
| `running` | 分析中 | 保持輪詢並顯示目前 stage |
| `succeeded` | 依 Run 顯示「待人工 QA」或「已核准」 | 停止輪詢，允許開啟完整結果 |
| `failed` | 分析失敗 | 停止輪詢，顯示 `error_summary` |
| `cancelled` | 分析已取消 | 停止輪詢 |

不要只看 `run_status` 判定完成。部分舊分析程式可能在中間階段先把 Run 設成 `qa_required`；背景 Job 尚未 `succeeded` 時，整套影片、報告與稽核仍未完成。

## 3. 建議輪詢的完整進度 API

若畫面需要 Job、Run、stage、軌跡數量，建議直接輪詢：

```http
GET /api/sites/{site_id}/project-results/{artifact_id}
```

這裡的最後一個參數是上傳回傳的 `artifact_id`，不是 `project_id`。

精簡 Response 結構：

```json
{
  "site": {
    "id": "...",
    "name": "..."
  },
  "project": {
    "project_id": "...",
    "project_name": "...",
    "project_status": "processing",
    "video_asset_id": "...",
    "artifact_id": "...",
    "filename": "survey.mp4",
    "width": 1920,
    "height": 1080,
    "fps": 25.0,
    "frame_count": 90000,
    "duration_seconds": 3600.0
  },
  "run": {
    "id": "...",
    "status": "processing",
    "queued_at": "...",
    "started_at": "...",
    "finished_at": null,
    "calibration_id": "...",
    "aerialmap_artifact_id": "..."
  },
  "analysis_job": {
    "id": "...",
    "status": "running",
    "attempt": 1,
    "max_attempts": 3,
    "heartbeat_at": "...",
    "error_summary": null,
    "result_summary": {}
  },
  "stages": [
    {
      "name": "track_oc",
      "sequence": 0,
      "status": "running",
      "started_at": "...",
      "finished_at": null,
      "quality_summary": {}
    }
  ],
  "track_count": 0,
  "observation_count": 0
}
```

### 輪詢範例

```js
class AnalysisTerminalError extends Error {}

const wait = (ms, signal) => new Promise((resolve, reject) => {
  if (signal?.aborted) {
    reject(new DOMException("Aborted", "AbortError"));
    return;
  }
  const onAbort = () => {
    clearTimeout(timer);
    reject(new DOMException("Aborted", "AbortError"));
  };
  const timer = setTimeout(() => {
    signal?.removeEventListener("abort", onAbort);
    resolve();
  }, ms);
  signal?.addEventListener("abort", onAbort, { once: true });
});

export async function pollFullAnalysis({ siteId, artifactId, signal, onUpdate }) {
  let retryDelay = 3000;

  while (!signal?.aborted) {
    try {
      const response = await fetch(
        `/api/sites/${encodeURIComponent(siteId)}/project-results/${encodeURIComponent(artifactId)}`,
        { credentials: "include", signal },
      );

      if (response.status === 401) throw new AnalysisTerminalError("登入已過期");
      if (!response.ok) {
        const payload = await response.json().catch(() => ({}));
        const message = payload.detail || `讀取分析進度失敗（${response.status}）`;
        if (response.status < 500 && response.status !== 429) {
          throw new AnalysisTerminalError(message);
        }
        throw new Error(message);
      }

      const result = await response.json();
      const job = result.analysis_job;
      onUpdate?.(result);

      if (!job) throw new AnalysisTerminalError("找不到這支影片的分析工作");

      if (job.status === "succeeded") {
        if (!["qa_required", "approved"].includes(result.run?.status)) {
          throw new AnalysisTerminalError("分析 Job 已完成，但 Run 狀態不一致");
        }
        return result;
      }

      if (job.status === "failed") {
        throw new AnalysisTerminalError(job.error_summary || "完整分析失敗");
      }

      if (job.status === "cancelled") {
        throw new AnalysisTerminalError("完整分析已取消");
      }

      retryDelay = document.hidden ? 10000 : 3000;
    } catch (error) {
      if (error.name === "AbortError") throw error;
      if (error instanceof AnalysisTerminalError) throw error;
      retryDelay = Math.min(retryDelay * 2, 15000);
    }

    await wait(retryDelay, signal);
  }

  throw new DOMException("Aborted", "AbortError");
}
```

建議前景頁面每 3 秒輪詢一次；瀏覽器分頁在背景時降為每 10 秒。元件 unmount、切換影片或離開頁面時必須 abort。

## 4. Stage 顯示

完整順序與建議中文名稱：

| `name` | 中文顯示 |
|---|---|
| `pipeline_preflight` | 檢查分析環境與輸入 |
| `track_oc` | YOLO 車輛偵測與軌跡追蹤 |
| `verify` | 軌跡與車輛 ID 驗證 |
| `sumo_road_section` | SUMO 路網與運動學 |
| `traffic_analysis` | 交通運行分析 |
| `ttc` | TTC 計算 |
| `conflicts` | 建立候選衝突事件 |
| `conflict_geometry` | 衝突點幾何驗證 |
| `pet` | PET 計算 |
| `ppet` | PPET 計算 |
| `sgap` | SGAP 計算 |
| `tgap` | TGAP 計算 |
| `drac` | DRAC 計算 |
| `mdrac` | MDRAC 計算 |
| `br` | BR 計算 |
| `candidate_descriptions` | 驗證各 metric version 已含計算說明，並登錄 normalized CSV／原始 JSON 稽核檔 |
| `derived_media` | 產生影片、影像與 HLS |
| `report_artifacts` | 產生線上資料、Word 與 PDF |
| `run_manifest` | 建立輸出清單與 checksum |
| `pipeline_audit` | 最終完整性稽核 |

同一個 stage 在 Worker 中斷後可能有多筆 attempt。`project-results` 依
`sequence, name, attempt` 由舊到新排序，且 stage object 已直接回傳 `attempt`。
前臺應依 `name` 分組，使用最大 `attempt`（同排序下最後出現）的紀錄作為目前
狀態；不要用第一筆紀錄。

不要用最大 `sequence / 18` 直接計算百分比，因為 preflight 與 tracking 都是 sequence 0，PET/PPET 在沒有候選事件時也可能是 `skipped`。建議以「最新 attempt 已 `succeeded` 或 `skipped` 的 stage 數量 / 20」顯示階段進度，或只顯示目前 stage 名稱。

取得目前 stage：

```js
export function latestStages(stages = []) {
  const byName = new Map();
  for (const stage of stages) {
    // API 依 attempt 由舊到新排序，所以後面的同名 stage 覆蓋前面。
    byName.set(stage.name, stage);
  }
  return [...byName.values()].sort(
    (a, b) => a.sequence - b.sequence || a.name.localeCompare(b.name),
  );
}

export function currentStage(stages = []) {
  const latest = latestStages(stages);
  return latest.find((stage) => stage.status === "running")
    || [...latest].reverse().find((stage) => ["succeeded", "skipped"].includes(stage.status))
    || null;
}
```

## 5. 頁面重新整理後恢復狀態

影片列表 API：

```http
GET /api/sites/{site_id}/project-videos
```

目前列表會回傳影片 Artifact 與縮圖，但不直接包含 Job 狀態。重新整理後，前臺可使用每筆影片的 `artifact_id` 呼叫：

```text
GET /api/sites/{site_id}/project-results/{artifact_id}
```

即可恢復 `run`、`analysis_job` 與 `stages`。不要只在 React 記憶體保存 Job；使用者關閉瀏覽器後，後臺仍會繼續分析。

結果頁路由可以繼續使用：

```text
/sites/{site_id}/projects/{artifact_id}
```

但在 Job 尚未成功時，結果頁應顯示進度畫面，不應立即載入依賴完整分析資料的圖表 API。

## 6. 錯誤處理

上傳 API 可能回傳：

| HTTP | 意義 | 前臺處理 |
|---:|---|---|
| 400 | 空檔案 | 顯示錯誤並允許重新選檔 |
| 401 | 未登入或 session 過期 | 導向登入 |
| 403 | 使用者不是 owner/admin/analyst | 顯示沒有上傳權限 |
| 409 | 場站缺少 active Calibration 或 ready aerialdata | 引導先完成 Calibration |
| 415 | 副檔名或 MIME 不是支援的影片 | 顯示允許格式 |
| 422 | FFprobe 無法讀取影片或影片 metadata 無效 | 顯示檔案無法分析 |
| 500 | 儲存、資料庫或伺服器錯誤 | 顯示通用錯誤，不標成已上傳 |

分析開始後的錯誤不會由上傳 HTTP request 回傳。前臺會在輪詢資料中的 `analysis_job.status === "failed"` 及 `error_summary` 取得錯誤。失敗時不得開啟完整結果或顯示完成勾號。

`thumbnail_error` 不代表完整分析失敗。若 201 response 中只有縮圖失敗，可先顯示影片預設圖，同時繼續輪詢分析 Job。

## 7. 現有前臺實作位置

Canonical source 位於 `/var/www/ssas/frontend/src`：

- `workers/calibrationUpload.worker.js` 以 raw bytes 上傳，並將 Project、Run 與 Job ID 回傳主執行緒。
- `components/sites/SiteProjectsTab.jsx` 分開顯示 upload 與 analysis 狀態；上傳完成不等於分析完成。
- `pages/ProjectResult.jsx` 輪詢 `project-results`，Job 尚未成功時顯示 stage 進度，成功後才載入完整 `ProjectWorkspace`。

建議狀態拆分：

```text
uploading       上傳中（XHR progress）
initializing    bytes 已傳完，等待 HTTP 201
queued          已上傳，等待分析
running         分析中
qa_required     分析完成，待人工 QA
failed          分析失敗
cancelled       分析已取消
```

前臺不應把 `done` 同時用於「上傳完成」與「分析完成」。

## 8. 完成後的資料來源

Job 成功後，前臺以 `run.id` 呼叫既有分析 API：

```text
GET /api/runs/{run_id}/tracks
GET /api/runs/{run_id}/traffic-analysis
GET /api/runs/{run_id}/conflicts
GET /api/runs/{run_id}/surrogate-safety
```

新 Pipeline 的 HLS 播放清單位於 streaming server：

```text
http(s)://{目前 hostname}:8088/hls/{casename}/{run_id}/tracking/index.m3u8
http(s)://{目前 hostname}:8088/hls/{casename}/{run_id}/aerial/index.m3u8
http(s)://{目前 hostname}:8088/hls/{casename}/{run_id}/network/index.m3u8
```

本機 HTTP 環境可沿用現有前臺，以 `window.location.protocol`、`window.location.hostname` 與 port 8088 組成 origin，並使用 `encodeURIComponent(casename)` 與 `encodeURIComponent(runId)`。播放器可沿用 `SynchronizedHlsPlayer`／`hls.js`。若主站經 HTTPS tunnel 對外提供，必須使用部署設定提供的 streaming origin；目前 8088 本機 Nginx 本身只提供 HTTP，不能直接猜成 `https://hostname:8088`。

前端已由 `src/lib/runStreams.js` 統一解析串流 URL。HTTP 環境預設使用目前 hostname 的 8088 port；HTTPS 環境必須在 build 時提供 `VITE_STREAM_ORIGIN`，未提供時播放器不會猜測一個無效的 HTTPS 8088 URL。播放器只接受 m3u8，優先使用 `GET /api/runs/{run_id}/artifacts` 回傳並驗證過的 `stream_path`，因此匯入 Run 會沿用 HLS Artifact 實際記錄的發布位置；沒有已註冊 HLS 時才使用標準 Run HLS。MP4 `content_url` 只供下載，不是播放 fallback。前端不得寫入個案名稱、舊影片檔名或舊 HLS 尾碼。

實作與資料登錄必須分開理解：程式從 Site API 讀取 `casename`，從 Project Result 讀取 Run ID，並從 Run Artifact API 讀取 `stream_path`；個別舊案例若補登既有 playlist，應新增 immutable Artifact 紀錄，不得把該案例名稱或實際檔名寫回共用程式。

### Run Artifact 後臺讀取契約

`GET /api/runs/{run_id}/artifacts` 已提供經 workspace 授權的 Run 輸出清單。每筆包含 `id`、`run_id`、`artifact_type`、`stage`、`mime_type`、`size_bytes`、`checksum_sha256`、`version`、`filename`、`content_url` 與 `created_at`。跨 workspace 或不存在的 Run 一律回 404；只列出 `available=true` 的版本。

`content_url` 只會出現在後臺白名單內、`storage_backend=local` 的可下載檔案。白名單涵蓋來源影片、衍生 MP4/PNG、Word、PDF、JSON、HTML、Run Manifest 與 safety audit CSV/JSON；HLS playlist 仍使用上一節的 streaming URL，不經這個下載 API。`GET /api/artifacts/{artifact_id}/content` 會再次檢查 workspace、available、storage backend、artifact type 及檔案是否位於 `_systeminfo.root_path` 下，並回傳原 MIME、檔名、`ETag` 與 `X-Checksum-SHA256`。

`project-results.stages[]` 現在包含 `attempt`，並維持 `sequence, name, attempt` 排序，前臺可顯示中斷前後的完整執行紀錄。這些 API 沒有修改 PostgreSQL schema、分析計算或 Worker。

Artifact routes 已存在 canonical source；正式 API 程序仍需在 source 修改後由管理者重啟，並以 live `/openapi.json` 驗證兩條 route 已出現。

分析總覽與報告不再包含固定 Songshan 資料。總覽的交通量、事件數、嚴重程度與高風險事件均讀取目前 Run API；報告的地點、影片規格、時間、數值、Word 下載及三張 generic report figures 均讀取 Site／Project／Run Artifact。沒有 Artifact 時隱藏該下載或圖片，不使用示範內容補值。尚無正式 AI 建議 API，因此原固定 AI 建議頁籤已移除。

## 9. 完成條件檢查表

- 上傳 201 後卡片顯示「已上傳，等待分析」。
- 頁面關閉或重新整理後仍能由 Artifact ID 恢復 Job 狀態。
- `queued/running` 時顯示目前 stage，不載入完整結果圖表。
- 多筆同名 stage 時使用 API 回傳順序中的最後一筆顯示狀態。
- Job `failed` 時顯示 `error_summary`，不顯示完成。
- Job `succeeded` 且 Run `qa_required` 時顯示「分析完成，待人工 QA」。
- Job `succeeded` 且 Run `approved` 時顯示「分析完成，已核准」。
- `qa_required` 不顯示成 `approved`。
- 前臺沒有自行啟動或重算 YOLO、SUMO、TTC 或其他安全指標。
