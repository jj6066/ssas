# 地點地理位置圖 API 契約

2026-12-17。地點版後臺已在 wenzao1 發布，專案版保留。前臺切換另行部署。
現行專案 API 與實作說明保留於 [原專案契約](archive/geographic-map-project-contract-20261217.md)。

## 功能歸屬

地圖屬於調查地點，與分析專案、來源影片、Run 無關。
地點總覽點擊「地理位置」直接載入地圖，不選擇專案或影片，也不先查 project-videos。
無專案或所有專案封存，不影響仍可存取的有效地點取得地圖。

## 請求

`GET /api/sites/{site_id}/geographic-map`

- site_id 為調查地點 UUID，不接受 project_id、run_id、影片 ID 或由前臺指定的標題與座標。
- 無 request body，無必填 query 參數。
- 同源 HttpOnly session，沿用既有地點讀取權限與封存判斷，不增加匿名入口。
- 純讀取，不寫入校正或分析資料，不排程影片分析。

## 成功回應

HTTP 200，Content-Type 為 application/json，Cache-Control 為 private, no-store。

| 欄位 | 型別 | 要求 |
| --- | --- | --- |
| site_id | string | 與請求地點 UUID 一致 |
| site_name | string | core.site 的正式地點名稱，非空白 |
| calibration_id | string 或 null | 實際用來畫觀測區的地點共用校正 ID，未畫觀測區時 null |
| svg | string | 完整且可解析的 SVG XML 字串 |
| orientation | string | 固定 north-up，正北朝上 |
| warnings | string[] | 圖資缺漏、未畫觀測區或推估限制，沒有警告時空陣列 |

以下為格式示意，site_id 與 calibration_id 由實際資料決定。

```json
{
  "site_id": "<請求的地點 UUID>",
  "site_name": "民權東路-行天宮",
  "calibration_id": "<實際使用的共用校正 UUID，或 null>",
  "svg": "<svg xmlns=\"http://www.w3.org/2000/svg\" viewBox=\"0 0 1000 1000\">...</svg>",
  "orientation": "north-up",
  "warnings": []
}
```

## 資料與繪圖規則

- 名稱及座標從地點取得，使用地點相機的目前共用校正。沿用地點校正入口的權威選取規則，驗證校正所屬相機確實屬於此地點。不從任一專案挑選 calibration_id。
- 有有效共用校正時，以 LTE、RTE、RBE、LBE 畫觀測區，回傳實際 calibration_id。重新校正後，下次請求使用更新後的資料。
- 只有地點座標、尚無可用共用校正時，仍產生以地點為中心的周邊路網圖，calibration_id 為 null，warnings 說明未繪製觀測區。不得猜造四角。
- 校正存在但幾何資料無效時回 422，明確指出校正問題，不靜默代換其他專案或其他地點。
- 沿用 `/var/www/ssas/map2svg/map2svg.py` 與本地 OSM 道路／設施索引，不改 Google Maps 或線上 OSM。
- 已校正地點沿用目前觀測區南北置中及範圍計算，半徑／範圍來自現有後臺設定，不硬編案例。
- SVG 正北朝上，保留指北針、N、觀測區、道路及既有圖層／物件 metadata。未知車道或標線不補造為實測資料。
- SVG 非可見 title 使用 site_name，文字安全跳脫。圖內既有可見標題／說明的顯示決策保持不變，不因 API 改名重新加回。
- 沿用現有來源署名與授權資訊處理，本契約不額外變更其呈現。
- SVG 內容符合前臺 validateGeographicSvg，使用 viewBox 支援等比例縮放，無 script、事件處理器、foreignObject、動畫或外部載入資源。
- 不改動校正、車流軌跡、安全指標、目前結果或既有匯出包。

## 錯誤回應

回應沿用 `{"detail":"可直接顯示的中文訊息"}`。

| HTTP | 情況 |
| --- | --- |
| 401 | 未登入或 session 失效 |
| 404 | 地點不存在、已封存或使用者沒有地點存取權限 |
| 422 | UUID 格式不合法、缺正式地點名稱／座標、校正幾何無效、超出產圖範圍或查無可繪製路網 |
| 503 | 本地圖資或產圖程式無法使用 |
| 504 | 產圖逾時 |

有效地點缺專案不屬於錯誤。缺校正但有地點座標依上述規則回 200 加 warning。
前臺保留 detail，不將所有 404 一律當作 API 尚未提供，不自動重送或輪詢。

## 前臺銜接

- 直接用當前 site.id 呼叫新路由，取消 project-videos 查詢及專案／影片選單。
- 對話框左上角使用 site_name，下載名稱為 `${site_name}.svg`，只替換非法路徑及控制字元。
- 前臺核對回傳 site_id，切換地點或關閉時取消請求並釋放 Blob URL，避免顯示上一個地點。
- 顯示框放大約 20% 為前臺 CSS 工作，不要求後臺擴大地理範圍或改比例尺。
- warnings 保留在契約與 SVG metadata，依目前介面不在圖下重複顯示說明。

## 相容及驗收

新路由先發布，舊 `/api/projects/{project_id}/geographic-map` 暫時保留原契約，以便現行前臺繼續使用。前臺切換另行部署，勿在這次 API 交接中直接刪舊路由。
依 [API 測試規則](API_TESTING.md) 更新 `/var/www/ssas/tests/api_geographic_map.py`，接受 --user、--sitename，並可指定 --site-id。可在本機執行下列 HTTP 驗收。

- 同一地點有零個、一個、多個專案，取得的地圖都不依賴專案選擇。
- 新增或封存專案不改變同一地點的地理位置來源。
- 地點共用校正更新後，下一次回應使用新的 calibration_id 與觀測區。
- 無校正但有座標回 200、null calibration_id 與 warning，缺座標／無效校正／無路網回 422。
- 匿名 401、非成員 404、合法成員 200，以及 503／504 失敗處理。
- 中文及特殊字元地點名稱正確，SVG 可解析、北向與觀測區正確，保留來源資訊且沒有外部圖資請求。
- 舊專案路由維持相容，未寫入正式資料或觸發分析。

### 本機驗收

```bash
/opt/ssas-api/.venv/bin/python tests/api_geographic_map.py \
  --user "$SSAS_TEST_USER" --sitename "$SSAS_TEST_SITE" --site-id "$SSAS_TEST_SITE_ID" \
  --check-errors --check-isolated --check-projects --deployment-url http://127.0.0.1
```

預設只測地點路由。--site-id 可省略，同名地點須指定。--check-projects 另驗舊路由。--check-isolated 需選擇有有效校正的樣本，使用本機臨時 PostgreSQL/PostGIS 私有 socket，結束後清除測試庫。成員驗證限本機 TestClient；--deployment-url 只驗正式匿名拒絕。
