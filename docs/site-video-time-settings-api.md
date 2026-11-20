# 使用者／調查地點影片日期時間設定

本機後臺契約；前臺不在本次修改範圍。

## GET /api/sites/{site_id}/video-time-settings

依登入使用者與 site_id 讀取；需具備該地點的既有存取權限。
沒有保存過時預設 true；GET 不建立資料列。成功 200：

```json
{"auto_recognize_time":true}
```

## PUT /api/sites/{site_id}/video-time-settings

同一登入使用者與地點範圍，非系統管理員也可保存自己的選項。
請求與成功 200 回傳相同：

```json
{"auto_recognize_time":false}
```

只接受 JSON boolean，不接受字串、數字、null、缺欄位或額外 user_id 等欄位。
登入使用者由 session 取得，不採用前臺指定的身份。所有回應禁止快取。

## 上傳與既有影片

- 新 Project 影片接收完成、建立 receipt 的同一交易，保存該使用者＋地點當時的值。
- true：影片驗證成功後先辨識首尾日期時間；辨識不到進 input_required，允許人工輸入。
- false：影片仍做完整有效性驗證，保留首尾參考圖；不呼叫 OCR，直接進 input_required。
  reason.code 為 manual_time_requested。確認物理時間前不啟動分析。
- OCR 引擎故障仍為 failed；無效影片仍為 invalid，不能用人工輸入跳過影片驗證。
- 修改選項不更改已接收影片或任何既有 Project／分析結果。
- 舊 receipt 的 auto_recognize_time 為 null，保留原 time_acquisition_mode，包含既有 ocr_only。
- physical_time 回應附 auto_recognize_time；可用來核對該影片快照，null 表示舊紀錄。
- 舊 /api/system/resources 的 time_acquisition_mode 欄位保留相容；不再作為新影片的策略來源。
  系統並行上限及其行為不變。前臺可移除系統層級時間選項並串接本 API，後臺不修改前臺。

## 錯誤

```json
{"detail":"錯誤原因"}
```

401 未登入；404 找不到地點或無該地點權限（不洩漏地點存在性）；
403 跨來源修改；422 格式錯誤；500 讀取／儲存失敗。

## 可執行驗證

```bash
/home/eric/anaconda3/envs/earth/bin/python tests/api_video_time_settings.py \
  --user "$USER" --sitename "$SITE_NAME" --deployment-url "$URL"
```

只有加 `--save true` 或 `--save false` 才保存有效設定；保存結果保留，不自動還原或重試。
使用既有 api_client/api_test_runtime，身份 override 僅在 in-process 測試 app，保留正式地點權限。
`tests/check_site_video_time_settings.py --run` 在隔離 DB 驗證兩使用者／兩地點、上傳快照、舊資料與權限。
