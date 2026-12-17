# SUMO 現況模擬前臺

專案分析結果新增「SUMO 模擬」，依 [v1 契約](sumo-simulation-api.md) 讀取選定 Run。
參數預設與上下界、查詢時間窗、列表大小及輪詢間隔來自 API；不內建正式政策值。
回放用 comparison.policy 保存的缺口政策。無設定／無權限時顯示錯誤並停用新建。

- 新建請求使用 UUID 冪等鍵；網路或 5xx 結果不確定時，重試保留原 body、token 和 key。關閉後先重新整理歷史確認，不自動重送。
- GET 與輪詢可取消，切換實驗會清除舊回放。完成後才載入比較、完整逐車清單及下載。
- 時間窗讀完所有分頁才顯示；鄰近窗提供跨窗插值的前後樣本。只在相同 segment 與該來源缺口上限內插值，不外推。NULL 速度保持缺值；平滑關閉時僅在有效前後樣本之間保留前筆位置。
- 座標直接採 API 車體中心、x 向右／y 向下；不再翻轉或補半車長。無車寬時畫圓點，不捏造尺寸。左右視圖共用時間與視野；標籤紅底白字白框。
- 比較表先載入所有車輛，才在瀏覽器搜尋、排序與分頁。後臺無需增加排序參數。NULL 排最後，旅行時間 n=0 時平均與分位數保持「—」，顯示 comparison_reasons。
- 下載只使用 API 回傳的同源 artifact content_url。沒有影片同步，也不修改原始軌跡、匯出包或安全指標。

## 驗證

```bash
node tests/frontend_sumo_simulation.mjs
npm --prefix frontend run lint
npm --prefix frontend run typecheck
npm --prefix frontend run build -- --outDir /tmp/ssas-sumo-ui-candidate
PYTHONPATH=tests:backend /home/eric/anaconda3/envs/earth/bin/python test/sumo_ui/capture.py --user sumo-ui-test --sitename isolated-ui --output test/sumo_ui/responses.json
node test/sumo_ui/build.mjs
python -m http.server 8766 --bind 127.0.0.1 --directory test/sumo_ui
```

capture 僅在一次性資料庫使用合成來源執行原生 SUMO，輸出真實 HTTP 回應；測試帳號僅在程序內生效。
驗收頁攔截全部 fetch，不存取正式 API。`?scenario=retry` 驗證回應中斷、完全相同請求重試及取消；`?scenario=unavailable` 驗證未啟用狀態。軌跡每頁刻意限制 13 筆、車輛每頁 1 筆以驗證完整分頁。
2026-12-17：隔離實驗 2 輛、185 筆樣本。Chrome/IAB 已驗證選車、兩種回放、播放、速度曲線、全量排序、NULL 與原因、三項下載連結、新建參數、重試與取消、404 禁用。截圖見 `test/sumo_ui/verified.png`。
當次 lint/build 通過；typecheck 保留 236 項既有診斷，新增檔案無診斷。未送出正式模擬，尚未完成正式登入後的真實模擬端到端驗收。

12/17 搜尋欄位修正：輸入文字與選定車號分離，避免每次打字立即補 V／前導零。瀏覽器逐鍵 V→V0→V00→V000→V0001、退格改 V0002、純數字、無結果、清空、場景點選均通過。先前整段 fill 驗證未涵蓋此問題。

12/17 播放器沿用既有影像檢視器控制樣式，新增符合寬度、完整顯示、縮小／放大、百分比、重設位置與全螢幕，保留雙擊全螢幕及滾輪／拖曳。左右視野同步，全螢幕包含播放列。車號顯示純數字；疊合模式優先在觀測位置標一次，只有模擬位置時仍顯示；分開視圖各自標示。瀏覽器全螢幕進出、100→120→100%、兩圖相同viewBox及各模式標籤驗證通過。截圖 test/sumo_ui/player-verified.png。
