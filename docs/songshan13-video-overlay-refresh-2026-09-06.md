# Songshan13 前端影片重建紀錄

> 歷史案例驗證：本文包含舊 HLS 路徑，只供稽核；現行路徑請見 `frontend-full-analysis-integration.md`。

日期：2026-09-06（Asia/Taipei）

## 範圍

前端保留既有兩個固定串流名稱，不修改 URL：

- 左側：`songshan13-carlist1-ids`
- 右側：`songshan13-net-replay`

兩支影片內容均改用 Processing Run
`09d5d9e4-a14c-4c9c-a748-b3ff396f0189` 的 v4 ID 命名空間。
左側從 PostgreSQL `tracking.normalized_track_sample` 與稽核來源表重建影像位置；
右側從同一 run 的 `songshan13.fcd.xml` 與 `songshan13.net.xml` 重建。

## 顯示規格

- ID 僅顯示數字，不顯示 `ID` 前綴。
- Noto Sans Bold 白字、紅色底、白色外框。
- SUMO 路網保持原本 `912×2520` 直式方向與座標範圍。
- 路網 ID 使用大字標牌、白色指示線及碰撞錯位，密集車流時避免互相遮擋。
- 汽車使用 `/home/eric/data/trans/car.png`。
- 機車使用 `/home/eric/data/trans/motorcycle.png`。
- PNG 先移除透明留白，再依當下 lane 的實際寬度及車種實際寬度縮放。
- 圖示依 SUMO heading 旋轉，位置仍以 FCD 車頭座標為基準。

## 正式輸出

- `/home/eric/data/trans/songshan13/videos/songshan13-carlist1-ids.mp4`
  - H.264、1920×1080、3.75 fps、13,443 frames、3,584.8 秒
  - 572 normalized IDs、69,537 normalized samples
- `/home/eric/data/trans/songshan13/videos/songshan13-net-replay.mp4`
  - H.264、912×2520、3.75 fps、13,443 frames、3,584.8 秒
  - 6 lanes、572 vehicles

HLS：

- `/var/lib/nginx/hls/songshan13/songshan13-carlist1-ids/index.m3u8`
- `/var/lib/nginx/hls/songshan13/songshan13-net-replay/index.m3u8`

兩組均為完整 VOD，各 359 個約 10 秒 segment，包含 `#EXT-X-ENDLIST`。

## 驗證

- 抽查 20、920、1019、1308 秒畫面。
- 密集車流三位數 ID 的錯位與指示線已視覺確認。
- HTTP playlist、第一／最後 segment 可下載並由 ffprobe 解碼。
- nginx 回應 `200 application/vnd.apple.mpegurl` 且 `Cache-Control: no-cache`。
- `test_track_oc_postprocessor.py`、`test_rendersumonetvideo.py`、
  `test_rendersumovideo.py`、`test_video_hls.py` 共 21 項測試通過。

原始影片、PostgreSQL raw/normalized tracks、分析指標與 SUMO FCD 均未改寫；
本次只替換衍生 MP4/HLS 並更新影片繪製程式。
