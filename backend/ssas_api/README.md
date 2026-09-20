# AI-SSAS Application API

本機 FastAPI 應用，處理 HttpOnly Session 認證、Workspace 授權、Site／
Calibration／Project、持久化分析 Job、Run 結果與 Artifact 下載。正式服務由
`ssas-api.service` 在 `127.0.0.1:8000` 啟動，Nginx 將 `/api/` 代理至此服務。

## 執行邊界

- PostgreSQL `ssas` 是業務資料與版本狀態的權威來源。
- 大型影片與分析產物位於 `_systeminfo` 指定的
  `<root_path>/<trans_directory>/<casename>/`，資料庫保存安全相對路徑、雜湊、
  大小、MIME、stage 與版本。
- HTTP request 只驗證、保存與排入佇列；不得在 request 內執行長時間影片分析。
- `ssas-analysis-worker.service` 使用 `core.analysis_job` lease／heartbeat 佇列，
  由 `/var/www/ssas/workers/full_analysis_worker.py` 呼叫唯一入口
  `run_full_analysis(run_id)`。
- `ssas-calibration-worker.service` 使用 `core.calibration_job` 的獨立
  lease／heartbeat 佇列；兩者都以 Project 為併發邊界，不會因其他 Project
  正在處理而拒絕工作。

## 主要契約

- `PUT /api/sites/{site_id}/project-video` 保存影片並在同一交易建立 Project、
  Video Asset 與該 Project 唯一的 draft Calibration v1；校正成功前不建立
  Processing Run。
- `GET /api/projects/{project_id}/calibration` 回傳 v1 與 HTTP `ETag`；
  `PUT /api/projects/{project_id}/calibration` 必須帶 `If-Match`，只排入一筆
  不可變輸入快照，避免多人用過期頁面覆蓋。
- `GET /api/analysis-jobs/{job_id}` 與
  `GET /api/sites/{site_id}/project-results/{video_artifact_id}` 提供持久狀態與
  stage attempts。
- `GET /api/runs/{run_id}/tracks|traffic-analysis|conflicts|surrogate-safety`
  提供目前 Run 的分析資料。
- `GET /api/runs/{run_id}/artifacts` 列出 `available=true` 的版本化產物；
  `GET /api/artifacts/{artifact_id}/content` 會重新驗證 Workspace、白名單、
  storage backend 與實體路徑 containment。

完整 Pipeline 與前端串接見 `../../docs/full-analysis-pipeline.md`、
`../../docs/frontend-full-analysis-integration.md`。

## Calibration

每個 Project 永遠只擁有一筆 Calibration，`version=1` 且沒有 supersession
鏈。控制點提交先保存在 `core.calibration_job.input_snapshot`；worker 成功產生
mapping 與鳥瞰圖後，才在單一交易更新 Calibration v1、目前 Dataset／Artifact，
並排入新的 pending 分析。失敗時原本可用的 Calibration 與分析結果保持不變。

同一 Project 同時只允許一個 Calibration Job，且完整分析執行期間不接受新的
Calibration 修改；不同 Project 可以平行處理。分析成功時才原子切換
`project.current_run_id`，失敗只清除 pending 狀態。舊的 Site 共用入口
`POST /api/sites/{site_id}/calibrations` 回傳 `410 Gone`。

舊案例若尚未匯入，可使用一次性 `workers/import_legacy_calibration.py`；遇到已有
Calibration 的攝影機會停止，不會覆寫版本。這不是日常處理入口。

## 認證與設定

- Session 為 HttpOnly cookie；mutation 會驗證同源 Origin。
- OAuth callback：`<PUBLIC_BASE_URL>/api/auth/oauth/{google|github}/callback`。
- 郵件、OAuth、Session 與資料庫憑證只存於 `/etc/ssas/ssas-api.env` 等受保護
  runtime 設定，不得寫入原始碼或文件。
- API 目前仍由 `/opt/ssas-api/.venv/bin/uvicorn` 啟動；分析 Worker 使用
  `/home/eric/anaconda3/envs/earth/bin/python`。

## 驗證與部署

```bash
/var/www/ssas/deploy/ssas-backend.sh --verify
curl -sS http://127.0.0.1:8000/api/health
```

修改 API source 後必須由管理者重啟 `ssas-api.service` 才會進入正式程序；修改
worker source後同理重啟 `ssas-analysis-worker.service` 與
`ssas-calibration-worker.service`。服務操作前後遵守根目錄
`AGENTS.md` 與 `docs/CODEX_HANDOFF.md`。
