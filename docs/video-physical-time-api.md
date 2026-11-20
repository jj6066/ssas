# 影片驗證與物理時間 API 契約 v1

狀態：**後臺已實作並部署本機 wenzao1；HTTP 驗證通過，前臺尚未接線。**
範圍：Project 影片上傳。既有 calibration/reference-video 不改為非同步契約。
更新日：2026-11-13。進度及部署證據統一見 CODEX_HANDOFF.md。

## 共通規則

- 沿用既有登入 Cookie、same-origin 與 workspace membership；讀取需成員，寫入需 owner/admin/analyst。
- ID 為 UUID 字串；`video_id` 一律代表 core.video_asset.id，不是 Artifact ID。
- 日期時間使用 RFC 3339，必須含 Z 或明確 UTC offset。時區名稱為 Site 的 IANA timezone。
- HTTP 4xx/5xx 的新流程錯誤格式：
  `{"detail":{"code":"...","message":"...","fields":{}}}`。
  fields 可為空；既有登入／權限 middleware 仍可能回傳原有格式，前臺需保留通用錯誤處理。
- GET 查詢成功一律 200；非同步失敗由 status/error 表達，不把 invalid/failed 當 HTTP 查詢失敗。
- 下列 JSON 中 UUID／日期僅為格式示意，非預設資料。

## 1. 上傳

`PUT /api/sites/{site_id}/project-video?filename={URL編碼檔名}`

