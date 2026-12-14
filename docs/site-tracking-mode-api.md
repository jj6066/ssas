# 地點屬性 · 跟蹤模式

## GET /api/sites/{site_id}/tracking-mode

以現有登入 session 讀取指定地點的跟蹤模式。路徑參數 `site_id` 為地點 UUID。
同一工作區的成員讀取同一份地點設定。請求不需要 body。

成功時回傳 HTTP 200，並帶有 `Cache-Control: no-store`。

```json
{
  "tracking_mode_id": null,
  "modes": [
    {"id": 1, "name": "低位架設相機"},
    {"id": 2, "name": "高位架設相機"}
  ]
}
```

- 下拉框名稱為「跟蹤模式」。用 `modes[].id` 當值，`modes[].name` 當顯示文字。選項依 ID 遞增排列。
- `tracking_mode_id` 是已保存的數字 ID。`null` 表示未曾選擇，顯示及分析都預設低位（ID 1）。不提供「尚未設定」選項。
- HTTP 401 表示未登入或 session 失效。HTTP 404 表示地點不存在或無存取權。UUID 格式錯誤回傳 HTTP 422。

## PUT /api/sites/{site_id}/tracking-mode

使用者改選後，按「儲存修改」才送出 PUT。沿用原登入 session 和同來源限制，
請求使用 `Content-Type: application/json`。地點編輯權限為 `owner`、`admin`、`analyst`。

以下範例選擇高位架設相機。

```json
{"tracking_mode_id": 2}
```

成功時回傳 HTTP 200 和 `Cache-Control: no-store`。回應只有資料庫實際保存的值。

```json
{"tracking_mode_id": 2}
```

- 只接受 GET 選項中的整數 ID。下拉選項若為字串，送出前請轉成數字。可直接保存預設的 1，也可在未改選時略過 PUT。
- 重複儲存相同值回傳原值，不重寫時間戳或產生重複異動紀錄。成功後以回應更新原值，重開地點再用 GET 讀取。
- 儲存失敗時保留使用者的選擇並顯示錯誤。此 PUT 與其他地點欄位的 PATCH 為獨立請求，請分別處理結果。
- HTTP 401 表示未登入或 session 失效。403 表示無編輯權限或跨來源請求。404 表示地點不存在或無存取權。
- HTTP 422 表示 UUID 或請求格式錯誤、模式不存在。缺欄位、額外欄位、`null`、字串、布林與小數都不接受。

## 資料與範圍

[遷移 056](../migrations/056_site_tracking_mode.sql) 建立 `core.tracking_mode`，
並讓 `core.site.tracking_mode_id` 以外鍵參照模式。查詢直接讀取模式表，
新增模式會自動列入選項，須同步提供算法及排程對應。未知模式會阻止建立新分析。
實際改選會在同一筆交易更新地點與異動紀錄。儲存不會觸發分析或修改歷史結果。

## 新分析的模式選擇

| 已保存的值 | 新任務採用的模式 | 設定檔 |
| --- | --- | --- |
| `null` 或 1 | 低位，YOLO + OSNet 外觀、運動配對及多輪重配 | [low.json](../aerialdata/camera_tracking/low.json) |
| 2 | 高位，原尺寸、縮圖、道路放大與固定位置檢查 | [high.json](../aerialdata/camera_tracking/high.json) |

- 新影片自動分析與手動重新分析共用 [enqueue_project_reanalysis](../backend/ssas_api/analysis_jobs.py)。以建立任務時的地點設定決定模式。
- `core.processing_run.parameters` 和 `core.analysis_job.parameters` 保存有效的 `tracking_mode_id` 和布林值 `tracking_mode_defaulted`。僅來源為 `null` 時後者為 true。不回填既有地點或歷史任務。
- [track_oc.py](../aerialdata/track_oc.py) 依該次 run 讀取模式，排隊和重試期間不重新讀取地點。舊任務沒有模式紀錄時沿用 OC-SORT。
- 新模式僅寫入實際觀測，沿用原本的校正、車輛驗證與結果發布流程。模式選擇不觸發歷史重算。
- 低位需要本機 [OSNet 權重](../aerialdata/camera_tracking/README.md)，啟動推論時檢查 SHA256。實驗調參與正式設定檔分開維護。

## 本機 HTTP 驗證

使用既有帳號和該帳號可存取的地點名稱，在專案根目錄執行。

```bash
/home/eric/anaconda3/envs/earth/bin/python -s -B tests/api_site_tracking_mode.py \
  --user "$SSAS_TEST_USER" --sitename "$SSAS_TEST_SITE"
```

測試使用程式內 FastAPI 用戶端，核對資料庫選項、地點選擇、禁止快取和 401、404、422 回應。
加上 `--deployment-url "$SSAS_ORIGIN"` 可同時檢查已部署服務的健康狀態及 GET、PUT 匿名請求的 401 回應。
只有指定 `--save "$MODE_ID"` 才會送出有效的儲存請求並再次 GET 核對。這會保留變更，請使用獲授權的測試地點。
