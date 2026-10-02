# SSAS 前端常用 API

Base URL 為同源 `/api`。除 `/api/health` 外，以下 API 均使用登入後的 session cookie；前端請以 `credentials: "include"` 呼叫。錯誤回應通常為 `{ "detail": "中文原因" }`。

## 1. 目前登入者

`GET /api/auth/me`

取得登入者與工作區成員資訊。頁面初始載入時用它判斷是否已登入及可存取的權限。

## 2. 取得調查地點與 Project

`GET /api/sites`

回傳目前使用者可讀取的 Site 清單、基本屬性及其 Projects。

`GET /api/sites/{site_id}`

取得單一 Site 的完整資料，包含 Camera、共享 Calibration 與 Project 摘要。

## 3. 上傳 Project 影片

`PUT /api/sites/{site_id}/project-video?filename={filename}`

Request body 是影片二進位資料，`Content-Type` 為 `video/*` 或 `application/octet-stream`。成功回傳 HTTP `201`、新 Project、影片 Artifact 與 Calibration 狀態。只有 `owner`、`admin`、`analyst` 可呼叫。

若 Site 的共享 Calibration 尚未有效，前端應引導使用者完成 Calibration，而不是直接要求完整分析。

## 4. 啟動完整分析

`POST /api/projects/{project_id}/analysis`

不需要 request body。前端在確認影片與共享 Calibration 已就緒後才呼叫。成功回傳 HTTP `202`：

```json
{
  "project_id": "...",
  "run_id": "...",
  "analysis_job_id": "...",
  "status": "queued"
}
```

可能回應：`403`（角色不足）、`404`（無權或不存在）、`409`（Calibration 或影片未就緒，或已有執行中的工作）。後端以 Project lock 防止多分頁重複排程。

## 5. 輪詢分析 Job

`GET /api/analysis-jobs/{job_id}`

回傳 `status`（`queued`、`running`、`succeeded`、`failed`）、`run_id`、時間欄位、heartbeat、`error_summary`、`result_summary` 與 `run_status`。分析期間前端應降低輪詢頻率；完成或失敗後停止輪詢並顯示結果或 `error_summary`。

## 6. Project 結果與影片

`GET /api/sites/{site_id}/project-videos`

列出該 Site 的 Project 影片與處理狀態。

`GET /api/sites/{site_id}/project-results/{video_artifact_id}`

讀取指定影片的 Project／Run 結果摘要及可用 Artifact。這是結果頁資料來源，不應以高頻率輪詢；Job 尚未結束時應以 Job API 為準。

## 7. Run 分析資料

`GET /api/runs/{run_id}/traffic-analysis`：交通分析結果。

`GET /api/runs/{run_id}/tracks`：車輛軌跡清單。

`GET /api/runs/{run_id}/tracks/{vehicle_id}/samples`：單一車輛軌跡樣本。

`GET /api/runs/{run_id}/conflicts`：安全衝突事件。

`GET /api/runs/{run_id}/conflict-zones`：固定 Conflict Zone 結果。

`GET /api/runs/{run_id}/surrogate-safety`：TTC、PET、PPET、SGAP、TGAP、DRAC、MDRAC、BR 等目前結果。

## 8. 健康檢查

`GET /api/health`

無需登入，用於部署與服務可用性檢查；不可用來判定某個分析 Job 是否完成。

## 前端流程摘要

```text
上傳影片 → 檢查共享 Calibration
  ├─ 未就緒：完成/等待 Calibration Job
  └─ 已就緒：POST Project analysis → 保存 job_id
                                  → GET analysis-jobs/{job_id}
                                  → succeeded：讀取 project-results 與 Run APIs
                                  → failed：顯示 error_summary，停止輪詢
```
