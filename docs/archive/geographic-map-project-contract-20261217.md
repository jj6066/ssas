# 地理位置圖前臺契約

2026-12-17。前臺與後臺均已發布。後臺提供唯讀的地理位置圖，不寫入資料庫或變更分析結果。

## 使用方式

地點總覽第一張卡片為「地理位置」，原影片數量卡片移除，其餘三張統計保留。
點擊後開啟對話框。既有 `GET /api/sites/{site_id}/project-videos` 提供專案 ID 與來源影片名稱。
只有一個專案時自動載入，多個專案時由使用者選擇來源影片，不猜選某個專案。
成功後對話框左上角使用正式 project_name，下載檔名為 project_name 加 `.svg`。
檔名內不合法的路徑／控制字元以底線替換，其餘名稱保留，包括名稱本身的副檔名。

## 已發布的 API

`GET /api/projects/{project_id}/geographic-map`

同源請求，沿用 HttpOnly session 與現有專案成員讀取權限。不要增加匿名入口。
前臺遇到 404/501 時顯示「後臺尚未提供此專案的地理位置圖」。
其他失敗保留後臺 detail 訊息。401/403 不轉成尚未接上提示。無自動重試或自動輪詢。

成功 HTTP 200，Content-Type 為 application/json，欄位如下。

| 欄位 | 型別 | 要求 |
| --- | --- | --- |
| project_id | string | 與請求 UUID 完全一致 |
| project_name | string | 資料庫正式專案名稱，非空白 |
| svg | string | 完整、可解析的 SVG XML |
| orientation | string | 固定 north-up，正北朝上 |
| warnings | string[] | 圖資缺漏／推估／觀測區限制，無警告時空陣列 |

## 地圖內容要求

- 使用 `/var/www/ssas/map2svg/map2svg.py` 產圖，接入已下載的本地 OSM。使用本地道路與設施索引，不回退線上 OSM。
- SVG 頂部只顯示指北針及 N。非可見的 SVG title 使用正式專案名稱，XML 特殊字元須跳脫。
- 依專案所屬地點與權威校正地理點定位，顯示觀測區輪廓及周邊路網。
- 正北朝上，SVG 內包含指北箭頭及 N 標示。前臺不自行旋轉或假定相機方向。
- 投影原點與東西中心沿用 core.site.location，南北中心取觀測區北端與南端投影的中點。圖框四周各至少 85 公尺。以專案連結的同地點有效 v1 校正 LTE、RTE、RBE、LBE 投影為藍框。沿用原先依地點到校正四角的最大東西或南北偏移算出的半邊長，保持左右範圍與比例尺。前臺未硬編地理半徑或案例座標。
- 缺地理資料或校正時應回明確錯誤／警告，不代入其他案例。缺路網時不要產生示範道路。
- SVG desc 保留 OSM 來源及授權連結，圖層與物件資料保留。公開使用時需另附可見署名。推估車道及缺失標線不可宣稱實測。
- SVG 為獨立、被動圖像，以 viewBox 支援等比例縮放。使用 SVG 呈現屬性或 inline style，勿含 style 元素、script、事件處理器、foreignObject、動畫、外部載入資源。內部 # 參照與 HTTP(S) 來源署名超連結可用。
- 前臺只用 Blob URL 加 img 顯示，不注入 SVG 到頁面 DOM。離開、切換專案時釋放 URL，舊請求取消。
- 不更動校正、分析結果、車流軌跡或安全指標，不觸發影片重分析。

## 後臺執行

[FastAPI 路由](../../backend/ssas_api/geographic_map.py) 完成成員驗證和唯讀查詢後釋放連線，依 [部署設定](../../map2svg/runtime.json) 以獨立 Python 程序執行 [離線產圖](../../map2svg/project_map.py)。不呼叫 7999 或 Google Maps。SVG metadata 包含道路、車道線、燈號、路面標識、道路名稱及觀測區六層、物件與 warnings。根節點 data-radius-m 表示實際半邊長，data-center-north-m 為視窗中心相對地點向北的公尺偏移。

匿名 401、非成員或封存 404。欠缺地點座標、校正無效、超出產圖上限或查無地面路網為 422。本地索引或產圖服務失效為 503，逾時 504。若周邊有路網但未與觀測區重疊，回傳 200 並列出警告，不移動觀測區。

## 驗證

`node tests/frontend_geographic_map.mjs` 使用模擬 HTTP 驗證前臺契約，不連正式資料庫。
後臺可依 [API 測試規則](../API_TESTING.md) 執行下列命令。使用本機程序內身份覆寫，正式服務只驗證匿名請求。可加 --project-id 指定單一專案。--check-errors 另查既有非成員並在測試程序內模擬無地理點、缺校正與無路網。

```bash
/home/eric/anaconda3/envs/earth/bin/python tests/api_geographic_map.py \
  --user "$SSAS_TEST_USER" --sitename "$SSAS_TEST_SITE" \
  --check-errors --deployment-url http://127.0.0.1
```