Body 為原始檔案 bytes，不是 multipart。Content-Type 使用 video/* 或 application/octet-stream。
必須帶 `X-Upload-Size: <File.size 十進位整數>`；可選 `X-Upload-SHA256: <原檔64位hex>`。
後端讀完 request body，核對大小及可選雜湊，正式落檔與 receipt transaction 提交後回應。
這個 202 只表示收到檔案並排入驗證，不保證影片有效。

成功：202；回傳下節完整 UploadStatus。初始 status=validating，
project_id/video_id/physical_time/analysis 均 null，artifact_id 與 upload_id 已有值。
前臺保留上傳處理項目，不能據此自行建立 Project 圖卡或呼叫 analysis。

同步錯誤：400 empty_video／upload_size_mismatch／upload_checksum_mismatch；
422 upload_size_required／invalid_upload_size／invalid_upload_checksum；
415 unsupported_video_format；403 禁止上傳。失敗時不建立 Project。

## 2. 恢復清單與輪詢

`GET /api/sites/{site_id}/video-uploads?limit=50&offset=0`

回應：`{"items":[UploadStatus],"limit":50,"offset":0,"total":123}`。
依 created_at DESC、upload_id DESC 穩定排序；limit 範圍 1..200，offset >= 0。
清單包含所有 receipt，含 invalid/failed 與已完成項目，讓重開頁仍能看到失敗原因。
前臺以 upload_id 去重；已有 project_id 的項目與正式圖卡合併顯示，不新增第二張圖卡。
尚未排入分析的 time_confirmed 也仍可查到。舊影片沒有 receipt，不會憑空補造。

`GET /api/video-uploads/{upload_id}`

回傳單筆 UploadStatus；不存在／無權限均 404 upload_not_found。
前臺可沿用既有輪詢週期；validating/recognizing_time 持續輪詢。
time_confirmed 且 analysis.status=waiting 可繼續輪詢或於校正完成後重新查詢。
invalid/input_required/failed 停止高頻輪詢，頁面重開仍重新讀取。

### UploadStatus 固定結構

```json
{
  "upload_id": "UUID",
  "site_id": "UUID",
  "artifact_id": "UUID",
  "filename": "uploaded-file.mp4",
  "status": "input_required",
  "project_id": "UUID",
  "video_id": "UUID",
  "created_at": "2026-11-13T07:00:00Z",
  "updated_at": "2026-11-13T07:01:00Z",
  "error": null,
  "physical_time": {
    "status": "input_required",
    "source": null,
    "time_basis_id": null,
    "actual_start_at": null,
    "actual_end_at": null,
    "actual_elapsed_seconds": null,
    "seconds_per_frame": null,
    "timezone": "Asia/Taipei",
    "reason": {"code": "clock_not_reliable", "message": "無法從影片取得可靠物理時間"}
  },
  "analysis": {"status": "waiting", "job_id": null, "run_id": null, "missing_requirements": ["physical_time"]}
}
```

- status：validating / invalid / recognizing_time / input_required / time_confirmed / failed。
- validating、invalid：project_id/video_id/physical_time/analysis 為 null。
- recognizing_time 之後：project_id/video_id 非 null；影片驗證已通過才建立 Project。
- failed：系統工作故障；可能發生於 Project 建立前或後，以實際 nullable 欄位為準。
- error：null 或 `{"code":"video_decode_failed","message":"影片無法完整解碼，請重新上傳"}`。
  invalid 表示影片本身無效；failed 表示執行環境／儲存／OCR 作業故障，不能自動要求人工時間。
- physical_time.status：recognizing_time / input_required / time_confirmed / failed。
  舊影片尚無可靠時間且無 intake 時為 input_required，reason.code=video_validation_required；
  此時需重新上傳完成驗證，不能直接提交未驗證影格的時間。
- physical_time.source：null / ocr / manual；既有 container_* 基準不算可靠物理時間。
- analysis.status：waiting / queued / running / succeeded / failed / cancelled。
  waiting 時 missing_requirements 可能含 physical_time、calibration；以後端回傳為準。
  job_id/run_id 尚未建立時為 null；已排入工作則沿用 GET /api/analysis-jobs/{job_id}。
- 前臺不可由「時間已確認」推論校正已完成，更不可再送一次分析請求。

## 3. 正式圖卡及結果查詢

既有 `GET /api/sites/{site_id}/project-videos` 的每個項目新增
`video_id`、`physical_time`（同上結構）；保留既有欄位。
既有 `GET /api/sites/{site_id}/project-results/{video_artifact_id}`
在最外層新增 `physical_time`；project.video_asset_id 保留，避免破壞既有讀取。

## 4. 人工輸入參考

`GET /api/videos/{video_id}/physical-time`

```json
{
  "video_id": "UUID",
  "project_id": "UUID",
  "physical_time": {"status": "input_required", "source": null, "time_basis_id": null, "actual_start_at": null, "actual_end_at": null, "actual_elapsed_seconds": null, "seconds_per_frame": null, "timezone": "Asia/Taipei", "reason": {"code": "clock_not_reliable", "message": "無法從影片取得可靠物理時間"}},
  "reference": {
    "reference_id": "UUID",
    "timezone": "Asia/Taipei",
    "decoded_frame_count": 1200,
    "start": {"frame_number": 0, "image_url": "/api/videos/UUID/physical-time/frames/start?reference_id=UUID"},
    "end": {"frame_number": 1199, "image_url": "/api/videos/UUID/physical-time/frames/end?reference_id=UUID"}
  },
  "analysis": {"status": "waiting", "job_id": null, "run_id": null, "missing_requirements": ["physical_time"]}
}
```

reference 在驗證未完成／舊影片無驗證證據時為 null；不要開啟可提交表單。
影格編號從 0 起，end 為實際完整解碼最後一幀；不使用估算 duration*FPS。
圖片是 same-origin、需登入的 GET，回傳 image/jpeg，不是公開靜態檔。
圖片 GET 過期 reference 回 409 reference_changed；無權限／不存在回 404 video_not_found。
時區來自 Site；表單應按此時區顯示，提交時明確附 offset。
不要以瀏覽器本地時區、上傳日期或容器 creation_time 自動補實際拍攝日期。

## 5. 儲存物理時間並繼續

`PUT /api/videos/{video_id}/physical-time`

Content-Type: application/json。只接受以下欄位：

```json
{
  "reference_id": "UUID",
  "actual_start_at": "2026-11-13T14:00:00+08:00",
  "actual_end_at": "2026-11-13T14:10:00+08:00"
}
```

起訖分別對應 reference.start/end；兩者均含完整日期與時區，end 必須晚於 start。
不接受只有時長、前臺自行計算的 seconds_per_frame 或自行指定影格編號。

成功：200，回傳與 GET physical-time 完全相同結構，physical_time.status=time_confirmed。
後端在同一交易保存時間與排程結果；校正未就緒則 analysis.status=waiting，
missing_requirements=["calibration"]。校正完成後後臺會接續排程，不依賴前臺再呼叫分析。
相同 reference 與相同起訖重送：200，回原結果，不重複建立基準／分析工作。
已確認時間改成不同值：409 physical_time_already_confirmed；本 API 不改寫已計算結果。

錯誤：
| HTTP | detail.code | 前臺處理 |
|---|---|---|
| 422 | invalid_physical_time | 保留輸入，顯示 fields 中欄位錯誤 |
| 409 | reference_changed | 保留輸入、重新 GET 參考並要求核對，不自動套用重送 |
| 409 | physical_time_not_ready | OCR／驗證尚未完成或故障，刷新狀態，不跳過 OCR |
| 409 | video_validation_required | 舊影片未經驗證，告知需重新上傳 |
| 409 | physical_time_already_confirmed | 刷新後臺已確認值，不覆寫 |
| 404 | video_not_found | 不存在／沒有存取權限 |
| 403 | physical_time_forbidden | 無輸入權限 |

例：
```json
{"detail":{"code":"invalid_physical_time","message":"實際結束時間必須晚於開始時間","fields":{"actual_end_at":"must_be_after_start"}}}
```

提交中停用按鈕；失敗保留輸入。PUT 成功後更新圖卡狀態即可，**不要呼叫 analysis API**。

## 6. 既有分析入口的後端阻擋

POST /api/projects/{project_id}/analysis 若沒有可靠物理時間，回 409：
```json
{"detail":{"code":"physical_time_required","message":"尚未取得可靠物理時間","fields":{"physical_time_status":"input_required"}}}
```
驗證／OCR 進行中則 fields.physical_time_status 為相應狀態。
已確認時間但其他條件不足仍使用既有分析條件檢查。
前臺不再於上傳成功、OCR 成功或人工時間儲存後自動呼叫此入口。

## 整合與驗收界線

- 前臺可依本契約開發及在 wenzao1 聯調；ai-system1 尚未部署本契約。部署與證據見 CODEX_HANDOFF.md。
- 此次不提供自動重試／失敗工作重新辨識 API；invalid 可重新上傳，failed 顯示錯誤等待修復。
- 已驗證無效影片、無時鐘人工輸入、合成完整日期時鐘 OCR、檔案大小／雜湊拒收、參考圖片、過期參考、無效日期、重複提交與正式 HTTP 登入邊界。
- OCR 目前辨識完整 YYYY-MM-DD HH:MM:SS（日期分隔也接受 / 或 .），以 Site 時區解讀；僅時間而無日期、不一致、多時鐘或證據不足均要求人工輸入。不能保證所有字型／影片可辨識。
- 合成測試 Site 沒有有效校正，實測保存後為 waiting/calibration；校正完成後排程分支已有單元測試，尚未用真實影片完成整段分析。既有 torchvision::nms 健康檢查問題仍在。
- worker 依序處理完整解碼；OCR 僅搜尋首尾各一個媒體秒內的影格（依 FPS 換算，短片不重疊），
  開頭正向、結尾反向，找到可靠完整時間即停止；不辨識中間影格、不要求時間等速。
- 日期文字位置由 OCR 偵測，不硬編案例 ROI；文字區以灰階／對稱色彩通道處理及雙模式一致結果辨識。
  首尾時間必須遞增，任一端辨識不到才 input_required；執行環境故障仍 failed。
- 兩端時間沿用既有兩個 boundary anchors 的內插計算。若辨識影格不是精確首尾，
  其時間近似用作影片起訖，ocr_evidence 保留真正影格與 boundary_times_approximate；不宣稱中間等速。
- 長影片仍需等待完整解碼驗證，不在 HTTP request 中解碼；既有 input_required 不會自動重試或改寫。

