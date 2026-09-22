# AI-SSAS Web

本機 SSAS 的 React 18／Vite 前端。正式環境由 Nginx 提供 `dist/`，並把同源
`/api/` 代理到本機 FastAPI。Base44 不參與開發、執行或部署。

## 開發與建置

需求：Node.js 20 以上。

```bash
npm ci
npm run dev
npm run lint
npm run typecheck
npm run build
```

Vite 預設將 `/api` 代理至 `http://127.0.0.1:8000`；若本機 API 使用其他位置：

```bash
SSAS_API_URL=http://127.0.0.1:9000 npm run dev
```

`npm run typecheck` 仍有已記錄的 JSX inference baseline；不得關閉規則掩蓋。
正式輸出位於 `dist/`，只修改 `src/`／`public/` 後重新建置，不直接編輯
`dist/`。

## 認證與資料來源

登入後由後端設定 HttpOnly `ssas_session` cookie；前端所有請求使用同源
Cookie，不保存或傳送 Bearer token。受保護頁面的 Site、Project、Run、軌跡、
交通、安全指標、報告與下載都必須來自本機 API／PostgreSQL。缺少資料時顯示
真實 empty/loading/error 狀態，不以固定示範數字、事件或檔案補值。

主要 API：

- `/api/auth/*`：註冊、OTP、登入、目前會員、登出與 OAuth。
- `/api/sites`、`/api/sites/{site_id}`：調查地點。
- `/api/sites/{site_id}/calibrations`、`/api/calibration-jobs/{job_id}`：校正。
- `/api/sites/{site_id}/project-video`、`project-videos`、`project-results/{artifact_id}`：影片、Run 與進度。
- `/api/analysis-jobs/{job_id}`：持久化完整分析 Job。
- `/api/runs/{run_id}/tracks`、`traffic-analysis`、`conflicts`、`surrogate-safety`：分析結果。
- `/api/runs/{run_id}/artifacts`：授權後的 Run 產物清單與下載連結。

## HLS

Tracking 沒有已登錄 Artifact 時，可使用標準 Run 路徑：

```text
/hls/{casename}/{run_id}/tracking/index.m3u8
```

鳥瞰影片不由前端組合路徑，只接受
`GET /api/runs/{run_id}/artifacts` 回傳的
`aerial_replay_hls.stream_path`，並將該相對路徑直接交給播放器。API 成功但未回傳
可用路徑時顯示「鳥瞰圖尚未發布」；API 失敗時顯示「無法載入播放清單」。
`src/lib/runStreams.js` 是唯一串流 URL 解析器；HLS 不經 Artifact content API，
也不得使用固定案例名稱或舊檔名作 fallback。

完整上傳、輪詢、狀態與 Artifact 契約見
`../docs/frontend-full-analysis-integration.md`。
