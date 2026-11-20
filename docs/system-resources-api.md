# 工作與資源 API

2026-11-16 實作：以使用者最後指定的簡化契約取代先前提案。
僅提供 GET/PUT `/api/system/resources`，不新增 `/job-settings`。

## GET /api/system/resources

需登入；成功 200，Cache-Control: no-store。

```json
{
  "concurrency_limit": 2,
  "time_acquisition_mode": "ocr_only",
  "running_jobs": 1,
  "queued_jobs": 3,
  "cpu_usage_percent": 35,
  "memory_usage_percent": 48,
  "gpu_usage_percent": 60,
  "gpu_memory_usage_percent": 42,
  "recommended_concurrency": null
}
```

範例不是部署預設值。CPU 為短區間實測，RAM 為系統實測使用率；
GPU 取 nvidia-smi 數據，多卡回各欄位最高使用率，避免平均掩蓋飽和設備。
無法取得的量測為 null；目前缺少各類工作的代表性尖峰用量資料，建議並行數為 null，
不能單憑瞬間 CPU 空閒比例推算 GPU 分析容量。

計數包括影片驗證／OCR、校正、完整分析，共用系統總額度。
執行數含已獲額度且正在啟動的工作；排隊數只計可執行但尚未獲額度者。
等待人工輸入、缺少校正前置條件、辨識停止及已完成／失敗工作不計入。
不回傳其他使用者的工作檔名或內容。

## PUT /api/system/resources

需登入且資料庫 `iam.app_user.is_system_admin=true`；工作區 owner/admin 不等於系統管理員。
註冊不接受管理員旗標；部署依使用者指定帳號另行授權。`GET /api/auth/me` 提供 is_system_admin。

```json
{
  "concurrency_limit": 2,
  "time_acquisition_mode": "ocr_only"
}
```

成功 200，僅回傳上述兩個實際保存欄位。兩項同一交易保存，留下修改前後審計。
並行上限為正整數（PostgreSQL integer 範圍），不接受字串、小數、布林或多餘欄位。
時間方式只能為 `ocr_only` 或 `ocr_with_manual_fallback`。
保存後，每次新工作取得額度皆讀取 DB；降低上限不終止既有工作，待執行數低於新上限再領取。
無需為修改設定重啟服務。本契約沒有 revision，競爭寫入由資料庫序列化，最後成功寫入為準。

## 排程實作

每個獲准工作使用獨立 thread；資料庫 session 全程保留執行額度。
分析／intake worker 與校正 worker 共同使用 `ssas_api.job_scheduler`。
PostgreSQL admission lock 原子檢查並行上限、取得工作鎖及登記額度；不由每個 worker 各自計算上限。
同一 job 的 session advisory lock 防重複；舊 job claim/lease/heartbeat 仍保留。
程序／連線結束後鎖釋放，利用 PostgreSQL session PID + backend_start 排除已死亡的額度紀錄。
正常服務停止先停止接新工作並等待現有 threads 完成。

migration 054 初始化為 1 與 ocr_with_manual_fallback，保留原本順序處理／人工 fallback 行為。
不把上述範例中的 2 或 ocr_only 當成部署預設。

## 時間策略相容說明（2026-11-16 後續變更）

新上傳已改用登入使用者＋調查地點的 auto_recognize_time，預設 true。
參見 [site-video-time-settings-api.md](site-video-time-settings-api.md)。
本端點的 time_acquisition_mode 保留介面相容，但不再影響新上傳；並行上限仍正常生效。
以下舊策略只用於變更前已保存該策略的 receipt，不改寫歷史資料。

## 既有影片的時間策略

上傳 receipt 建立交易從當時系統設定保存 `time_acquisition_mode`。
既有 receipt 遷移為 ocr_with_manual_fallback；之後修改系統設定不改既有影片。
兩種模式都只辨識首尾，成功沿用原時間內插，不改中間計算。

- `ocr_with_manual_fallback`：無可靠時間為 input_required，允許人工輸入。
- `ocr_only`：無可靠時間為 time_recognition_failed，停止該工作；reason.code 為 ocr_time_not_recognized。
  該影片人工時間 PUT 回 403，不能繞過策略。
- OCR 引擎／系統故障為 failed；影片損壞仍為 invalid，並非人工輸入 fallback。
- physical_time 回應新增 acquisition_mode；沒有 intake 的歷史影片為 null。

## 錯誤

這兩個系統資源端點統一使用 `{"detail":"錯誤原因"}`。
狀態碼：200 成功、401 未登入、403 無管理權限或跨來源修改、422 輸入錯誤、500 系統錯誤。
部分資源量測失敗仍回 200，該值為 null；設定／工作計數讀取失敗回 500，不捏造數字。

## 驗證工具

- `tests/api_system_resources.py --user "$USER"`：in-process HTTP，沿用測試身份注入，真實 DB 權限檢查。
- 加 `--save --concurrency-limit "$LIMIT" --time-acquisition-mode "$MODE"` 才實際保存；不自動還原或重試。
- `--expect-forbidden` 驗證一般帳號 PUT 403，不寫入設定。
- `--deployment-url "$URL"` 驗證正式未登入 GET/PUT 401。
- `--live --base-url "$URL"` 用真正登入 API，密碼從隱藏輸入讀取，不寫入程式或命令。
- `tests/check_system_resources_integration.py --run`：獨立測試 DB，驗證多連線競爭、
  降低上限、停止時等待、死亡連線回收、策略快照及 HTTP 權限；失敗保留測試 DB，不修改正式資料。
