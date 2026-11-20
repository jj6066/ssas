# AI-SSAS Codex handoff

## Daily record — 2026-11-16（上傳白屏修復；本機前臺已建置）

### Status

本次依使用者指定的上傳／物理時間前臺範圍完成整合，已建置至本機 frontend/dist，
Nginx 實際提供檔案與建置逐位元一致。未部署遠端；本次未更改後臺、資料庫或服務設定。

### Previous-day carry-over

11/13 後臺已完成 202 receipt、影片驗證、OCR、人工物理時間與恢復查詢，542 項測試通過。
前臺整合原始碼其後已編寫，但前一輪中斷於建置前，本機仍提供舊 bundle。
SUMO/VISSIM 完整影片驗收及 torchvision::nms 問題仍未解決，歷史未提交變更全部保留。

### Today's objective

修復使用者回報的上傳後白屏，讓本機前臺完整接上已部署的影片驗證與物理時間契約。

### Completed work

已重現舊 worker 未送 X-Upload-Size，422 detail 物件直接當 React child，導致白屏。
新 worker 送出檔案大小並將結構化錯誤轉成字串；只接受 202 與 upload_id。
上傳項目先顯示驗證進度，從後臺恢復清單並輪詢；驗證有 project_id 才刷新正式圖卡。
圖卡／結果頁區分辨識中、待輸入、已確認與系統失敗。人工視窗顯示後臺指定首尾影格、
Site 時區與實際日期時間；送出只有 reference_id、actual_start_at、actual_end_at。
422 保留輸入、409 更新影格並要求重新核對、送出中禁止重複按鈕；前臺不另啟動分析。

### Code/data/service changes

修改 SiteProjectsTab、ProjectResult、SiteCalibrationTab、calibrationUpload.worker；
新增 useVideoUploads、PhysicalTimePanel、physicalTime 及相關測試／測試頁。
更新 tests/README.md。未更動後臺 API、認證、DB 或服務。
原前臺備份：deploy/backups/frontend-physical-time-20261113-180429。
本機正式資產：index-DsP24RtE.js、index-DdA0blml.css、calibrationUpload.worker-JL3rb2lw.js。

### Verification evidence

npm run lint 通過；npm run build 通過（既有大型 chunk／Browserslist 提示）。
時區／狀態／校正測試 17 項通過；最新 worker 與時區測試合計 5 項通過（有重疊）。
tests/frontend_video_intake.mjs 以實際 React 元件與模擬 API 跑瀏覽器驗證，確認結構化
上傳錯誤不白屏、202 不建圖卡、重新開頁恢復、invalid 不建圖卡、OCR 不要求輸入、
成功驗證只一張圖卡、Site 時區、422 保留值、409 重新核對、提交停用、failed 不當人工。
瀏覽器 pageerror 為零、額外 analysis POST 為零；桌面視窗與行動失敗狀態截圖已檢視。
api_video_physical_time.py 的既有帳號／測試 Site 唯讀清單及部署登入邊界檢查通過。
以 HTTP 比對 Nginx index 與所有新入口／worker 檔案，均與 dist 完全相同；worker 含大小標頭。

### Known issues and risks

npm run typecheck 仍失敗，共 236 診斷；共有 Button/Dialog 的 JSX props 型別推導問題
也影響本次新增呼叫，不宣稱所有診斷均為未變動的舊問題。未停用檢查或弱化設定。
瀏覽器流程使用模擬 API；尚未完成使用者登入後以真實影片上傳的端到端驗收。
既有 torchvision::nms 問題仍在，本次不代表完整影片分析、SUMO/VISSIM 已驗收。

### Next ordered tasks

1. 使用者重新整理本機頁面後，以實際影片確認驗證、OCR／人工輸入與恢復流程。
2. 若出現實際 API 契約問題，先保留回應並診斷；後臺變更依現有規則取得具體授權。
3. 獨立處理共有 UI 型別問題及分析 runtime，之後驗收完整影片成果與 SUMO/VISSIM。

### Restrictions for the next session

本次前臺修改僅限使用者指定的上傳／物理時間及白屏修復範圍；不推廣成其他前臺授權。
其他範圍維持 AGENTS.md 的後臺限定及具體後臺變更須授權規則。不得使用 Base44。
不部署遠端、不重算既有成果；保留資料、密鑰、備份與其他未提交變更。

## Daily record — 2026-11-13（影片驗證／OCR 優先物理時間 API；本機已部署）

### Status

使用者確認流程並授權自主完成後臺 API、必要 DB／服務操作；要求不要重複確認。
本機 wenzao1 後臺已完成並載入，前臺未修改，ai-system1 未部署。
前臺契約：docs/video-physical-time-api.md。Project upload 改回 202、必填 X-Upload-Size，
前臺必須接新流程，不能仍把上傳完成當成建立圖卡或立即呼叫 analysis。

### Previous-day carry-over

11/12 兩端已部署 3GP 白名單但實際影片全流程待驗收。本機 SUMO/VISSIM 入口已修正建置，
尚未同步遠端；舊 Run 未補產、VISSIM 原生未驗證。本機 torchvision::nms 與前臺 typecheck
問題仍存在。現有工作目錄含大量歷史未提交修改，均保留。

### Today's objective

接收上傳完成 → 背景驗證有效影片 → 有效才建立 Project → OCR 真實時間；辨識不到才等
前臺人工輸入，時間確認且其他條件齊備才排入分析。無效影片不建立圖卡。

### Completed work

新增 upload receipt 清單／單筆查詢、physical-time 查詢／PUT、首尾影格 GET。
全片嚴格 FFmpeg 解碼後採用實測幀數；核對原始上傳大小及可選 SHA-256。
Project 只有驗證通過才建立；有效影片可共用尚未完成的 Camera Calibration 等待校正。
OCR 讀取檔案的 keyframes 加解碼首尾，全幅辨識，不使用案例 ROI 或硬編影格。
完整日期時鐘採 Site timezone，兩種文字分割模式一致、首尾及中間時間推進可靠才確認。
辨識不到可靠時間為 input_required；執行環境／系統錯誤為 failed，損壞影片為 invalid。
人工輸入限制明確影格 reference、含時區完整起訖；相同提交不重複建基準或分析。
正式圖卡／結果查詢新增 physical_time，重新開頁可恢復待辦。
分析 API 與 pipeline 移除容器／上傳時間自動確認替代路徑，舊 container_* 不放行新分析。
已有舊結果與基準保留，不自動重新分析或改寫。

### Code/data/service changes

新增 migrations/053_video_intake.sql（已套用）及 core.video_intake；
新增 backend/ssas_api/video_intake.py、workers/video_intake_worker.py。
修改 main.py、analysis_jobs.py、full_analysis.py、full_analysis_worker.py；
新工作由原 analysis worker 消費，用 session advisory lock 防止重複處理並支援中斷接續。
安裝 Ubuntu tesseract-ocr 與其 4 個依賴，沒有全面系統升級或 autoremove。
僅重載本機 API／analysis worker，User 保持 eric，未改認證、Nginx 或校正 worker。
原始檔快照 deploy/backups/20261113-before-video-intake；前臺 166 檔 SHA256 清單保留。
新增 tests/api_video_physical_time.py、test_video_intake.py，更新既有格式與 pipeline 測試。
合成測試 Site「API intake verification 20261113」保留，ID：
6e6bd25a-8182-4d11-93ed-4f4e8c941148；4 個 receipt（1 invalid、3 confirmed），
有效測試 Project 無正式校正，沒有啟動完整分析。測試資料不是正式交通成果。

### Verification evidence

完整 pytest：542 passed（PYTHONPATH 包含根目錄、backend、aerialdata、workers）。
首次全套因既有 backfill 測試少 workers import path 中止；修正執行環境後通過，未刪除測試。
首次 HTTP 身份用 demo 不匹配，改用資料庫既有 demo@carboom.tw；沒有新增帳號。
新路由首次 GET 因延後 annotation 令 FastAPI 把 user 當 query 而 422；
已移除該模組延後 annotation，加入 route/schema 回歸測試，完整重測通過。
實際 HTTP invalid 檔不產生 Project／圖卡；blank 影片進 input_required，
缺時間 analysis 回 409，首尾圖為 JPEG，過期 reference 409、無效時間 422，
手動保存與同資料重送得到同一 basis，waiting/calibration 狀態保留。
帶完整時鐘的合成影片經真實 Tesseract 得到 5 anchors，HTTP 自動 confirmed/source=ocr。
大小缺漏／不符、checksum 不符均拒收且不新增 receipt。格式入口 10 項檢查通過。
正式 127.0.0.1:8000 新 GET／PUT 未登入皆 401；health/providers 200、退休 AI 路由 404。
API／analysis worker active、User eric、NRestarts=0。最終選欄修正後重新載入並再次驗證。

### Known issues and risks

healthcheck 仍報既有 torchvision::nms 不存在；沒有擅改套件或宣稱完整分析 runtime 健康。
合成 Site 未校正；校正就緒後排程／已有工作去重分支有單元測試，未實測真實影片全分析。
OCR 支援完整數字日期與整秒時鐘；無日期、特殊字型、多時鐘、推進不一致需人工輸入。
完整解碼及全幅 OCR 依序佔用既有 worker，長影片需等待；尚未做長片負載測試。
失敗 receipt 可查詢；本次未提供自動重試／重新 OCR API，不暗中重試失敗作業。
前臺未接新契約時，現有上傳流程可能被 X-Upload-Size 要求拒收；需前臺配套，不能宣稱端到端已完成。
服務重啟曾中斷本次工作；本條記錄恢復進度，沒有記錄任何密碼。

### Next ordered tasks

前臺依 docs/video-physical-time-api.md 接上傳進度、輪詢／恢復清單、物理時間表單，
並取消上傳後立即分析。使用者另外授權前臺修改時才可動前臺。
以真實影片做 OCR／人工／校正完成後自動排程整合驗收，另行處理既有 torchvision 問題。
遠端部署需後續指示，不自動同步。

### Restrictions for the next session

後臺限定，不改 frontend/src、public、dist；不操作 Base44、不補產舊 Run。
不使用容器時長或上傳日期假造物理時間；無可靠基準時回 physical_time_required。
保留真實會員權限；API 測試用 api_client/api_test_runtime，以 --user、--sitename 指定目標。
保留目前未提交歷史修改、測試證據及備份，不記錄秘密。

## Daily record — 2026-11-12（wenzao1 SUMO／VISSIM 匯出入口可見性）

### Status

使用者回報兩站看不到匯出入口，明確要求先修改 wenzao1；本次限定前臺入口修正及本機建置，已完成。

### Previous-day carry-over

11/05 遠端統一 eric runtime 身份並修復 SUMO 圖檔權限；11/12 兩端部署 3GP 上傳支援。
兩端 SUMO/VISSIM 程式及前臺資產原本相同，匯出入口僅在圖卡且受 projectId 控制，結果頁沒有入口。
舊 Run 未自動補產、VISSIM 原生驗證未完成；本機 torchvision runtime 問題及前臺型別 baseline 仍未解決。

### Today's objective

讓 wenzao1 圖卡及分析結果頁可直接找到既有 SUMO/VISSIM 下載入口。

### Completed work

圖卡匯出列不再受 projectId 控制；刪除仍需 Project 及原 membership 條件。
ProjectWorkspace 頂部新增「模擬格式匯出」，復用原下載元件，以目前 project.run 取得成果。
沒有 Run 時仍停用，沒有包仍回報原缺包訊息；未新增後臺生成或重跑行為。

### Code/data/service changes

僅修改 SiteProjectsTab.jsx、ProjectWorkspace.jsx，執行正常 Vite build 更新本機 dist。
本機備份 deploy/backups/export-buttons-20261112-233821 保存兩個原始檔及原 dist。
新 JS index-CMVfkN_R.js、CSS index-pxxyeke5.css；ai-system1、API、DB、workers 未修改。

### Verification evidence

npm run lint、npm run build 通過。從本機 Nginx HTTP 讀取 index.html 及其 JS/CSS，逐檔內容與 dist 一致。
npm run typecheck 仍因既有 JSX/props 型別問題失敗，未停用或放寬檢查。
本輪未測試 API、未登入瀏覽器執行真實下載；不宣稱 ZIP 或完整使用者流程驗收成功。

### Known issues and risks

使用者原頁面未提供，不能斷言原回報一定由 projectId 缺漏造成；此次處理明確的入口限制並增加結果頁入口。
舊 Run 缺包仍需另行授權後臺補產；VISSIM 是輸入包，原生相容性仍未驗證。

### Next ordered tasks

使用者重新整理 wenzao1，核對圖卡與分析結果頁頂部入口及既有成果下載。
若需要 ai-system1 同步，依使用者後續方向處理；不自動部署遠端。

### Restrictions for the next session

此次前臺授權僅限 wenzao1 匯出入口；不代表永久解除 backend-only。
保留既有認證、下載契約、資料與回復備份；不得擅自補產或重新分析。

## Daily record — 2026-11-12（3GP 上傳支援；兩端部署）

### Status

使用者回報 SSAS 讀不了 .3gp，確認上傳白名單不含此副檔名；使用者指示一起部署。
wenzao1 與 ai-system1 已更新後端及前端、建置並重啟各自 API，User/Group 保持 eric。

### Previous-day carry-over

11/05 遠端 API 已改 eric:eric，修正 SUMO 目錄 700 導致 www-data 讀取失敗問題，
統一現用資料 owner，撤回誤加縮放並通過兩專案圖檔/HLS 檢查。未做瀏覽器視覺驗收；
前臺 typecheck baseline、VISSIM 原生驗證及舊 Run 未補產限制仍有效。

### Today's objective

接受 .3gp 上傳，沿用原 FFprobe/FFmpeg 與分析流程；部署兩端，不新增自動轉碼。

### Completed work

兩個影片 PUT 共用 handler 的 suffix allowlist 加入 .3gp；既有 lower() 支援 .3GP。
SiteProjectsTab 補副檔名 fallback、選檔 accept 與 3GP 格式提示。
新增離線格式／權限 gate 測試及手動 HTTP 測試 tests/api_video_upload_format.py。
手動程式用 --user/--sitename，預設僅空檔探測：接受格式後回「影片檔案是空的」400，
不新增 Project/Artifact；--file 必須同時 --upload 才會真的上傳，成功資料保留，不重試。

### Code/data/service changes

兩端只針對 backend/ssas_api/main.py、frontend/src/components/sites/SiteProjectsTab.jsx
做相同文字修改，保留各自其他改動。新增兩個測試檔並更新此筆記與 tests/README.md。
兩端正常 lint/build，JS index-BW2XxBCD.js；只重新載入 ssas-api.service，未重啟 Worker。
本機備份 deploy/backups/20261112-before-3gp-231327；遠端備份
/var/www/ssas/deploy/backups/20261112-before-3gp-upload。原檔與 dist 均保留。
首次遠端備份因 parent 權限失敗，未套用 patch，當時測試 4 failed/15 passed；
以 sudo 建立本次 eric 專用備份目錄後完成 patch，才重新驗證。沒有改整個備份根權限。

### Verification evidence

兩端 pytest test_video_upload_format.py + test_project_calibrations.py 各 19 passed。
手動 API 程式使用既有 demo 帳號與堤顶交流道 17k+790，兩端各 10 組入口檢查通過：
3gp/3GP/mp4 到空檔驗證、txt 與 text/plain 拒絕；實際 membership/role 檢查保留。
合成 H.263 176x144、10 fps、一秒 3GP 經兩端 ffprobe 解析與 ffmpeg 縮圖成功，未上傳。
兩端 lint/build 通過；typecheck 仍有既有 JSX/props baseline，未弱化設定。
既有 api_backend_boundaries.py 驗證本機及公開 carboom.tw health/providers 200，
退休 AI endpoints 404；兩端 API active，User/Group eric。公開前臺新資產可讀。

### Known issues and risks

未取得使用者實際 3GP，未完成實際影片上傳／校正瀏覽器播放／完整分析驗收。
3GP 容器接受不保證任意內部 codec 可由瀏覽器播放；此次沒有轉碼或修改時間軸。
本機 analysis_healthcheck 出現 torchvision::nms 不存在，依 worker 現有 PYTHONPATH
重查仍失敗；屬既有 runtime 套件問題，本輪未修改。遠端 PYTHONNOUSERSITE=1 執行
healthcheck 通過。不得將本次格式測試宣稱為本機完整分析 runtime 已健康。

### Next ordered tasks

使用者重新整理兩站，重新選擇實際 .3gp 上傳；如已能上傳但校正預覽無法播放，
取得該檔實際編碼再討論轉碼。另行處理本機 torchvision runtime，不混入此次格式修正。

### Restrictions for the next session

本次前臺與後臺授權限 3GP 上傳及兩端部署，不擴大至轉碼、重跑分析或其他前臺功能。
維持 SSAS runtime/data owner eric:eric；不修改認證、schema、計算規則或秘密。

## Daily record — 2026-11-05（ai-system1 統一 eric owner；修復 SUMO 圖片讀取）

### Status

使用者明確要求全部 SSAS owner 為 eric:eric，並指示修正。遠端 API 已從 www-data
改為 eric:eric，分析／校正 Worker 原已是 eric:eric。SUMO 圖片讀取檢查通過。
遠端今日誤加的 SUMO 自動放大／軌跡中心定位已撤回，恢復 wenzao1 正常顯示 source。

### Previous-day carry-over

11/04 已同步後臺與前臺，但遠端 API 保留 www-data，Worker 使用 eric，留下身份不一致。
新 SUMO 成果透過 TemporaryDirectory 原子改名發布，目錄 mode 700；本機同帳號可讀，
遠端 API 則讀不到。11/05 遠端另一工作階段將缺圖誤判成縮放問題，修改兩個前臺檔，
尚未實際驗收使用者頁面。舊 Run 未補產與 VISSIM 原生未驗證限制仍有效。

### Today's objective

以既有使用者要求統一 runtime／現用資料 owner，恢復正常圖檔讀取及本機顯示方式；
不改分析、路網生成、軌跡座標或資料庫。

### Completed work

遠端日誌確認 network.png PermissionError/HTTP 500；兩個 SUMO 目錄均 eric:eric 700。
比對 SUMO 原生 renderer、export、automatic network 及配置均與本機相同。
新增 API systemd drop-in 30-runtime-owner.conf：User=eric、Group=eric；daemon-reload
並只重啟 API。Worker PID 不變。統一現用 source、data/trans 與 HLS 的 47 筆 uid/gid
差異，保留原 mode；排除 .env 與既有部署備份，系統秘密與 systemd 配置仍由 root 管理。
以 wenzao1 的 VideoTrajectory.jsx、ImageOverlayViewer.jsx 恢復遠端，正常 lint/build。

### Code/data/service changes

遠端新增 /etc/systemd/system/ssas-api.service.d/30-runtime-owner.conf。
前臺只恢復上述兩檔，資產 index-DZBECWxi.js / index-Ca5_P8yv.css。
備份 /var/www/ssas/deploy/backups/20261105-eric-owner-194148，保存原 unit/drop-ins、
兩個 source、完整 dist、ownership-before.json。沒有重新產圖、重跑分析或改 DB。
本機除本交接筆記外無程式或服務修改。兩端各自保留既有筆記，不互相覆蓋。

### Verification evidence

服務變更前 12 項 SUMO display/backend boundaries pytest 與 analysis_healthcheck 通過。
遠端 tests/api_sumo_display.py 以既有帳號、明確 sitename/run-id 執行：堤顶交流道
17k+790（6501556f-3b31-4afb-a34f-2c0b5b62a9d0）及國3南新台五路交流道
（c7732b75-93f6-401b-b26f-6f991720ff8e）均 passed。此為 eric 下 in-process
FastAPI frontend-style GET，保留會員檢查；SUMO image/bundle/manifest 200 且 SHA256
一致。兩專案公開 aerial/SUMO HLS 清單及首尾片段 200。公開首頁 JS/CSS 200 且雜湊
與遠端 dist 相同。三服務 active，API User/Group=eric，資料與 HLS owner 無剩餘差異。

### Known issues and risks

未取得登入瀏覽器進行實際車輛軌跡畫面視覺驗收，不把 in-process 測試冒充正式登入測試。
前臺 typecheck 的既有 baseline 仍需另外處理；本次不擴大修正。
SUMO 目錄 700 現由同身份 API 讀取；不要再以放寬 mode 或 www-data owner 掩蓋身份落差。

### Next ordered tasks

使用者重新整理正式頁面，核對 SUMO 底圖及原本完整顯示視角。
若仍有畫面問題，先查實際 Run／Artifact／HTTP，不再憑圖形比例推測缺圖原因。

### Restrictions for the next session

SSAS API、analysis/calibration workers 及現用專案資料統一 eric:eric；未來部署須核對
有效 systemd User/Group，不可再保留 www-data API。系統服務秘密與回復備份保留原保護。
禁止改計算、改座標、重產媒體或擅自補產舊 Run；前臺授權僅涵蓋此次回復。

## Daily record — 2026-11-04（ai-system1 前臺同步；AI 直連獨立 service）

### Status

使用者本輪明確解除此次前臺部署限制，要求將 wenzao1 現有前臺一併同步到 ai-system1，
並指定 AI 助理連接 carboom.tw/ssasai-line 獨立 system service。部署已完成。
正式 JS index-DZBECWxi.js、CSS index-Ca5_P8yv.css；公開首頁與全部 9 個建置檔
HTTP 200、SHA256 與 wenzao1 相同。

### Previous-day carry-over

本日已完成 ai-system1 後臺增量部署、舊 AI 代理移除、SUMO/VISSIM 附加匯出及下載 API。
修正遠端 Jammy SUMO 與 Noble 系統不相容問題、補齊 Xvfb 和 SAM3，兩端各 524 pytest
通過。原本依 backend-only 規定未同步前臺；此次使用者另行明確授權前臺部署。
VISSIM 仍為輸入資料包，原生模型/精確重播與 2020～2024 相容性未實機驗證。

### Today's objective

部署現有 frontend source/public/dist 與建置設定，核對 AI 聊天/語音使用獨立服務，
不新增介面功能、不修改後臺或獨立 AI 服務。

### Completed work

確認 aiChatUrl 固定為 https://carboom.tw/ssasai-line/ssasai/api/chat，語音將尾端
/chat 替換為 /transcribe；兩者 credentials=include。以 mock fetch 執行實際 api.chat
方法驗證 URL，不送出真實聊天或音訊。
遠端 ssasai-line.service active/running，既有 Nginx /ssasai-line/ 轉至 127.0.0.1:8002，
與 SSAS FastAPI 的 8000 分離。公開聊天/語音 GET 405（僅 POST）、OPTIONS 204，
origin=https://carboom.tw、credentials=true、POST/OPTIONS 預檢正常。
178 個選定前臺檔案比對後，發布 28 個內容有差異的檔案；包含 SUMO/VISSIM 圖卡等
既有本機功能。先發布新 hash 資產再原子替換 index.html，保留舊 hash 資產供既有分頁使用。

### Code/data/service changes

本輪沒有編輯前臺功能 source；在 wenzao1 執行正常 Vite build，更新 dist 並同步
ai-system1 /var/www/ssas/frontend。排除 node_modules、秘密檔與無關後臺內容。
備份 /var/www/ssas/deploy/backups/20261104-before-frontend/，含完整舊 dist、被替換的
source、部署 SHA256 清單、差異檔名、原服務 PID 與檢查日誌。
API、analysis/calibration workers、ssasai-line、Nginx PID 全部不變；無服務重啟、
DB/環境檔/Nginx/AI service 變更。

### Verification evidence

npm run lint 與 npm run build 通過，frontend source/public git diff --check 通過。
Node 前臺測試 32/33 通過；一項 siteCalibrationEntry.test.js 舊靜態 regex 要求
!autoRequestAnalysis 緊接 !currentCalibration.project_id，但現有程式中間新增
mayFollowCalibration 防護，原本兩項防護仍存在；未為部署刪除防護或弱化測試。
npm run typecheck 仍失敗，共 223 個既有 JSX/props 等診斷；沒有停用或宣稱通過。
公開 HTTPS 下載全部 9 個本次 build 檔案，逐一核對 SHA256 與本機一致。
獨立 AI 路由與預檢已由 tests/check_ai_gateway.py 驗證；沒有送出聊天、錄音或建立分析工作。

### Known issues and risks

typecheck 及上述一項靜態 source 測試仍未通過，不應稱所有前臺測試通過。
未執行登入後瀏覽器圖卡雙下載、實際聊天回答或錄音轉寫驗收；本次驗證部署資產及路由。
VISSIM UI 版本文字沿用既有前臺，不能視為原生 VISSIM 相容性保證；舊 Run 未自動補產。

### Next ordered tasks

1. 正常登入後驗收圖卡下載與獨立 AI 互動；有既有成果才會下載，不自動回填。
2. 在獨立前臺維護工作中處理 JSX typecheck 與過時靜態 regex 測試。
3. 新分析正常執行時驗證 SUMO/VISSIM 附加 stage；原生 VISSIM 留待實機環境。

### Restrictions for the next session

本次只授權部署現有前臺，不代表永久解除 backend-only 或授權新增介面功能。
AI 聊天與語音必須直連 /ssasai-line/ssasai/api/*，不要恢復 SSAS 後臺代理。
保留前後臺兩份部署備份、秘密及既有專案資料；不要把預檢成功當完整聊天/語音驗收。

## Daily record — 2026-11-04（ai-system1 後臺增量部署完成）

### Status

使用者授權自行將 wenzao1 差異部署至 ai-system1 /var/www/ssas。本次後臺部署完成，
API、analysis worker、calibration worker 於 17:45:48 CST 載入，均 active/running，
NRestarts=0、ExecMainStatus=0，啟動後沒有錯誤日誌。新分析完成 SUMO 後會準備
VISSIM 雙下載包；仍為 prepared_not_native_validated，非原生 VISSIM 驗收通過。

### Previous-day carry-over

本機已完成 SUMO 附加路網/重播與 VISSIM 輸入包自動生成、Artifact 授權下載，
校正正式鳥瞰圖維持照片投影。舊網站 AI 代理已在本機移除，遠端先前尚未同步。
本機已有前臺另一工作階段的修改，本次遵守 backend-only，沒有搬移前臺。
既有 Run 不會因程式部署而自動補產 SUMO/VISSIM；VISSIM 原生模型與精確控制器仍未完成。

### Today's objective

比較兩端差異，只部署後臺與必要 runtime，保留遠端資料、認證設定、前臺、Nginx
及獨立 AI 服務；驗證 API、下載與新路網辨識所需執行環境。

### Completed work

SHA256 比對 296 個候選後臺/測試/設定文字檔，選定 50 個差異檔案（含模型與設定）
備份後發布；另加入 tests/api_deployment_readonly.py，以及公開代理適用的
api_backend_boundaries.py --skip-openapi。API 不再提供 /api/chat、/api/transcribe。
已退休遠端專用舊代理測試 test_chat_config.py、test_chat_proxy.py、api_openclaw_chat.py，
舊檔保留於備份；獨立 AI 服務及其測試未移除。
SAM3 權重 SHA256 與本機/官方 provenance 一致，使用遠端真實影片通過 CUDA 推論。
沒有新建分析或校正 job，沒有補產既有 Run、搬移資料庫或改寫成果媒體。

### Code/data/service changes

後臺差異包括 full_analysis、Artifact API、舊 AI 代理清理、SUMO/VISSIM 生成模組與測試。
新增 analysis worker 非秘密 road-render.conf，指向 deploy/road-render.json；
現有 API 的 earth runtime、www-data 身份、服務秘密檔、Nginx/TLS 設定均保留。
兩端並非完全相同：遠端 Ubuntu 24.04 殘留 SUMO 1.27.1-1~jammy，netconvert 會 SIGSEGV。
已從 wenzao1 的已安裝套件重打包並對齊為 1.27.1-1，執行檔一致，補齊 6 個 Noble
GDAL 等依賴。原安裝已缺少 SUMO 桌面 MIME 檔，重打包未虛構該檔，調整包內 md5 清單。
另安裝缺少的 Xvfb，依套件依賴將 4 個 xserver 套件由 1ubuntu1.8 更新為 1ubuntu1.9；
未重新啟動桌面、Nginx或獨立 AI 服務，未做系統全面升級/清除。
備份：/var/www/ssas/deploy/backups/20261104-before-backend/，含原程式、舊 SUMO
可安裝 deb、逐檔清單、前臺 SHA256 及驗證證據。保留，不要清除。

### Verification evidence

wenzao1 全部 524 pytest 通過；ai-system1 候選版本修正實際環境差異後 524 通過。
初次候選 pytest 根目錄誤指正式舊 source，補入候選 pytest.ini 修正；另保留 SUMO
SIGSEGV 與缺 Xvfb 的失敗記錄，沒有跳過測試或用自動重試隱藏失敗。
正式 worker 環境 analysis_healthcheck 通過；SAM3 以既有 Run
690a21b2-c02f-40df-83c8-ba9441d4d95c 的第 42016 幀測得 296904 road pixels，無 DB 寫入。
正式 localhost API：health/providers 200、OpenAPI 包含必要 SSAS 路由且無舊 AI 路由、
chat/transcribe 404。公開 https://carboom.tw 相同 API 檢查通過；公開 /openapi.json
由既有 Nginx 回傳 SPA，故 schema 另從直連 API 驗證，未更改 Nginx。
本機 TestClient 身份測試使用遠端既有成員、Site、Run，auth/me、sites、artifacts 及
run_manifest 附件皆 200，55 個 Artifact 可列出，實際下載大小/SHA256/附件標頭正確。
測試以一般 eric 使用者執行；部署工具自動從同使用者 worker 取得資料庫設定並傳入測試
process environment，未手動輸入秘密、未改正式認證或對外加入 username bypass。
兩端及部署前後 schema 指紋相同（選定 schema 515 欄位、全應用 620 constraints、
245 indexes）；遠端 queue 仍 analysis succeeded=8、calibration completed=5/failed=3。
frontend/src、public、dist 全檔 SHA256 與部署前一致。

### Known issues and risks

VISSIM 2020～2024 尚未原生驗證，兩包僅輸入資料；本次未執行新完整影片分析。
遠端既有 Run 未補產新 SUMO/VISSIM 包，下載 UI 不會因後臺部署自動出現舊 Run 成果。
前臺未部署本機更新；本輪只有後臺與必要環境，不能宣稱完整前後臺同步。
遠端 API 使用 www-data，普通 eric 無法直接讀其 /proc environ；本輪測試工具由
同使用者 worker 自動取得 DSN 傳入。既有 api_test_runtime 單獨 CLI 的自動解析仍以
API PID 為準；沒有為部署擅改服務身份或認證。

### Next ordered tasks

1. 下次正常新分析驗證實際 SUMO/VISSIM 附加 stage 與 Artifact 發布；不自動回填舊 Run。
2. 若要同步前臺，需使用者對該次前臺部署的明確指示，由負責前臺的工作階段處理。
3. 有 VISSIM/SDK 實機環境後才完成原生模型/控制器與相容性驗收。

### Restrictions for the next session

後臺限定；保留遠端資料、.env、/etc/ssas 秘密、回復備份及獨立 AI。
YOLO 原已存在未重新下載；使用者釐清缺 SAM3 後才補齊 SAM3。不得混稱兩種模型。
不得將 524 單元/整合測試、HTTP 200 或準備完成標記當完整影片或原生 VISSIM 驗收。

## Daily record — 2026-11-04（VISSIM 圖卡下載）

最新修正：使用者指定兩包一併下載，先彈框註明「支援 VISSIM 2020～2024」。
已替換分開選項為 Dialog 確認；一次 GET artifacts 找齊同 Run 兩種包，並行取得兩個 blob，
兩者皆成功才送出兩檔下載。缺包或任一下載失敗顯示原因；忙碌防重複，取消不下載。
彈框提醒瀏覽器可能要求允許多檔下載。版本相容文字依使用者指定，未驗證 VISSIM 執行。
本次 lint/build、git diff --check 通過並更新 dist，未做登入瀏覽器雙檔下載驗收。
以下原始分開選項描述由本修正取代。

### Status

圖卡「導出 VISSIM」已接上既有 Artifact 下載 API，正常建置部署。

### Previous-day carry-over

SUMO 圖卡下載、分析總覽觀察區域已部署；網站 AI 已統一連到 carboom.tw 獨立服務。
localhost 跨來源允許問題屬遠端 AI 設定，SSAS 後臺清理僅提出需求未操作。

### Today's objective

依使用者提供的契約下載同 Run 的 VISSIM 模擬/重播輸入包。

### Completed work

點「導出 VISSIM」展開「模擬輸入包」「重播輸入包」選項。各選項 GET Run artifacts，
限定相同 run_id 與 vissim_simulation_bundle / vissim_replay_bundle，選最新版本/時間。
以 content_url、same-origin 登入 Cookie 下載；沿用 Content-Disposition 檔名，
提供缺包、下載失敗訊息與下載中防重複點擊。無 Run 時停用。

### Code/data/service changes

新增 VissimExportButton.jsx，替換 SiteProjectsTab 的停用佔位按鈕。正常 build 更新 dist。
沒有改後臺、排程、資料庫或生成成果；只下載已存在的包。

### Verification evidence

npm --prefix frontend run lint、build、git diff --check 通過。
本輪沒有呼叫正式 API 或登入瀏覽器下載驗收；依使用者提供的 API 契約實作。

### Known issues and risks

沒有輸入包時只能顯示尚未產生，不會自動觸發生成。實際 ZIP 內容未驗收。

### Next ordered tasks

在有 VISSIM 成果的圖卡分別下載兩種包，確認檔名及內容。

### Restrictions for the next session

Desktop 僅負責前臺；不可為下載功能修改後臺或自動重新分析。

## Daily record — 2026-11-04（VISSIM 輸入包下載 API 完成；無原生 VISSIM 驗證）

### Status

使用者明確要求完成下載 API，並確認沒有 VISSIM 可測試。已完成本機生成、Artifact
註冊與授權下載，API/analysis worker 已載入。資料包仍是 input_data_only，
prepared_not_native_validated；不代表完整 INPX 模型或精確重播控制程式完成。
本段取代下方早先「未接 pipeline/API」的狀態。

### Previous-day carry-over

本機舊網站 AI 代理已移除，前臺直連獨立 AI；先前 46 項回歸通過。
鳥瞰照片生成已恢復，既有缺圖校正問題未在本輪處理。VISSIM 已有獨立輸入準備程式，
保留 physical time/canonical pose 與來源 checksum。ai-system1 尚未增量部署。

### Today's objective

完成兩種 VISSIM 輸入資料包的後臺生成、登錄與下載，公開未經原生驗證的限制。

### Completed work

既有 GET /api/runs/{run_id}/artifacts 列出 vissim_simulation_bundle、
vissim_replay_bundle、vissim_export_manifest，包含 export_validation。
前臺 GET 回傳 content_url 即下載，沿用現有登入與成員權限。
新分析在 SUMO 後執行附加 vissim_export stage 20；失敗保留原分析成果。
生成後校驗 lineage、來源與所有 ZIP/檔案 checksum 才 transactionally 註冊三項 Artifact。

### Code/data/service changes

更新 aerialdata/vissim_export.py、full_analysis.py、backend/ssas_api/run_artifacts.py、
workers/analysis_healthcheck.py；新增 tests/api_vissim_export.py 與獨立手動寫入工具
 tests/publish_vissim_export.py，更新相關測試與 tests/README.md。無 schema 變更。
手動補產 Site「堤顶交流道 17k+790」Run 8d387ae5-13ec-4bdd-b34f-f4b752e8dd4c，
檔案位於該 Run 的 vissim 目錄；原 Run/job/非 VISSIM stage/artifact 快照相同。
healthcheck 通過且分析佇列空後，API SIGHUP、analysis worker 平順重啟至 PID 99615，active。
未修改前臺、服務設定或遠端 ai-system1。

### Verification evidence

53 項 pytest 通過（VISSIM/SUMO 匯出、Artifact routes、pipeline、worker）。
手動 api_vissim_export.py --user/--sitename/--run-id 通過，使用本機 TestClient
實際下載兩 ZIP 與 manifest，HTTP 200、大小/附件標頭/SHA256/ZIP checksum/lineage 正確。
模擬包 1,061,884 bytes；重播包 130,190,848 bytes；manifest 2,935 bytes。
此為前臺式本機 HTTP 測試，非瀏覽器已登入正式服務驗收，更非 VISSIM 原生驗收。

### Known issues and risks

所有 2020～2024 native_validation=not_run。COM 需求配置、原生 INPX 儲存、external
精確 XY replay adapter 尚未實作。資料包不是直接可跑的完整 VISSIM 專案。
stage succeeded 僅代表資料包準備/發布成功。SUMO demand 證據非 VISSIM 原生需求。
既有其他 Run 未批次補產；GET 缺成果時不啟動長時間生成。

### Next ordered tasks

1. 前臺可依 tests/README.md 契約接既有 Artifact 下載（本代理不修改前臺）。
2. 有 VISSIM/SDK 驗證環境後，再依實際介面完成原生配置及精確 replay 並驗收。
3. 遠端 ai-system1 部署仍需獨立安排，不能宣稱本機變更已同步。

### Restrictions for the next session

僅後臺；不改前臺或底圖顯示。不得把輸入準備或 HTTP 測試當原生 VISSIM 成功。
不得虛構 SDK、車輛尺寸、號誌或硬編碼案例；不得自動補產所有既有 Run。

## Daily record — 2026-11-04（VISSIM 雙用途匯出：輸入準備完成，原生介面待 SDK）

### Status

使用者要求 VISSIM 模擬與實測重播兩套，目標 2020～2024，有 COM/外部控制授權。
目前只完成可獨立驗證的輸入資料準備，並非完整原生 VISSIM 匯出/重播。尚未接入
正式 pipeline 或 Artifact API，未部署服務。已詢問可存取 Windows 主機或 SDK 路徑，未收到。

### Previous-day carry-over

本機 SSAS 網站 AI 代理已刪除並載入，46 項回歸與 live HTTP 驗證通過；前臺直連
獨立 carboom.tw AI，遠端 ai-system1 增量部署仍未做。鳥瞰照片生成已恢復但既有
缺圖校正問題仍有待辦，本輪不處理、不重跑原分析或更動前臺。

### Today's objective

建立模擬/重播分開的 VISSIM 匯出資料基礎，保留既有時間、座標、來源與缺失資訊。
不以 SUMO 檔改副檔名冒充 INPX，不以吸附車道的 COM 移動冒充原始 XY 重播。

### Completed work

新增獨立 vissim_export.py：顯式指定 Run、既有 SUMO export 與新 output，檢查來源
run/variant/IDs/checksum，使用 netconvert 轉 OpenDRIVE 1.4。原始觀測轉 Y-up/netOffset
座標，保留 frameid/physical_time，從 canonical center/heading 與既有 class 車長推
前後端點；不插值、重設時間、吸附車道或補造速度。缺 pose 明列 exclusions。
產生 simulation-inputs.zip、replay-inputs.zip，各自 manifest/checksum 完整。
所有版本 native_validation 明確為 not_run，status 為 prepared_not_native_validated。

### Code/data/service changes

新增 aerialdata/vissim_export.py、tests/test_vissim_export.py，更新 tests/README.md。
未改 API、pipeline、資料庫、服務、前臺或正式媒體。實際資料 QA 僅寫
/tmp/ssas-vissim-inputs-4562fbf6-20261104。

### Verification evidence

7 項測試通過：多個觀測時間/缺幀、非零 offset、canonical 車身端點、缺 pose 列明、
非有限值/負時間/重複時間拒絕、不同 Run/來源 checksum 損壞拒絕、原生 netconvert
OpenDRIVE 1.4、ZIP 各項校驗碼、來源不變與不覆寫。
唯讀使用 Run 4562fbf6-4fda-40b8-80c9-8db8d1007f82 的已發布 SUMO 輸出，成功生成
候選路網與 47,951 筆姿態，排除 0 筆；時間不重設、沒有 DB 寫入或新 job。
限定 diff --check 通過，沒有測試任何 API。官方 2020/2024 Help 確認可匯入 OpenDRIVE；
2020 文件限制到 1.4，不能推論所有版本的 native import 已成功。

### Known issues and risks

尚無可存取 VISSIM Windows/SDK，不能宣稱 2020～2024 相容或完整工作完成。
COM 需求/路徑匯入、INPX 原生儲存、external driver 精確 XY replay adapter 尚未實作。
source routes.rou.xml 僅保存 SUMO 需求證據，並非 VISSIM 路徑檔。資料包不是直接可跑
的 VISSIM 模型。OpenDRIVE 不會自動帶入本案車流/號誌/速度，現有影像推估路網
本身也不是測量級；保留來源限制。現有資料使用 class 車長，無每車實測車寬，不捏造。

### Next ordered tasks

1. 取得 Windows 主機存取，或安裝版本 COM Help、DriverModel.h、Interface_Description.pdf。
2. 依各版本實際介面實作 COM 模擬需求配置與 external driver 精確重播 adapter。
3. 實機核對原生路網、車輛/時間/位置/heading/缺幀及 SDK 支援後，再接 pipeline 與
   授權 Artifact 下載；不把 prepared 狀態當 succeeded 或把資料包冒充正式成果。

### Restrictions for the next session

只負責後端生成/下載，不動前臺，不套用其他案例、不猜版本接口/車種映射/控制常數。
SDK/Windows 尚未提供，不能因使用者說有授權就聲稱本機能執行 VISSIM；外部模型 SDK
定義不能靠網上新版 COM Help 猜測。禁止自動回填舊 Run、覆寫正式媒體或重算原資料。


## Daily record — 2026-11-04（SSAS 後端移除網站 AI 助理代理，已本機載入）

### Status

使用者明確要求後臺不再管理或通訊前臺 AI 助理。已刪除 SSAS FastAPI 的舊聊天代理、
專用設定、OpenClaw token 讀取與舊測試。本機 API 已 SIGHUP 平順載入，正式 HTTP
確認 POST /api/chat 回 404。尚未同步 ai-system1。

### Previous-day carry-over

前臺 Desktop 已把聊天/語音統一為 carboom.tw 的獨立 ssasai-line 服務，前臺已建置。
此 CLI 後端工作保留前臺與獨立服務；鳥瞰生成已恢復照片投影，但既有缺圖/世賢路校正
問題仍有待辦。ai-system1 有可運作舊版本，近兩天後端增量部署仍未執行。

### Today's objective

SSAS 後端不提供網站 AI 聊天/語音代理，不管理其 URL、模型、token、timeout 或會話。
共用登入/OAuth、權限、分析/成果查詢，以及獨立 AI 所需既有資料介面維持原狀。

### Completed work

移除 main.py 的 ChatRequest 與 POST /api/chat handler；移除 Settings 的四個
chat_backend 欄位、環境讀取及 _openclaw_gateway_token。backend source 不再有
chat_backend/OpenClaw/chat/transcribe 整合引用。沒有新增 redirect 或替代代理。
httpx 是 OAuth token/profile 請求及共用測試依賴，保留套件與鎖檔；json/Path 仍為
Google Maps 設定所需，保留。部署 source 無舊 AI 專用設定，執行中 API 的舊 AI
環境 key 清單為空，沒有修改 /etc/ssas 或獨立服務環境。

### Code/data/service changes

修改 backend/ssas_api/main.py、config.py；刪除 tests/api_openclaw_chat.py、
test_chat_config.py；新增 tests/test_backend_boundaries.py、api_backend_boundaries.py。
更新 tests/README.md 與 1004program.md 舊測試索引。保留先前其他 backend 變更。
正式 worker 環境 analysis_healthcheck 通過後，對 API supervisor PID 3701 發 SIGHUP，
API active/running。沒有重啟分析/校正 worker、修改 schema/資料、前臺、Nginx 或 CORS。
tests/check_ai_gateway.py 是前臺獨立服務的唯讀診斷工具，非 SSAS 代理依賴，保留且未執行。

### Verification evidence

46 項回歸通過：backend_boundaries、origin、analysis_route_schema、analysis_jobs、
run_artifact_routes、project_calibrations、full_analysis_worker、api_test_runtime。
首輪沙箱於 TestClient 階段停滯後中止；核准在沙箱外執行同組，46 passed。
api_backend_boundaries.py --user demo@carboom.tw --sitename 臺北市松山路一段：
本機身份注入 HTTP health/providers/auth-me/sites 均 200，舊 chat/transcribe 均 404；
OpenAPI 保留登入、analysis POST、run artifacts 路由。無分析 mutation 或 AI 請求。
重載後 --live --base-url http://127.0.0.1:8000：實際 API health/providers 200、
chat/transcribe 404，schema 不含 AI 路由。限定 diff --check 通過。
唯讀核對 frontend/src/api/client.js：聊天直連
https://carboom.tw/ssasai-line/ssasai/api/chat，語音由同 URL 替換為 /transcribe。

### Known issues and risks

未執行真實帳密登入/OAuth 換票、完整新分析或遠端聊天/語音端到端測試；身份與 Site
HTTP 測試使用既有 api_test_runtime，不代表實際登入流程已重驗。HTTP 套件有既有
Starlette deprecation 提示。ai-system1 仍是原版本，不能宣稱遠端代理已清理。

### Next ordered tasks

1. 後續 ai-system1 增量部署包含本次後端清理，先核對遠端版本、環境與依賴。
2. 遠端載入後以 api_backend_boundaries.py --live --base-url <實際 API origin> 核對。
3. AI 聊天/語音問題由獨立服務處理，不將代理加回 SSAS。CORS 另案，不在此清理範圍。

### Restrictions for the next session

只處理 SSAS 後端舊 AI 助理整合；不刪遠端 AI、知識庫、模型或前臺元件，不改共用
認證/資料查詢。交通分析模型、SAM3/SUMO 並非網站聊天助理，不在移除範圍。
不改 frontend/src、frontend/public 或 frontend/dist；不擅自部署 ai-system1。


## Daily record — 2026-11-04（網站 AI 統一遠端服務）

### Status

依使用者明確指定，網站聊天與語音統一使用 https://carboom.tw/ssasai-line；前臺已建置部署。

### Previous-day carry-over

分析總覽「觀察區域」已移至鳥瞰底圖選單後，只在原始影像疊框。世賢路儲存轉換停用仍待查。
Desktop 負責前臺，PyCharm CLI 負責後臺。原 AI 依 hostname 分流到本機 8001 或相對代理路徑。

### Today's objective

確認公開 AI API 路徑並統一連線，不再依 localhost/127.0.0.1 分流。

### Completed work

服務首頁明示 /ssasai/api/chat；正確公開聊天路徑為 /ssasai-line/ssasai/api/chat，
語音為 /ssasai-line/ssasai/api/transcribe。舊 /ssas/api/chat、transcribe 回 404。
移除前臺 hostname 分支及舊 VITE_SSAS_AI_CHAT_URL/TRANSCRIBE_URL 覆寫，使用指定固定服務。

### Code/data/service changes

修改 frontend/src/api/client.js，新增唯讀 tests/check_ai_gateway.py，正常建置 frontend/dist。
沒有修改遠端或本機後臺、認證、CORS、服務設定，沒有送使用者聊天或音訊。

### Verification evidence

lint/build、git diff --check 通過。公開首頁 GET 200；healthz GET 200、Ollama 可達且模型已安裝。
chat/transcribe GET 405（POST-only 路徑存在）；OPTIONS 204。
可重跑：earth Python tests/check_ai_gateway.py --url https://carboom.tw/ssasai-line
--origin http://localhost --origin http://127.0.0.1 --origin https://carboom.tw
--path /ssasai/api/chat --path /ssasai/api/transcribe --path /ssasai/api/healthz。

### Known issues and risks

遠端允許 http://127.0.0.1 與 https://carboom.tw 的 credentialed CORS；http://localhost 未回允許來源。
不同 port 的 Origin 需另外確認。本輪沒有登入遠端、發送聊天或錄音驗收；跨站 Cookie/登入仍需實際驗收。

### Next ordered tasks

後臺 CLI 將使用者實際 localhost Origin 加入遠端允許清單，再重跑 OPTIONS 確認來源/credentials。
登入網站驗收聊天及語音；不要將路徑正確或 healthz 正常當作已完成聊天端到端測試。

### Restrictions for the next session

Desktop 前臺工作；後臺 CORS/認證變更交 CLI，禁止偷偷改為無認證或重回本機服務。

## Daily record — 2026-11-04（分析總覽觀察區域）

最新介面調整：依使用者要求，分析總覽的「觀察區域」checkbox 移到「鳥瞰底圖」
下拉選項後方同一列。BirdEyeBackgroundSelector 新增 children 插槽，由 AnalysisOverview
渲染該列，ProjectWorkspace 避免重複顯示。仍僅控制原始影像，其他頁面不增加 checkbox。
lint/build 與 git diff --check 通過，已更新 dist；未做登入後瀏覽器驗收。

後續使用者修正：觀察區域只畫在原始影像，不畫鳥瞰。已移除右側空拍/SUMO overlay，
並移除觀察區域對 aerial_grid_width/height 的依賴，保留四控制點驗證及 checkbox。
本次 lint/build、git diff --check 通過；未登入瀏覽器驗收。以下初次實作的雙畫面描述已被此修正取代。

### Status

Desktop 前臺已加入分析總覽「觀察區域」checkbox，預設不勾選，切換原始影片與鳥瞰影片的半透明框。

### Previous-day carry-over

已部署鳥瞰底圖選項、SUMO 下載、失敗分析手動重跑及校正頁避免歷史 job 自動分析。
世賢路手動刪底圖後「儲存並轉換」仍停用的問題尚未完成診斷；沒有代送校正或分析。

### Today's objective

依使用者指定，以 lt、rt、rb、lb 顯示可切換的觀察區域，不修改交通入口線/出口線資料。

### Completed work

AnalysisOverview 讀取既有 Project calibration GET，檢查 calibration_id 一致及四點/鳥瞰尺寸完整。
原始影片疊四邊形，鳥瞰依 geocord.from_control_points 的映射疊矩形；SVG object-contain 對齊影片。
淺藍填色透明度 15%，邊線不透明度 85%；缺資料顯示原因，不猜測座標。

### Code/data/service changes

僅修改 AnalysisOverview.jsx、SynchronizedHlsPlayer.jsx 及正常 build 更新 frontend/dist。
後臺、資料庫、服務與影片檔案未修改。

### Verification evidence

npm --prefix frontend run lint、npm --prefix frontend run build、git diff --check 通過。
建置 index-rlTp8hkw.js；核對 aerialdata/geocord.py 四點映射至 (0,0)～(width-1,height-1)。
本輪未呼叫正式 API、未登入瀏覽器做影片視覺驗收。

### Known issues and risks

現有 GET 提供 Project 校正；若與結果 calibrationId 不符，顯示錯誤而不畫其他校正的區域。
待使用者登入頁面確認實際影片顯示。世賢路校正停用問題仍待續查。

### Next ordered tasks

重新整理分析總覽，勾選「觀察區域」，核對原始/空拍/SUMO 影片及放大視窗的邊框。

### Restrictions for the next session

使用者已明確分工：Codex Desktop 負責前臺，可修改/建置/部署前臺；PyCharm Codex CLI 負責後臺。
本 Desktop 對話後臺僅唯讀診斷，不自行改後臺或提交重跑；此前共用 backend-only 不適用本前臺任務。

## Daily record — 2026-11-04（世賢路校正頁不再開頁自動分析）

### Status

使用者回報世賢路無法校正/分析。已修正前臺開啟校正頁就自動送分析的觸發錯誤。
只在本次頁面實際 PUT 提交的 calibration job 完成後，才接續原有自動分析流程。

### Previous-day carry-over

既有重跑按鈕/直接追蹤 Job、SUMO 下載與鳥瞰背景改色已建置。底圖被刪後，部分
Calibration 仍 active，但實際 JPG 不存在；不得以 active 等同檔案有效。

### Today's objective

解除歷史校正完成紀錄造成的意外分析與鎖定，讓使用者能先重建底圖。

### Completed work

查世賢路 active Project c039a9f7-a959-46db-b1d3-8137fcdd1b2b 的兩筆 13:19 job 都
failed，原因是 aerialmap-75f1e42f-30b4-4f34-b95c-f403eb0d428f.jpg 不存在。
此 Project 無 calibration job；Camera 共用的舊 completed job 觸發頁面 POST。
新增 mayFollowCalibration，以本頁 PUT 回傳 job_id 與 latest_job.id/completed 配對。
分析追蹤間隔 60 秒改 3 秒，查詢失敗繼續查詢；提交後保存 ID 給既有前臺追蹤工具。

### Code/data/service changes

修改 SiteCalibrationTab.jsx；新增 lib/calibrationFollowup.js 及其測試。
後端、服務與資料未改；沒有送校正、重跑或刪除。正常前臺 build 更新 dist。

### Verification evidence

兩項觸發條件測試通過，涵蓋開頁、歷史 job、processing/failed 及本次 completed。
lint/build 通過。資料庫與檔案唯讀確認，未呼叫 API mutation 或瀏覽器送出。

### Known issues and risks

缺少的正式底圖尚未重建，需要使用者按「儲存並轉換」。頁面重新整理會失去本次
自動接續意圖；若校正在重新整理後才完成，可由圖卡「重新分析」手動啟動。

### Next ordered tasks

使用者重新整理校正頁，確認原控制點後儲存並轉換；校正成功後再分析。
若仍無法按鈕，按實際 API 錯誤追查，不猜測成功或自行修改校正資料。

### Restrictions for the next session

本次修復限校正頁誤觸發及失敗狀態追蹤；不主動重建底圖或替使用者提交分析。


## Daily record — 2026-11-04（沿用既有重跑 API，直接追蹤 Job）

### Status

後續使用者明確要求圖卡「導出 SUMO」接既有 GET。新增 SumoExportButton.jsx 並
接入 SiteProjectsTab：以該卡 runId 查 artifacts，限定同 Run 的 sumo_export_bundle，
以 content_url、same-origin cookie 下載 blob，沿用 Content-Disposition 檔名
（UTF-8/一般檔名，缺時用 Artifact filename）。缺包、HTTP 錯誤明示，下載中防重複點擊；
無 Run 時禁用。未呼叫生成、重跑或其他 mutation，VISSIM 保持未開放。
lint/build 通過並更新正式 dist；tests/api_sumo_display.py 以 demo@carboom.tw、
臺北市松山路一段、Run 4562fbf6-4fda-40b8-80c9-8db8d1007f82 唯讀驗證 artifacts
與圖片/ZIP/manifest content 全 200、checksum 相符。未登入瀏覽器實點下載驗收。

後續使用者同意試用淡灰藍 #E8EEF3 鳥瞰檢視區背景，已套用分析總覽右側鳥瞰
HLS、車輛軌跡圖、安全衝突圖、衝突區域圖與幾何設定視窗。修改共用
ImageOverlayViewer、SynchronizedHlsPlayer 的 aerial/sumo 區及 TrafficGeometryEditor。
只改圖片/影片周圍底色，媒體像素、下載圖片、原始影片區及校正頁不變。
執行 lint/build；視覺偏好由使用者重新整理試看，本輪未登入逐頁截圖驗收。

後續使用者授權車輛軌跡頁：選取車輛播放到 track.last_frame / fps 後，淺藍色框
保留實際 5 秒即隱藏（暫停或影片結束也會清除）。修改 VideoTrajectory.jsx 的前臺
高亮顯示，不刪車輛/軌跡資料。倒回該車軌跡內或換車時重設計時，離開頁面取消 timer；
不因每次 timeupdate 重啟倒數。npm lint/build 驗證，未改後端、影片或執行分析。

後續使用者要求按鈕「重新執行分析」改名「重新分析」，同元件提示文字一併一致化。
使用者說舊失敗專案由自己刪除重跑；本代理不刪除、不提交分析、不續做歷史 job 修復。
本次僅文案調整與正常前臺建置。

使用者再次明確指定 POST /api/projects/{project_id}/analysis。已沿用既有 API 完成
前臺提交後追蹤，沒有新增或修改後端 API。正式 frontend/dist 已 npm run build。
這取代下面「前臺待部署」狀態，但不代表舊失聯 job 的 API 查詢缺口已消失。

### Previous-day carry-over

失敗原因是刪除校正底圖；job failed 而 Project current/pending pointers 空，結果 API
遺漏 job。前臺錯誤卡與按鈕已草擬。已讀另一個「閱讀筆記」對話確認現有 POST 回傳
新 Run/Job、重複提交 409，以及 10:57 已有新圖；本輪未替使用者重跑或校正。

### Today's objective

用既有 POST 重新執行分析，取得 job ID 後直接 GET job；failed 結束等待、顯示原因，
保留列表原來的刪除按鈕，不重複新增，不自動重試。

### Completed work

新增 analysisJobTracking.js：以 Project 為 key 保存 job ID 到記憶體/sessionStorage，
狀態始終查 authorized GET /api/analysis-jobs/{id}。合併結果 API、校正 job 與保存的
ID，以伺服器 queued_at 選最新、排除其他 Project；網路錯誤回報而非吞掉。
手動重跑與上傳後自動提交都保存新 ID。失敗卡使用「重新執行分析」字樣，列表沿用
原刪除，結果頁有確認刪除；按既有 owner/admin/analyst 權限顯示。
沒有任何 job 身分且無結果時改為 unavailable，顯示無法取得狀態及錯誤原因的限制，
提供重新執行與刪除，不繼續假裝 running。每 3 秒輪詢已知進行中工作。

### Code/data/service changes

修改前臺 projectAnalysis/analysisStatus、SiteProjectsTab、ProjectResult、
AnalysisFailureActions；新增 analysisJobTracking.js 與測試、
tests/api_analysis_job_status.py 唯讀 HTTP CLI。後端、schema、worker、正式資料未改。

### Verification evidence

31 項 Node 測試、lint、正式 build 通過。唯讀 api_analysis_job_status.py 使用
--user demo@carboom.tw --sitename 臺北市松山路一段
--job-id cc11afee-f2c5-432d-811b-05f957a14679：GET sites/project-videos/job 全 200，
正確回 failed、缺檔原因、10:40:50 finished_at。未觸發 POST/DELETE 正式 mutation，
未以瀏覽器登入逐一驗收。typecheck 未通過；既有 Button 的 RefAttributes 型別問題
也出現在新元件的 5 個 Button 呼叫，不能稱診斷數完全未增；未關閉檢查。

### Known issues and risks

舊 job 若 current/pending/calibration 三種來源都無 ID，且本分頁從未記住其 ID，
現有 API 不能按 Project 找回它：會明示 unavailable，不能呈現其實際歷史錯誤。
sessionStorage 僅同一瀏覽器分頁會話；不宣稱跨裝置可恢復所有歷史 job。
仍需後端查詢的單獨授權才能補齊歷史缺口。未修改後端自動重試政策。

### Next ordered tasks

1. 使用者重新整理頁面，選擇重新執行或刪除；代理不自行提交。
2. 需要回查無 ID 的歷史失敗時，由後端代理修正狀態查詢或取得本代理單獨授權。
3. 新 job 以回傳 ID 追蹤終態；不得以 HTTP 200 代替 job 成功判斷。

### Restrictions for the next session

本輪前臺授權只限失敗顯示、重跑/刪除與輪詢。沒有後端修改或實際重跑/刪除授權。
保留原分析結果與照片/SUMO 生成流程；不寫死案例或 job ID 到產品程式。


## Daily record — 2026-11-04（失敗 job 顯示與重跑／刪除，後端授權待覆）

### Status

使用者要求頁面更新失敗狀態、顯示原因並提供重跑或刪除。本輪此具體要求授權相關
前臺頁面修改。前臺 source 已修改，尚未部署 frontend/dist；後端查詢修正已提出
async 授權問題，尚未收到答覆，不可稱整項完成。

### Previous-day carry-over

一般鳥瞰生成已恢復照片投影，校正 worker 已載入。底圖被刪後，松山新 job
cc11afee-f2c5-432d-811b-05f957a14679 於 11/04 10:40:50 failed；Run 同為 failed，
原因 Calibration aerialmap 不存在。worker PID 3702 active，不是服務死亡。
舊生成影片仍保留燒入的底圖，不主動補產；其他遠端同步與下載工作不在本輪。

### Today's objective

頁面停止錯誤 running 顯示，完整顯示失敗原因，讓使用者自行選擇重跑或刪除專案。

### Completed work

查明 get_project_result 只查 current_run_id/pending_run_id；這筆失敗後兩者為空，
因此結果 API 遺漏仍存在的失敗 job。已向使用者要求單獨允許 GET API 查詢修正：
補回同 Project 最新 job，不改資料/queue/權限，唯讀 HTTP 驗證。
前臺新增 AnalysisFailureActions：錯誤文字與結束時間、重跑、校正設定與刪除確認。
沿用 POST /api/projects/{id}/analysis 和 DELETE /api/projects/{id}，前臺角色提示
配合現有 API 權限；未呼叫任何正式 mutation。缺底圖明確提示先重建校正。
列表輪詢改為穩定每 3 秒，focus 時更新、同 artifact 查詢不重疊，不因 uploads
更新重置 timer；分析中允許開啟進度頁。結果頁與列表都接失敗操作；有舊結果也
顯示失敗提示，保留舊成果。狀態工具預備讀取 latest_analysis_job（待後端授權）。

### Code/data/service changes

修改 frontend/src/lib/analysisStatus.js、analysisStatus.test.js、projectAnalysis.js、
components/sites/SiteProjectsTab.jsx、pages/ProjectResult.jsx；新增
components/sites/project/AnalysisFailureActions.jsx。尚未改後端、DB 或服務。
只有 /tmp/ssas-job-failure-build 暫存建置，正式 dist 未在本輪更新。

### Verification evidence

26 項 Node lib 測試通過，新增空 Run pointers 但最新 job failed、舊結果加失敗及
重跑排隊狀態案例。npm run lint 通過。尚未做正式 HTTP/UI end-to-end 驗證，
未測正式 retry/delete mutation，以免實際重跑或刪使用者資料。

### Known issues and risks

後端尚未提供 latest_analysis_job，前臺更動不能單獨解決重新開頁後遺漏失敗的情況。
不可先部署後宣稱完成。需要手動 HTTP 程式覆蓋 GET result/job 及預計測試的操作；
後端授權後補回歸測試、API/前臺建置與實際失敗案例唯讀驗證再部署。

### Next ordered tasks

1. 等待 async 授權答覆；未允許不得改 GET API 或服務。
2. 允許後新增 latest_analysis_job 同 Project 查詢，保留 current/pending 原語意；
   對照最新與舊成功 job，避免 calibration 舊 job 覆蓋新工作。
3. 完成 HTTP 測試、UI 驗證與建置部署，更新此筆記為實際完成狀態。

### Restrictions for the next session

本輪僅頁面失敗更新/重跑/刪除操作的前臺授權。後端查詢仍待單獨答覆。
不能自行重跑/刪除專案，不重建底圖或改 auth/schema/worker 行為。


## Daily record — 2026-11-04（共用鳥瞰生成恢復照片投影，校正 worker 已載入）

### Status

使用者明確要求修改生成程式，未來每個專案的鳥瞰圖都必須維持原本照片投影。
已移除一般鳥瞰生成的語意替換入口，校正 worker 已載入修正；54 項相關測試通過。
不是只換圖片；本輪未改前臺，未重新生成既有正式圖片或影片。

### Previous-day carry-over

前輪僅依使用者指定恢復松山單張 calibration 照片並同步 Artifact checksum，HTTP
確認逐位元組相同。較早雖已使一般校正忽略 SUMO 環境設定，但 geocord/drawroad
仍留顯式語意繪圖參數及替換分支，worker 也仍可發布語意 metadata。本輪徹底移除
一般鳥瞰入口；獨立 SUMO 生成仍保留。舊 bulk backfill 仍停止，其他既有語意媒體
沒有批次恢復，圖片下載與 AI 遠端同步未處理。

### Today's objective

每個校正依自己的來源影片第一幀、homography 與 aerialdata 映射生成照片鳥瞰圖；
保留原畫布、直接映射像素平均與逆投影補洞，不借用固定照片，不改前臺展現。

### Completed work

geocord.draw_aerialmap 移除 configured_background 呼叫、語意圖替換與 road_render
回傳欄位；geocord/drawroad 移除 road_render_config 參數與 CLI 選項。校正 worker
移除語意 metadata 參數與發布邏輯。刪除已無呼叫者的 configured_background helper。
照片生成不再匯入 SAM3 模組；SSAS_ROAD_RENDER_CONFIG 不影響一般鳥瞰生成。
獨立 road_semantic_renderer CLI 與末端 SUMO 的辨識/建網流程保持原狀。

### Code/data/service changes

修改 aerialdata/geocord.py、drawroad.py、road_semantic_renderer.py、workers/calibration_job.py；
更新 tests/test_road_semantic_renderer.py 與 tests/README.md；新增
 tests/test_photographic_aerialmap.py。原 worker 語意相關差異撤除後與 Git 基準一致。
正式 worker 環境 healthcheck 通過，校正 queue 無 queued/processing、程序屬於目前
使用者且 Restart=always 後，SIGTERM 平順結束舊校正 worker，由 systemd 載入新版。
PID 3703 → 38230，active。未重啟 API/analysis worker，未改服務配置、DB 或正式媒體。

### Verification evidence

40 項照片/校正/原流程/語意模組測試通過，報表 3 項、SUMO export 11 項通過，共 54。
照片測試用兩個不同無損影片、不同校正平移，分別經 geocord 與 drawroad 生成圖片，
完整像素等於各自第一幀投影及直接映射平均；第二幀刻意不同，映射 DB bytes 未變。
測試阻斷語意模組匯入並設定不存在的 SUMO config，生成仍通過；兩 CLI 拒絕語意選項。
首輪新增 CLI 測試誤用 geocord parser 名稱，修正測試後 40 項通過。首輪合併測試另有
SUMO 失敗/停滯，未取得完整失敗 traceback 即中止，不把該輪稱通過；隔離 SUMO 測試
於核准的沙箱外執行，11 項全部通過。正式環境 healthcheck 通過，限定 diff --check 通過。
沒有提交新全分析 job，不能宣稱已驗收新的完整正式影片。未新增/測試部署 API；SUMO
既有離線 HTTP 測試對應手動程式仍為 tests/api_sumo_display.py。

### Known issues and risks

既有其他語意圖片/已繪製影片仍保留，本輪只改共用生成程式並載入校正 worker。
已有專案若沿用舊 calibration 圖，不會自動還原；不得宣稱所有現存媒體已恢復。
healthcheck 的 Ultralytics 暫存目錄提示與 HTTP 套件 deprecation 不影響本次通過結果。

### Next ordered tasks

1. 下一次使用者正常建立校正/專案時，生成照片投影圖；需要時核對該來源與校正。
2. 不主動重跑舊專案、替換其他媒體或恢復 bulk backfill。

### Restrictions for the next session

所有功能都只負責計算與生成，不負責前臺展現。不修改 frontend/src、frontend/public、
frontend/dist 或建置前臺。不把 SAM3/SUMO 接回一般鳥瞰生成，不以共用固定照片代替
每個校正自己的影片；不改計算、座標或時間。歷史前臺單次授權不得延伸使用。


## Daily record — 2026-11-04（指定鳥瞰照片恢復；重申生成與展現責任界線）

### Status

使用者指出照片投影鳥瞰圖被語意底圖取代，明確指定原照片並要求「改回來」。
已恢復指定松山 calibration 圖片，HTTP 內容與使用者提供檔案逐位元組相同。
本輪沒有改前臺 source/dist、顯示選項或邏輯，也沒有重跑分析、影片或 SUMO。

### Previous-day carry-over

11/03 語意底圖補產曾替換 5 張校正圖及 8/16 組影片，之後停止；一般校正與原鳥瞰
生成流程已恢復，但既有圖片未恢復。11/04 SUMO 改原生 GUI 路網、emoji 與紅白 ID。
另有結果頁底圖選項變更紀錄；使用者本次重申所有功能均只允許本代理計算與生成，
前臺展現不能動，不能把較早單次前臺授權延伸到本輪或以後。圖片下載及 AI 遠端同步
沿用既有待辦，本輪未處理。

### Today's objective

只把使用者指定的校正鳥瞰底圖恢復成照片投影；保留同一 Artifact ID/URL、畫布與校正。

### Completed work

核對使用者提供原圖與目前圖片均為 912×2520。將指定照片原始 bytes 恢復到現有圖片
路徑，不重新編碼、不推估、不從別的案例挑圖。更新 storage.artifact checksum/size，
移除本輪已不適用的 road_render/display_style metadata；保留來源與校正 lineage。

### Code/data/service changes

來源（使用者明確指定）：
/home/eric/data/trans/.Trash-ssas/songshan13-10000000-0000-0000-0000-000000000001/aerialmap.jpg
目標：
/home/eric/data/trans/site-6cbf3fd6/calibration/c0cfdeba-0380-40db-8f72-e3d0b23561b2/aerialmap-189fb61a-af42-4dbc-be34-cebe9e819dca.jpg
Artifact：f0a4158b-125f-4f0d-9b39-217363bc1bc9。
僅該 Artifact 的 checksum_sha256、size_bytes、metadata、updated_at 改變，校正列前後相同。
舊圖及原 Artifact 記錄保留於 deploy/backups/20261104-restore-calibration-photo-f0a4158b/。
新增唯讀手動 HTTP 測試 tests/api_calibration_image.py，復原操作程式為
/tmp/ssas-restore-calibration-photo.py（所有目標與來源由顯式參數提供）。未改服務或產品程式。

### Verification evidence

圖片 SHA256：b662d11a77cd66bb60bc54017f3e672b42ddc51d9217530120b980de4e2db441。
正式檔案與來源 bytes 相同，尺寸 912×2520，DB size/checksum 一致，校正列未變。
手動測試：earth Python 執行 tests/api_calibration_image.py
--user demo@carboom.tw --sitename 臺北市松山路一段
--artifact-id f0a4158b-125f-4f0d-9b39-217363bc1bc9 --expected-image <上述來源>。
透過 api_test_runtime 的 in-process 身分與 ApiClient 執行 GET content，200 且完整 bytes
相符；正式認證未改。首次沙箱無法讀 API 環境，核准後於沙箱外一般使用者執行通過；
未透過自動重試或還原隱藏 API 失敗。未宣稱已登入瀏覽器畫面驗收。

### Known issues and risks

本次僅恢復指定的一張靜態鳥瞰圖；其他既有語意底圖與已繪製影片沒有批次還原。
不得把這次修復描述為全站或所有 HLS 已恢復照片底圖。沒有修改既有前臺選項。

### Next ordered tasks

1. 使用者可檢查此圖片；若有其他指定資源需恢復，再依明確目標處理。
2. 不自行恢復 bulk backfill、不重跑分析、不替換其他媒體。

### Restrictions for the next session

使用者最新明確界線適用所有功能：本代理只負責計算、生成成果與提供資料；前臺選擇、
載入、顯示與互動不許修改。不可藉更換既有資源、預設值或後端行為間接更動展現。
這次圖片恢復是使用者明確指定的單次修復，不授權其他展示變更；不動 frontend/src、
frontend/public 或 frontend/dist，不建置前臺。Base44 禁止，案例值僅由權威資料或顯式
參數提供。後續後端變更仍依 AGENTS.md 的具體範圍授權規則辦理。


## Daily record — 2026-11-04（結果頁鳥瞰底圖選項）

### Status

使用者先要求列出頁面，確認分析總覽、車輛軌跡、安全衝突、衝突區域及交通分析的
鳥瞰幾何設定視窗後，明確指示「那你開始改」。此指示針對本次底圖選項解除前臺禁改
限制，包含正常前臺 build。已修改並建置 frontend/dist；Nginx 直接服務新版檔案。
未更動後端、資料庫、服務設定或正式媒體；未提交分析 job 或補產舊成果。

### Previous-day carry-over

先前已恢復原分析流程，SAM3 留在末端 SUMO，修復 worker Python 套件混用、SUMO_HOME
及完整 XML 驗證。之後 SUMO 圖與 HLS 改為原生 GUI 路網、既有 emoji 及紅白 ID；禁止
自動補產仍有效。最新 Run 4562fbf6-4fda-40b8-80c9-8db8d1007f82 已產生新版原生路網，
但前臺固定讀 calibration aerialmap 與 aerial_replay_hls，使用者仍看到語意底圖。
本輪修正前臺選擇資源；未處理其他筆記中的遠端同步、停止的 bulk backfill 或觀光下載。

### Today's objective

上述五個位置可選「模擬空拍圖」或「SUMO style 路網圖」；切換只改顯示資源，
保留座標、軌跡、幾何草稿與 HLS 時間／播放狀態。校正頁保留原樣。

### Completed work

ProjectResult 從現有 artifacts API 取得同 Run 的 sumo_network_image.content_url 與
sumo_replay_hls.stream_path，沒有推測 SUMO URL 或跨案例替代。ProjectWorkspace 保存
共用選項，跨結果分頁維持選擇；Run 變更時重設。五個位置共用選定的 aerialmapUrl，
既有車輛軌跡／安全衝突 PNG 匯出函式自然使用同底圖。幾何視窗內也提供同一選項，
切換不重載幾何資料、不清除草稿。總覽切換右側 HLS，原始影片不重載；新影片 metadata
就緒後依左側實際時間、paused 狀態與 playbackRate 同步。缺 SUMO 圖時選項禁用並說明；
有圖但缺影片時顯示影片未發布，不偷偷使用另一種底圖的影片。

### Code/data/service changes

修改 frontend/src/pages/ProjectResult.jsx、components/sites/ProjectWorkspace.jsx、
project/AnalysisOverview.jsx、TrafficGeometryEditor.jsx、SynchronizedHlsPlayer.jsx、
lib/runStreams.js。新增 project/BirdEyeBackgroundSelector.jsx、lib/birdEyeBackgrounds.js
及 birdEyeBackgrounds.test.js。未修改其他既有未提交的 client.js、ChatWidget、index.css
等 source；正常 build 會包含工作樹目前 source。沒有 API 合約、auth、schema、worker
或 Nginx 修改。前臺授權只適用本次五個位置，不代表撤銷一般 backend-only 規則。

### Verification evidence

node --test src/lib/*.test.js：23 passed；npm run lint 與 npm run build 通過。
npm run typecheck 仍失敗；以 /tmp 隔離副本還原本輪改動作基準，前後皆 208 個診斷，
忽略行號後完整錯誤集合相同，無新增型別錯誤。限定 diff --check 通過。
既有 tests/api_sumo_display.py --user demo@carboom.tw --sitename 臺北市松山路一段
--run-id 4562fbf6-4fda-40b8-80c9-8db8d1007f82 --stream-base-url http://127.0.0.1
唯讀驗證通過：圖、manifest、ZIP HTTP 200/checksum 正確；兩套 HLS 各 359 segments，
playlist 及首尾 segment HTTP 200。使用既有 in-process 身分測試，正式登入機制未變。
瀏覽器未登入，未冒稱完整登入後五頁逐一驗收。另以 /tmp 隔離 Vite 頁載入實際 source
的 Selector、SynchronizedHlsPlayer 與此 Run 的兩套真實 HLS；暫停 5 秒切到 SUMO 後
兩片均 paused=true/time=5；播放中切回仍播放，切回 SUMO 時兩片維持 rate=1.25，
觀測時間 18.912718 / 18.883881 秒，時間差約 0.029 秒。目視確認語意道路與黑白路網。
截圖 /tmp/ssas-background-switch-qa.png。暫存 QA server 用後停止，未部署測試頁。

### Known issues and risks

未在已登入的正式瀏覽器逐一操作五個頁面或實際點擊 PNG 下載；靜態圖與匯出沿用
原元件、僅共用替換 image URL。完整使用者驗收仍待重新整理後操作。typecheck 既有
208 項錯誤保留，build 的大 bundle/Browserslist 提示未另擴大處理。
舊 Run 無 SUMO 圖時不能選 SUMO；本輪不補產。既有空拍底圖可能仍為之前產生的
語意道路圖，這次只做選項，不重新繪圖。選擇保留於目前結果 workspace，整頁重新整理
或切換 Run 會回到模擬空拍圖；不寫資料庫偏好。

### Next ordered tasks

1. 使用者重新整理結果頁，確認五個位置的底圖切換、PNG 下載與幾何視窗符合需求。
2. 若發現問題，按該 Run 資源與實際頁面診斷，不重跑分析或自動補產。
3. 如另需更改後端、校正頁或其他前臺功能，先取得相應範圍的使用者指示。

### Restrictions for the next session

本輪僅授權結果頁底圖選項與 HLS／既有下載對應。保留原 pipeline、校正頁、所有計算
與資料；不可把 SUMO 再插回原鳥瞰階段。不修改正式 auth；不寫死案例資源、不自行
恢復舊 bulk backfill。不得把隔離播放器測試描述為完整正式五頁瀏覽器驗收。


## Daily record — 2026-11-04（觀光圖片下載關機前交接）

### Status

使用者準備關機，要求記錄明天續跑方法。下載工作目前仍 active；本次只寫筆記，未停止工作。
最後讀到的 progress.json 時間為 00:26:06：清單已掃完 472 頁、9,430 筆；
完成 4,471 張，失敗 839 筆，待下載 4,120 筆，圖片約 13.26 GB。數字會隨背景工作更新。

### Previous-day carry-over

使用者先要求下載觀光多媒體網站 10 張圖片，已存至 Downloads/taiwan-tourism-10-20261103，
附來源清單及 ZIP。隨後要求全站圖片下載至 ~/origin_imgs；已建立可續跑下載器與 SQLite 清單，
採照片分類公開原始檔，不含影音及海報／摺頁文件分類。既有 10 張已連同來源匯入新目錄。
部分網站原檔連結回 404，下載器記錄失敗後繼續，不繞過權限限制。

### Today's objective

保留圖片與進度，讓使用者關機後可在下次開機繼續下載。

### Completed work

已保存全量照片清單、逐筆下載狀態、檔案 SHA256、尺寸、來源頁及顯名資料。
本輪查閱目前進度並記錄續跑指令，沒有修改 SSAS 或下載程式。

### Code/data/service changes

下載根目錄：/home/eric/origin_imgs
程式：/home/eric/origin_imgs/_download/download.py
清單與即時狀態：_download/catalog.sqlite（含可能存在的 WAL/SHM，勿刪除）
進度：_download/progress.json；日誌：_download/download.log
來源匯出：_download/sources.csv（工作結束時更新，進行中以 SQLite 為準）
背景工作：使用者層級 transient unit taiwan-photo-download.service；不保證重開機後存在或自啟動。

### Verification evidence

00:26:06 的進度快照如上；systemctl --user show 回 active，PID 137404。
全量下載尚未完成。沒有執行任何 SSAS API 測試或改動。

### Known issues and risks

失敗數包含網站下載問題，不能保證所有原檔可取得；應查看 SQLite error 欄位分類。
下載器會重試 failed/pending 並跳過 done。未完成檔案會重新下載，並非 HTTP Range 位元組續傳。
低於 5 GiB 剩餘空間會停止；遇 403/429 會停止，不繞過封鎖。
來源網站後續新增項目不會由已完成的這份清單自動補入，需另做更新盤點。
關機可能留 .part 暫存檔，正式圖片與 SQLite 進度保留；不要刪資料庫或程序鎖檔來強行重複啟動。

### Next ordered tasks

1. 使用者說「繼續下載圖片」時，先確認沒有既有下載程序，讀 progress.json 及磁碟餘量。
2. 執行以下指令接續（手動執行須保持終端機開著；助理可沿用獨立使用者背景 unit）：

```bash
/home/eric/anaconda3/envs/earth/bin/python ~/origin_imgs/_download/download.py >> ~/origin_imgs/_download/download.log 2>&1
```

3. 確認進度更新；完成後報告成功／失敗／不可公開下載的數量，不把存在失敗的結果稱全數完成。

### Restrictions for the next session

此任務僅下載照片至 origin_imgs；不修改 SSAS 後端、前端或服務。保留原圖與來源顯名資訊。
不擅自加入影片／文件下載或繞過網站權限，不清除既有圖片／清單。使用者未要求自動開機啟動。


## Daily record — 2026-11-04（新 SUMO 輸出改原生路網、emoji 與紅白 ID；不補產）

### Status

使用者明確要求只改程式，自己重新跑，不補產既有成果。SUMO 底圖已由 Python 自繪
改為實際 SUMO GUI standard scheme，和先前 NetEdit／SUMO 原生道路呈現相同來源。
HLS 使用同一張 native network.png，車輛沿用既有 car/motorcycle emoji，ID 沿用
紅底白字白框 badge。50 項測試、正式 worker 環境的暫存 HLS 預覽與目視檢查完成。
未提交 job、未補產／替換任何正式媒體或資料列；下一次新 Run 會使用此程式。

使用者最新指示「你先做筆記吧」：本輪停在交接記錄，不繼續改程式、提交工作或補產。
新版原生圖／emoji 尚未經使用者重新跑完整 job 驗收；不可把先前舊樣式 job 的成功
或本輪一幀預覽，描述為新版完整影片已正式完成。

### Previous-day carry-over

11/03 恢復原鳥瞰／報表及一般校正流程，SAM3 只留在末端 SUMO；分析子程序排除
user site 修復 torch/torchvision 混用。另修復 SUMO_HOME/XSD 定位與完整離線 XML
驗證。民生南路 Run 213f1d1f... 的 SUMO 曾單獨補產成功；松山 Run 7118fde7... 自動
完成原分析與 SUMO，兩版 API/HLS 均驗證。使用者之後指出自繪路網不符合既有原生
圖片要求，明確要求改程式、不再補舊成果。AI 遠端同步、舊 SAM3 bulk backfill 的未完
核對仍保留，不在本輪處理；所有 Runs 仍需人工 QA。

### Today's objective

新 Run 的路網圖與 SUMO HLS 使用 native SUMO 路面／標線；沿用以前的車輛 emoji、
紅底白字白框 ID，保持實測位置、原影格時間、FPS 與畫布對齊，不改原分析與前臺。

### Completed work

新增 sumo_native_display.py，使用 OS SUMO 的 TraCI 與私有 Xvfb 顯示器啟動 sumo-gui，
讀同 Run 的 net.xml、選 standard scheme。以 gui.getBoundary 的實際可視公尺範圍和
原生截圖尺寸，換算至原校正畫布；只重採樣原生像素，不自行重畫道路。native-render.json
保存 viewport、netOffset、尺寸與像素轉換矩陣，納入原 manifest checksum／ZIP。
影像對齊含非零 netOffset、已知單車道路中心／外側白底測試，不以人工猜相機偏移。
HLS 使用這張 network.png，再套用原本 frameid 的 bottom_center anchor，不重算軌跡。
emoji 使用既有 rendersumonetvideo.VehicleIconAtlas；圖檔從 DB 所得 case_root.parent
取得 car.png、motorcycle.png，無寫死案例或資料根目錄。既有實體車寬決定圖示尺寸，
可靠的 safety_heading_rad 決定旋轉；缺 heading 時符號不旋轉，不捏造姿態。ID 沿用
既有 draw_vehicle_labels/id_badge，包含紅底、白字、白框及避重疊放置。
GUI 只做靜態空路網截圖，不執行需求車流來取代實測軌跡；有連線／截圖逾時與獨立
SUMO/Xvfb cleanup。不修改呼叫端 DISPLAY、SUMO_HOME 或任何 worker service env。

### Code/data/service changes

新增 aerialdata/sumo_native_display.py、tests/check_sumo_native_display.py；修改
sumo_display_export.py、analysis_healthcheck.py、相關測試及 tests/README.md。
原 aerial_replay.py、full_analysis.py、前臺、API、schema、正式資料和服務設定未改。
Xvfb 原先未安裝，sudo 無非互動權限；使用者依要求執行 apt-get install xvfb 並回覆
「好了」，已確認 /usr/bin/Xvfb。仍使用 OS SUMO/TraCI，沒有安裝 PyPI traci。
不需重啟 worker：它啟動新的 exporter 子程序時直接讀新版 source；本輪沒有重啟服務。

### Verification evidence

最終 50 項測試通過：test_sumo_display_export、test_automatic_sumo_network、
test_sumo_runtime、test_rendersumonetvideo、test_full_analysis、test_aerial_replay。
包含 native GUI/Xvfb 真實截圖、非零 offset 像素相同、已知車道位置、兩版座標／時間／
缺幀一致、原分析順序、XML 壞檔拒絕，以及無既有網路的新 Run 合成 MP4/HLS 整鏈。
py_compile 與限定 git diff --check 通過。早期小畫布被 GUI 控制列占滿／空車流結束等待
導致測試失敗，已改用既有顯示參考尺寸保證 native capture 區域，並明確指定截圖用的
短模擬終點；此範圍僅控制空 GUI，不改影片時間或資料。最後測試及程序清理均通過。
手動 tests/check_sumo_native_display.py 讀 worker 實際環境，使用松山已發布匯出作唯讀
測試來源，只寫 /tmp/ssas-native-emoji-qa-final。依觀測影格中位數選 source_frame=6785，
5 輛車，輸出一幀 912×2520 的 MP4/HLS 預覽，成功解碼並目視確認黑路面、白標線、
既有車輛 emoji 與紅白 ID。原始 frameid 記於 verification.json；這是一幀 QA 預覽，
不可冒稱已跑新的完整分析。正式 worker 環境 healthcheck 通過，Xvfb/GUI 程序已結束。
沒有執行部署 API 測試；既有 API 合約離線測試保留，其手動程式仍為 api_sumo_display.py。

### Known issues and risks

原生標準道路呈現不含 NetEdit 紅色編輯控制點或操作介面；與使用者給的 SUMO 原生
network.png 同類型。幾何仍取決於該 Run 自動辨識的 net.xml，未在本輪改車道辨識；
不能保證新推估路網與舊參考路網的車道數完全相同。原始校正畫布範圍不變，並非貼上
固定參考截圖；不將其他專案的路網套入目前 Run。下一個新完整 job 由使用者提交。
既有已發布 SUMO 仍是舊樣式，本輪未替換。缺失 emoji／字型／圖形依賴會明確失敗，
不退回圓點或自繪道路。非本機尚未部署，其他主機需安裝 Xvfb／SUMO GUI。

### Next ordered tasks

1. 使用者重新跑新 Run 後，檢查 sumo_display_export 與 network.png／HLS 是否為新版。
2. 必要時以既有 api_sumo_display.py 檢查該新 Run 的成果及 HLS。
3. 不自行補產或替換舊成果，不改前臺，不重跑原分析。

### Restrictions for the next session

最新授權只改程式讓使用者重新跑；禁止自動補舊資料。必須維持 native SUMO 道路，
HLS 共用同底圖、既有 emoji 與紅底白字白框 ID。不得再把 Python 自繪底圖冒稱原生。
原分析流程、時間、座標與權限不變；只在末端 SUMO 輸出改顯示。


## Daily record — 2026-11-03（SUMO 正式環境 XML 修復；兩筆雙版本已驗證）

### Status

使用者要求修正 SUMO 匯出失敗。已修正、完成測試並驗證正式成果。民生南路新 Run 的
原分析成功但 SUMO 失敗，已僅補產 SUMO；稍後松山另一筆新 job 原分析及附加 SUMO
均自動成功，23:27:21 結束。兩筆兩版 HLS 及成果 API 已核對。這取代先前「完整 job
尚未驗證」的狀態；Processing Runs 仍為 qa_required，不代表人工 QA 完成。

### Previous-day carry-over

11/02 AI 語音未同步 ai-system1。11/03 舊 SAM3 批次補產已停止，5 張圖及 8/16 組影片
已發布但最終摘要核對未完成，不恢復。先前已將 SAM3 從一般鳥瞰／報表及校正的自動
路徑撤除，保留末端 SUMO；分析子程序排除 user site，兩個 worker 已載入。第一筆修正
後新 job 原分析成功，卻在 SUMO XML 檢查失敗，原因是終端機有 SUMO_HOME 而 worker
沒有。本輪修正這個環境遺漏並補足完整 XML 驗證。

### Today's objective

讓 SUMO 匯出不依賴互動式 shell 設定；使用本機 XSD，保留嚴格驗證；只補缺少的
SUMO 輸出，不重算原分析、不修改前臺或已完成的原媒體。

### Completed work

新增 aerialdata/sumo_runtime.py：明確 SUMO_HOME 優先，缺少時用 PATH 找到 SUMO
執行檔，再由 dpkg-query 的實際套件 owner/file list 解析本機 XSD 位置，不寫死安裝
prefix。錯誤的明確設定不靜默 fallback。檢查 routes/net/config schema 與 include/import
依賴；本機缺檔直接報錯。xmllint 由 PATH 或實際 Python 所在環境的 bin 解析，因
worker 直接啟動 Conda Python，PATH 並不含 Conda bin。本機未安裝／移除任何套件。
匯出 CLI 在 DB 讀取、模型推論及建網前檢查 runtime；native SUMO 子程序帶解析出的
SUMO_HOME。net/routes/flows 全檔使用 xmllint --nonet --schema 本機 XSD 檢查，再由
native SUMO 載入 simulation/flows 設定，原 --xml-validation always 保留。

### Code/data/service changes

新增 aerialdata/sumo_runtime.py、tests/test_sumo_runtime.py、手動 mutation 程式
 tests/repair_sumo_display.py；修改 sumo_display_export.py、analysis_healthcheck.py、
相關測試及 tests/README.md。沒有 API、schema、前臺、unit/env 或 Nginx 修改。
worker 在獨立子程序啟動匯出，因此本輪不需重啟；沒有中斷第二筆執行中工作。
手動補產只呼叫 Pipeline.sumo_display_export，避開會寫 analysis-config 的 initializer。
第一筆 Run 213f1d1f-1266-4b0f-8b41-36e3f81df8d2，Project
426762e4-e664-4427-8562-2ff5da8b13ad，SUMO 五項成果已登記，原 Run/job/非 SUMO
stage/artifact 全列前後相等。原失敗 attempt 與 job 的歷史 result_summary 保留；查
目前 SUMO 狀態應看最新 stage/artifacts，不能把舊 job 摘要改寫成當時已成功。
第二筆 Run 7118fde7-4ab8-4c32-9818-4574c15204e0，Project
8d63ed84-deba-4f71-81c0-77931c792f20，job ca8be4c9-95fb-4bae-ba8b-fd3ee3d6e06a
自然完成，sumo_export.status=succeeded，無手動補產。

### Verification evidence

41 項測試通過，包含無 SUMO_HOME、無 Conda PATH、壞設定、缺 XSD include、整份
車流檔末端插入非法 XML 必須拒絕、無既有路網的合成 MP4/HLS 整鏈。py_compile 與
限定 git diff --check 通過。正式環境 healthcheck 通過。
測試過程發現僅 native --end 0 可能尚未讀完 routes；嘗試 route-steps=0 時 bare
routes 缺 schema 宣告而失敗，未保留該選項。最終改完整離線 XSD 驗證加原 native
load。SUMO 的舊 configuration 根元素由 native parser 支援，但新版 config XSD
根元素不同，因此設定檔使用 native parser，沒有冒稱 configuration 已通過 xmllint。
第一筆成果在增加全檔驗證前已補產，之後以 worker 實際環境重新唯讀驗證正式
net/routes/flows 完整 XSD 及兩份 native config load 均通過；worker_SUMO_HOME=null，
解析得 /usr/share/sumo。原影片和所有分析結果沒有重跑或覆寫。
兩筆皆執行 tests/api_sumo_display.py --user demo@carboom.tw --sitename <實際站名>
--run-id <上述 Run> --stream-base-url http://127.0.0.1。API GET artifacts、底圖／ZIP／
manifest 內容均 200 且 checksum 相符；兩版 HLS playlist 與首尾 segment 均 200。
民生南路每版 61 segments，松山每版 180 segments。匯出程式亦完整 ffprobe 解碼驗證
各 Run 的尺寸、FPS、frame_count；本輪未改前臺顯示選項。

### Known issues and risks

推估路網的車道／邊界品質仍需 QA；成功匯出不代表測量精度或交通結果已人工核准。
舊語意校正底圖未回復、舊 bulk backfill 仍停止。其他主機若非 dpkg 管理 SUMO，需
明確配置 SUMO_HOME，缺少本機 xmllint 則須提供可執行的 runtime，程式不自行安裝。
第一筆 job 歷史摘要仍記錄當時 SUMO 失敗，最新附加 stage 已成功；避免只讀歷史摘要
判斷目前是否有成果。沒有 ai-system1 遠端部署。

### Next ordered tasks

1. 前臺若要顯示 SUMO，沿用既有 artifact_type/stream_path；本輪不改前臺。
2. 按使用者後續要求做路網品質 QA；保留原分析與原媒體。
3. 不再重跑這兩筆；它們已完成本輪驗證。原失敗 attempt 保留供追溯。

### Restrictions for the next session

只在末端追加 SUMO，不得把 SAM3 接回一般鳥瞰／報表／校正。不可關閉 XML 驗證來
掩蓋環境問題，不可寫死案例／路徑或借用其他案例。部署驗證必須覆蓋無 shell 初始化
的 worker 環境。手動補產需指定 Run，保留 job 歷史，不重算或改寫原分析。


## Daily record — 2026-11-03（修復原鳥瞰流程被 SAM3 改動及正式環境套件衝突）

### Status

使用者指出部署後第一筆 job 失敗，明確要求恢復原鳥瞰流程、SUMO 辨識只留在獨立
輸出階段，以及修正正式執行環境。已修正並載入兩個 worker。先前「原 pipeline 不動」
的紀錄不正確：較早加入的 aerial_background 呼叫當時沒有撤除，本筆更正。
本次沒有重跑失敗 job，不宣稱完整分析已恢復成功。

### Previous-day carry-over

11/02 獨立 AI 語音尚未同步 ai-system1。11/03 SAM3 舊媒體補產已停止，5 張圖、8/16
組影片已發布，最終摘要核對未完成；不恢復補產。稍後已發布松山參考 Run 的五項 SUMO
成果，並實作新 Run 自動建網及末端輸出。21:19 worker 載入後，21:23 開始的首筆 job
於 21:29 在原鳥瞰階段新增的 SAM3 載入失敗，不能視為偶發套件故障或新版已有成功紀錄。

### Today's objective

恢復原鳥瞰／報表與一般校正路徑；保留 finalize 後的獨立 SUMO 輸出，並用正式 worker
環境驗證模型依賴及實際推論，而非只靠離線替身測試。

### Completed work

刪除 Pipeline.aerial_background；aerial_replay 恢復直接使用 context.aerialmap，
report 恢復原命令，不附加 SAM3 底圖。configured_background 不再讀取 ambient
SSAS_ROAD_RENDER_CONFIG，避免一般 calibration job 因 SUMO 設定而改畫底圖；獨立
繪圖 CLI 的明確 config 參數仍保留。sumo_display_export 仍在 finalize 之後讀取設定。
Pipeline 子程序環境強制 PYTHONNOUSERSITE=1，避免 ~/.local 的 torch 與 earth 的
 torchvision 混用；不安裝、移除或升級套件，不修改 service env/unit。

### Code/data/service changes

修改 aerialdata/full_analysis.py、road_semantic_renderer.py、geocord.py（CLI 說明）、
workers/analysis_healthcheck.py、相關測試與 tests/README.md；新增手動唯讀
 tests/check_sumo_worker_runtime.py。healthcheck 現在實際匯入 torchvision；有 SUMO
設定時額外檢查 Sam3Model/Sam3Processor 及模型設定。未改前臺、API、schema 或分析資料。
兩個 queue 均無 queued/processing 後，確認 eric 擁有程序及 Restart=always，再發
SIGTERM 正常停止並由 systemd 重啟。analysis PID 182434、calibration PID 182435，
兩者 active。沒有 daemon-reload，沒有重啟 API，也沒有修改既有發布媒體。

### Verification evidence

正式 journal 的失敗 job d732b6a1-c51b-4189-83aa-af9893b88ddb、Run
8106fbe3-d773-454d-b55d-ba1db8181ddc，trace 顯示 transformers→torchvision，earth
的 torchvision 呼叫 ~/.local 的 torch，報 operator torchvision::nms does not exist。
53 項相關測試通過，涵蓋原鳥瞰／報表忽略 SUMO 設定、一般校正不啟用辨識、末端順序、
獨立輸出失敗隔離與建網。既有 HTTP 合約測試對應 tests/api_sumo_display.py；本輪無
部署 API 呼叫。正式 worker 環境經 Pipeline 子程序環境建立器後，healthcheck 通過，
兩個套件均來自 earth；對失敗 Run 原影片的時間中位影格 5400 實際載入 SAM3/CUDA 並
推論成功，road_pixels=951209、score=0.9453125。不寫資料庫或產出正式媒體。
手動重現命令：earth Python 執行 tests/check_sumo_worker_runtime.py，提供
--worker-service ssas-analysis-worker.service 與上述 --run-id；目標沒有寫入程式預設。

### Known issues and risks

尚未重新提交或重試該失敗 job，未驗證修正後完整分析至 SUMO/HLS 發布成功。
舊 calibration 圖及先前補產的鳥瞰媒體可能仍是語意底圖，本輪只恢復後續執行路徑，
沒有回填或覆寫現有成果。SUMO 仍是影像推估路網，車道數／邊界品質另待 QA。
healthcheck 有 Ultralytics 暫存設定目錄警告及 transformers deprecation；實際檢查與
推論通過，沒有修改暫存目錄權限來隱藏警告。套件隔離限 Pipeline 子程序，不宣稱全機
所有 Python 服務都已隔離。

### Next ordered tasks

1. 由下一次明確提交的 job 驗證原鳥瞰、報表、finalize、獨立 SUMO/HLS 完整鏈。
2. 保留這次失敗紀錄，不以自動重試或改寫 job 狀態掩蓋失敗。
3. 不恢復舊批次補產、不改前臺、不把既有語意校正圖宣稱已還原為照片。

### Restrictions for the next session

保留原 pipeline 及原媒體；SAM3 自動辨識只能出現在附加 SUMO 階段。不得重新將
worker 的 SUMO 設定套回一般校正、鳥瞰或報表。正式環境驗證須用 worker 實際設定及
相同子程序環境，不輸出秘密；不得將單次模型推論冒稱完整 job 驗收。


## Daily record — 2026-11-03（新專案自動產生 SUMO 雙版本，已啟用）

### Status

使用者明確要求新專案必須自動建網與生成 SUMO 成果，前臺只負責選擇顯示 style。
已撤除預設依賴 Project 預存 net.xml 的限制；新 Run 自動以自己的影片、校正、實測
軌跡和既有部署模型生成路網，再輸出底圖、FCD/demand、MP4/HLS 及成果登記。
程式與 65 項測試通過，五站點建網與幾何檢查完成。analysis worker 已於
2026-11-03 21:19:43 CST 重新載入，PID 164983，active/running，自動輸出已啟用。

### Previous-day carry-over

11/02 語音的遠端同步仍未處理。11/03 SAM3 原顯示補產按指示停止，5 張圖及 8/16 組
影片已完成，最終 manifest/摘要核對仍未完成，本輪不恢復。稍後完成獨立 SUMO 匯出、
原 pipeline finalize 後追加雙版本，並正式發布松山參考 Run 的五項 SUMO Artifact。
原有 55 項成果未改，兩版 HLS 的 Nginx playlist/首尾 segment 已驗證 200，API 已
SIGHUP reload，但當時 worker 未載入新步驟，且預設需既有 net.xml。使用者這次明確
要求補足自動產生及啟用，不再等待前臺或額外建網範圍確認。

### Today's objective

原 pipeline 計算、鳥瞰成果不動；最後自動識別路網、生成並登記 SUMO 底圖與 HLS。
每個新 Run 使用自身來源，不依賴案例名稱、固定車道數、人工先建網或前臺 style 選項。

### Completed work

新增 automatic_sumo_network.py，沿用已部署 LocalSam3/config 與自動時間中位取樣，
從 road/islands/occluders 與來源影像亮度對比取得道路及標線證據。車流遮擋處使用
既有 canonical center 與既有車體尺寸的內切足跡補充可行駛路面證據，不移動軌跡。
依每車整段軌跡 repeated-median Y 趨勢分方向，避免單幀 heading 翻轉虛構逆向路幅；
道路邊界用 repeated-median 擬合為觀測窗內的直線路段，避免 SAM3 遮擋鋸齒變成道路彎曲。
雙方向共用從證據估計的縱向斜率並分隔路幅，避免不同遮擋造成虛假相交。
標線連通元件按實測縱橫比加權，橫線/箭頭不能直接當作縱向車道線；支持度使用
資料決定的 Otsu 分割，車道數由影像分隔線決定，窄碎片以既有
實際觀測車種寬度排除。保存來源影像、遮罩、路緣 raw/regularized profiles、支持度、
模型辨識分數、設定 checksum 與幾何證據，netconvert 產生真正 net.xml。

sumo_display_export 預設呼叫自動建網，快取綁定 Run/Project/Calibration/checksum；
--network-export 只保留為顯式匯入選項。仍用原 aerial_replay 疊圖並驗證完整 HLS。
實際資料存在未合格物理姿態樣本：顯示全部沿用原鳥瞰 anchors，FCD 僅寫合格物理
姿態，fcd-exclusions.json 明列每個排除原因；不補造位置、不影響原分析或顯示母體。
模擬 demand 用每車整段實際位移選方向，對無同向 lane 的樣本記錄最近 lane 分派與
方向不符，不把此模擬分派套回顯示軌跡。demand-assignments.json 保存距離/相容性。

### Code/data/service changes

新增 aerialdata/automatic_sumo_network.py、tests/test_automatic_sumo_network.py；
修改 aerialdata/sumo_display_export.py、tests/test_sumo_display_export.py、tests/README.md、
workers/analysis_healthcheck.py（新增自動輸出檔案、scipy、SUMO/netconvert 檢查）。
原 Pipeline.run 順序與計算不變、前臺不動、沒有 schema/env/unit/Nginx 修改。
確認 queued/processing 都為 0、worker 屬於一般開發使用者且 Restart=always 後，
向舊 PID 83853 發 SIGTERM，worker 既有 handler 正常退出，由 systemd 重新啟動；
新 PID 164983，active/running。僅讀新程序 SSAS_ROAD_RENDER_CONFIG 欄位，確認仍為
/var/www/ssas/deploy/road-render.json；沒有列出其他環境或秘密。API 不需再次重啟。

### Verification evidence

相關 65 項測試通過；healthcheck、py_compile、限定 git diff --check 通過。
合成測試不提供任何既有路網，產生 net.xml、SUMO demand、MP4 與 HLS 並解碼驗證；
另測不同標線數、空路面拒絕、跨 Run 快取拒絕、單幀反向 pose、缺物理 pose 顯示保留。
實際松山從自己的原影片自動生成路網及完整 HLS：/tmp/ssas-auto-sumo-qa-v2/，
457 輛、47,968 筆，解碼 912×2520、15/4 FPS、13,443 frames；沒有提供舊 net.xml。
該完整片測試完成於 footprint/缺 pose 修正前，松山完整姿態沒有受這兩項修正影響；
最終 source 新增變動另以合成整鏈測試覆蓋，不宣稱已排隊新的完整分析 job。
初版 mask 輪廓鋸齒與漏線未發布；v2 改 robust profiles/來源對比，實測上下行各三條。
跨站點初測三站被不完整 pose 卡住，之後以有效 pose 做幾何、原 anchors 做顯示分開；
堤頂仍被車流遮擋形成窄縫，加入觀測車體內切足跡後成功建出三條。未調整案例閾值。
五站點模型辨識輸入在 /tmp/ssas-auto-sumo-verified；後續目視發現國3方向路幅交叉，
沒有發布此測試圖。最終共同斜率及縱向標線修正，重用相同影像證據與唯讀原軌跡
重新建網，成果在 /tmp/ssas-auto-sumo-longitudinal-verified/verification.json。
五站點均能編譯及繪圖，估計路幅/車道數依序 2/5/3/3/7，不能宣稱這是真實車道數
人工 QA 通過。四站方向路幅交集為 0，國3為 0.010172 m²（netconvert 座標/寬度小數
序列化造成的邊緣微量差異），已排除先前大面積相交。原始及最終預覽均留存。
實際完整 HLS 驗證為前述松山自動建網版本；最終幾何修正與缺 pose 的最新整鏈由合成
測試驗證，未重新發佈任何已存在的 Run，也沒有提交新完整分析 job。

### Known issues and risks

路網是觀測視窗內的影像推估直線路段，不是測量級道路、不臆造畫面外路口/號誌。
無標線部分只表達實際可行駛路幅，不宣稱已確認真實車道數；被遮擋路緣有推估誤差。
模型或必要資料失敗仍會明確記錄 supplementary stage failed，保留原分析成果，
不以其他案例路網冒充成功。FCD 排除數與 demand 方向不符紀錄必須保留。

### Next ordered tasks

1. 新上傳專案走原 pipeline 後會自動建立 Run/sumo-network，再生成 Run/sumo 的五項成果；
   前臺按 aerial_replay_hls / sumo_replay_hls 選 stream_path，無需傳 style 參數。
2. 下一個正常新 job 完成時，核對 sumo_display_export 階段及 Artifact/HLS；不能把本輪
   啟用核對說成已跑過啟用後的新上傳全分析。路網品質仍是影像推估，保留辨識證據。
3. 不補產既有影片、不更換已發布松山成果、不改前臺。

### Restrictions for the next session

使用者已授權新專案自動生成雙版本與啟用，不再重複詢問是否需要自動建網。
前臺決定顯示 style，後端始終生成兩套。所有來源取自該 Run/Project/Calibration，
禁止硬編碼案例、車道數、預選影格、偷換資料或修改既有交通/安全計算。

## Daily record — 2026-11-03（松山參考 Project 雙版本成果已正式登記）

### Status

使用者明確要求「發佈，才能讓前臺改」，並詢問鳥瞰與 SUMO HLS 名稱。
已把驗證完成的松山參考 Project SUMO 檔案及 HLS 複製至正式位置，登記五項 Artifact；
API 已平順 reload，兩版 playlist 與首尾 segment 經 Nginx 實際 GET 均 200。
前臺尚未修改；本次只發布這個已有有效路網的 Run。

### Previous-day carry-over

11/02 AI 語音的 ai-system1 同步仍未處理。11/03 早先 SAM3 補產已按使用者要求停止，
5 張圖及 8/16 組影片已完成，最終 manifest/摘要核對未完成；本輪不恢復。後續已建立
松山的獨立 net.xml 匯出，再完成原 pipeline finalize 後追加 SUMO 雙版本顯示，56 項
測試與完整 13,443-frame HLS 驗證通過。當時僅 /tmp 成果，尚未正式登記；這次補上發布。

### Today's objective

發布已驗證的 SUMO 顯示成果，讓前臺按 artifact_type 取得鳥瞰與 SUMO 的 stream_path。
保持既有媒體、分析數值、前臺與服務設定不變。

### Completed work

指定 Run 16896604-5dc0-4bfb-ad0c-8ae0f1713dcf，Project
564d4060-20b5-4b2b-bcc0-031b2b0303ef。來源 QA manifest、全部檔案及 HLS segment
checksum 核對通過，Run 仍為 Project current Run；發布前沒有 processing analysis job。
新檔案放到正式 Run/sumo 與獨立 HLS/sumo 目錄，Pipeline.sumo_display_export 僅做
完整性核對與登記，沒有重跑完整分析。原有 55 項 Artifact 全部欄位核對未變。

前臺契約：GET /api/runs/{run_id}/artifacts，按 artifact_type 選擇其 stream_path。
鳥瞰為 aerial_replay_hls，SUMO 為 sumo_replay_hls；兩者檔名都是 index.m3u8，目錄不同。
SUMO 底圖類型 sumo_network_image、匯出包 sumo_export_bundle，使用各自 content_url。

### Code/data/service changes

正式資料：/home/eric/data/trans/site-6cbf3fd6/projects/runs/16896604-5dc0-4bfb-ad0c-8ae0f1713dcf/sumo/
鳥瞰 HLS：/hls/site-6cbf3fd6/16896604-5dc0-4bfb-ad0c-8ae0f1713dcf/aerial/index.m3u8
SUMO HLS：/hls/site-6cbf3fd6/16896604-5dc0-4bfb-ad0c-8ae0f1713dcf/sumo/index.m3u8
五項新 Artifact：sumo_network_image、sumo_replay_video、sumo_replay_hls、
sumo_export_bundle、sumo_display_manifest；新增 sumo_display_export succeeded 階段。
API supervisor PID 3702 收到官方支援 SIGHUP，兩個 worker 更新為 140512/140569，
服務 active/running。沒有修改 unit/env/Nginx、沒有重啟 analysis worker（仍 PID 83853）。
更新 tests/api_sumo_display.py，加入顯式 --run-id 與 --stream-base-url。

### Verification evidence

發布前 healthcheck 通過、相關 18 項測試通過；發布後相同相關測試再次通過。
一般使用者測試身份僅注入 in-process FastAPI，真實 membership/role checks 保留。
實際 PostgreSQL 成果的 /api/runs/.../artifacts 與底圖/ZIP/manifest content GET 均 200，
下載 checksum 一致；Nginx 實際 HTTP 兩版各 359 segments，playlist/首尾 segment 均 200。
紀錄在 /tmp/ssas-sumo-display-final-qa/publication.json 與 published-api-verification.json。
初次以檔名解析測試選到同名另一個 Project d06b7c8d... / Run 1d703b67...，所以報缺成果；
沒有因此替另一個 Project 發布。改用確切 Run ID，並唯讀核對 Run 屬於指定 Site 後測試通過。
原參考 Project 不在 project-videos 的 project_source_video 清單中；測試不得以同名影片代替。

### Known issues and risks

只有上述松山參考 Run 已發布。其他缺 net.xml 的 Project 不能宣稱具備 SUMO 版。
analysis worker 尚未重新載入前輪追加程式，不能宣稱未來新 job 已自動啟用；本次既有
成果及 API 切換契約已可供前臺實作。原始 run manifest 保留原 pipeline 快照，新增
成果完整性由獨立 sumo_display_manifest 記錄。完整 HLS 已在前輪實際解碼驗證。

### Next ordered tasks

1. 前臺可使用上述 artifact_type / stream_path 做選項；本輪未獲前臺修改指示，不動前臺。
2. 如需啟用未來 job 的追加步驟，載入 analysis worker 新程式；缺路網自動建網仍待範圍確認。
3. 不恢復舊 bulk backfill、不改原鳥瞰成果、不對同名其他 Project 套用本路網。

### Restrictions for the next session

雙版本同時保留；新 SUMO 是實測軌跡重播，不是重新模擬車流。既有計算、前臺與資料庫
schema 不動。不得把測試身份注入部署 API，或使用硬編碼案例作共用預設。

## Daily record — 2026-11-03（原 pipeline 後追加 SUMO 雙版本顯示，實作與離線驗證完成）

### Status

使用者最新明確授權：原 pipeline 不動，在最後追加獨立 SUMO 格式匯出、由 net.xml
產生的底圖及對應 HLS。原鳥瞰圖/HLS 與 SUMO 版同時保留，供未來前臺選擇。
本次不改前臺。已完成追加步驟與實際媒體驗證，尚未重啟服務或發布既有 Run 新媒體。
已詢問缺 net.xml 的場景是否也需自動建網；尚未收到答覆，先依已有路網接入，
不將松山幾何複製給其他 Project，也不擅自增加辨識數值預設。

### Previous-day carry-over

11/02 AI 語音工作仍有未同步至 ai-system1 的變更，本輪不處理。11/03 前段已啟用
SAM3 顯示設定，5 張底圖及 8/16 組影片補產後按使用者要求停止，最終 manifest 同步
與摘要比對尚未完成；不得恢復。之後獨立匯出松山參考 Project 的 net.xml、457 輛
FCD、routes/flows 及原生 SUMO/NetEdit 預覽，已驗證。該路網是影像推估的分隔路段，
不包含路口號誌，也不是通用任意影片建網器。使用者此次新授權取代「不得接回 pipeline」
的限制，但只允許最後追加雙版本輸出，不能改原分析、原媒體或前臺。

### Today's objective

保留原流程與成果，最後追加獨立 SUMO 顯示匯出；共用 aerial_replay 的軌跡、車號、
原影格時間與校正畫布，只更換 net.xml 底圖；新增獨立 Artifact 類型供後續前臺切換。

### Completed work

新增 aerialdata/sumo_display_export.py，唯讀指定 Run 資料，以 Project 名稱及 DB
case_root 取得 Project/sumo 路網，或接受顯式 --network-export。檢查 Project、
Calibration、畫布、homography 與 net.xml/geometry-evidence checksum。
FCD 保留 physical time 和 canonical front bumper，顯示則完全共用既有 bottom_center
鳥瞰 renderer；另外匯出首次觀測單 edge demand、交通原始 JSON、ZIP 及 display manifest。
原 Pipeline.run 的順序不動，在 finalize 後才呼叫 sumo_display_export；追加階段失敗
單獨記錄，不重算原資料或覆蓋原成果。新增檔案類型與 HLS allowlist，既有權限檢查不變。

### Code/data/service changes

新增 aerialdata/sumo_display_export.py、tests/test_sumo_display_export.py、
tests/api_sumo_display.py；修改 aerialdata/full_analysis.py（末端追加）、
backend/ssas_api/run_artifacts.py（新增 Artifact 類型）、tests/README.md 及本筆記。
沒有 schema、服務設定、前臺、既有影像或分析資料變更。保留工作目錄其他既有變更。

### Verification evidence

相關 56 項測試已通過（HLS、manifest、pipeline、雙版本對位、發布恢復與損壞 ZIP
拒絕及 frontend-style HTTP），py_compile 與限定 git diff --check 通過。
實際松山唯讀來源的最終媒體 QA 在 /tmp/ssas-sumo-display-final-qa/export 與
/tmp/ssas-sumo-display-final-qa/hls/sumo/index.m3u8。457 輛、47,968 筆；ffprobe
完整解碼 HLS 得 912×2520、15/4 FPS、13,443 frames，無補幀或時間重設。
FCD/routes/flows 通過 OS SUMO XSD，兩份 demand 通過 native SUMO 載入；僅載入，
本輪沒有宣稱完整跑完新增 demand 模擬。影片依觀測 frame 中位數 6709 擷取作目視檢查，
在 /tmp/ssas-sumo-display-final-qa/median-observed-frame.png，車號與軌跡可見。
初版 QA 的 flow 未設 end 導致 --end 0 載入失敗，已改用觀測時間間隔明確寫入 end；
初版共用 renderer 把中心線畫為分隔線，已改成 net.xml lane-width polygon 與邊界標線。
初版 /tmp/ssas-sumo-display-qa 不作最終成果。最終 code 又把來源 network manifest
改名 network-source-manifest.json，避免當成本次成果 manifest；這個檔名整理及 FCD
浮點運算順序修正由測試覆蓋，不影響已驗證影片。最新 FCD serializer 額外比對全部
47,968 筆，與既有匯出每個 timestep、ID、x/y/angle/speed/acceleration 字串完全相同。
正式檔案未寫入、原媒體未替換、PostgreSQL 未寫入。API process 設定受沙箱限制後，
依核准提升以一般使用者讀取供唯讀驗證，不曾列印秘密。
API 測試 CLI 使用 --user --sitename --projectname，經 api_test_runtime 與 ApiClient，
只做 GET，不修改部署認證。此 CLI 尚未對正式已發布雙版本執行（尚未發布）；
HTTP 合約已以測試 app 驗證。workers/analysis_healthcheck.py 通過。

### Known issues and risks

目前須有同 Project 且校正一致的已驗證 net.xml。缺路網時追加階段明確失敗；不能
宣稱所有新影片可自動建立路網。這次為無 GUI 的 net.xml 幾何底圖，保持原校正畫布，
不是原生 NetEdit 螢幕截圖；export manifest 清楚標記。原部署的 SAM3 設定保持原狀，
沒有把既有已替換的鳥瞰媒體恢復成原始影片投影。

### Next ordered tasks

1. 本輪程式與驗證完成，未重啟正式 API/analysis worker；啟用時只需載入修改後的程式，
   不需 migration，不需重跑原分析或補產原媒體。原 frontend 不變。
2. 如需對既有 Run 正式發布雙版本，僅執行追加 export/registration，不提交全分析 job；
   正式發布後使用 tests/api_sumo_display.py --user --sitename --projectname 檢查。
3. 缺路網的自動建網範圍依使用者後續答覆處理；不得宣稱任意新影片已有通用建網。

### Restrictions for the next session

原 pipeline 計算及已發布鳥瞰成果不動；只能在最後追加兩套並存所需的 SUMO 輸出。
禁止恢復先前 bulk backfill、修改前臺、使用 Base44 或寫死案例/幾何/辨識參數。
本輪沒有重啟服務或發布新正式媒體，不可聲稱已上線。

## Daily record — 2026-11-03（獨立 SUMO 路網、車流與原生底圖已匯出）

### Status

最新要求：先做臺北市松山路一段，既有資料匯出到對應 Project 的 sumo 目錄，
再由同一份 net.xml 產生與 NetEdit 相同的底圖。使用者再次明確限定只新增匯出程式，
不得修改其他程式。後續使用者明確要求再做一次獨立匯出，已完成松山路參考 Project
的 net.xml、routes/flows、FCD 與 SUMO 原生底圖，也實際用 NetEdit 開啟同一份 net.xml。
此為影像推估的路段模型，外側遮擋路緣有不確定性；不是測量級道路或完整路口模型。

### Previous-day carry-over

11/02 的 AI 語音工作保留原狀。11/03 先前已啟用 SAM3 顯示流程，補產發布了 5 張
校正圖片及 8/16 組影片後，依使用者指示停止；完整資料摘要比較及 manifest 同步尚未做。
使用者否定該遮罩底圖，要求先產生真正 SUMO 路網。這次不得恢復補產或修改已部署流程。

### Today's objective

只新增獨立匯出程式，唯讀現有資料，輸出至 Project 的 sumo 目錄。路網須有可追溯
車道幾何；預覽必須從產出的 net.xml 生成，不能將 SAM3 遮罩當成路網。

### Completed work

- 新增 aerialdata/export_existing_sumo.py。以參數指定 Project、source tree、output
  與 SUMO XSD，唯讀 repeatable-read 交易擷取 current Run，不改服務、不寫資料庫。
- 松山參考 Project songshan13-564d4060，目前 Run 16896604-5dc0-4bfb-ad0c-8ae0f1713dcf，
  已匯出 457 輛車、47,968 筆觀測。保留 physical_time_seconds，以既有 canonical
  centre/heading 加半車長轉換 SUMO 車頭位置與 Y-up，沒有平滑、插值或車道吸附。
- 既有交通成果原樣保存為 JSON；它不是 SUMO flow XML，也沒有冒稱 457 為計數線流量。
- 唯讀確認此 Site 沒有 analysis.traffic_geometry_version 或 core.road_lane_geometry；
  core.road_geometry.metadata 是 needs_lane_recognition。資料目錄、舊 rollback tree、
  Git 歷史未找到舊 net/nod/edg XML。歷史文件記載以前做過，不能據此捏造現存檔案。
- 使用原影片時間中位數、既有道路/分隔島辨識證據及 DB 校正控制點，將 LSD 標線投影
  到公尺平面，依支持長度聚類與擬合；沒有寫死車道數。此次得到上下行各 3 車道。
  樹木遮擋的左外緣用道路遮罩下分位包絡推估；為符合 SUMO 固定車道寬度，僅在匯出
  對各方向作平行規則化。原始線段、擬合係數與規則化係數均保存於 geometry-evidence.json。
- netconvert 產生 2 個方向 edge、6 條 lane、4 個邊界 dead-end node；只表示縱向觀測
  路段，不臆造交叉路口、轉向去向或號誌。speed cap 來自已存最高觀測速度，非道路速限。
- routes 與 flows 兩種表達均保留 457 輛首次觀測需求。FCD 車道映射只增加 lane/pos，
  沒有改 x/y/angle/speed 或時間。模擬車流會自行移動，不宣稱重現原始影片軌跡。
- 由 SUMO GUI 的 standard scheme 截取 network.png，並用 NetEdit 1.27.1 實際載入
  同一份 net.xml，保存 netedit-preview.png。後者含紅色編輯控制點，不能稱兩張截圖像素相同。

### Code/data/service changes

本次僅新增 aerialdata/export_existing_sumo.py 及更新本筆記；其他既有修改保持原狀。
輸出：/home/eric/data/trans/site-6cbf3fd6/projects/songshan13-564d4060/sumo/
包含 observed.fcd.xml、observed-mapped.fcd.xml、source-observations.json、existing-traffic.json、
net.xml、nodes.nod.xml、edges.edg.xml、routes.rou.xml、flows.rou.xml、simulation.sumocfg、
flows.sumocfg、network.png、netedit-preview.png、viewsettings.xml、geometry-overlay.png、
geometry-evidence.json、recognition-evidence.json、來源影像與遮罩、README.txt、獨立程式副本。
export-manifest.json 已標 complete_with_estimated_road_geometry；原始 partial manifest
保存在 trajectory-export-manifest.json，完整查核與檔案 SHA-256 在 network-export-manifest.json。
原型 /tmp/ssas-export-existing-sumo.py 與輸出內副本保留，可重現；拒絕覆寫既有輸出。

### Verification evidence

OS SUMO fcd_file.xsd 經 xmllint 驗證通過。座標轉換再還原 canonical centre 的最大誤差
7.99e-15 m。2,742 筆沒有已存速度，省略 speed 屬性而非填零。交通來源有 1 筆 analysis
run、457 筆 vehicle summary、456 筆 interval summary、0 筆 line crossing。
初次 lxml 不存在，改用標準庫 XML + 已安裝 xmllint，未安裝依賴。讀服務設定遭沙箱
限制後按規則以授權提升執行，只讀 DB、寫指定輸出目錄，沒有列印秘密。
- routes/flows/mapped FCD 通過 OS SUMO XSD；netconvert 與 SUMO 載入通過。
  兩份 demand 各自完整跑到所有車輛結束，均 inserted=457、running=0、waiting=0。
  --verify-existing 逐一比對全部 timestep、車輛 ID 及原始 FCD 屬性不變。
  影像已目視檢查，NetEdit 畫面顯示 4 nodes/2 edges loaded；底圖是 native SUMO screenshot。
  初次高於螢幕的截圖尺寸造成黑塊，已修正為原生 viewport 大小並重新目視驗證，舊失敗
  圖不再作成果。腳本加入空白/截斷截圖檢查。最終 network.png 為 490×703。
  python py_compile 與限定檔案的 git diff --check 通過。沒有安裝套件、改服務或跑 API 測試。

### Known issues and risks

外側路緣有遮擋推估，車道作平行規則化；路網未建立路口或號誌。最近方向車道距離中位
0.679 m、95% 約 2.000 m、最大 12.190 m；越界/異常軌跡沒有被吸附或修改。
需求量是首次出現車輛，不等於計數線交通量（原 DB 無 line crossing）。
目前獨立程式接受顯式辨識影像/遮罩與量測參數，來源證據均複製至輸出，不依賴 /tmp。
不能宣稱已建立適用任意新影片的無條件全自動路網辨識服務。xvfb-run 不存在；此次
使用既有 DISPLAY 與已安裝 SUMO 原生 GUI。不得擴張成可改後端系統或寫死案例幾何。

### Next ordered tasks

1. 讓使用者先看 network.png 及 NetEdit 核對圖，不擴大到其他 Project。
2. 如要求調整幾何或匯出其他案例，只在獨立匯出程式及該 Project/sumo 內處理。
3. 不將這版模型接回既有影片、校正、資料庫或分析服務；任何此類擴大變更先討論。

### Restrictions for the next session

使用者明確說只多一個匯出程式。禁止修改其他既有程式、資料庫、服務、前端或現有
顯示媒體；不可恢復 bulk backfill。匯出與原生預覽已完成，但須保留上述幾何與流量語意限制。

## Daily record — 2026-11-03（全自動 SUMO 樣式已啟用；既有顯示補產依使用者要求停止）

### Status

最新指示：「先停止」。已對補產程序 PID 91451 發送 SIGINT，確認 exit code 130。
已發布 5 張共用底圖及 8/16 組影片，保留已完成更新；剩餘影片未繼續處理。
/tmp/ssas-road-display-backfill/verification.json 已標 stopped_by_user，部分 MP4 暫存檔保留。
完整結束後的資料摘要比對、媒體索引 manifest 同步及最終驗證尚未執行。不得自行恢復。

使用者明確授權後端繪製修改：鳥瞰圖片與影片改為 SUMO 樣式，其他計算邏輯不變；
新影片完全自動辨識，不經人工確認。最新指示允許不使用 Google Maps，只要完成工作。
已完成後端接入、五場景實際辨識、正式 CLI 與追蹤短片對位驗證。模型與設定已放到
持久位置。使用者執行啟用指令後回覆 done；已核對 wenzao1 兩個 worker 於
2026-11-03 14:11:48 CST 重啟，均 active/running，且實際程序環境已載入繪圖設定。
新工作已啟用自動底圖。後續使用者明確要求既有專案「補上」，並限定「只是改變顯示
的方法」；已開始對 15 個 Project、16 組既有鳥瞰 MP4/HLS、5 張 calibration_aerialmap
做純顯示補產。不提交校正／完整分析 job，不變更追蹤、Run 狀態、幾何與分析結果。

### Previous-day carry-over

11/02 已完成獨立 AI 語音草稿輸入，之後依指示撤回錄音切片、時長限制與 CPU fallback；
僅本機 wenzao1 修改，ai-system1 尚未同步。AI compare/events 與語音仍有未驗證項目。
本次使用者已切換至鳥瞰路網繪製，不繼續 AI 工作。既有 main.py、Nginx、前端與交接
筆記的未提交變更均保留，不將其算作本次修改。

### Today's objective

從原始影片自動辨識路面、標線與分隔島，再以既有校正轉換至原鳥瞰座標，讓圖片、影片
與報表共用 SUMO 樣式底圖。不靠舊分析結果或既有 net.xml；保留車輛座標、追蹤、影格
時間、交通及安全計算。使用者原先不要求補做舊成果，後續已明確授權補換既有顯示媒體；仍不重算分析成果，
不可增加人工核對流程。

### Completed work

- 查明現有 geocord.draw_aerialmap 原為影片第一幀投影，沒有自動車道辨識；舊
  info0829.txt 記載依各案例鳥瞰影像／車輛 X 分布建立 nod.xml、edg.xml，再用 netconvert
  產生 net.xml，不能視為通用自動辨識。現存 5 個 active Calibration 沒有道路車道幾何。
- 初版 road_network_preview.py 的時間中位數＋Otsu/LSD 是診斷候選，真實影片發現路桿
  誤判與中央島缺漏，未拿這些候選正式發布，也不將線段數當車道數。
- 新增 road_semantic_renderer.py：在來源影片像素平面對時間中位數做 SAM3 分割，
  分開處理 road/markings/islands/occluders；使用原校正矩陣投影，沿用既有 SUMO 配色。
  本機模型、GPU、文字提示由明確 JSON 設定；不在推論時下載、不猜車道數、不吸附車輛。
- geocord/drawroad 支援 --road-render-config 或 SSAS_ROAD_RENDER_CONFIG；校正 worker
  發布影像時附辨識證據。未設定時既有部署保持不變；設定後失敗直接報錯，不轉人工確認。
- full_analysis.aerial_background 讓沿用舊校正的新影片也從自己的 source video 產生
  Run 目錄下的 aerial-road.png，影片與報表使用同圖。沒有新增資料庫 schema 或改計算算法。
- SAM3 的 `road surface` 提示在實測未取得路面，改用全場景共用的 `road`；沒有更改
  模型預設 confidence threshold。粗標線遮罩再以來源像素 top-hat/Otsu 細化，避免把
  粗模型遮罩直接畫成寬線。依模型實際 288×288 遮罩解析度推得遮擋邊界不確定範圍。
  明確設定 vehicle/pole/traffic sign 下的路面顏色插值，樹木不在填補清單；標線不插值。
  推論結束會釋放模型與 GPU allocator 快取，避免常駐校正 worker 持續占用。
- 曾測試 Google Maps Static API，官方回覆 403/API 未啟用。使用者最新允許不用 Google，
  不再等待 API 啟用、不再取圖；沒有聲稱地圖已核對車道數。

- 既有顯示補產新增 workers/backfill_road_display.py：只 UPDATE storage.artifact 的
  checksum/size/顯示 metadata/updated_at，維持原 ID、網址、Run 與版本。來源、校正、
  路徑由 DB 取得，不寫死案例。相同底圖、軌跡摘要、FPS/影格數/尺度才共用已繪製影片。
  先完整產生並驗證媒體，再發布；舊媒體保留於工作目錄 backups，資料庫發布失敗還原
  檔案。前後讀取全部 analysis/tracking 及校正/道路幾何/Run/stage 資料摘要驗證不變。

### Code/data/service changes

新增 aerialdata/road_network_preview.py、road_semantic_renderer.py 與對應離線測試；
修改 aerialdata/geocord.py、drawroad.py、full_analysis.py、report_artifacts.py、
workers/calibration_job.py、tests/test_full_analysis.py、tests/README.md 與本日交接。
保留手動外部 API 能力測試 tests/api_google_maps_reference.py 及離線測試，非產品依賴。
沒有修改前端、認證、API 行為、PostgreSQL schema、計算資料或既有媒體。
使用者已執行部署腳本，重啟本機 calibration/analysis worker；API 未重啟。
官方 facebook/sam3 權重下載時最後一區段 RemoteProtocolError，僅補該區段後全檔官方
SHA-256 驗證通過；持久模型已複製到 aerialdata/models/sam3 並再次核對 checksum。
來源 revision/checksum 記於該目錄 ssas-model-provenance.json；模型目錄加入 .gitignore，
不提交大型權重。deploy/road-render.json 明確指定相對模型路徑、CUDA、提示與填色種類。
新增 deploy/enable-road-render.sh：只安裝兩個 worker 的非秘密 systemd override 並重啟，
不修改 /etc/ssas 既有秘密檔。現有不同內容的 override 會拒絕覆寫。使用者已執行啟用；
兩個 /etc/systemd/system/ssas-*-worker.service.d/road-render.conf 均已載入。

補產新增 tests/test_backfill_road_display.py 及操作說明；本輪不修改服務設定或前端。
--apply 已依使用者要求停止，工作目錄 /tmp/ssas-road-display-backfill 保留。
不可宣稱全部補產完成或最終資料摘要核對已通過。

### Verification evidence

新增測試涵蓋來源像素先辨識後投影、島與遮擋排除、空辨識拒絕、設定缺漏拒絕、同一
鳥瞰尺寸／座標、資料庫映射不變與失敗不覆寫底圖。既有 aerial_replay 合成影片驗證
換底圖後 96×128、12 FPS、9 frames 與已知車輛位置保持一致。
完整相關測試 55 個先通過，新增 paint-width 與限定 surface 插值測試後 semantic 9 個通過；
最終合併套件 57 個全部通過（1.81 秒）。analysis_healthcheck 在服務啟用前再次通過；
git diff --check 與部署 shell 語法檢查通過。
/tmp/ssas-road-render-inputs.json 與 /tmp/ssas-road-preview-20261103/calibration-*.json
來自唯讀 DB，連結五個 active Calibration 的 Project source video；不是共用預設案例。
5 個 scene 的最終語意輸出在 /tmp/ssas-road-semantic-final/{0..4}/，各有 source.png、
network.png、source-warp.png、comparison.png、evidence.json。尺寸依序 1580×2858、
492×2010、266×1466、912×2520、778×2424；取樣數依影片 metadata 推得 17/15/17/15/15。
正式 CLI 使用持久 deploy/road-render.json 也成功輸出 /tmp/ssas-road-production-qa.png
及證據 JSON，使用真正 LocalSam3 與 GPU 清理路徑，不是注入測試 segmenter。
/tmp/ssas-road-video-qa/ 驗證松山來源影片既有 Run 的唯讀座標；從實際最早有效 frame 179
開始，19 frames、3.75 FPS、912×2520，兩個底圖版本的 42 次車輛 overlay 座標完全相同。
source.mp4/road.mp4、首幀 PNG 與 verification.json 留存，未覆寫正式成果。
影片測試最初以不存在的 run.created_at 排序失敗，查 schema 後修正為 queued_at；
沙箱無法讀 API process 環境及 CUDA 時依規則改以正常使用者在沙箱外驗證，沒有 sudo
執行測試、沒有改身份、沒有寫 PostgreSQL。

部署後核對：analysis MainPID 83853、calibration MainPID 83846；兩者
ExecMainStartTimestamp 為 2026-11-03 14:11:48 CST，ActiveState=active、SubState=running。
僅從 /proc/<pid>/environ 選取 SSAS_ROAD_RENDER_CONFIG，確認兩者皆指向
/var/www/ssas/deploy/road-render.json；設定解析成功、持久 model.safetensors 存在、device=cuda。
未列印其他環境內容或秘密。這是服務設定載入驗證，不宣稱啟用後已完成新的端到端分析 job。

補產前確認全部 16 支既有 MP4 的 FPS/影格數與 source video DB metadata 一致。
新補產測試加既有 aerial_replay 共 9 個通過（0.18 秒）；包含只更新媒體索引、保留 ID、
DB 發布失敗還原 HLS、拒絕並行索引改動、拒絕時間／尺寸改動及禁止路徑越界。
乾跑確認 5 張圖、16 支片、15 個專案；沙箱讀取 API process 設定受限後按規則以正常
使用者在沙箱外執行，沒有要求 sudo 或手動載入秘密環境檔。

### Known issues and risks

語意底圖是繪圖，沒有建立可供 SUMO 模擬的連通拓撲或 net.xml。樹木／長期遮擋的道路
邊界仍可能缺口或不規則，褪色、被遮擋的標線不會憑空補齊；不能宣稱所有影片都精確
辨識車道數，lane_count 保留 null。沒有人工確認工作流，缺少可用路面或標線直接失敗。
本機系統權限步驟已由使用者完成，兩個 worker 已啟用設定。未連線／部署 ai-system1。
啟用前唯讀 queue 檢查沒有 queued/processing 工作，analysis 15 succeeded/1 failed、
calibration 8 completed；既有失敗列未改動。尚未在啟用後提交新影片作端到端分析。

### Next ordered tasks

1. 保持停止，等待使用者新的明確指示；不要自動恢復補產、同步 manifest 或重算資料。
2. 若之後要求繼續，先讀 verification.json 的已完成清單。已發布 5 張圖及 8 組影片，
   其餘 8 組尚未完成，當時正在繪製國3新台五路交流道影片；保留工作目錄與備份。
3. 已發布影片的 manifest 媒體校驗碼尚待同步；刷新功能已加入工具並有測試，但未執行。
   最終 analysis/tracking/core 摘要比對也尚未完成，不得宣稱整批驗證成功。

### Restrictions for the next session

使用者已明確要求停止本次補產，未有新指示不得恢復。已完成媒體保留，沒有回復舊顯示。

後端繪圖範圍已授權，不重複詢問同一範圍。禁止前端修改／建置、Base44、硬編碼案例、
車道數、幾何、選定影格及擅改分析邏輯。其他未提交變更必須保留。禁止記錄秘密。
使用者要求新影片全自動且已允許不用 Google。實際模型／短片測試已通過，wenzao1
兩個 worker 已載入設定；不得聲稱 ai-system1 已部署或啟用後新分析 job 已跑完。

## Daily record — 2026-11-02（撤回語音分段、僅使用 GPU）

### Status

依使用者明確指示撤回自行加入的長錄音處理，Breeze 僅使用 CUDA GPU；失敗直接回傳錯誤。
本輪修改本機 wenzao1，ai-system1 尚未同步，不能聲稱正式站已修正。

### Previous-day carry-over

已部署錄音→Breeze→草稿、不自動傳送。ai-system1 使用者手動 SSH 登入後提供日誌，
確認 21:14 GPU OOM；舊程式會永久改 CPU 直到重啟，正式站紅字直接 HTTP 原因仍未確認。
使用者反對未經要求加入 30 秒 chunk 與長錄音處理，要求撤回且失敗不得轉 CPU。

### Today's objective

恢復不指定 chunk_length_s 的原始辨識呼叫，移除錄音時長處理，取消 CPU fallback／重試。

### Completed work

移除 chunk_length_s、max_seconds、FFmpeg -t 與長度拒絕；移除前端 60 秒自動停止。
移除 _force_cpu 與 OOM CPU 重試；CUDA 不可用直接失敗，模型固定 device=0、float16。
辨識例外沿既有 API 回錯誤，暫存音檔仍清理，文字仍只填草稿。保留請求等待逾時及上傳大小限制。

### Code/data/service changes

trainer/breeze_asr.py、qiguan_line.py、frontend/src/hooks/useVoiceInput.js；建置前端，
重新載入本機 qiguan-line.service。沒有改 SSAS 後端或資料庫，也未改遠端。

### Verification evidence

Python py_compile 通過；前端 lint/build 結果見本輪工具輸出。未執行音檔或 API 測試。

### Known issues and risks

ai-system1 仍須同步上述 Python 檔與前端 hook 後建置、重啟 ssasai-line.service。
工具只能讀取使用者的 app terminal，不能輸入；先前獨立 SSH 金鑰登入遭拒絕。
不額外處理超過 30 秒錄音；任何辨識失敗直接回錯誤，不默默用 CPU。

### Next ordered tasks

完成遠端檔案同步後才能認定正式站採用新行為；若使用者要求，再測實際錄音。

### Restrictions for the next session

不可恢復 CPU fallback、切片、時長限制或擅自追加長錄音功能。SSAS 後端不在修改範圍。


## Daily record — 2026-11-02（收工交接）

### Status

使用者指示「做筆記吧，今天到這裏」，本輪到此停止，不再繼續修改或測試。
最後部署為 AI 聊天語音草稿輸入；獨立 qiguan-line.service 最後確認 active，PID 97284。

### Previous-day carry-over

11/01 已完成八項安全指標通用唯讀 SQL 工具（TTC、TGAP、SGAP、PET、PPET、DRAC、
MDRAC、BR），處理事件／樣本、有效值／缺值與設限；保留模型實際 tool calling JSON。
TTC→TGAP→樣本的三輪追問曾驗證通過。SSAS AI 經 8001 獨立服務，使用 Ollama
nemotron-3.5-lightning:latest；RAG embedding 為 intfloat/multilingual-e5-base。
不採用 OpenClaw/MCP；SSAS 後端禁止未經特定同意修改。對話記憶仍在程序內。

### Today's objective

完成追問／公平比較／來源追溯的功能擴充，以及國語／臺語錄音辨識填入草稿；
整理收工狀態，供下次續接。

### Completed work

- 通用安全工具新增 compare/events，提供觀測時長、交通量分母、方法／QA、SQL 描述性率、
  比較限制與事件分頁明細；數值加總與率由 SQL 計算。
- 回答附實際查詢來源 JSON，含時間、條件、專案／分析 ID；保留原始 LLM calling JSON。
- AI 框加入錄音／停止／取消，呼叫 trainer/breeze_asr.py；辨識後追加到原草稿，
  不自動按傳送。關閉聊天會停止錄音，過期辨識結果不回填。
- 完成前端建置與獨立 AI 服務重新載入，詳細變更記錄見同日下方兩個主題條目。

### Code/data/service changes

AI：trainer/qiguan_safety.py、qiguan_db.py、qiguan_tools.py、qiguan_line.py、breeze_asr.py。
前端：ChatWidget.jsx、api/client.js、index.css，新增 hooks/useVoiceInput.js；
依使用者本次語音需求明確授權重建 dist。
最後資產：index-Bn7gbSMD.js、index-BLRzjVxE.css。
只重啟 qiguan-line.service；沒有修改 SSAS 後端、SSAS API service、Nginx、資料庫資料或 schema。

### Verification evidence

前端 lint/build、AI Python py_compile、git diff --check 通過。
唯讀核對資料欄位與既有 traffic summary；ffmpeg 與 Breeze 本機模型目錄存在。
最後服務狀態確認時間 00:09:43 CST，PID 97284 active。
本日新 compare/events 聚合 SQL、完整聊天流程與語音辨識未執行測試；不可聲稱已實測通過。

### Known issues and risks

- 首次語音辨識需載入模型；麥克風權限、實際國臺語辨識品質尚待驗證。
- 取消辨識只取消瀏覽器等待；已開始的伺服器辨識仍會完成及清理暫存音檔。
- 比較率的安全事件／交通量時空涵蓋尚未確認一致，只能描述比較，不支持安全排名或因果結論。
- 舊版交通摘要可能沒有有效車輛分母，率必須為 null，不能偷換其他計數。
- 對話歷史不跨重啟保存；重新開始請先指定地點。新來源紀錄是回覆中的證據，不是持久化查詢 API。
- 既有 systemd unit 磁碟差異警告未處理；非本機反向代理及先前 Chrome Failed to fetch 未驗證。

### Next ordered tasks

1. 等待使用者下次指示，不自動繼續工作。
2. 若要求驗證，先以使用者提供的音檔／授權操作檢查語音回填與不自動送出，再檢查取消與錯誤流程。
3. 若要求驗證分析查詢，依序檢查追問→compare→events→分頁，核對 SQL 結果與來源、QA、分母。

### Restrictions for the next session

保持獨立 AI 與 SSAS 後端分離；後端修改須特定明確授權。前端本次授權限語音輸入，
不擴大至其他功能。禁止自動送出辨識文字、覆寫既有草稿或擅自錄音。
不寫入秘密、不寫死地點或專案、不偽造 tool calls；未要求測試時不新增或執行測試。


## Daily record — 2026-11-02（AI 聊天語音草稿輸入）

### Status

AI 聊天框加入麥克風錄音，停止後送獨立 8001 的 /qiguan/api/transcribe；
Breeze 辨識文字加入輸入草稿，絕不自動傳送聊天。qiguan-line.service 已重新載入，
PID 97284，00:09:43 CST active。尚未實際以麥克風或音檔進行辨識測試。

### Previous-day carry-over

AI 已有通用八項安全指標查詢與前一輪新增的 compare/events、查詢來源紀錄；
後兩項尚未端到端驗證。SSAS 前端直連獨立 AI 8001，帳號由原有 auth/me 驗證，
SSAS 後端不在修改範圍。對話歷史仍為程序記憶體，服務重啟會清空。

### Today's objective

依使用者明確要求修改 AI 框，加入國語／臺語錄音辨識後填入輸入框的操作。
本輪請求是僅針對此語音功能的前端修改與建置授權，不解除其他前端限制。

### Completed work

- 找到 trainer/breeze_asr.py，使用既有 transcribe_audio_bytes 與本機 Breeze-ASR-26-fp16。
- 新增 useVoiceInput hook：請求麥克風、錄音、停止辨識、取消、錯誤提示、關閉／卸載清理。
  支援瀏覽器提供的 WebM/Opus、Ogg 或 MP4；不使用瀏覽器雲端語音辨識。
- 結果以 functional state append 保留現有草稿；錄音與辨識中禁止按送出／Enter 送出。
  關閉聊天或取消會停止 tracks、取消客戶端請求，晚到的辨識結果不寫回草稿。
- AI 新增 raw audio POST /transcribe，沿用聊天的登入驗證與 CORS，不呼叫聊天 LLM、
  不寫聊天記憶或資料庫。音檔沿用暫存檔 finally 清理。
- Web 語音用 Breeze 的可選 max_seconds 限制解碼長度，使用 30 秒 chunk 辨識長錄音；
  LINE 既有呼叫未傳該參數，維持原本辨識方式。補 WebM/Ogg 副檔名。
- 前端錄音預設 60 秒停止，可由 VITE_SSAS_VOICE_MAX_SECONDS 配置；辨識等待上限 5 分鐘。
  服務 WEB_ASR_MAX_BYTES 預設 20 MiB、WEB_ASR_MAX_SECONDS 預設 120 秒。
  VITE_SSAS_AI_TRANSCRIBE_URL 可覆寫；未設定時從現有 AI chat URL 推得同服務 /transcribe。

### Code/data/service changes

前端 ChatWidget.jsx、api/client.js、index.css，新增 hooks/useVoiceInput.js，重建 frontend/dist。
AI 修改 trainer/qiguan_line.py、breeze_asr.py，僅重啟 qiguan-line.service。
未修改 SSAS backend、API 服務、Nginx、PostgreSQL schema 或資料。

### Verification evidence

npm run lint 通過，npm run build 通過，Python py_compile 通過；本機 ffmpeg 與
Breeze 模型目錄存在。git diff --check 通過。新增輸入框最小寬度後由 frontend 重新建置。
曾在 repo 根目錄誤執行 build 得 ENOENT，隨後改由 frontend 執行。
未新增或執行測試，未開啟使用者麥克風、未上傳音檔或呼叫新 API。

### Known issues and risks

實際錄音權限、辨識品質及 GPU 模型推論尚未本輪驗證。首次辨識需載入模型。
取消只停止客戶端等待／寫入草稿，已開始的伺服器推論仍會完成並清理暫存檔。
既有非本機 AI 反向代理部署未測試；本機仍直連 8001。
systemd 既有 unit 磁碟差異警告未變，本輪未修改 unit 或 daemon-reload。

### Next ordered tasks

1. 使用者重新整理後可按麥克風錄音，再按停止，確認文字留在草稿並手動送出。
2. 如使用者要求測試，以明確提供的國語／臺語音檔及授權登入驗證辨識與錯誤流程。
3. 持續保持 SSAS 後端與獨立 AI 分離。

### Restrictions for the next session

本次前端授權僅限語音輸入。不得自動送出辨識文字，不得覆蓋使用者現有草稿。
保持登入與來源驗證，不寫入秘密或長期保存音檔；不擅自錄製使用者麥克風。


## Daily record — 2026-11-02（追問、比較與來源追溯）

### Status

獨立 AI 的通用 query_safety_metrics 新增 compare/events；qiguan-line.service 已載入，
PID 96298，2026-11-02 00:04:12 CST active。功能尚未做本輪端到端／執行 SQL 測試，
不要將服務 active 或 Python 語法通過描述為查詢功能已驗證。

### Previous-day carry-over

昨日完成八項安全指標通用唯讀查詢、事件／樣本計數、缺值與設限處理、會員範圍限制，
以真實 tool calling JSON 顯示模型決策。既有三輪 TTC→TGAP→樣本追問曾通過；
對話記憶在程序內，重啟會清空。AI 使用 Ollama nemotron-3.5-lightning:latest，
獨立 8001；SSAS 後端與資料列不在 AI 修改範圍。OpenClaw/MCP 不採用。

### Today's objective

依使用者要求，補齊地點／專案／交通／安全追問、考量暴露量與方法的專案比較、
查詢條件與事件證據可追溯性。

### Completed work

- query_safety_metrics 同一工具加入 compare/events 操作；project_ids 可指定最多 12 個
  已查得專案，全部仍經會員授權／範圍檢查，不把部分不可存取的比較默默當完整結果。
- 每專案附同 Run 交通分析、觀測起訖／時長、原始交通量種類、有效車輛分母、計算方法、
  參數簽章、幾何來源與 QA 狀態。每小時／每千輛有效車輛的符合條件數均由 SQL 除算。
  舊交通摘要可能沒有 effective_count；此時率為 null，不用 track_count 偷換分母。
- 比較列出方法／參數／幾何差異、待 QA、缺值／設限、分母缺漏；安全與交通的時空涵蓋
  一致性及調查條件尚未確認，因此只可描述比較，不提供安全排名或因果改善結論。
- events 沿用相同指標來源、條件及授權，提供事件 ID、QA、位置、物理時間、參與車輛、
  證據與影片 artifact ID。可按 event_id 追查，limit/offset 分頁，回 next_offset。
  無門檻明細包括缺值；有門檻僅列符合條件的有效值。PET 仍沒有 sample 查詢。
- 工具結果附查詢時間／evidence_id／完整參數與來源 ID；UI 回答末尾由程式附實際查詢
  來源 JSON，模型原始 LLM calling JSON 繼續保留，不造假。evidence_id 是該次結果識別碼，
  並非新增的持久化查詢紀錄 API；後續以專案／分析／事件 ID 查證目前狀態。
- 概覽回傳精簡交通摘要，保留正式速度單位與方法，去掉逐軌跡／histogram 巨量 payload。
  舊概覽安全統計不再提供給 LLM，應使用通用工具取得來源一致的安全統計。
- 大結果保留合法結構與來源，標示省略專案；過大時要求縮小範圍，停止傳送半截 JSON。
- 提示補上上下文延續、跨指標不盲目沿用門檻、逐項來源引用、比較限制及位置時間語意。

### Code/data/service changes

修改 /home/eric/pr_llm/trainer/qiguan_safety.py、qiguan_tools.py、qiguan_db.py、
qiguan_line.py；更新本筆記。僅重啟 qiguan-line.service，沒有改 SSAS 後端、前端、
Nginx、service unit、schema 或 PostgreSQL 資料。保留工作目錄的既有其他改動。

### Verification evidence

四個 AI Python 檔 py_compile 通過。唯讀 information_schema 核對八種 analysis table
均有 method/parameters；讀取現有 traffic summary 確認 observation duration 與舊版
volume 欄位，舊版缺 effective_count 時不產生有效車輛率。systemctl restart 成功，
show 回 active 與新 PID。依本輪工作規則未新增或執行測試，未呼叫聊天 API 或執行新聚合 SQL。

### Known issues and risks

新 compare/events SQL、LLM 選用參數與來源說明尚待使用者授權測試後驗證。服務啟動不
等於查詢正確。來源 footer 可能較長；對話仍是記憶體內，重啟後須重新指定地點。
描述性率不代表事故機率；安全事件與交通分母的時空涵蓋尚未核對，不得排名或宣稱改善。
Artifact ID 只表示資料庫關聯，未驗證檔案可讀；不將物理秒數直接當影片 seek 時間。
既有 systemd unit 磁碟差異警告仍在，本輪沒有 daemon-reload 或修改 unit。

### Next ordered tasks

1. 使用者要求驗證時，依序檢查概覽→指標→樣本→compare→events→next_offset 的實際查詢。
2. 依使用者指定專案核對暴露母體、時空範圍及 QA，才可放寬比較限制。
3. 如需重啟後仍延續對話，再明確設計 AI 自有持久化記憶與留存政策。

### Restrictions for the next session

AI 修改留在 trainer；SSAS 後端不得未經特定同意更動。只讀、參數化及會員範圍不可繞過。
不寫死地點／專案或捏造分母；保留事件／樣本、缺值／零、設限與 QA 差異。
未要求測試時不新增或執行測試；不能把未驗證功能寫成已通過端到端驗證。


## Daily record — 2026-11-01（通用安全指標查詢工具）

### Status

獨立 AI 新增 query_safety_metrics，取代 count_ssas_ttc_events。
同一工具支援 TTC、TGAP、SGAP、PET、PPET、DRAC、MDRAC、BR，輸入指標、地點／專案、
event/sample、count/statistics、可選比較條件；總計、均值及分位數均由 SQL 計算。

### Previous-day carry-over

先前 TTC 專用工具能查民生南路 >0.5 秒 7 件，但缺少 TGAP 通用計數能力，模型誤用 TTC
並反覆搜尋文件。對話迴圈已有完整工具記憶、有限回合及自主選擇，仍需精簡資料與驗證結果。
使用者已決定維持 Python Agent + RAG + 資料庫，不引入 OpenClaw 或 MCP。

### Today's objective

以統一語意介面涵蓋八種安全指標，模型選參數、程式驗證授權、SQL 計算、模型解釋。

### Completed work

- 新增 trainer/qiguan_safety.py，以已查證的 publisher/schema 契約對應各指標資料表。
- 事件代表值：TTC/TGAP/SGAP/PPET 為 min、DRAC/MDRAC/BR 為 max，PET 為事件 PET。
- PET 讀 conflict_pet_result；PPET 讀專用 result/sample；其餘讀正式指標／樣本表，
  TTC sample 讀 fhwa_ttc_sample。PET sample 明確回 unsupported，不偽造逐影格資料。
- 使用最新 approved/qa_required Processing Run 及目前來源 conflict analysis，核對
  metric_version/source lineage；目前 TTC 支援 FHWA SSAM method，其他 method 明確不可用。
- 回傳原始紀錄數、有限有效值數、缺值、非有限值、設限值、條件符合數，分專案與 SQL 總計。
- filter=null 不套門檻；gt/gte/lt/lte/eq/between 使用參數化 SQL，單位由正式指標契約決定。
- 無門檻可計入有數值的設限紀錄；條件比較及數值統計排除設限值並揭露數量。
- 只允許已驗證帳號的 membership 範圍；名稱有多個候選先回澄清，ID 仍驗證授權。
- 從工具清單及 qiguan_db 移除 TTC 專用實作，更新概覽工具引導至通用查詢。

### Code/data/service changes

新增 trainer/qiguan_safety.py、tests/test_safety_query.py、tests/check_safety_queries.py。
修改 trainer/qiguan_db.py、qiguan_tools.py、qiguan_line.py。只更新獨立 AI，無 SSAS 後端、
前端、schema 或資料列變更。沿用現有私有連線設定，不記錄或輸出秘密。

### Verification evidence

6 個離線契約測試通過。手動唯讀檢查程式以 --config、--user、--sitename、--threshold
提供部署及目標，八種指標事件查詢、七種指標樣本查詢、門檻互補、數值統計及授權檢查通過。
民生南路 TTC 事件 9/9 有值；TGAP 事件 9 筆中 5 有值、4 缺值，樣本 140 筆中 93 有值；
SGAP 同為 5/9；PET 有值 9 且 1 設限；PPET 有值 9；DRAC 有值 9；MDRAC 有值 7；BR 有值 9。
不存在使用者被拒絕，SQL 注入文字僅當搜尋字串；PET sample 回 unsupported_counting_unit。
瀏覽器完整三輪驗證通過：民生南路 TTC >0.5 事件 7 件，接續「那 TGAP 個數？」
保留地點、改 metric=TGAP、無門檻，回 9 筆中 5 有值；再問「那樣本數呢？」
改 counting_unit=sample，回 140 筆中 93 有值。全程由 query_safety_metrics 計算。
模型曾傳 filter 字串 None，工具回 invalid_arguments 而非 HTTP 503，模型自行修正成功。
後續將 filter 明確設為選填、建議無門檻省略，減少無意義的 null 格式修正。
最終服務載入成功，PID 94226，healthz 為 OK。systemctl restart 逾時後確認目標為
目前使用者擁有的 AI 程序，以既有 Restart=on-failure 重新載入；未修改任何 service unit。

### Known issues and risks

事件總紀錄不等於有有效指標值的事件數，回答須揭露缺值。未計算分析回 null，不冒充零。
查詢目前狀態，非所有歷史 Processing Runs；qa_required 不等於已審核。
新工具本身不生成任意 SQL；僅執行已審核的表、單位與聚合對應。
舊 Agent 的長對話／重複檢索仍有上下文預算限制，本次重點為通用查詢與精簡統計結果。
對話記憶仍在程序內；本次重啟已清空先前工具記憶，新一輪請先提供地點再追問。

### Next ordered tasks

1. 持續觀察其他指標的混合查詢與省略條件的追問，必要時補充通用參數說明。
2. 持續依實際需求擴充已定義的查詢能力，避免新增逐問句的規則或指標專用工具。

### Restrictions for the next session

保持 AI 獨立，不修改 SSAS 後端；不引入 OpenClaw/MCP。所有統計由 SQL 計算，不讓 LLM 加總。
不可將模型參數直接拼接為 SQL，不混淆事件／樣本、缺值／零、不同單位或已核准／待 QA。

## Daily record — 2026-11-01（TTC 條件事件計數）

### Status

民生南路 MinshengSouthRoad-e43a3e65 的現行 TTC 分析 succeeded，9 件事件中，
事件最小 TTC > 0.5 秒為 7 件，<= 0.5 秒為 2 件，等於 0.5 秒為 0 件。
Processing Run 為 qa_required；不得稱為已通過 QA。

### Previous-day carry-over

獨立 AI 已使用工具自主選擇與完整回合記憶。概覽工具沒有任意門檻計數能力，模型誤讀
traffic_summary.gaps.excluded_metrics，將交通概覽未包含 TTC 說成整個專案沒有 TTC。
SSAS 後端與資料庫 schema 均不得未經授權修改。

### Today's objective

讓 LLM 自行選擇可接受門檻的事件計數工具，直接查安全分析結果，正確區分樣本和事件。

### Completed work

- AI 新增 count_ssas_ttc_events，參數為 site_query、project_query、operator 和 threshold_seconds。
- 以 analysis.conflict_event 搭配 conflict_metric_value 的 TTC/min 計數不同事件，核對
  metadata 中的 ttc_analysis_run_id；處理目前已 approved 或 qa_required 的最新 Processing Run。
- 門檻及比較運算來自工具參數，沒有將使用者問句或 0.5 秒寫成固定路由／固定計算規則。
- 按使用者 membership 讀取；有同名候選時回傳 candidates 要求釐清，無資料回 null。
- 區間設限事件另報數量、不當成精確 TTC 比較；回覆必須交代排除與 QA 狀態。
- 工具說明指出交通概覽 excluded_metrics 不代表安全分析沒有計算。

### Code/data/service changes

僅修改 /home/eric/pr_llm/trainer/qiguan_db.py、qiguan_tools.py、qiguan_line.py，
重啟獨立 qiguan-line.service。未改 SSAS 後端、前端、服務設定、資料庫 schema 或資料列。

### Verification evidence

直接唯讀 SQL 與新增工具均確認 9 件 TTC 事件、7 件 > 0.5 秒；本專案設限事件為零。
驗證 > 與 <= 件數相加等於 9，等於門檻為零；不存在地點回 null，多地點回待釐清，
未知使用者被拒絕，負數／NaN／布林門檻被拒絕。Python 編譯通過。
systemctl restart 命令逾時且 PID 未更新；確認程序屬於目前使用者及 qiguan_line.py 後，
停止該 AI 程序，由既有 Restart=on-failure 自動重啟。新 PID 90650，healthz 回 OK。
瀏覽器實測「嘉義市民生南路 TTC 大於0.5秒的有幾件」，模型自行呼叫
count_ssas_ttc_events，參數 operator=gt、threshold_seconds=0.5，回覆 7 件、9 件總事件，
並揭露 qa_required；實際 tool call ID 為 call_8lgjiy8f。

### Known issues and risks

新增條件工具目前支援 TTC 事件最小值，非逐影格樣本、非所有安全因子的任意 SQL。
有區間設限時 count 為未設限事件的精確條件件數，應同時揭露被排除件數。
概覽長結果仍可能截斷；不可從 traffic_summary 推斷安全分析不存在。

### Next ordered tasks

1. 追蹤後續門檻及專案追問，保持事件定義、範圍和 QA 狀態清楚。
2. 依實際需求擴充其他安全因子條件查詢，先核對各指標事件／樣本定義。

### Restrictions for the next session

維持獨立 AI、唯讀 SQL、使用者範圍及原始 LLM tool-call JSON；不改 SSAS 後端。
不要將零件、尚未計算、未通過 QA 混為一談，不把未觀測精度內的 TTC 當成精確值。

## Daily record — 2026-11-01（Agent 自主選工具與追問記憶）

### Status

依使用者要求移除以問題關鍵字決定 DB 路由的方式，改由 LLM 根據工具描述、使用者問題和
完整工具對話自主選擇。追問「地點的名稱」可沿用上一輪 SQL 結果列出三個名稱。

### Previous-day carry-over

獨立 AI 的 PostgreSQL 唯讀工具已啟用，demo 帳號可存取 3 個 Site、9 個 Project。
先前以關鍵字強制特定工具、全域套用 RAG 提示，且記憶只有文字回答，造成追問失敗。
Chrome 連線錯誤仍未重現；SSAS 後端禁止未經同意修改。

### Today's objective

讓模型自主規劃工具呼叫、讀取結果及處理追問，停止逐題新增關鍵字規則。

### Completed work

- 移除 is_live_ssas_data_question 及 required_tool 強制／補呼叫流程。
- 每個工具執行階段最多做一次通用的證據／能力自檢，由模型決定是否使用工具或回答，
  所有步驟共用有限回合預算；若單一工具未取得證據，模型可評估其他工具。
  沒有依問題文字分流、沒有指定必用工具，也不合成 tool call。內部自檢訊息及草稿不留入記憶。
- 統一 agent 系統提示，停止把文件專用 system prompt 套用到全部問題。
- 移除 RAG 查無資料時覆蓋整個回答的程式分支；模型可依需要改查其他工具。
- 對話以完整回合保存 user、assistant tool calls、tool results 與 final answer，
  按完整回合保留最近內容；JSON 僅列本輪模型實際呼叫，沿用已有證據時可為空。
- DB 結果新增獨立 sites 清單，沒有 Project 的 Site 也能列出；不再僅靠 Project 列推得名稱。
- 長結果以帶 truncated 標記的合法 JSON preview 傳回，模型可縮小查詢補取細節。

### Code/data/service changes

修改 trainer/qiguan_line.py、qiguan_tools.py、qiguan_db.py，重啟 qiguan-line.service。
沒有修改 SSAS 後端、前端、資料庫 schema 或資料列。保留唯讀與帳號 membership 授權。

### Verification evidence

Python 編譯通過。唯讀 SQL sites 清單回傳嘉義市世賢路一段、嘉義市民生南路、
臺北市松山路一段，分別有 2、2、5 個 Project。
瀏覽器詢問「目前有幾個路段」由 LLM 自行呼叫 query_ssas_database；追問
「地點的名稱」沿用工具證據列出三個名稱，本輪 tool_calls 為空。
模型回答仍有多餘澄清，因此追加通用提示：範圍已知即直接完成、工具可取得的資訊先自行查。
模擬模型先反問、再呼叫工具、最後回答的流程通過；確認保留原始工具 ID 及完整 tool result，
歷史回合只包含 user／assistant call／tool／assistant answer。
最新重啟後單獨詢問「地點的名稱」也成功：模型自行產生 query_ssas_database 空參數呼叫
（call_qtlhtxxx），並列出三個正確 Site 名稱，沒有程式依問句強制指定該工具。

### Known issues and risks

對話記憶在 AI 程序內，重啟會清空；不要把重啟前頁面文字當成 agent 仍持有的工具記憶。
長結果仍有截斷上限，深入分析需縮小範圍；尚非任意 SQL 生成器。
概念檢索準確性、混合問題和長期改善方案仍需更多實際資料驗證。
名稱查詢的回答曾將「包含專案」寫成「屬於專案」，雖名稱與數量正確，關係措辭仍須改善。

### Next ordered tasks

1. 驗證連續追問與資料庫／文件混合問題，檢查模型使用真實證據。
2. 視需求補足工具可表達的查詢能力及結構化分頁，不恢復關鍵字路由。

### Restrictions for the next session

保持獨立 AI 架構、SSAS 後端變更需明確同意。不可偽造工具呼叫或將每個新問法寫成路由分支。
領域實體關係放在 agent／工具描述；授權、唯讀、參數驗證與資源上限由程式執行。

## Daily record — 2026-11-01（獨立 AI 資料庫工具啟用）

### Status

8001 的 Qiguan 已能直接以唯讀 SQL 查詢 PostgreSQL。登入 demo 帳號在聊天詢問
「目前有幾個路段」時，LLM 實際呼叫 `query_ssas_database`、arguments 為空物件，
回答可存取 3 個 Site、9 個 Project。這是帳號授權範圍，不能視為全資料庫總數。

### Previous-day carry-over

先前已將聊天前端直連 8001，SSAS 後端聊天恢復原版；AI 經現有 auth/me 驗證登入身分。
獨立 qiguan_db.py 已有交通與安全指標 SQL，但因 AI 未配置連線而未註冊工具。
Chrome 曾回 Failed to fetch，內建瀏覽器未重現；Chrome 完整來源仍未確認。

### Today's objective

啟用 AI 專用資料庫設定，驗證路段數量實際經過 LLM tool call 和唯讀 SQL。

### Completed work

- 後續依使用者澄清，AI 將「路段／地點／調查地點／場址／Site」視為同一實體；
  更新即時資料辨識、系統提示及 DB 工具說明，通稱不作 site_query 篩選，Project 仍獨立。
  五種用語的數量問句辨識檢查及 Python 編譯通過，重啟獨立 AI 服務載入。
  瀏覽器「目前有幾個調查地點」實際呼叫 query_ssas_database 並回 3 個；觀察到回答
  多加了錯誤的地點／專案歸屬描述，另補提示明確規定 Site 包含 Project、數量題簡短回答。
- 從本機 API 可讀取的既有 runtime 連線設定建立 AI 私有連線檔，內容未輸出。
- qiguan_db.py 支援由部署設定指定的私有 JSON 連線檔；檔案不可開放 group/other 權限。
- qiguan.json 的 ssas_database_config 指向該檔；環境變數密碼模式仍可使用。
- 移除將前一題拼入當前使用者問題的處理，避免工具選擇受到不相關前題影響。
- 對已判定為即時資料的問題，若模型跳過已註冊的 DB 工具，工具迴圈會限次要求模型
  實際呼叫；沒有合成或偽造 tool call JSON。若仍跳過，原有無查詢結果防護仍保留。

### Code/data/service changes

修改 /home/eric/pr_llm/trainer/qiguan_db.py、qiguan_line.py、qiguan_tools.py、qiguan.json。
私有連線檔位於 /home/eric/.config/qiguan/ssas-database.json，權限 0600，不在專案 source。
重啟 qiguan-line.service；沒有修改 SSAS backend、API service、schema、資料列或前端。

### Verification evidence

Python 編譯檢查通過。直接唯讀 SQL 查得 demo 帳號 3 個 Site、9 個 Project，
與已登入 dashboard 一致；不存在的 UUID 使用者觸發 PermissionError。
已登入瀏覽器完整聊天流程顯示模型原始 query_ssas_database tool call，並回覆 3/9。

### Known issues and risks

本次驗證涵蓋工具連線、使用者檢查、路段與專案總數；各安全指標語意、跨專案比較和
長期改善方案仍需逐項驗證。先前 PET 對話可見模型未檢索而生成錯誤定義，尚未修正。
Chrome Failed to fetch 的來源未確認；不要聲稱本次資料庫修正解決了 Chrome 連線問題。
systemd 提示既有 unit 磁碟差異；本次未修改 unit 或執行 daemon-reload，服務重啟成功。

### Next ordered tasks

1. 驗證指定路段及專案的交通與安全指標回答，檢查未計算資料的呈現。
2. 改善概念問題跳過檢索及沿用錯誤歷史的問題，保留真實工具呼叫顯示。
3. 若 Chrome 再出現 Failed to fetch，取得實際來源及 Console 錯誤後再修正。

### Restrictions for the next session

SSAS 後端仍不得未經特定授權修改。AI 獨立在 trainer；SQL 限唯讀、參數化及已驗證帳號
membership 範圍。不可將私有連線檔內容輸出、提交或寫入筆記；不得偽造 LLM tool calls。

## Daily record — 2026-11-01（聊天前端直連 Qiguan 8001）

### Status

本機聊天按送出後由前端直接呼叫 `http://127.0.0.1:8001/qiguan/api/chat`；非本機網域
使用 AI 服務的同源反向代理路徑 `/ssasai-line/ssas/api/chat`。SSAS 後端未為此功能新增或
修改 API；其原有聊天設定已恢復 OpenClaw `127.0.0.1:18789`，但不在本機聊天按鈕的請求路徑。
Qiguan 以請求 Cookie 呼叫既有 `/api/auth/me` 驗證使用者，聊天 session 依驗證後的 user ID
隔離。資料庫查詢模組已改為 AI 端直接使用唯讀、參數化 PostgreSQL SQL；因服務環境尚未設定
`QIGUAN_SSAS_DB_PASSWORD`，資料庫工具目前保持停用，未完成即時資料查詢驗證。

### Previous-day carry-over

先前使用者要求 SSAS 聊天改用本機 Qiguan 8001，之後又明確要求 SSAS 後端恢復原版並禁止未經
同意修改。SSAS `/api/chat` 已恢復 OpenClaw 預設與原始請求/回覆格式，API 已重啟、health
為 OK，資料庫內部工具路由回 404。與聊天無關的 `SITE_SUMMARY_SQL` 軌跡統計差異被保留。
使用者隨後澄清限制是不要改 SSAS 後端，並指示聊天傳送直接到 AI 服務；本記錄是本次特定
前端與 Qiguan AI 服務改動的授權範圍。

### Today's objective

不修改 SSAS 後端，讓本機聊天按鈕直接呼叫 Qiguan 8001，保留登入驗證與使用者隔離，並讓
資料庫查詢由 AI 端直接讀取 PostgreSQL。

### Completed work

- 前端聊天 `api.chat.send` 改為直接呼叫本機 Qiguan `/qiguan/api/chat`；非 loopback 網域走
  已有的 AI 反向代理路徑，保留 `VITE_SSAS_AI_CHAT_URL` 覆寫設定。
- Qiguan 的網站聊天 CORS 改為精確允許本機及正式來源並允許 credentials；未登入或來源不在
  allowlist 的呼叫會被拒絕。Qiguan 轉送 `ssas_session` Cookie 至既有 `/api/auth/me`，並以
  驗證後的 user ID 隔離聊天 session。沒有新增或修改 SSAS API。
- `/home/eric/pr_llm/trainer/qiguan_db.py` 改為直接建立 PostgreSQL 唯讀連線；搜尋值為參數，
  固定 SQL 依登入者的 `iam.workspace_member` 限定 Site/Project，涵蓋專案交通摘要、TTC、
  PET/PPET 及 TTC/TGAP/SGAP/DRAC/MDRAC/BR 統計。
- 資料庫工具只在 AI service 環境有 `QIGUAN_SSAS_DB_PASSWORD` 時註冊；密碼未寫入 source、
  命令、日誌或本筆記。該變數目前尚未設定，資料庫工具暫不可用。
- 前端 lint/build 通過，`qiguan-line.service` 已載入更新後程式。重啟命令雖逾時，systemd
  journal 記錄成功停止並重新啟動，服務狀態為 active。

### Code/data/service changes

修改 `frontend/src/api/client.js` 並重新建置 `frontend/dist`；修改外部 AI 專案
`/home/eric/pr_llm/trainer/qiguan_line.py`、`qiguan_db.py`。只重啟獨立 AI 服務
`qiguan-line.service`。沒有修改 SSAS backend、SSAS API service、PostgreSQL 資料/schema、
Nginx 或 Worker；未保存任何密碼。

### Verification evidence

trainer Python `py_compile` 通過；`npm run lint` 與 `npm run build` 通過。分析 runtime
healthcheck 通過。Qiguan `/qiguan/api/healthz` 回 `status=ok` 且知識庫已初始化；CORS
OPTIONS 對本機來源回 HTTP 204 並允許 credentials；無 Cookie 的直接聊天呼叫回 HTTP 401。
已登入瀏覽器直接問「跟車模型」及「TTC 是什麼」均由 Qiguan 回覆，頁面顯示
`search_knowledge` tool call JSON；不需要 SSAS `/api/chat`。`git diff --check` 通過。未驗證
資料庫連線，因 AI service 密碼環境變數尚未設定。

### Known issues and risks

- 直接 SQL 的完整端到端尚未驗收；需在 Qiguan 服務的受保護環境中設定
  `QIGUAN_SSAS_DB_PASSWORD`，可選設定 `QIGUAN_SSAS_DB_HOST/PORT/NAME/USER`，預設使用本機
  `ssas` DB 的 `postgres` 角色。
- 目前正式網域以既有 AI 反向代理路徑直達 AI service；本機則直接呼叫 8001。SSAS 登入
  身分由既有 `/api/auth/me` 驗證，因此 Qiguan 仍依賴該唯讀身份 API，但不依賴 SSAS 聊天代理。
- `ssas-api.service` 仍維持原有 OpenClaw 聊天設定；禁止未經使用者同意修改 SSAS 後端。

### Next ordered tasks

1. 透過受保護的 Qiguan service environment 設定 PostgreSQL 密碼，重啟 AI service，使用登入
   使用者驗證 Road/Site、Project 數量、交通分析與安全指標 SQL 查詢。
2. 以實際專案資料驗證各安全因子的回答和長期改善方案；清楚列出缺漏、樣本數與不可推論處。
3. 若變更 AI service 的 CORS origin 或部署代理路徑，先從明確部署設定讀取；勿修改 SSAS 後端。

### Restrictions for the next session

除非使用者對特定變更明確同意，禁止修改 SSAS backend source/config/API/service。這一筆明確
授權僅涵蓋聊天前端直連 AI service 與 Qiguan 登入驗證；未授權其他前端或 SSAS backend 變更。
不得把 PostgreSQL 密碼或其他 secrets 放進程式、命令、日誌或 handoff。資料庫工具在
`QIGUAN_SSAS_DB_PASSWORD` 未安全設定前必須維持停用；保留本機及正式 AI endpoint 分流。

## Daily record — 2026-11-01（SSAS 聊天後端恢復原版）

### Status

SSAS 聊天後端已恢復使用原有 OpenClaw Chat Completions 介面，預設 URL 為
`http://127.0.0.1:18789/v1/chat/completions`；模型名稱與 Gateway token 讀取設定也已恢復。
`ssas-api.service` 已重新啟動並載入恢復後程式。資料庫專用內部 API 路由不存在，POST
檢查回 HTTP 404。未修改 PostgreSQL、Nginx、前端或 Worker。

### Previous-day carry-over

較早的 2026-11-01 工作曾依使用者要求把 SSAS 聊天接至 Qiguan Line 的本機 8001，並在
trainer 開始建立資料庫工具。之後使用者要求 AI 與 SSAS 分離，並明確禁止未經同意修改
SSAS 後端；資料庫內部路由及 token 曾短暫加入後端，現已從 source 移除。trainer 的直接
PostgreSQL 連線、登入者範圍驗證與資料庫指標回答仍未完成；不得把密碼寫入程式、命令或筆記。

### Today's objective

依使用者明確要求，將 SSAS 後端聊天設定及 API 轉接恢復到切換 Qiguan RAG 前的原有
OpenClaw 版本，並讓正在執行的 API 載入該版本。

### Completed work

- 恢復 OpenClaw Gateway token 載入、model 設定及 `/v1/chat/completions` 請求/回覆格式。
- 移除資料庫專用短效 token 與 `/api/internal/ai-chat/database-query` 路由；Qiguan 聊天轉送
  不再帶資料庫 token。
- 恢復原有 OpenClaw 聊天設定測試與手動 API 測試說明。
- 保留 `main.py` 內既有、與聊天無關的 `qa_required` 軌跡統計修改，沒有覆蓋其他工作目錄變更。
- 重啟 `ssas-api.service`，使執行中的程式套用恢復後 source。

### Code/data/service changes

恢復 `backend/ssas_api/config.py` 與 `backend/ssas_api/main.py` 的 OpenClaw 聊天部分；恢復
`tests/test_chat_config.py`、`tests/api_openclaw_chat.py` 與 `tests/README.md` 的 OpenClaw
文件。刪除本次建立的 RAG 專用手動 API 測試檔。只重啟 `ssas-api.service`；沒有執行
daemon-reload，沒有變更任何資料列、schema、服務單元或服務環境秘密。

### Verification evidence

`workers/analysis_healthcheck.py` 通過。`ssas-api.service` 為 active；`GET
http://127.0.0.1:8000/api/health` 回 HTTP 200 且 `status=ok`。POST
`/api/internal/ai-chat/database-query` 回 HTTP 404。原始碼差異確認 `config.py`、聊天相關
`main.py`、聊天測試及 README 均已回復；未執行 pytest。

### Known issues and risks

- systemd 回報 `ssas-api.service` unit 檔在磁碟上有先前變更，建議 daemon-reload；本次未執行，
  因恢復聊天程式不需要修改 unit。API restart 與 health check 均成功。
- `main.py` 仍保留先前 `SITE_SUMMARY_SQL` 將 `qa_required` 納入軌跡統計的差異；該修改與聊天
  無關，本次刻意保留。
- AI 端直接連接 PostgreSQL、可驗證地取得目前 SSAS 使用者範圍，以及各專案交通/安全指標
  摘要尚未完成。不得未經使用者明確同意修改 SSAS 後端。

### Next ordered tasks

1. 若繼續獨立 AI 資料庫工具，僅在 `/home/eric/pr_llm/trainer` 實作唯讀、參數化 SQL，
   並先確定不修改 SSAS 後端時可用的可信使用者範圍傳遞方式。
2. 以不落盤於 source、命令或筆記的秘密設定方式，配置 AI 服務的 PostgreSQL 連線；再依使用者
   要求驗證各專案交通量、安全指標與資料不足時的回答。

### Restrictions for the next session

沒有使用者針對特定變更的明確同意前，不修改 SSAS backend source/configuration、API 行為或
服務。不可把資料庫密碼或其他 secrets 放入程式、命令、日誌或交接筆記。勿覆蓋本次保留的
`SITE_SUMMARY_SQL` 既有差異；勿修改前端、資料庫、Nginx 或 Worker。

## Daily record — 2026-11-01（SSAS 聊天改接 SSASAI RAG）

### Status

SSAS FastAPI `POST /api/chat` 預設呼叫本機
`http://127.0.0.1:8001/qiguan/api/chat`。Qiguan Line 在回答前顯示 Ollama 原始
`message.tool_calls` JSON；「跟車模型」在 8001 實測會實際呼叫 `search_knowledge`，並從
同一知識庫回答、引用 PDF。8001 已改用與 9001 一致的 E5 query 前綴及 hybrid retrieval，
並把檢索結果接回 tool handler。 「現在有幾個路段」不會錯把 RAG 當資料庫，會顯示空
`tool_calls` 並清楚說目前沒有 SSAS 即時資料庫工具。port 8001 已重啟並載入最新 source。
SSAS 登入驗證維持原樣；前端只包含使用者另行指定的聊天面板高度調整。OpenClaw Gateway
不在目前 SSAS 聊天路徑。AI 聊天面板已按使用者本次明確要求加高，
從應用程式主導覽列下方延伸至頁面底部；手機版也與頁面內容區對齊。

### Previous-day carry-over

最新較早的交接記錄（2026-10-14）將 `GET /api/sites` 軌跡統計納入
`approved` 與 `qa_required` Runs；當時尚未部署至 ai-system1，並待正式部署及
API 確認。更早的 2026-10-06 聊天記錄把 SSAS 聊天接到本機 OpenClaw
`127.0.0.1:18789`，而 RAG 生成當時受 Ollama 連線失敗影響。使用者本次明確指示
改用 `carboom.tw` 上的 RAG，並指出 API 路徑可能是 `/ssasai/api/chat`；當時先依該
路徑完成轉接。使用者隨後補充 ai-system1 使用 `/ssasai-line/ssasai/api/chat`，已
據此修正 URL，並保留其他分析 QA、ai-system1 部署與測試待辦。

### Today's objective

讓 wenzao1 本機 SSAS 登入聊天使用本機 Qiguan Line port 8001，並在回答前顯示
Ollama 原始 tool-call JSON，同時保持既有 SSAS `/api/chat` 使用方式；依使用者明確指示，
再將 AI 聊天面板高度延伸至頁面內容區上下緣。

### Completed work

- SSAS API 預設 RAG URL 改為本機 Qiguan Line
  `http://127.0.0.1:8001/qiguan/api/chat`，接收 `message`、`session_id`，成功時回傳
  `answer`。保留 `SSAS_CHAT_BACKEND_URL` 覆寫能力。
- FastAPI 以目前登入者 ID 加上 browser session 雜湊形成 RAG session，避免使用者間
  共用聊天歷史；回傳 SSAS 原有的 `answer`、`reply`、`session_id` 欄位。
- 移除 SSAS 設定中 OpenClaw Gateway token/model 讀取及 Chat Completions 格式轉接。
- 更新聊天設定的離線測試定義與手動 API 測試程式 `tests/api_ssasai_rag_chat.py`。
- 重啟 `ssas-api.service`，執行程序沒有 `SSAS_CHAT_BACKEND_URL` 覆寫，因此採用新的
  SSASAI RAG 預設值；服務與本機/正式 health endpoint 均回 OK。
- 新增 `/home/eric/pr_llm/trainer/qiguan_tools.py`：提供 Ollama bounded tool-call loop、
  明確 allowlist、RAG adapter，以及需呼叫端注入授權 handler 的 Site 專案數工具介面。
- 將 Qiguan Line `answer_support_question` 改為使用 bounded Ollama tool loop；`search_knowledge`
  handler 直接回傳本地 hybrid 檢索內容與來源。修正原 tool registry 繞過局部 handler、導致
  檢索結果沒有設置 context flag 而被覆寫成無資訊回答的問題。RAG 索引以 query:/passage:
  前綴載入，候選使用 rag_core 的 hybrid retrieval，不再套用舊距離門檻。對即時專案數
  問題保留無 DB tool 時的拒答保護。`qiguan_ragmain.py` 未修改。
- 每次 tool loop 保存 Ollama 原始的 `message.tool_calls` 陣列；網站 API 的 `answer` / `reply`
  及 LINE 回覆在回答前以 JSON code block 顯示原始內容。未呼叫工具時顯示
  `{"tool_calls": []}`。新增即時 SSAS 計數問題的分類與無 DB tool 明確拒答分支；
  LINE 聊天歷史仍只保存純回答，前端原始碼未更動。
- 本次修改位於 wenzao1 的本機工作樹 `/var/www/ssas` 及 trainer
  `/home/eric/pr_llm/trainer`；沒有連線或修改 ai-system1。
- 使用本機 API 測試 runtime 以 `demo@barboom.tw` 查詢可用帳號時，local SSAS DB 沒有
  此帳號，因此無法用該測試身分確認 Site 權限與專案數；未嘗試使用密碼登入。
- 使用者明確指示本次調整 AI 聊天框高度。修改 `frontend/src/index.css`，桌面版面板自
  主導覽列下方延伸至頁面底部，手機版自頁首下方延伸到底部；聊天打開時隱藏重複的浮動按鈕。
  重新建置 `frontend/dist` 讓畫面可套用。除此特定調整外，沒有修改其他前端、資料庫或 Worker；
  `qiguan_ragmain.py` 未更動。

### Code/data/service changes

修改 `backend/ssas_api/config.py`、`backend/ssas_api/main.py`、
`tests/test_chat_config.py`、重命名手動 API 程式為 `tests/api_ssasai_rag_chat.py`、
`tests/README.md`、外部 trainer 的新檔 `/home/eric/pr_llm/trainer/qiguan_tools.py` 及本筆記。
另修改外部 trainer 的 `/home/eric/pr_llm/trainer/qiguan_line.py`，讓網站與 LINE 共用
工具呼叫流程，並在網站及 LINE 回應文字前置原始 Ollama tool-call JSON；改用 `rag_core`
的 E5 query/passage contract 和 hybrid retrieval，並將 search handler 接回上下文閉包。
本機 `qiguan-line.service` 已重啟載入最新 source。另將 `backend/ssas_api/config.py` 的 chat backend 預設設為
`http://127.0.0.1:8001/qiguan/api/chat`，更新 `tests/test_chat_config.py`，並重啟
wenzao1 本機 `ssas-api.service`。未修改
`qiguan_ragmain.py` 或 SSAS 的登入/資料權限行為。
預設 URL 為 `http://127.0.0.1:8001/qiguan/api/chat`，仍可用既有
`SSAS_CHAT_BACKEND_URL` 環境變數覆蓋。重啟時 systemd 提示 unit 檔在磁碟上已有變更；
沒有執行 `daemon-reload`，因該檔案變更不屬於本次修改。未變更 PostgreSQL、案例資料、
Nginx 或 Worker。

### Verification evidence

SSAS `/api/health` 與本機 Qiguan `/qiguan/api/healthz` 均回 `status=ok`；SSAS 有效
chat URL 為 `http://127.0.0.1:8001/qiguan/api/chat`，service 沒有
`SSAS_CHAT_BACKEND_URL` 覆寫。`workers/analysis_healthcheck.py` 通過；trainer 的
`qiguan_tools.py`、`qiguan_line.py` 以 earth Python `py_compile` 通過，`git diff --check`
通過。9001 的唯讀 status 顯示與 8001 同一知識庫 ID、4,077 chunks；`POST /qiguan/api/chat`
對「跟車模型」回 HTTP 200、`grounded=true`、找到 5 個段落並引用 `115-042-1487p.pdf`。
修正後 8001 同題回 HTTP 200，原始 tool_calls 為 `search_knowledge(query="跟車模型")`，
回答引用同一 PDF。對「現在有幾個路段」仍回空 `tool_calls` 並明確拒答，因尚無 SSAS DB
tool。`qiguan-line.service` 重啟後為 running。未執行 pytest 或正式登入身分的 SSAS chat。
前端 `npm run lint` 通過，`npm run build` 成功；建置僅有既有 caniuse-lite 過舊與 JS
chunk 大小警告。

### Known issues and risks

- RAG endpoint 未要求 SSAS 傳送 OpenClaw token；SSAS 登入檢查仍在本地 FastAPI 路由。
- 尚未用登入身份完成端到端聊天驗證；不得把 OpenClaw 舊路徑當作 SSAS 目前預設服務。
- `qiguan_tools.py` 的資料查詢 tool 只接受呼叫端注入的 handler；trainer 的 RAG/LINE
  endpoint 目前沒有 SSAS 登入者憑證，也沒有 SSAS DB connector，因此不可直接開放全域
  Site/Project 查詢。要啟用資料工具，需先決定由 SSAS FastAPI 以 `current_user` 執行
  查詢，或設計可驗證、使用者範圍受限的服務間身分傳遞。
- 本機 qiguan-line.service 與 ssas-api.service 已重啟並載入修改；ai-system1 未修改、
  未部署。測試帳號未出現在本機測試 runtime 使用的 SSAS DB。
- 網站聊天 trace 已由真實 Ollama 呼叫驗證；「跟車模型」可檢索並回答，引用來源是
  `115-042-1487p.pdf`。
- 即時資料數量問題尚無 SSAS DB tool；目前會明確拒答，不會偽稱查過資料庫。若要查出數字，
  必須新增以 SSAS 登入者 `current_user` 範圍執行的授權查詢。
- systemd unit 有尚未 reload 的磁碟修改提示；先檢查既有差異，再決定是否 daemon-reload。

### Next ordered tasks

1. 如需真的查專案數，先決定由 SSAS FastAPI 在 `current_user` 下提供授權查詢，或採用
   窄權限、短效服務間授權，再接入 `qiguan_tools.py` 並測試模糊意圖問題。
2. 繼續處理 2026-10-14 交接的 ai-system1 部署確認與其他尚未完成 QA。

### Restrictions for the next session

本次使用者明確要求將 AI 聊天框加高貼齊頁面，故本次僅就 `frontend/src/index.css` 及
`frontend/dist` 的相應建置套用此項特定例外；未授權其他前端改動。使用者另曾允許將工具框架
接入 trainer 的 `qiguan_line.py`；本機 qiguan-line.service 已重啟，但正式/外部路由尚未驗收。
維持 backend-only，不修改 `frontend/src`、`frontend/public`、`frontend/dist`、資料庫或
Worker。若要新增 SSAS DB tool，需先取得針對該 backend API/權限傳遞改動的明確指示。
不要加入 OpenClaw fallback 或暴露任何服務秘密。手動聊天 API 程式會產生真實 RAG 查詢，
只有在明確要求功能驗收時才執行。

## Daily record — 2026-10-14（儀表板車輛軌跡統計）

### Status

`GET /api/sites` 的 `trajectory_count` 現在納入 `approved` 與 `qa_required` Processing Run 的 `tracking.normalized_track` 記錄。儀表板前端原本就讀取此 API 欄位，因此沒有前端修改。此次只改 wenzao1 canonical source；尚未部署至 ai-system1。

### Previous-day carry-over

2026-10-14 已將 wenzao1 commit `395bcea` 的應用程式 source 部署至 ai-system1，保留遠端 PostgreSQL 資料列，並對齊資料庫結構及 API 權限；部署後沒有做 HTTP/API/UI 驗收。本機另整理完成運行空間平均速度說明文件。松山 `qa_required` Run 的人工 QA、八項安全指標核對、Site→報告完整生命周期測試，以及 RAG context 尚未交由 OpenClaw 生成，仍待後續處理。

### Today's objective

修正儀表板的車輛軌跡總數，使已產生但待人工 QA 的 Run 也能計入，並保留前端既有 API 欄位契約。

### Completed work

- 將 Site summary SQL 的 Run 狀態條件由只計 `approved` 改為計 `approved` 和 `qa_required`。
- 維持 `trajectory_count` 欄位名稱與前端讀取方式不變；失敗、取消及 superseded Run 不會被納入。
- 沒有修改前端、資料列、資料庫 schema、Worker、服務設定或 ai-system1。

### Code/data/service changes

修改 `backend/ssas_api/main.py` 中 `SITE_SUMMARY_SQL` 的軌跡統計條件。修改前，wenzao1 本機資料有 11 個 `qa_required` Run、共 3,659 條 normalized tracks，另有 1 個 `superseded` Run、457 條 tracks；舊查詢因沒有 `approved` Run 而回傳 0。沒有改寫或刪除任何資料。

### Verification evidence

以唯讀查詢確認上述 Run 狀態與軌跡數；檢查前端 `Dashboard.jsx` 仍加總 API 回傳的 `site.trajectory_count`。本次未執行測試或部署。

### Known issues and risks

- ai-system1 尚未取得這項 API 修正；正式站需在後續部署 backend source 後才會套用。
- `trajectory_count` 現在代表 `approved` 與 `qa_required` Run 的已保存軌跡總數，不代表只有通過人工 QA 的軌跡。
- 現有工作目錄在本次前已有 `deploy/nginx-ssas*.conf` 與本 handoff 的未提交修改；均保留。

### Next ordered tasks

1. 依部署流程驗證並部署 wenzao1 backend source 至 ai-system1；部署後檢查 API health 與 Site list 回傳的 `trajectory_count`。
2. 依既有順序完成松山 Run 人工 QA、八項安全指標核對及 Site→報告生命周期測試。
3. 等待 RAG context＋OpenClaw 生成的明確 backend 範圍指示。

### Restrictions for the next session

本次明確授權僅涵蓋 Site summary API 的軌跡計數規則。維持 backend-only，不修改 `frontend/src`、`frontend/public` 或 `frontend/dist`。ai-system1 尚未部署此項修改；部署或其他 API 行為、資料庫、Worker、服務設定變更仍須依既有流程及明確授權處理。保留工作目錄原有修改，不輸出任何秘密。

## Daily record — 2026-10-14（wenzao1 部署至 ai-system1）

### Status

ai-system1 的應用程式 source 已由 canonical wenzao1 版本 `395bcea` 覆蓋，前端 production build 也一併更新。PostgreSQL 表格欄位、約束及索引與本機一致；本次只套用本機 migration 052 的 `ssas_api` 權限撤銷，未搬移或刪除任何資料列。API、分析 Worker、校正 Worker 已由 wenzao1 的 unit 範本重新載入並重啟。

### Previous-day carry-over

此前交接記錄的待辦仍包括：松山 Run `qa_required` 的人工 QA、八項安全指標逐項核對、Site→報告完整生命周期測試，以及 RAG 檢索 context 尚未交由 OpenClaw 生成。2026-10-14 的本機文件工作已整理運行空間平均速度說明。部署前 wenzao1 已將 commit `395bcea` 推至 GitHub；ai-system1 自有 Git 分支及未提交檔案較舊且分歧，本次依使用者指示不採用其 Git source。

### Today's objective

以 wenzao1 最新程式覆蓋 ai-system1，讓 PostgreSQL 結構及 API 資料庫權限設計跟隨本機版本；保留遠端資料列。

### Completed work

- 完成本機 `./deploy/ssas-backend.sh --verify`：458 tests passed，analysis runtime healthcheck passed。
- 前端 lint 通過；typecheck 仍回報既有 JSX baseline 類型錯誤；production build 成功，輸出 `index-BYRtHUzo.js` 與 `index-CY_BGkNN.css`。
- 將 wenzao1 source（含 frontend source/build）同步覆蓋 ai-system1；遠端 `.env/`、Git metadata 及既有部署備份保留。
- 以本機整合 unit 範本安裝 API、分析 Worker、校正 Worker 及 thumbnail backfill service unit，執行 `systemctl daemon-reload`，並重啟 API、分析 Worker、校正 Worker。
- API PostgreSQL DSN 改用遠端既有 postgres 維護帳密；套用 `migrations/052_remove_ssas_api_grants.sql`，撤銷 `ssas_api` 直接 grants。
- 建立遠端 source、systemd unit、API 環境檔及 PostgreSQL dump 備份。主要 source 備份為 `/var/www/ssas/deploy/backups/20261014-222721-before-wenzao1-sync/`；受限 PostgreSQL/API 設定備份為 `/var/backups/ssas/20261014-222721-before-wenzao1-sync/`。

### Code/data/service changes

ai-system1 `/var/www/ssas` 已覆蓋為 wenzao1 commit `395bcea` 的應用程式版本；保留 ai-system1 的 `.git` metadata，但不以其 branch 作為 source。安裝的 API/Worker units 以本機模板渲染至既有服務路徑。遠端 `/etc/ssas/ssas-api.env` 只更新 `SSAS_DATABASE_DSN` 的資料庫角色為 `postgres`，其他秘密與設定保留。PostgreSQL 僅變更 `ssas_api` ACL，沒有執行 data restore、刪除資料列或 DDL table change；既有遠端資料仍在。

### Verification evidence

部署前結構指紋比對顯示兩端可見 table columns `1260`、constraints `620`、indexes `245` 相同；本次 migration 052 成功完成 transaction。遠端 `pg_dump` custom-format 備份可由 `pg_restore --list` 讀取。source rsync、systemd reload/restart 命令均成功返回。依使用者指示，部署後未再執行遠端 health/API/UI 檢查。前端 typecheck 的 baseline JSX 錯誤未隱藏或停用。

### Known issues and risks

- PostgreSQL data、Artifact payload、`/home/eric/data/trans` 案例檔案與 HLS 不在本次同步範圍；遠端原資料保留，沒有替本機 DB row 搬移檔案。
- ai-system1 的 Git metadata 仍記錄其舊分支及提交；未來部署 source 仍以 wenzao1 為準。
- 遠端 PostgreSQL 曾回報 database collation version `2.35` 與 OS `2.39` 不一致；本次未執行 reindex 或 refresh。
- 遠端 service restart 命令成功，但未以 HTTP health、journal 或瀏覽器作部署後驗收。

### Next ordered tasks

1. 若需要確認正式頁面，重新登入 ai-system1 檢查 Site/Project 及其分析頁面，並呼叫 API health。
2. 依既有順序完成松山 Run 人工 QA、八項安全指標核對與 Site→報告生命周期測試。
3. 若要求本機資料也出現在 ai-system1，另行規劃 Artifact、案例檔案與 HLS 的一致性同步。

### Restrictions for the next session

此次明確授權的整體覆蓋僅涵蓋本次部署；後續仍遵守 backend-only 規則，未取得新指示前不改 `frontend/src`、`frontend/public` 或 `frontend/dist`。程式 source 以 `/var/www/ssas` 的 wenzao1 為準，勿使用 ai-system1 Git 分支覆蓋 source。不得輸出 `/etc/ssas` 秘密；保留本次兩個備份目錄。不要未經指示搬移或清除 PostgreSQL 資料、案例檔案、Artifact payload 或 HLS。

## Daily record — 2026-10-14（運行空間平均速度論文式說明）

### Status

已新增 `docs/speed_mean.md` 及 Word 版 `docs/speed_mean.docx`。Word 版的主要公式以可見的排版文字呈現，經渲染檢查共 3 頁。正文統一使用「有效軌跡」描述母體，並說明它與正式計數線交通量不同。未修改算法程式、分析結果、API、資料庫、前端或服務。

### Previous-day carry-over

最新既有工作紀錄為 2026-10-06。當時本機 AI-SSAS 聊天已轉接 OpenClaw，登入態 API 測試成功；但 RAG 雖檢索到文件片段，內部 Ollama 無法連線，答案仍為 `grounded=false`，RAG context 尚未交由 OpenClaw 生成。該後端編排變更仍待使用者明確指定。2026-10-05 正式 Traffic pipeline 已接入運行空間平均速度，松山路分析及 HTML/DOCX/PDF 報告已發布，新 Run 為 `qa_required`，待人工 QA；八項安全指標仍待逐項人工核對。Site 到報告的完整生命周期測試計劃已記錄，尚未實作。較早的運行速度專題筆記記載算法使用有效軌跡、RUN/STOP/UNKNOWN 分類及距離時間 pooled ratio；本次將其整理成面向讀者的說明文件，沒有變更算法。

### Today's objective

將運行空間平均速度說明整理成論文式文件，使用「有效軌跡」作為分析母體的文字稱呼，並在 `speed_mean.md` 中說明定義及公式。

### Completed work

- 新增 `docs/speed_mean.md`，包含摘要、指標區別、有效軌跡篩選、觀測分段、速度估計、停走分類、距離時間公式、示例、限制及結論。
- 公式明確寫為 `3.6 × 有效軌跡 RUN 路徑總距離 / 同區間 RUN 時間總和`；說明 STOP 與 UNKNOWN 不納入主公式，亦非逐車速度算術平均。
- 將有效軌跡的方向性縱向位移門檻、部分觀測限制，以及正式計數線交通量與有效軌跡數的差異寫入正文。
- 正文使用「有效軌跡」敘述納入母體，沒有使用內部資料欄位表達式。
- 依使用者回報 Markdown 公式不可見，另生成 `docs/speed_mean.docx`；以 Word 可見公式、章節標題、頁首頁碼排版，沒有更動 Markdown 原文。

### Code/data/service changes

新增 `docs/speed_mean.md`、`docs/speed_mean.docx` 並更新本交接筆記。沒有修改 `docs/traffic-running-space-mean-speed-algorithm.md`、算法 source、既有未提交程式變更、測試、資料庫、服務、前端或報表資料。

### Verification evidence

已對照 `docs/traffic-running-space-mean-speed-algorithm.md` 與 `aerialdata/running_space_mean_speed.py` 的有效軌跡條件、物理時間處理、RUN 距離/時間 pooled 公式及無有效分母時的處理。文件公式與 100 m/10 s、100 m/20 s 示例一致，整體為 24 km/h。`rg` 確認 Markdown 使用「有效軌跡」且沒有內部 flag 表達式；`git diff --check` 通過。Word 檔經文件渲染流程輸出 3 頁，逐頁檢查後確認公式清楚可見、標題無多餘橫線，未見文字截斷或孤立末頁。沒有執行測試或重算。

### Known issues and risks

- 新文件是算法說明，不是經同儕審查的研究論文；未附外部文獻，也未宣稱各影片參數已完成實證驗證。
- 門檻與影像品質會影響結果；實際報告仍應列出使用參數並核對代表性影片片段。
- 工作目錄在本次開始前已有多項未提交程式、測試及文件變更；均保留未動。
- RAG grounded 生成、松山 Run 人工 QA、安全指標核對及完整 Site→報告測試等交接事項仍未完成。

### Next ordered tasks

1. 依日常 QA 流程核對 `qa_required` 的松山 Run 與八項安全指標。
2. 等待使用者指定是否實作 RAG context＋OpenClaw 生成；若指定，先界定後端行為與 API 測試範圍。
3. 依已記錄的隔離測試目標計劃，後續再實作 Site→報告生命周期測試。

### Restrictions for the next session

本次只授權文件整理。維持 backend-only，不修改 `frontend/src`、`frontend/public` 或 `frontend/dist`；未獲明確指示前，不擴大 FastAPI、資料庫、worker、服務或分析行為。不得新增未核准的固定案例、ID、路徑或算法參數。保留工作目錄中原有未提交變更。RAG、Gateway 與資料庫秘密不得輸出或記入筆記。

## Daily record — 2026-10-06（AI-SSAS 接入本機 OpenClaw）

### Status

AI-SSAS 的登入聊天 API 已接到本機 OpenClaw Gateway `127.0.0.1:18789`；OpenClaw
Chat Completions 已啟用。OpenClaw 活動指示檔原先把 RAG 路徑寫成 `/api/chat`，已
修正為目前服務的 `/qiguan/api/chat`。但 RAG 查詢雖檢索到 5 個 chunks，內部 Ollama
`11434` 無法連線，故回 `grounded=false`；AI-SSAS 目前仍直接把原問題送 OpenClaw，
尚未把 RAG context 交由 OpenClaw 生成。可靠的 RAG＋OpenClaw 後端接法待使用者明確
指定範圍後實作。

### Previous-day carry-over

2026-10-05 已將運行空間平均速度接入正式 Traffic pipeline，松山路完整分析及
HTML/DOCX/PDF 報告已發布；Run 狀態 `qa_required`，待人工 QA。ai-system1 尚未部署
該速度算法依賴，遠端重跑待處理；八項安全指標仍待逐項人工核對。Site→報告完整
生命周期自動測試計劃已記錄，尚未實作。

### Today's objective

讓 AI-SSAS 頁面經既有已登入的 FastAPI `/api/chat` 呼叫本機 OpenClaw，並確認它能
使用既有 RAG 知識庫；保留使用者及瀏覽器對話 session 隔離。

### Completed work

- FastAPI 以 OpenAI Chat Completions 格式呼叫 `http://127.0.0.1:18789/v1/chat/completions`，
  使用 `openclaw/default`，並將使用者 ID 與 browser session 組成穩定的 Gateway `user` 值。
- Gateway token 僅由 FastAPI 後端讀取：優先使用 `SSAS_OPENCLAW_TOKEN`，否則讀同一服務
  使用者家目錄下的 OpenClaw 私有設定。沒有把 token 放入前端、回應、日誌或本筆記。
- 啟用 Gateway `gateway.http.endpoints.chatCompletions.enabled`。變更前備份 OpenClaw
  設定至 `/home/eric/.openclaw/openclaw.json.before-ssas-chat-20261006-221231`。
- 新增手動 API 程式 `tests/api_openclaw_chat.py`；依既有 username-only 測試規則，
  只在本機測試程序覆寫帳號身分，不改已部署 API 的驗證行為。
- 修正 OpenClaw 活動 workspace 的 `AGENTS.md`、`TOOLS.md`、`USER.md`、`IDENTITY.md`
  中錯誤的 RAG 路徑及 NDJSON 回應讀法；未更動 RAG 服務本身。
- 重啟 `openclaw-gateway.service` 與 `ssas-api.service`；未重啟或修改 RAG、Nginx、Worker。

### Code/data/service changes

修改 `backend/ssas_api/config.py`、`backend/ssas_api/main.py`、
`tests/test_chat_config.py`、`tests/README.md`，新增 `tests/api_openclaw_chat.py`，
並更新本 handoff。另只修改 OpenClaw workspace 的 RAG 使用指示檔。OpenClaw 私有設定
啟用 Chat Completions；API 程序以其服務使用者讀取該設定中的 Gateway token。未變更
PostgreSQL、migration、資料列、前端、Nginx 或 `qiguan-ragmain.service`。

### Verification evidence

OpenClaw `GET /v1/models` 以 Gateway token 回 HTTP 200，列出 `openclaw/default`；
Gateway `/health` 回 HTTP 200。手動 frontend-style API 程式經本機 FastAPI `/api/chat`
送出一則測試訊息，兩次皆回 HTTP 200、非空答案且保留 browser session，耗時約
2.8 秒（首次約 6.5 秒）。`tests/test_chat_config.py` 為 2 passed；四個修改/新增
Python 檔 `py_compile` 通過；`git diff --check` 通過。`ssas-api.service` 與
`openclaw-gateway.service` 均 active，API health 回 HTTP 200、database `ssas`。
另確認 RAG `/api/status`、`/api/chat` 為 404，實際 `/qiguan/api/status` 為 200；直接
呼叫正確 RAG chat path 回 NDJSON 200，檢索 5 chunks、context 2324 字元，但
`grounded=false`、`llm_error=ConnectionError`、無引用來源；`11434/api/tags` 亦無法
連線。這是「答案像純 LLM」仍未解決的原因。

### Known issues and risks

- OpenClaw 官方文件說明：使用 Gateway bearer token 的 Chat Completions 呼叫具有
  operator 權限；目前預設 `main` agent 設定為 `coding` tool profile，並非純檢索問答
  agent。SSAS 帳號可呼叫聊天頁時，模型可使用該 agent 實際允許的工具。若要供更多
  使用者使用，應先檢視並限制該 agent 的工具，或指定專用受限 agent。
- RAG 指示路徑已修正，但 RAG API 的檢索後生成目前依賴不可連線的 Ollama。若要讓
  OpenClaw 直接生成有引用的 RAG 答案，需修改 FastAPI `/api/chat`：先呼叫 RAG、取出
  NDJSON 最終事件的 `llm_context` 與候選來源，再將 context 交 OpenClaw；無檢索 context
  時不可退回純 LLM。此額外 backend 行為尚待使用者明確指定。
- 本次透過本機 FastAPI TestClient 驗證聊天路由到 OpenClaw；沒有以登入瀏覽器做視覺
  點擊檢查。使用者可重新載入頁面驗證實際登入態聊天。
- 系統 Python 缺少 FastAPI；測試需用 `/home/eric/anaconda3/envs/earth/bin/python`。

### Next ordered tasks

1. 等待使用者指定是否讓 FastAPI `/api/chat` 編排 RAG 檢索 context＋OpenClaw 生成；
   如核准，為此 API 增加 frontend-style 測試並驗證來源及 grounded 路徑。
2. 在擴大聊天頁使用者範圍前，決定是否改用具有最小工具權限、且保留 RAG 能力的
   專用 OpenClaw agent。
3. ai-system1 的 `running_space_mean_speed` 依賴部署、松山 Run 人工 QA、八項安全
   指標人工核對，以及 Site→報告生命周期測試計劃，仍沿用先前交接順序。

### Restrictions for the next session

本次授權涵蓋 AI-SSAS FastAPI 聊天轉接至 `127.0.0.1:18789`、啟用 Chat Completions
及修正 OpenClaw workspace 的 RAG endpoint 指示。不要修改 `frontend/src`、
`frontend/public`、`frontend/dist`、RAG 服務原始碼或其 `9001` 設定，除非使用者另行
明確指定。不要變更 OpenClaw `main` agent 工具政策。Gateway token 不得輸出或寫入
repository/筆記。

## Daily record — 2026-10-06（Project 圖卡顯示建立時間）

### Status

Project 圖卡現在顯示影片 Artifact 的資料庫建立時間，標示為「建立時間」，大螢幕
改為四欄排列；縮圖維持 16:9，隨卡片寬度縮放。這個時間用於辨認近期重複上傳，
不宣稱是精確的上傳完成時間。使用者明確指示此項前臺卡片修改。

### Previous-day carry-over

2026-10-05 已完成 Traffic 運行空間速度整合，並完成松山路 Project 的完整分析
與報表發布；該 Run 狀態為 `qa_required`，仍待人工 QA。Site→Project→Calibration
到報告的自動測試計劃已記錄但尚未實作。ai-system1 尚未部署
`running_space_mean_speed` 依賴，遠端重跑待處理；八項安全指標仍待逐項人工核對。

### Today's objective

在 Project 圖卡加入每支來源影片的近似建立時間，讓使用者能區分同一檔案的多次
上傳，並調整寬螢幕圖卡排列密度。使用既有 API 欄位，不新增上傳時間 API 或資料庫欄位。

### Completed work

- `SiteProjectsTab` 以影片 Artifact 的 `created_at` 顯示本地化日期與時間。
- 依使用者後續指示移除該頁的時間「約」字樣、Project/Calibration 說明句，並隱藏
  該頁分析卡片中的 `pipeline_audit` 階段標籤；完整階段統計仍保留。
- 依使用者指示將大螢幕卡片網格由三欄調整為四欄；縮圖的 16:9 比例沿用原設定，
  因網格欄寬而同步縮放。
- 上傳成功後重新讀取既有 `project-videos` API，以資料庫 `created_at` 更新新圖卡；
  上傳期間則先以瀏覽器開始選檔的時間作近似值。
- 確認後端已回傳 `video.created_at`；此欄位是在影片接收及媒體處理後新增 Artifact
  時產生，因此是近似上傳時間，不是精確的傳輸結束時間。未新增查重、拒絕或合併
  行為。

### Code/data/service changes

修改 `frontend/src/components/sites/SiteProjectsTab.jsx` 顯示時間並於上傳完成時同步
資料庫時間；執行 `npm run build` 更新本機 `frontend/dist`，讓 Nginx 靜態前端可載入
新資產。未修改 backend、資料庫、API 或服務設定；未部署至 ai-system1。此項前臺
修改依使用者針對 Project 圖卡的明確指示進行。

### Verification evidence

對照 `GET /api/sites/{site_id}/project-videos` 查詢，確認回傳 `video.created_at`；
確認 `storage.artifact.created_at` 使用資料庫 `DEFAULT now()`。`npm run lint` 通過，
`npm run build` 成功；建置輸出原有 caniuse-lite 過舊及大型 JS chunk 警告。未執行
測試或瀏覽器端視覺檢查。

### Known issues and risks

- `created_at` 是 Artifact 建立時間，位於上傳傳輸、`ffprobe` 和縮圖處理之後；不等於
  精確的上傳開始或結束時間。
- 同一影片仍可重複建立 Project；卡片時間僅協助辨識，不會限制重複上傳。
- 既有工作目錄另有未提交的分析程式、測試、migration 與文件變更，本次未修改或
  清理它們。

### Next ordered tasks

1. 使用者重新載入本機頁面確認圖卡時間格式和位置。
2. 若要讓 ai-system1 顯示此變更，依遠端部署流程另行發布前端資產。
3. 若要實際阻止或詢問重複影片，另行決定 checksum 查重及使用者可否仍另建 Project
   的行為；本次沒有實作。

### Restrictions for the next session

本次明確授權涵蓋 Project 圖卡時間顯示、同頁指定文案移除、寬螢幕四欄版面及其
本機建置資產。除非
使用者另行明確指示，不得據此擴大前臺修改範圍或修改後端重複上傳行為。遠端部署仍
待指示；保留原有未提交變更。

## Daily record — 2026-10-05（Site 到分析報告自動化測試計劃）

### Status

已建立一份獨立的 Site→Project→Calibration→Analysis→Report 自動化測試計劃：
`docs/end_to_end_automated_test_plan.md`。本次只完成測試計劃與交接筆記，
沒有實作測試程式、執行測試、建立測試資料或部署。

### Previous-day carry-over

本機正式 Traffic pipeline 已接入通用運行空間平均速度，松山路 Project 的
完整分析已產生 22.768 km/h 結果並發布 HTML/DOCX/PDF 報告；新 Run 為
`qa_required`，仍待人工 QA。現有 `tests/api_project_analysis_report.py`
可以由既有 Project 跑完整分析至報告，但不涵蓋 Site 建立、影片上傳及
Calibration Worker，因此完整生命周期自動測試仍待實作。ai-system1 尚未
部署這次的運行空間算法依賴；遠端 `running_space_mean_speed` 缺檔錯誤待
使用者上傳依賴後再重跑。八項安全指標的數值仍未逐項人工核對。

### Today's objective

設計單一、可審閱的自動化測試計劃，涵蓋建立地點、上傳影片、Calibration、
`track_oc.py`、`verify.py`、後續分析及報告發布，並把工作狀態記入本 handoff。

### Completed work

- 新增 `docs/end_to_end_automated_test_plan.md`，定義 pytest 與人工啟動之
  live mutation 測試邊界、隔離資料環境、各階段 API/worker/assertions、失敗
  證據、報告一致性檢查和分階段實作順序。
- 明確記錄現有 API 完整分析測試只從既有 Project 開始；Site、upload、
  Calibration Worker 到報告的單一 lifecycle 測試目前尚不存在。
- 測試計劃遵循現有規則：執行時提供使用者、目標及 fixture，不硬編碼真實
  Site/Project/ID/path；live mutation 不納入 pytest，不以 rollback、還原或
  自動重試隱藏失敗；不自動刪除測試資料。

### Code/data/service changes

新增 `docs/end_to_end_automated_test_plan.md` 並更新本 handoff。未修改程式、
測試程式、前端、資料庫、HLS 權限或 systemd service；未連線 ai-system1。

### Verification evidence

只檢閱現有 `tests/README.md`、Project 分析 API 測試、Analysis Job 與
Calibration validation 測試作為計劃依據。沒有執行 pytest 或 live API 測試，
沒有建立 Site、Project、Run 或 Calibration job。

### Known issues and risks

- 計劃尚未實作；完整 Site→upload→Calibration→tracking→report live 測試尚未
  可一鍵執行。
- 端到端分析需 YOLO/model、Calibration fixture 及 Workers，耗時且會寫入資料；
  必須先有專用本機測試 workspace/database/data root。
- 前台「Calibration 設定後不可修改」規則不屬於本次測試計劃的後端實作；若要
  自動驗證 UI 限制，需另行授權前端/browser 測試工作。

### Next ordered tasks

1. 先建立或指定隔離的 local test workspace、帳號、影片 fixture 與 Calibration
   fixture；確認 API、Calibration Worker、analysis Worker 共用該測試目標。
2. 依計劃先補離線 unit/API contract tests，再做 Calibration Worker integration
   test。
3. 最後實作 opt-in `tests/api_site_to_report.py`；以專用測試 Site 執行一次，
   驗證 Report artifacts 與 Traffic API 一致後再考慮其他 deployment。

### Restrictions for the next session

本次只要求設計和記錄計劃，不等同授權新增測試程式、執行 live mutation、建立
Site/Run、清理測試資料或部署至 ai-system1。遵守 backend-only，除非使用者另行
明確授權，勿修改 `frontend/src`、`frontend/public` 或 `frontend/dist`。使用隔離
測試目標和執行時參數；不得使用世賢路已刪除複本或其他真實案例作為預設。

## Daily record — 2026-10-05（正式分析接入運行空間速度與完整 Project 驗證）

### Status

正式 `traffic_analysis.py` 已接入通用 pooled 運行空間平均速度計算；摘要寫入 `speed_mps`、`running_speed_mps` 與詳細 `running_space_mean_speed`，有效交通量、有效軌跡旅行時間和有自由流基準時的平均延誤也改用同一個有效軌跡母體。Report template 現在說明有效交通量並呈現正確速度母體。本機聚焦測試 20 passed。使用者要求的松山路 `songshan13.mp4` 完整分析至報表已由 durable Worker 成功完成，新 Run `16896604-5dc0-4bfb-ad0c-8ae0f1713dcf` 已成為 Project current Run，Run 狀態 `qa_required`，報表 HTML/DOCX/PDF 已發布且由 API 驗證。

### Previous-day carry-over

2026-10-04 已建立無 Site 專屬常數的 `running_space_mean_speed.py` 通用算法和手動重算工具；算法需要保存的行駛方向、正物理時間 XY 軌跡、道路長度及六項停走／取樣參數，以合格軌跡 pooled RUN 路程除以 RUN 時間計算速度，並對同一有效軌跡母體計算部分觀測旅行時間與可用時平均延誤。手動重算可預覽或原位更新 current Traffic row。當時仍未接上正式完整分析 Pipeline，因此前端正式 API／報表仍會讀舊 Traffic 摘要。昨日已依使用者指示完成本機服務使用 PostgreSQL `postgres` 的切換和 `ssas_api` grants 撤銷；地圖 key 載入仍待使用者頁面確認。現在不再選用使用者已刪除的「世賢路一段複本」。

### Today's objective

把通用運行空間平均速度及有效軌跡指標接入正式 Traffic pipeline、既有 Traffic API 摘要與報表，再以一個仍存在且來源影片／軌跡齊備的 Site Project 從正式完整分析 API 跑到報表驗證。只改 backend、tests 和文件；不改 `track_oc.py`、`verify.py`、前端或資料庫 schema。

### Completed work

- `traffic_analysis.py` 讀取已保存 `tracking.carlist.direction`，依 `flag>0` 的物理時間 XY 軌跡呼叫通用算法；Run 道路長度優先用已存 `verify.aerial_height_meters`，新 Run 尚無該欄時用同一校正範圍的 `aerial_grid_height * grid_meters`。W/G 沿用每 Run 有效物理取樣間隔中位數的 3 倍／1.5 倍；其餘四項停走閾值沿用 Traffic 參數。
- Traffic current 摘要的主速度現在是 pooled RUN XY 距離／RUN 時間；有效交通量、有效軌跡首末觀測旅行時間、有效軌跡方向性速度及有自由流速度時的平均延誤也使用已核准的四分之一道路推進母體。逐車 `vehicle_operation_summary` 對應欄位由同一次計算產生。正式計數線穿越數維持獨立。
- 報表摘要／結論已改成區分正式計數線交通量、有效交通量和有效軌跡運行速度母體；不再把速度描述成完整入口出口旅次平均。
- 新增手動 API 程式 `tests/api_traffic_analysis.py` 與完整耐久工作驗證程式 `tests/api_project_analysis_report.py`。後者按 Site 名稱與來源影片檔名由 API 選 Project，排入唯一一次 full analysis，能以既有 job ID 接續檢查，完成後比對速度並查核 HTML/DOCX/PDF 報表 Artifact。
- 完整驗證目標為仍存在的「臺北市松山路一段」Project `songshan13-564d4060`／`songshan13.mp4`。使用者已刪除的世賢路複本未作為目標。新 Run 由 API 排入並經 durable Worker 完成 22 個 stage；Run 目前為 Project current Run，Analysis Job succeeded；沒有直接在 HTTP request 跑長分析，也未重啟／部署服務。

### Code/data/service changes

修改 `aerialdata/traffic_analysis.py`、`aerialdata/report_template_20260908.py`、`tests/test_traffic_analysis.py`、`tests/README.md`、`docs/traffic-running-space-mean-speed-algorithm.md` 與本交接筆記。新增 `tests/api_traffic_analysis.py`、`tests/api_project_analysis_report.py`。未變更前端、migration、schema、服務設定或資料庫 ACL。完整 Project API 測試建立一個新 Processing Run 和 Analysis Job；本機資料庫已有該新 Run 的分析結果及報表 Artifact，且新 Run 已成為 Project current。

### Verification evidence

`py_compile` 對 Traffic、Report template 及新增 API 程式通過；`pytest tests/test_running_space_mean_speed.py tests/test_traffic_analysis.py tests/test_traffic_routes.py -q` 為 20 passed；`git diff --check` 通過。完整 API test 的站點／檔名解析唯一，API queue 回 202；22 個 pipeline stages 全部 succeeded，Report artifacts 包含 HTML/DOCX/PDF，Project `current_run_id` 指向新 Run、pending_run 為 NULL、analysis_stale=false。API `GET /api/runs/{run_id}/traffic-analysis` 回 200，`GET /api/runs/{run_id}/artifacts` 及 HTML 下載回 200；HTML 含 API 的運行空間速度文字。Traffic 結果 version 固定 1：pooled method，22.768135626 km/h（6.324482118 m/s），444 條有效交通量軌跡，436 條有 RUN 時間並寫入逐車摘要；旅行時間平均 26.703487925 秒。自由流速度未設定，因此延誤仍 NULL、availability=false。API 測試 JSON 記錄 job succeeded、Run qa_required、報表檔已發布。安全八項分析階段亦全部 succeeded；未做 TTC 因子數值人工復核。API／analysis Worker 服務 active。

### Known issues and risks

- 分析 job 已完成並切換 Project current Run。Traffic 有效數值存在；延誤沒有自由流基準所以正確為 NULL。使用者仍需依正常流程人工 QA 此 `qa_required` Run。
- API／Report 驗證通過但沒有重啟 API 或部署程式；Worker 在 canonical source tree 執行後續 stage，API route 直接讀取已發布摘要。
- Report 的歷史時間區間資料表目前仍由既有區間分析器產生；本次總體摘要、方向別速度與報告摘要／結論已改用新的 pooled 結果。檢視最終報表時需確認區間圖不會被誤讀為本次總體速度。
- 已知前端把 null 數值轉成 0 的呈現問題需要前端修改；目前專案 backend-only 禁止仍有效，本次不碰前端。有效軌跡有資料並分類出 RUN 時，正式摘要會提供非 NULL pooled speed。

### Next ordered tasks

1. 由使用者對新 `qa_required` Run 執行人工 QA，並查看新報告；如回報結果錯誤，依該具體項目先檢查證據再修。
2. 本次尚未做 TTC 八項因子的數值人工復核，不要將 pipeline succeeded 當作指標數值已驗證。
3. 若之後使用者要前端修正 null/0 呈現，先依專案規則取得針對該 frontend source 的明確解除限制指示。

### Restrictions for the next session

不要選用或復活「世賢路一段複本」。分析工作已排入且正在執行，不要重複 POST 建立第二個 Run；用既有 `analysis_job_id` 接續檢查。只可由 durable worker 執行長分析。保持 backend-only：禁止修改 `frontend/src`、`frontend/public`、`frontend/dist`。不要改 `track_oc.py`、`verify.py`、資料庫 schema、服務設定或權限。正式完整 Traffic 結果仍按每 Processing Run current-state 覆蓋，不新增算法版本。

## Daily record — 2026-10-05（API 資料庫角色與 ssas_api grants 撤銷）

### Status

本機 API、分析 Worker、校正 Worker 已改用 PostgreSQL `postgres` 角色連線。資料庫中授予 `ssas_api` 的直接資料庫、schema、relation、欄位、sequence 與函式 ACL 已撤銷；新增並套用 migration 052，避免完整 migration 流程再次留下這些直接 grants。三個服務均 active，API health 回 200。

### Previous-day carry-over

2026-10-04 完成通用運行空間平均速度、有效交通量、有效軌跡旅行時間與延誤的手動重算流程整理及相關實作；本機 current Traffic 結果曾有新算法值，之後只移除算法版本標記，保留結果數值。ai-system1 的 Calibration Worker 已安裝並運行；API 及頁面問題逐項修復。Maps key 已由本機 API 設定讀取，但仍待登入態 `/api/config/maps` 和瀏覽器重新載入確認。此前 `ssas_api` 缺少部分讀取權限的問題已由使用者明確要求改採 `postgres` 連線，本次完成本機切換。

### Today's objective

讓本機服務依使用者指定以 PostgreSQL `postgres` 角色存取資料庫，撤銷 `ssas_api` 的直接 grants，並保留可重現的 migration 狀態。

### Completed work

- 唯讀檢查發現本機 API、分析 Worker、校正 Worker 共用 `/etc/ssas/ssas-api.env`；三者原先各自以 `ssas_api` 建立連線。
- 在不輸出或記錄秘密的情況下，只替換既有環境檔的資料庫連線角色與憑證，保留檔案 owner/mode；依序重啟三個服務。資料庫連線目錄確認服務連線均為 `postgres`。
- 逐 schema 撤銷 `ssas_api` 對 `analysis`、`audit`、`core`、`iam`、`public`、`review`、`storage`、`tracking` 的資料表／檢視表直接 grants；逐項撤銷 11 張表的欄位 UPDATE、8 個 sequence 權限、7 個 schema grants、`core.delete_site_owned_data(uuid)` EXECUTE，以及 `ssas` database CONNECT。
- 新增並套用 `migrations/052_remove_ssas_api_grants.sql`。舊 migration 保留歷史內容；052 在其後撤銷 `ssas_api` 的直接 grants，並明確不更動 `PUBLIC` ACL。
- 不修改 API 原始碼、資料列、schema 定義、前端或分析結果。

### Code/data/service changes

新增 `migrations/052_remove_ssas_api_grants.sql`；更新本交接筆記。資料庫只變更 `ssas_api` 的直接 ACL，沒有改動資料列或 schema。更新 `/etc/ssas/ssas-api.env` 的資料庫連線，並重啟 `ssas-api.service`、`ssas-analysis-worker.service`、`ssas-calibration-worker.service`。設定秘密沒有寫入 repository 或筆記。

### Verification evidence

套用 migration 052 成功完成 transaction。全庫目錄查核 `ssas_api` 的 database、schema、relation、column、function、default ACL 與 object ownership 計數全為 0；目前資料庫連線以 `postgres` 為角色。API health 回 HTTP 200，資料庫為 `ssas`；三個服務均為 active。沒有執行測試套件，因本次是服務環境及 ACL 調整，使用 health、service state 與 PostgreSQL catalog 核對。

### Known issues and risks

- `ssas_api` 角色本身仍保留 LOGIN 屬性；PostgreSQL `PUBLIC` 共用權限未撤銷，因此可能仍有由 `PUBLIC` 繼承的連線或函式執行權限。這不是授予 `ssas_api` 的直接 ACL。本次沒有改動其他資料庫使用者共用的 `PUBLIC` 權限。
- 舊 migration 004–051 仍保留當時的 `GRANT ... TO ssas_api` 歷史語句；migration 052 必須在這些 migration 之後執行。之後新增 migration 不應再授權 `ssas_api`。
- 三個本機服務現在以高權限 `postgres` 連線，符合使用者指定，但程式或 SQL 錯誤可直接影響整個資料庫。

### Next ordered tasks

1. 後續新增資料庫 migration 時，保留 `ssas_api` 不得重新取得直接資料庫物件 grants 的原則。
2. 若需要停用 `ssas_api` 登入或移除 PostgreSQL `PUBLIC` 預設權限，先明確界定其他使用者／資料庫的影響；本次未做這些全域或角色屬性變更。
3. 請使用者重新載入地圖頁面，確認登入態 Maps 設定與顯示。

### Restrictions for the next session

本機服務使用 `/etc/ssas/ssas-api.env` 的 `postgres` 連線；不得輸出、複製或記錄該檔秘密。不得將 `ssas_api` grants 加回；不得修改歷史 migration 004–051。保留 PUBLIC ACL 未變更，除非使用者另行指定具體範圍。

## Daily record — 2026-10-05（ai-system1 Google Maps 設定載入）

### Status

使用者同意在 ai-system1 使用伺服器既有 Google Maps key。檢查確認 key 已在 `/var/www/ssas/.env/pmo.json`，`www-data` 可透過 API 設定讀取函式取得非空值；該檔修改時間晚於 API 原程序啟動時間，因此沒有重寫或搬移秘密，只重啟 `ssas-api.service` 讓程序重新載入。服務 active，health endpoint 回 200。尚未取得登入態測試 `/api/config/maps` 的 HTTP 200；請使用者重新載入地圖頁面確認。復核後依使用者要求移除本機 Traffic 輸出與 current row 中的 methodology、speed-methodology、analysis schema 版本標記及方法名稱尾碼；保留資料表 current-row `version=1`，速度 22.7681 km/h 與逐車結果不變，未重新計算。重算程式與原分析輸出之後也不再寫入這些算法/參數版本標記。未修改 ai-system1 的分析資料。資料表沒有 updated_at，且 PostgreSQL `track_commit_timestamp=off`，不能確認最初寫入本機 current row 的時間或執行者。

### Previous-day carry-over

ai-system1 的 API 已使用 earth Conda runtime。使用者回報 Google Maps 顯示「API key 尚未設定」；API 設定支援 `SSAS_GOOGLE_MAPS_API_KEY` 或預設 `/var/www/ssas/.env/pmo.json` 的 `GOOGLE_MAPS_API_KEY`。伺服器已存在 key，但檔案比當時 API 程序更新，需在不輸出 key 的前提下確認讀取並重新載入。

### Today's objective

以伺服器既有 key 修復 Google Maps 設定未載入，避免輸出或複製 key，並驗證 API 服務恢復。

### Completed work

- 確認 API 使用 `/etc/ssas/ssas-api.env`，其中沒有直接 Maps key，也未覆寫 `SSAS_PMO_CONFIG`；程式預設讀取 `/var/www/ssas/.env/pmo.json`。
- 僅檢查 key 是否存在，不輸出 key 值。該 JSON 設定檔存在且含非空 `GOOGLE_MAPS_API_KEY`；以 `www-data` 執行 API 設定解析函式也確認可讀到非空值。
- 比對檔案與服務時間：設定檔更新於 2026-10-04 23:58 CST，API 舊程序則在 23:36 CST 啟動。未修改任何設定檔，只重啟 `ssas-api.service` 以載入既有設定。
- 依使用者要求，將手動重算實際採用的運行空間平均速度、有效交通量、有效軌跡旅行時間與延誤算法整理至 `docs/traffic-running-space-mean-speed-algorithm.md`。改以目前核心與重算 CLI 的實際行為為準，清除原文件中已過時、仍把已實作事項寫成提案的說明；明確區分有效交通量與正式計數線交通量，記下預設參數、公式、current 結果原位覆蓋與已知限制。

### Code/data/service changes

只重啟 ai-system1 的 `ssas-api.service`。本機另更新 `docs/traffic-running-space-mean-speed-algorithm.md` 與本交接筆記；沒有改算法程式、分析資料庫、前端、key、環境檔或其他服務。任何筆記均未記錄秘密值。

### Verification evidence

重啟後 `ssas-api.service` 為 active/running；`GET http://127.0.0.1:8000/api/health` 回 `HTTP 200`、database `ssas`。API 設定解析函式在 `www-data` 身份下回報 key configured=true，沒有輸出 key。未以登入態呼叫 `/api/config/maps`，地圖前端結果待使用者重新載入確認。運行空間算法文件已逐條對照目前計算核心與手動 CLI；`git diff --check` 通過，未執行測試（本次只整理文件）。

### Known issues and risks

設定端點需要登入，當前沒有可用的登入態 HTTP session 供本次端到端測試。若重新載入後仍顯示未設定，應檢查實際前端請求所連 API 主機和該 API 的設定路徑；不得把 key 放入前端原始碼、建置產物或日誌。

### Next ordered tasks

1. 請使用者重新載入地圖頁面；確認錯誤提示消失及地圖載入。
2. 若仍失敗，使用瀏覽器對應的 API host 與登入態檢查 `/api/config/maps` 回應狀態，再依日誌定位；勿輸出回應中的 key。

### Restrictions for the next session

Maps key 是秘密，不能輸出、複製到聊天/原始碼/交接筆記或前端。現有 key 位於伺服器安全設定；本次只重啟 API，未更改設定。後續地圖修正仍遵守 backend-only 規則，不改 `frontend/src` 或 `frontend/dist`，除非使用者另行明確解除限制。

## Daily record — 2026-10-04（ai-system1 校正 Worker 部署）

### Status

`ai-system1`（118.163.207.42）的 `ssas-calibration-worker.service` 已安裝、enabled 且 active/running。初次啟動使用 API DSN 時，Worker 因資料庫角色無法使用 `core` schema 而失敗。依使用者指定，已為此服務單獨設定 PostgreSQL `postgres` DSN，密碼存於 root-only 環境檔；重啟後服務穩定運行，最近日誌沒有錯誤。登入 API 502 已透過 earth Conda runtime 修復。儀表板 `/api/sites` 曾因 `ssas_api` 缺少 core/storage/iam 權限而 500；依使用者同意，migration 004、005 和 `iam.workspace_member` SELECT grant 已套用。以 API 的 `ssas_api` DSN 執行相同 site-summary SQL 成功。地點校正與 project-results 500 經日誌確認分別缺少 `core.calibration_job` 與 `core.analysis_job` 的 SELECT；依使用者明確同意，已授予 `ssas_api` 這兩表的 SELECT，並以該角色成功執行兩表讀取查詢。尚待使用者重新載入頁面確認端到端請求。

### Previous-day carry-over

遠端 `/var/www/ssas` 已有校正 Worker 程式、服務範本及 earth Conda 執行環境；缺少的是 systemd unit。遠端 API 與 analysis Worker 使用既有環境檔，本次未讀取或輸出其中的秘密。服務範本執行時需填入 runtime user/group/home，並使用既有 `eric` 帳號及 `/home/eric` 路徑。

### Today's objective

在 `ai-system1` 安裝並啟用校正 Worker，確認 systemd 能載入服務及 Worker 能讀取其工作佇列。

### Completed work

- 透過 SSH 登入 `ai-system1`，確認目標主機、程式路徑、Conda Python 與服務範本存在。
- 將範本中的 runtime placeholders 渲染為遠端 `eric` 帳號及 `/home/eric`，並通過 `systemd-analyze verify`。
- 安裝 `/etc/systemd/system/ssas-calibration-worker.service`，執行 `daemon-reload`，並 enable。
- 曾啟動 Worker；API DSN 回報 `permission denied for schema core`。依使用者指定的 DB 身份建立 `/etc/ssas/ssas-calibration-worker.env`，權限為 `0600 root:root`，並加上 systemd drop-in 引用該環境檔；使用此 DSN 重啟後 Worker active/running。
- 登入 502 的原因是 API 每次啟動都 SIGSEGV。API venv Python 匯入 `_ctypes` 時報 `undefined symbol: _PyErr_SetLocaleString`，而 earth Python 可成功匯入相同 API 模組。經使用者明確同意，在遠端新增 `/etc/systemd/system/ssas-api.service.d/10-earth-runtime.conf`，只覆寫 API ExecStart 為 earth Python 的 `-m uvicorn`，重啟 API。

### Code/data/service changes

只在遠端 `ai-system1` 安裝 calibration Worker systemd unit、enable，新增此服務專用的 root-only PostgreSQL DSN 環境檔與 systemd drop-in；另依使用者明確同意，新增 API earth-runtime systemd drop-in 並重啟 API。依使用者同意，套用 migration 004、005、授予 `iam.workspace_member` SELECT，並授予 `ssas_api` 對 `core.calibration_job`、`core.analysis_job` 的 SELECT；沒有修改這兩表資料或授予寫入權限。未修改應用程式碼、analysis Worker 或 frontend。遠端 repository 原有未追蹤 `package-lock.json` 保留未動。秘密值不記入筆記。

### Verification evidence

遠端 `systemd-analyze verify ssas-api.service` 通過，只有與本次 unit 無關的 AnyDesk `/var/run` 路徑警告。Calibration Worker 顯示 active/running、enabled，執行 earth Conda Python；其 DSN 檔確認為 `0600 root:root`，最近日誌無資料庫權限錯誤。API 顯示 active/running、`ExecMainStatus=0`；`GET http://127.0.0.1:8000/api/health` 回 200，`GET /api/auth/providers` 回 200；以本機 Nginx HTTPS 轉發的 `/api/health` 也回 200。API 新日誌顯示兩個 Uvicorn worker startup complete。未用真實帳號密碼執行登入 POST。

### Known issues and risks

Worker 目前使用使用者指定的 PostgreSQL `postgres` 帳號；啟動後未觀察到新的 calibration job claim，因此本次只驗證服務和資料庫輪詢啟動，尚未端到端處理實際校正工作。API venv 的 `_ctypes` 符號錯誤已透過 earth runtime drop-in 修復；API health、auth providers 均回 200，使用者已成功登入。依使用者先後同意，已執行 `004_sites_api.sql` 和 `005_calibration_reference_upload.sql`，並授予 `ssas_api` 對 `iam.workspace_member` 的 SELECT。確認 core、storage、iam site-summary 權限為 true；以 API 設定中的 `ssas_api` DSN 執行 `SITE_SUMMARY_SQL` 成功（測試 UUID 無 membership，回傳 0 rows，重點為 SQL 和所有 relation ACL 通過）。對 `core.calibration_job`、`core.analysis_job` 僅授予 SELECT 後，`has_table_privilege` 顯示兩者 SELECT=true；以 `ssas_api` 執行兩表 `SELECT count(*)` 均成功。沒有授予 INSERT/UPDATE，也沒有修改表資料。Migration 006 含非冪等 CREATE TABLE，因此沒有重跑整份 migration；只執行使用者核准的精確 GRANT。頁面端到端確認待使用者重新載入。

### Next ordered tasks

1. 請使用者重新載入地點校正與 project-results 頁面確認 500 是否排除；若仍失敗，讀取新 API 日誌定位下一個缺少的 relation 權限或錯誤。
2. 後續觀察 `ssas-calibration-worker.service` 正常輪詢；有使用者提交的 calibration job 時，核對 claim/heartbeat 與輸出發布。

### Restrictions for the next session

遠端 Worker 與 API 目前皆 enabled 且 active。Worker 專用密碼環境檔保持 `0600 root:root`，不得讀出或記錄密碼。API earth-runtime 使用 systemd drop-in `/etc/systemd/system/ssas-api.service.d/10-earth-runtime.conf`。Migration 004/005 與 `iam.workspace_member`、`core.calibration_job`、`core.analysis_job` SELECT grants 已依使用者明確同意套用；後兩表不得因此擴大為寫入權限。不要重啟 API 或 analysis Worker 來處理 calibration Worker。

## Daily record — 2026-10-04（通用運行空間平均速度開始實作）

### Status

使用者澄清目標是通用「運行空間平均速度」算法，不是世賢路專案修補，
並明確授權開始修改。已新增可配置的純計算核心，且交通分析讀取母體
改成已合併 `flag > 0`。依使用者最新澄清，手動重算工具也更新 current
Traffic 結果的有效交通量、同母體有效軌跡旅行時間與可用時的平均延誤；
前端來源只改相關標籤/欄位。當時紀錄無法確認套用；2026-10-05 唯讀復核
已在本機 current Traffic row 找到新算法結果，詳見本日復核註記。完整入口到出口
旅行時間與首末有效物理觀測跨度分開；延誤需 Run 明確自由流速度。

### Previous-day carry-over

先前留下的設計筆記把本次算法綁定世賢路案例，並記錄完整入口/出口速度
因無完整穿越而缺值、參數及人工影片核對尚未完成。本次依使用者澄清，將
算法範圍改為可由各 Run 明確配置的通用功能；世賢路與松山路只用於唯讀
盤點，沒有沿用舊 Run ID 當程式預設。`docs/traffic-running-space-mean-speed-algorithm.md`
已補上目前實作與未完成項。原有未提交交接內容和未追蹤算法文件均予保留。

### Today's objective

完成通用運行空間平均速度手動重算流程，依有效軌跡母體計算交通量與時間指標。
不修改 `track_oc.py`、`verify.py` 或無關分析程式；前端只改使用者要求的
交通指標呈現來源，不建置、不部署。

### Completed work

- 新增 `aerialdata/running_space_mean_speed.py`：要求呼叫端提供六項參數，
  對物理時間上的 XY 位置作局部線性速度估計，分段處理大觀測間隔，以停走
  確認狀態機區分 RUN/STOP/UNKNOWN，依方向 Y 淨推進至少四分之一整段路長
  篩選軌跡，並按 RUN XY 路程總和 / RUN 秒數總和計算 km/h。
- `aerialdata/traffic_analysis.py` 讀取母體條件由 `flag>=0` 改為 `flag>0`。
- 新增 `tests/test_running_space_mean_speed.py`，涵蓋參數缺漏、兩車 pooled
  速度 24 km/h、斜向路徑 10 m、四分之一邊界及長間隔列未知。
- 新增手動執行的 `tests/recalculate_running_space_mean_speed.py`：以 `--user`、
  `--sitename`、`--projectname` 動態選取該 Project 最新 Run，無須輸入 Run ID。
  四項停走預設為 0.8 m/s、3.0 s、1.5 m/s、2.0 s；W 預設為有效物理取樣
  間隔中位數的 3 倍，G 為 1.5 倍。預設只預覽；`--apply` 才更新該 Run 的
  traffic current v1 整體速度摘要及逐車運行速度欄位。
- 將算法專題文件改為通用 Site/影片/Run 範圍並更新實作狀態。
- 修正手動重算 CLI 將 `--user`、`--sitename`、`--projectname` 錯讀為不同
  Namespace 屬性的錯誤；三個參數現在正確傳入資料庫選取函式。
- 使用者執行 `--apply` 時，預設資料庫角色因缺少 UPDATE 權限而停止，未寫入。
  migration 034 已明確顯示 `ssas_api` 原本只獲 `analysis.traffic_analysis_run`
  的 SELECT 權限，本次未撤銷任何權限。程式的授權檢查已收窄至實際更新的
  車輛摘要 4 欄及 Traffic 結果 2 欄；唯讀查詢確認這 6 欄目前都沒有 UPDATE。
- 依使用者澄清，人工重算的資料庫連線應以 PostgreSQL `postgres` 維護帳號執行，
  不是沿用 `ssas_api`。程式現在重用 API 的 host/database 設定，但預設切換為
  `postgres`；密碼由 `.pgpass`、`PGPASSWORD` 或互動隱藏提示提供，不保存於程式。
- 使用者確認 direction=0 入口 LB-RB、出口 LT-RT，且 YOLO 不必恰好在兩線偵測；
  合併軌跡方向性 Y 進度至少達路長 1/4 即為有效交通量。旅行時間及平均延誤
  使用同一合格軌跡母體。延誤從 Run 已存自由流速度或明確 CLI 參數計算；未設定則 NULL。
- 重算工具 `--apply` 原位更新 current `version=1` Traffic 結果及逐車摘要，不新增版本。
  前端來源只將交通量標成「有效交通量」並呈現相同母體的時間指標；未改 `frontend/dist`，
  未 build/deploy。

### Code/data/service changes

修改/新增僅限 `aerialdata/running_space_mean_speed.py`、
`aerialdata/traffic_analysis.py`、`tests/test_running_space_mean_speed.py`、
`tests/recalculate_running_space_mean_speed.py`、`tests/README.md`、
`docs/traffic-running-space-mean-speed-algorithm.md`、
`frontend/src/components/sites/project/TrafficAnalysis.jsx` 和本交接筆記。
`track_oc.py`、`verify.py`、`full_analysis.py`、API、schema、`frontend/dist`、服務及部署均未更動。
當時紀錄未嘗試資料庫套用，但 2026-10-05 唯讀審計已發現本機 Traffic 結果有新算法欄位與逐車值；
故不能沿用原先「資料庫結果未更動」的結論。未使用或保存對話提供的密碼。

### Verification evidence

執行：
`/home/eric/anaconda3/envs/earth/bin/python -m pytest -q tests/test_running_space_mean_speed.py tests/test_traffic_analysis.py`
結果 18 passed。唯讀檢查目前兩個 `qa_required` Run 的 `processing_run.parameters`
沒有新算法參數；現有交通幾何的停走設定也未提供本算法完整六參數。舊結果
仍是既有 methodology v2，不能當作新算法輸出。新增重算程式通過 `py_compile`
及 `--help`，並用使用者提供的松山路參數執行唯讀預覽：匹配來源檔
`songshan13.mp4` / Project `songshan13-564d4060`，current Run
`8cc812a5-b91a-44d1-96b0-aa9d340e07c8`，457 輛合併車，444 輛符合資格，13 輛
排除； pooled 運行空間平均速度 22.7681356 km/h，使用取樣間隔中位數
0.2666865 秒、平滑窗 0.8000595 秒、最大觀測間隔 0.4000298 秒。預覽只讀，
首次預覽未寫 PostgreSQL。手動 CLI 首次回報 `AttributeError`；定位為
argparse 參數屬性名稱不一致並已修正。唯讀預覽通過，聚焦測試 18 passed。
之後使用者嘗試 `--apply`，在任何 UPDATE 前因當時連線角色為 `ssas_api` 而停止；
確認沒有寫入。新增有效時間/延誤的唯讀預覽曾以松山路 current Run 得到 444 條
有效軌跡、平均首末觀測跨度 26.7035 秒、P85 81.2194 秒；自由流速度為 NULL，
故延誤不可用。前一版運行速度預覽為 22.7681 km/h。這些預覽均未寫資料庫。
目前程式改以 `postgres` 預設連線，當時筆記記載尚未用該維護連線重跑套用；若沒有 `.pgpass`
或 `PGPASSWORD`，會於執行時隱藏提示密碼。完成本次程式修改後再執行手動 CLI
預覽，連線階段回報本機 API 資料庫設定不可讀；該次預覽本身沒有發出 SQL 寫入。
2026-10-05 唯讀復核曾在本機 current Traffic row 查到 methodology v3、運行空間平均速度
22.7681356 km/h、六項算法參數及 436 筆逐車 running_speed_mps；遠端 ai-system1 同一
Run 當時仍是 methodology v2 且沒有該速度。此證明原先「本機資料庫沒有更新」的結論不成立；
本機 row 無 updated_at，且 track_commit_timestamp 關閉，最初寫入時間及執行者無法確認。
之後依使用者「不要算法版本」指示，只移除本機 current Traffic summary/parameters 中的算法版本
標記，並把計算方法名稱改為不帶版本的描述；保留 `analysis.traffic_analysis_run.version=1`，
22.7681356 km/h 及 436 筆逐車速度未重算、未變更。復核與清理均未觸及 ai-system1 分析資料。

### Known issues and risks

- 新模組尚未接入 `build_analysis` 或分析 Worker；手動重算工具不更新 traffic
  interval summary，因此分時交通量仍沿用既有值。
- 六項參數的每 Run 儲存/傳入來源尚未完成；不得採用歷史候選值或新增預設。
- 目前松山路 Run 的 `free_flow_speed_kmh` 為 NULL，因此其平均延誤尚無法計算；
  不得恢復前端曾寫死的 50 km/h / 55 m。
- 新模組雖有解析測試，尚需核實品質欄位與實際影片中的停車、爬行、換道、
  起步及中斷片段。需要補齊分時/分方向彙總、pipeline audit 和可執行 API test。
- `flag>0` 改動影響現有 traffic 其他彙總母體，須在後續聚焦回歸中確認。
- 套用使用 `postgres` 維護帳號；驗證帳號連線前不要把密碼放入命令、原始碼、
  交接筆記或輸出。程式會優先使用 `.pgpass` / `PGPASSWORD`，否則互動提示輸入。

### Next ordered tasks

1. 檢視新計算核心的未知間隔、重複時間與品質失敗處理，補上解析測試。
2. 確認通用參數應存於 Run 的哪個既有可配置載體；若需新增 API 行為，維持
   backend-only 並新增符合 `tests/api_client.py` / `api_test_runtime.py` 規定的
   可執行 HTTP test 程式。
3. 用 `--user`、`--sitename`、`--projectname` 執行目前版本預覽，核對目標 Run、
   有效交通量、旅行時間與自由流基準；使用者已授權 `--apply`，再以 `postgres`
   維護連線原位更新 current 結果並讀回核對。
4. 若需正式分方向/分時結果，先補 interval 計算與一致性檢查，再接 Pipeline.audit；
   不跑追蹤、verify、kinematics 或安全分析。
5. 以人工核對片段確認參數適配，完成後記錄實際結果、參數、測試與限制。

### Restrictions for the next session

不修改 `track_oc.py`、`verify.py`、前端其他區域或與分析無關的程式；不得建置
或部署前端。不得硬編碼 Site、
Run、影片、ID、校正比例或新停走參數。保留 `flag > 0`、既有合併身份、物理時間
及原始錨點。未完成實資料 QA 與回寫前檢查，不重算/發布。絕不把密碼寫進
命令、程式、筆記或輸出。

## Daily record — 2026-10-02 (速度指標比較與定義澄清；本對話筆記)

### Status

使用者要求「做筆記」。本次只記錄討論，不代表同意更換主要指標、實作、重算或部署。
本對話先建議每車等權平均，經使用者引用 Gemini 比較 SMS/TMS 後，修正為：
若評估指定路段的通行效率與壅塞，包含停等的空間平均旅行速度較符合目的。
這是本對話的建議，並未取代下方另一份已記錄的「有效觀測軌跡運行速度」待審算法；
下一次實作前須明確區分完整路段旅行速度與部分觀測軌跡運行速度。

### Previous-day carry-over

先前完成產品型錄與 120 秒示範影片；本站刪除問題的 UUID 與校正來源 Artifact
依賴順序已由既有紀錄記載修復。世賢路目前速度 0、急加速 938、急減速 0 的
合理性問題仍待處理。既有診斷指出速度母體因無完整參考線通行而為空，NULL 被
前端轉成 0；加速度量值被當成有正負號的縱向加速度，且衍生量異常值仍被納入。
下方已有觀測軌跡、連續性、平滑與停等狀態機的算法提案，尚非已完成實作。

### Today's objective

釐清「平均車速」「空間平均速度」「平均運行速度」的物理意義，以及先前回答的修正。

### Completed work

1. 空間平均旅行速度：在明確路段、方向與分析期間內，以相同通行母體的總行駛距離
   除以總旅行時間；包含停等。對相同長度的完整通行，等於路段長度除以平均旅行時間。
2. 平均運行速度：扣除停等，描述移動期間速度。不能僅因英文 SMS 就推論必須扣停等。
   如採下方觀測軌跡算法，RUN 距離與 RUN 時間必須配對；不能把未知間隔當停車或運行。
3. 每車等權平均：先算每車有效觀測距離／對應時間，再取算術平均。
   這不自動等於定點量測通過車輛瞬時速度的 TMS，先前回答應避免混稱。
4. Gemini 的相同 1 公里、50 與 100 km/h 例子：算術平均 75 km/h；
   空間平均 2/(1/50+1/100)=66.67 km/h，計算正確。
   合理性來自符合路段旅行時間，而非數字較低就較科學。
5. 本對話建議：若目的為路段整體通行效率，主要呈現「路段平均旅行速度
   （空間平均，含停等）」，輔助呈現「平均運行速度（不含停等）」。使用者尚未
   指示採納或實作；另一筆記保留運行速度名稱與部分軌跡算法的討論須一併核對。
6. q=k*v 須使用一致空間、時間與母體的流量、密度及速度；不能將扣除停等的
   運行速度直接代入包含停等車輛的整體密度，或混用不同方向／路段的觀測母體。

### Code/data/service changes

只新增本筆記。未修改前後端、資料庫、設定、服務、分析結果、型錄或影片。

### Verification evidence

本次討論查閱 FHWA 官方資料：
- https://www.fhwa.dot.gov/ohim/tvtw/natmec/00020.pdf
- https://www.fhwa.dot.gov/ohim/handbook/chap1.pdf
手冊區分包含停等的旅行速度與排除停止延滯的運行速度；無停等時兩者相同。
本筆記未執行程式測試、重算或新增現場量測。

### Known issues and risks

「平均車速」未附定義容易混淆每車等權、定點時間平均與距離／時間加權。
部分觀測軌跡統計不能直接宣稱是完整指定路段的旅行速度。無效／遺失時間不是停等。
目前顯示 0 的缺值問題與指標選擇是不同問題；無有效母體應回傳缺值與原因，
真正有效觀測到零位移且時間為正，才可按所選定義判定為實測零速度。
938／0 的加減速問題仍未修復。

### Next ordered tasks

1. 續作時核對本比較筆記與下方觀測軌跡算法，確認使用者最終要呈現的主要指標、
   母體、路段／方向範圍，以及是否包含停等；不可把助手建議當作使用者批准。
2. 取得相應實作指示後，按已確認定義處理計算、缺值與結果說明。
3. 加減速正負號與異常值處理另依使用者明確指示進行。

### Restrictions for the next session

保留目前停止實作／先討論的狀態。本次「做筆記」只授權文件紀錄。
遵守既有 backend-only、前端修改須特定新指示、禁止未批准硬編碼與
現行結果交易式替換規則；不得據此自行改門檻、重算、改服務或發布。


## Daily record — 2026-10-02（工作日結束：運行速度算法、回歸檢查與明日交接）

### Status

依使用者後續指示，完整算法已獨立整理至
[運行空間平均速度算法與驗證規格](traffic-running-space-mean-speed-algorithm.md)。
**後續算法修訂以該文件為入口；下方詳記保留為當時的歷史快照，不另行維護第二套算法。**
本次只新增專題文件與交接連結，計算程式、資料與服務均未改動。

**今天只完成筆記；使用者指示「明天再做」。停止計算程式修改、重算與部署，
不設定自動執行。明日恢復本次世賢路運行速度修正時，以本節為接手入口。**

本節整併今天多輪算法討論，取代先前置頂的英文算法草稿。更下方的歷史記錄
用於查證，不得用舊候選參數或舊結論覆蓋本節的狀態。筆記不是驗證證據：
下一次工作必須先把規則轉成獨立可核對的測試，再修改程式。

同一本筆記另新增「速度指標比較與定義澄清；本對話筆記」一節，記錄另一段
討論建議含停等的旅行速度作主要指標，但該節也註明使用者尚未指示採納。
保留該節原文；不得將它的未採納建議當成本次「保留運行空間平均速度」
決定已被撤銷。本次仍須區分運行速度與旅行速度，恢復時核對使用者當前
指示，不能只憑頁頂位置選擇算法。


目前沒有完成運行速度修正、停走狀態機、回歸檢查或新的 traffic API 測試程式。
今天只修改 docs/CODEX_HANDOFF.md。先前試寫的校正邊界 helper 已全部撤回，
計算 source 沒有保留那段未完成的修改。今天未寫入計算結果、修改 schema、
改動服務、前臺或影片資料。

**使用者已明確決定：**

| 項目 | 決定 |
|---|---|
| 後續車輛識別 | 使用已合併的 flag；運行計算母體為 flag > 0 |
| YOLO ID | 不再用於分車、重新合併或觸發停走狀態切換 |
| direction=0 | 入口 LBE–RBE，出口 LTE–RTE；Y 遞減 |
| direction=1 | 入口 LTE–RTE，出口 LBE–RBE；Y 遞增 |
| 有效軌跡規則 | 合併後的縱向 Y 推進小於整段路長 1/4，為 flag=-1 |
| 部分軌跡 | 可能偵測時已在入口內、消失時還沒到出口；不能因此排除 |
| 主指標名稱 | 保留「運行空間平均速度」 |
| 影片差異 | 格距、實際觀測間隔、影像誤差與參數不能用單一影片數值代替 |
| 硬編碼 | 新增硬編碼需使用者同意；地點、影片、ID、尺度與選定影格不作共用預設 |
| 今日範圍 | 詳細整理筆記，明日再恢復工作 |

**仍屬提案、不是已驗證或已部署的部分：**
使用平滑 XY 路徑計算換車道距離；同一停走狀態機；未知時間的處理；
行駛區間距離與時間相配的主公式；平滑算法選擇；最終六項參數；
人工核對資料與回歸阻擋條件。實作時不得把助手的提案誤寫為使用者已核定數值。

### Previous-day carry-over

前一段開發處理 Site DELETE：migration 050 修正 UUID/text 比較，
migration 051 修正校正 dataset 仍引用 Project/Run Artifact 的刪除順序。
40 項聚焦測試與含校正依賴的實際 API/SQL 測試通過。這些測試完成不代表
交通分析結果合理；本次不重做刪除、不新增還原或重試機制。

本日查閱「嘉義市世賢路一段」的 ShixianRoadSection.mp4，發現：
198 個有效合併車輛被完整入口/出口穿越條件全部排除，運行速度在資料庫是
NULL，前臺將 NULL 轉成 0；另有急加速 938、急減速 0，原因涉及加速度
幅值被當作帶正負號的縱向加速度，以及 outlier 仍標 derivative_valid。
使用者要求先處理運行速度，後來停止實作改為討論；今天結束時只整理筆記。

使用者指出原先曾約 21 km/h、現在顯示 0，認為反覆修改造成退步。
已確認目前 0 的資料/顯示鏈，但尚未確認使用者所指 21 對應的影片、
Run、來源與公式。歷史筆記有不同資料的 21.62 km/h 每車算術平均，
也有約 20.0758 km/h 運行空間平均；不能直接當同一個結果比較。
先追溯來源，不能以「重新算到 21」作驗收目標。

### Today's objective

形成明日可執行的交接：固定決策與未定事項、列出精確修改範圍、
把算法分解為可驗證步驟、記錄數據證據與實際缺口，
安排先建立參考答案、再修改、最後回寫與 API 核對的次序。

### Completed work

**一、目前確認的錯誤鏈**

1. traffic_analysis.load_samples 讀取合併 flag 的 physical-time 觀測。
2. build_analysis 卻把完整 entry->exit 穿越當作速度計算的必要條件。
3. 此 Site 沒有 observation-window entry/exit 設定；即使使用校正邊界，
   現有觀測也沒有同時抵達兩端的完整軌跡。
4. reference_distance、travel_time 為 NULL，全部被記為
   incomplete_reference_traversal；速度母體為零，彙總速度為 NULL。
5. 前臺 TrafficAnalysis.jsx 的 Number(null) 轉成 0，顯示 0 km/h。
6. full_analysis.Pipeline.audit 主要檢查階段完成、安全指標方法及檔案，
   沒有攔住交通計算母體清空；所以 stage succeeded 不代表速度合理。

因此先修正「部分有效軌跡的計算母體與距離/時間」，不是先調門檻企圖
把速度調回 21。前臺 NULL 顯示也是已確認問題，但屬另外的前臺修改範圍。

**二、算法輸入、方向與有效性**

- 先經現有驗證/合併取得 flag；本次運行計算只使用 flag > 0。
  不重跑 YOLO、不以 raw_track_id 分車、不自行重寫合併結果。
- 使用每筆 physical_time_seconds、校正後 bottom_center_x_m/y_m、
  persisted direction，以及同一 flag 的觀測/插補/品質來源。
  原始 bottom_center 保留；平滑位置是計算衍生資料，不改原始 lineage。
- 道路入口出口使用上表。direction=0 的有序 Y 推進是
  startY-endY；direction=1 是 endY-startY。可信首末位置的取法沿用
  現有驗證政策，不另外用逐幀 abs(deltaY) 把抖動累加成覆蓋距離。
- Y 推進 < L/4 為無效；等於 L/4 可通過。X 變換車道不代替 Y 覆蓋。
  此次讀取已算好的 flag；不能因速度樣本品質差就順便重新賦值 flag。
- 校正程式 geocord 將上邊映成 y=0，下邊映成 (height-1)*grid_meters。
  現有 verify 的路長卻使用 height*grid_meters，差一格。
  這是明確記錄的共享規則差異，不在本次偷偷修改 verify 或重新篩車。
- 缺少實際入口/出口穿越時間時，完整道路旅行時間仍未知。
  實際觀測跨度不是完整入口到出口時間，不能把兩者放在同名欄位而不說明。
  不推算首次偵測之前或最後偵測之後的路程/時間。

**三、每支影片的參數與品質核對**

下表只是歷史比較組，不是全站/全影片的設定：

| 參數符號 | 意義 | 使用者原始候選 | 助手放寬提案 | 現在狀態 |
|---|---|---:|---:|---|
| v_stop | 停止速度上限 | 0.3 m/s | 0.8 m/s | 最終值未核定 |
| tau_stop | 停止確認持續時間 | 1 s | 2 s | 最終值未核定 |
| v_resume | 起步速度下限 | 0.5 m/s | 1.5 m/s | 最終值未核定 |
| tau_resume | 起步確認持續時間 | 0.5 s | 1 s | 最終值未核定 |
| W | 平滑時間窗 | 0.5 s | 1 s | 方法/最終值未核定 |
| G | 相鄰可信觀測容許間隔 | 0.2 s | 此影片暫保留 0.2 s | 不可當各影片固定值 |

參數基本約束是 v_stop < v_resume，持續時間、時間窗與 G 為正值；
時間單位為物理秒，速度單位 m/s。最後顯示 km/h 才乘 3.6。

每支影片先讀自己的 calibration、physical time basis 和當次觀測時間。
量測正常有效 dt 的分布及可信靜止/爬行片段的平滑後速度，才評估參數。
格距只代表座標解析度，不代表實際定位誤差；FPS 也不代替真實有效 dt。

特別的退步風險：
- 0.03 m、18 FPS 只屬目前已查的世賢路例子；一格原始幀間變動約
  0.54 m/s 是量綱示例，不是各影片的誤差上限或門檻推導。
- 歷史 songshan13 筆記記載 3.75 FPS。名義幀間隔約 0.267 s；
  如果把 G=0.2 s 寫死，可能連正常相鄰觀測也全部當成中斷，再次造成
  沒有可計算區間。仍要讀物理時間戳，不能只用名義 FPS 作最後判斷。
- G 不適應正常採樣時，先報告配置不適用，不能輸出一份「成功但全部
  未知」的結果，也不能悄悄自動加大 G 而跨越實際遮擋。
- 速度門檻提高會把部分爬行納入停滯；確認時間延長會漏掉短停止；
  平滑窗加長會改變邊界時刻；G 變大是允許更多區間內估算。
  四種作用須分開驗證，不能一口氣調大後宣稱全部更正確。
- 維持相同交通指標的物理意義；記錄每支影片的配置與定義。
  不單憑影像噪聲無限制提高「停止」門檻。

如何傳入/保存每影片參數尚需查核。現有 CLI、Run/job metadata、結果 parameters
與 API 的 current observation-window 參數必須一致。既有 window 是
Site/Calibration 範圍，不等於每影片設定。若現有載體不足，需要先報告
新增 API/schema 的具體需求，不能在這五個程式之外默默擴大範圍。

**四、連續觀測區間**

每個 flag 按物理時間及影格來源排序，要求有限座標與嚴格遞增的時間。
缺值、互相衝突的重複資料、品質失敗或不可靠跳點，記錄原因。

- 相鄰可信觀測的 dt > G：在最後可信時間結束舊片段，間隙標未知；
  下一筆可信觀測建立新片段。
- 相鄰 dt <= G：在已核定的短間隔近似條件下，使用同一區間的線性插值；
  不能跨品質失敗或缺值繼續積分。
- 已有插補點仍須保留來源。插補不能把原本超過 G 的缺資料間隙掩飾
  為連續的實測。這是同一 flag 內的品質核對，不用 YOLO ID 重分車。
- 不可靠區間不自動計入 STOP 或 RUN；未知距離是不知道，不是已知零。
- 未知原因分開記錄：真正缺資料、座標/估速品質失敗、或初始停走狀態
  尚未能確認，不能全部籠統稱為遮擋。

**五、平滑與停走狀態機提案**

平滑 W 用秒，不固定成七點或某個 FPS 的樣本數。提案是：
在同一連續片段、[t-W/2,t+W/2] 內，對 X(t)、Y(t) 做局部線性擬合，
使用擬合位置與斜率 vx、vy，速度大小 v=sqrt(vx^2+vy^2)。
這尚未人工驗證，也不是已同意改寫共享 physical_kinematics 的算法。
邊界只用可觀測資料，標記截短窗；不能在缺資料外補觀測或平移時間戳。
不同平滑方法需與參考片段比較後選定，不在 source 中默換。

每個連續片段使用同一個 FSM 產生狀態及全部停走統計：

| 已確認狀態 | 候選條件 | 確認結果 |
|---|---|---|
| RUN | v <= v_stop 持續 tau_stop | STOP，回溯到低速候選起點 |
| STOP | v >= v_resume 持續 tau_resume | RUN，停止終點回溯到起步候選起點 |
| RUN/STOP | v_stop < v < v_resume | 維持原已確認狀態 |
| RUN/STOP | 候選條件中斷、未達持續時間 | 取消候選，維持原狀態 |

- 持續時間使用 t_now-t_candidate_start，不使用樣本數乘固定幀間隔。
- 候選須持續滿足自身門檻；中間帶會取消候選，但不推翻已確認狀態。
- 成功確認後回填候選區間；停止不是從「確認時刻」才開始。
- 短暫低速未確認時仍維持 RUN；短暫起步未確認時仍維持 STOP。
  這是停走狀態的操作定義，不宣称 STOP 的每一時刻物理速度完全為零。
- 擬採初始 UNKNOWN：達停止/起步確認後，回填對應候選起點。
  中間帶初始狀態尚無歷史，維持未定，不偷偷假設已停或已走。
  此初始政策也要測試：長時間爬行可能無法确認，須明列原因/覆蓋率。
- 片段結束或中斷時，未確認候選不得補足持續時間；已有狀態按上述
  原則保留到最後有效觀測，下一片段重置候選與狀態。
- 停止起點回溯到真正低速候選起點，只有第一筆就是該候選時才回溯
  到第一筆。首次觀測已停的確認事件，標記停止起點不完整。
- 已確認 STOP 到影片結束/消失，只計到最後有效時間，標記終點不完整。
  起點/終點不完整只限縮可觀測時間，不加上看不到的部分。
- 每個已確認 STOP 片段記一次，完整/不完整片段數分開報告。
  中斷兩側的兩個停止片段不能宣稱是兩次真實開始停車，也不能自動合併。
- stop-go 只計同一連續片段內已確認 STOP->RUN；停止後沒有確認起步，
  不計 stop-go。事件數、停止秒數、運行秒數不得再各自用不同算法算。
- 單憑速度或持續時長，不判斷紅燈、壅塞、路邊停車等原因。
  現行 300 s 長停留自動視為非交通並排除的規則與這一點有衝突，
  明日要報告並處理定義，不能無說明地照搬或偷偷刪除。

**六、XY 路程與時間配對**

先完成 FSM 的回填，再切分時間區間；不在每分鐘開始時重置狀態。

在可信、連續片段內，平滑相鄰位置的路徑增量為：
delta_d = hypot(x[k+1]-x[k], y[k+1]-y[k])。
逐段累加才能保留斜向換車道與曲線路程。整條軌跡首末直線距離會漏掉
中間行駛；Y 淨推進也不能直接代替這個距離。

需要分割狀態/分時邊界時，只在可信短間隔內對位置與時間線性分割。
停止抖動不是實際路程；不得新設未核定的距離死區，把所有低速移動抹掉。

對每個 flag 定義：
- T_span：首次到末次可定位觀測的物理時間跨度。
- T_run：最終分類 RUN 的區間時間。
- T_stop：最終分類 STOP 的區間時間。
- T_unknown：上述跨度內無法使用/無法確認的時間。
- D_run：與 T_run 完全相同區間的可信 XY 路程。
- D_stop：STOP 區間內清理後的可信移動路程，獨立保存供爬行/品質核對。
- D_known：D_run+D_stop；未知區間沒有估計路程。

必須成立 T_span=T_run+T_stop+T_unknown（以浮點計算容差檢查）。
不能直接 T_run=T_span-T_stop，否則未知又被當成行駛。
D_run 也不能包括 T_unknown 的跨段直線或停止抖動。

**七、擬採公式與口徑變更須說明**

擬採主公式（km/h）：
V_running = 3.6 * sum(D_run_i) / sum(T_run_i)。

這是有效觀測軌跡的行駛期間聚合速度。名稱按使用者要求保留，
说明需指出只代表可用的 RUN 區間；不是每車速度算術平均，也不是完整
道路入口到出口速度。此公式與原来的整段 reference_distance/running_time
不完全同一口徑；明日要先對照歷史來源與參考答案，不可以當作單純
重構而靜默改定義。先前「總路程/運行時間」的 shorthand 已改為距離/
時間取相同 RUN 區間，這是本日提案的明確化，尚未實作驗證。

另可核對含停止的有效觀測旅行速度：
V_observed_travel = 3.6 * sum(D_known_i) / sum(T_run_i+T_stop_i)。
未知區間兩邊都排除，須附覆蓋率；不能標為已完整觀測的道路旅行速度。
STOP 中若有可信低速爬行，D_stop 可以非零，所以兩個公式的分子不一定相同。

全體、方向、車種與分時結果都先加總距離/時間再相除。
跨時間桶時分配路程與秒數，不平均各桶平均速度。
全體與各方向/各桶需使用同樣的資格和區間規則。

沒有有效母體/分母為零 -> NULL，加 unavailable reason；
不是「速度測得為零」。可信區間實際距離為零、分母為正的零速度，
是另一種合法情況，不能一律攔住零。

**八、明日預計修改範圍（今天都未修改）**

| 程式 | 目的 |
|---|---|
| aerialdata/traffic_analysis.py | flag/部分軌跡母體、時間與 XY 距離、統一停走、未知區間、分組分時、回寫前驗證與必要讀回核對 |
| aerialdata/full_analysis.py | 既有 Pipeline.audit 加入交通數值與母體稽核，不以階段完成替代合理性檢查 |
| tests/test_traffic_analysis.py | 獨立解析答案及人工核對樣本的計算回歸 |
| tests/test_full_analysis.py | 故意給錯誤交通結果，驗證流程會攔住 |
| tests/api_traffic_analysis.py（新增，目前不存在） | username + 地點/專案選取的現有 API 請求與資料庫結果核對 |

測試參考輸入/答案放 tests/ 下，為明確測試資料，不作 runtime 預設。
配套更新 tests/README.md 和本筆記。不要提前建立無驗證的實作。

目前預計沿用 backend/ssas_api/traffic_routes.py 的回傳格式。它現在以
current observation-window 判定 stop_configuration，再與 result parameters 比較。
若新參數來源不是 window，可能仍將停止顯示為未設定；實作前必須查清楚。
發現需要 API/schema 調整就報告具體影響，取得該變更方向，不為了完成
五檔計畫假裝 API 已相容，也不擅自擴大到前臺或共享 safety/kinematics。

**九、將筆記變成能攔住退步的測試**

先有獨立的輸入與預期答案，再讓新舊程式跑同一份資料。不得用受測程式
產生自己的正確答案，不因測試失敗就同步改答案讓它通過。

解析案例是測試值，不是實際 Site/影片的固定設定：

| 案例 | 必須核對的答案/行為 |
|---|---|
| 100 m，運行 10 s，無停止 | 36 km/h |
| 兩車各 100 m，運行 10/20 s | 聚合 24 km/h；不是算術平均 27 |
| 兩車 100/50 m，運行 10/20 s | 聚合 18 km/h；不能套等距離調和平均 |
| 局部路徑 (5,5)->(8,9)->(5,13) | 路徑長 10 m、Y 推進 8 m；不是首末距離 8 m |
| 部分軌跡已達 L/4，未經兩端線 | 可納入觀測速度；完整道路旅行時間仍未知 |
| Y 推進 L/4 以下、等於及以上 | 嚴格遵守 <1/4 無效，邊界不搞反 |
| 10 s 低速開始、18 s 起步開始 | 確認後停止仍為 8 s，不用確認時刻相減 |
| 低速/起步未達候選持續時間 | 不產生未確認的停止/起步轉換 |
| 已停/已走時速度在中間帶 | 維持已確認狀態，不反覆切換 |
| 首次已停、末次仍停 | 累計可觀測部分，標不完整，不補時段 |
| dt>G 但表內填有插補 | 原始缺觀測段仍未知，不累加跨段路程 |
| D_run=100 m、T_run=20 s、T_stop=8 s、未知4 s | 主速度18 km/h；T_span=32 s，未知不可當運行 |
| 同一 flag 的不同 raw ID | 對停走狀態不產生身份切換效應 |
| 跨分鐘的同一次停止 | 先全軌跡定狀態，再分桶；事件不重算 |
| 無有效分母/合法零距離 | NULL 與真實 0 清楚區分 |
| 不同校正/物理採樣頻率 | 依各自輸入與設定核對，不寫死 .03 m、18 FPS 或 G=.2 s |

表中幾何、聚合與 FSM 的解析答案分別測試各層：幾何例的座標是已指定的
可信位置；FSM 的 10/18 秒是已知候選起點，不是聲稱經任意平滑後都恰好
在這兩秒轉換。端到端案例另核對平滑造成的位移/時刻偏差，不能把單層
答案直接套入完整流程，也不能讓完整流程替自己生成預期答案。

測試還要故意引入：全部 partial 被排除、m/s->km/h 忘乘 3.6、
dt 用錯媒體時鐘、停走時間使用兩套算法、未知間隙算成行駛、
或分時切割距離時間不一致。必須看到失敗，而不是只有正常例子通過。

回歸基準保存資料來源/簽章、算法定义、影片參數、每 flag 的 D/T/資格/
排除原因及總量。相同輸入/定義/參數應重現答案；任一項改變須列差異，
不能把不同條件的 21 與新結果直接當作程式退步比較，也不能忽視真退步。

真正回寫前，traffic_analysis 自己先验证母體、距離/時間與總量；
不能只等最後 Pipeline.audit，因為目前它在 traffic 已保存之後才執行。
已有可靠正距離、正運行時間的參考母體却得到 NULL/0，必須失敗。
空母體也必須有可核對的原因，不能將除零變成成功的 0 km/h。

沿用現有一次交易替換 current result、version=1；寫入後在同交易內核對
儲存總量。失敗由既有交易保留之前的 current result，不建立新備份、
歷史版本、重試或自製回存流程。

### Code/data/service changes

今天僅更新 docs/CODEX_HANDOFF.md 的最新交接節，整併前面草稿；
其他來源、測試、API、schema、服務、前臺與影片檔均未修改。
沒有執行 YOLO、重算交通結果、啟動 job 或進行部署。
新的 tests/api_traffic_analysis.py 尚不存在，下面的操作計畫不能當已完成。

### Verification evidence

以下是本日先前的唯讀查詢證據，明日必須重新由名稱解析當前目標，
不可把 ID 當固定值塞進程式：

| 項目 | 已查資料 |
|---|---|
| Site | 嘉義市世賢路一段 |
| 原始影片檔名 | ShixianRoadSection.mp4 |
| casename | site-c12f14f7 |
| Site ID | f5fd2b75-2ce3-4482-91db-d2a429e3c600 |
| Project ID | dd8c071a-9841-4e74-b113-6aae058bdbd6 |
| Current Run ID | 115bdb08-4b83-4e9d-9628-e9d47ad733a0 |
| Calibration ID | fabb34f2-a98f-4c90-a874-b686d5ed7ea8 |
| Physical kinematics ID | 6772f40a-40e2-4501-9934-0ad45fa65196 |
| Current traffic result ID | ac26cf2d-8a75-4bae-b03f-788db4140a34 |
| 道路型態 | road_section |
| 影像/校正 | 18 FPS、778x2424、grid=0.03 m |
| carlist | 55,576 筆；flag>0 共198車，direction=0 88車、direction=1 110車 |
| derivative_valid | 44,829 筆 |
| 速度母體 | complete=0、eligible=0；全部 incomplete_reference_traversal |
| 資料庫速度 | running/travel mean 和 space_mean 為 NULL |
| 校正邊界 | y=0..72.69 m；沒有任何有效 flag 同時觸及兩端 |
| 有效相鄰觀測 | 45,819 對，median/p95 dt 約0.0555607 s |
| derivative-valid 相鄰觀測 | 44,631 對，同樣 median/p95 |
| dt>0.2 s | 兩個母體均3個間隔；最大約0.944532 s |
| 加速度候選 | 938 急加速、0 急減速；儲存負加速度筆數0 |
| 異常樣本 | 21,490 個有效加速度超過既有10 m/s²；最大約472.9015 |
| 速度 outlier | 50 個有效樣本超過當次既有30 m/s 設定 |

唯讀定位到的現有入口：
- aerialdata/traffic_analysis.py：
  load_samples、build_analysis、stop_metrics、interval_exposure、
  running_time_seconds、aggregate_trip_speeds、save_analysis。
- aerialdata/full_analysis.py：Pipeline.traffic、Pipeline.audit；
  pipeline_audit 是 stage 名，沒有另一個 pipeline_audit.py 供修改。
- aerialdata/verify.py：road_segment_y_motion_metrics、vehicle_direction_codes；
  本次預計不改它們。
- aerialdata/physical_kinematics.py：現為七點局部二次擬合；
  公開共享量影響多個 consumer，不得以改 traffic 為理由一併替換。
- backend/ssas_api/traffic_routes.py：get_traffic_analysis；
  既有 stop_configuration 遮罩需要在參數設計時核對。
- tests/api_client.py、tests/api_test_runtime.py：現有 username-only 測試共用入口。

本次只查閱 source/既有紀錄與整理筆記，沒有聲稱新算法測試通過。
文檔修改檢查以 git diff --check 完成；沒有為文檔執行分析/服務測試。

### Known issues and risks

1. 最終停走參數與平滑方法尚未核定；不同影片須先驗證適配性。
2. 舊 21 km/h 的同片同 Run 來源還沒確認，不能當固定正確值；
   歷史21.62與20.0758的不同口徑也不能混用。
3. 擬採 XY/D_run 定義可能與歷史 reference-distance 公式不同，
   改定義需明示；不要將有意變更誤當普通重構。
4. 初始中間帶狀態、短候選、資料未知及截短平滑窗仍需人工/解析驗證；
   不完善的處理可能再產生空母體或漏算起末時間。
5. 已填的插補、flag>0、derivative_valid 都不等於每個速度樣本可信；
   但不得因為部分品質失敗就把已合併車重新分割身份。
6. 現有 threshold-based 停止秒數與 min-duration 事件不是同一個 FSM；
   現有長停止自動非交通排除也與討論中的原因不可推定不一致。
7. 前臺 NULL->0 確認存在，但禁止改前臺 source/public/dist；
   不用回傳字符串或造出數值來繞過顯示問題。
8. 加速度符號/outlier 是共享資料問題，另案處理，不能混入本次速度修正。
9. 僅 flag>0 且已達1/4路長的母體會漏掉靜止/短軌跡/未偵測車；
   結果不能稱所有道路使用者的壅塞程度。

### Next ordered tasks

**明日恢復後按順序執行，前一步未完成不能跳到回寫：**

1. 讀本節、AGENTS.md，查看 git status；來源基線先前為 8b635f2，
   明日自行確認當前 commit 和使用者的未提交變更，不覆蓋它們。
   向使用者簡述已確定/未定項，不把「昨天有筆記」當來源已驗證。
2. 唯讀從 Site 名稱與影片原檔名解析當前 Project/current Run/calibration。
   核對追蹤、物理時鐘、旗標、參數、速度及排除原因；記錄 baseline。
   若已換 Run/資料，先說明，不能使用上表舊 ID 當 fallback。
3. 追溯使用者所說約21的來源；確認同影片、Run、樣本、時基、distance/
   stop 定義。如證據不足，明說尚無可用基準，不自行假定正確或錯誤。
4. 先建立 tests/ 的獨立解析參考案例與預期答案，至少讓「有效 partial
   被完整穿越條件排光」的案例在舊行為下失敗。保存每 flag 的 D/T/
   狀態明細，不只留總速度。
5. 用明確選取的可信影片片段核對靜止、爬行、換車道、起步及中斷。
   檢查正常 dt 與 G、校正誤差與 W/速度門檻；先完成實作定義與參數來源。
   未定項可继续做不依賴它的測試/診斷，不能將助手候選值安裝成默認。
6. 在指定範圍內先改 traffic_analysis，再改既有 audit 與其測試。
   函數级检查與同輸入新舊對照同步進行；對照差異要能追到母體、D/T，
   不能看到結果不對就同時改多層。
7. 執行相關測試。例如從 /var/www/ssas 使用 earth Python：

   ```bash
   /home/eric/anaconda3/envs/earth/bin/python -m pytest -q tests/test_traffic_analysis.py tests/test_full_analysis.py tests/test_traffic_routes.py
   ```

   新增測試一併加入；此處是計畫，今天未執行。
   不以修改預期值、關掉測試或重跑直到剛好通過處理失敗。
8. 新建並驗證 tests/api_traffic_analysis.py，重用現有共用 client/runtime，
   接受 --user、--sitename、專案/原檔名輸入，從現有 API 選取 current Run；
   帳號不用登入/Cookie/sudo，不改部署認证、不寫固定 Site/Run/影片。
   CLI 的新專案參數名尚待實作時固定並記錄，今天沒有可執行的新程式。
9. 測試與人工QA通過、且使用者恢復指定實作範圍後，才在既有流程中
   計算/回寫指定當前 Run。保留計算前的檢查、交易內讀回和 current v1。
   長計算不塞 HTTP，若需 job 用原 durable queue；不新增 worker/queue。
10. 回寫後使用 API 測試核對資料庫與介面，以及方向/分時加總。
    如果既有報告引用舊交通結果，確認既有交通重算流程的 report/audit
    更新方式，不讓新 API 和舊報告混用；不要因此重跑 YOLO/安全計算。
11. 寫清楚更動、測試命令/結果、人工QA、母體、總距離/三種時間、
    實際新速度與剩餘問題，再更新本筆記。
    任一步未做就標未做；不能只寫「全部完成、合理」。
    若需服務變更，先依既有規定跑 healthcheck 等必要检查，才進行服務操作。

### Restrictions for the next session

- 今天已停止實作；「明天再做」不是自動排程，沒有自行啟動工作。
  明日使用者恢復後依此範圍承接，不反覆索取已授權例行步驟的確認。
  新 backend/API/schema/service 範圍或未同意硬編碼仍須具體方向。
- 本次運行速度修正的交接入口是本節，先區分 confirmed/proposal/evidence/unverified，
  不憑記憶、不挑歷史段落中方便的數字當規則。
- 先參考答案/適配檢查，再 source、再重算；不得跳過驗證重建結果。
- 保留既有合併 flag、原始校正 anchor、物理時間與來源；
  不改 YOLO、verify、共享 physical/safety consumer 來掩蓋速度問題。
- Backend-only；不改 frontend/src、frontend/public、frontend/dist，
  不 build 前臺。不使用 Base44 或舊開發樹。
- 不新增回存、重試、結果版本歷史或刪除機制；延用 current v1 與既有交易。
- 不把候選參數、此影片 .03/18、舊 UUID、21 km/h 写成共用 runtime default。
- 不在命令、筆記、source 或輸出中放秘密；API 測試重用配置而不打印憑證。
- 遵守 tests/ 可執行 API 程式規則，對下一個維護者交代實際完成程度。
- 本節不能保證沒有 bug；有用之處是给下一次工作可核對的依據和失敗條件，
  這些必須真正落成測試與回寫前檢查，才算完成防退步工作。

## Daily record — 2026-10-02 (Shixian traffic result reasonableness diagnosis)

### Status

The user requested examining 「嘉義市世賢路一段」 / ShixianRoadSection.mp4:
running space-mean speed displayed as 0 km/h, 938 hard-acceleration candidates,
and zero hard-braking candidates. Read-only inspection confirmed missing
entry/exit geometry, a magnitude-versus-signed acceleration publication bug,
and physical outliers still counted as valid derivatives. No calculation,
database result or frontend/source repair was performed in this diagnosis.

Follow-up: the user specified direction=0 entry LBE–RBE / exit LTE–RTE and
direction=1 the reverse, initially directing running space-mean-speed work.
They then explicitly said 「先停止，討論」. All implementation/recalculation
work is stopped. A just-added, unverified calibration-boundary helper was
fully removed; traffic_analysis.py has no remaining diff. No result/database
write, recalculation or service change occurred.

Discussion remains active, not implementation authorization. The user retained
running space-mean speed and explained that merged flag>0 trajectories are
often partial because YOLO does not observe boundary crossings. Proposed
correction: retain Y-progress quarter-road validity, distinguish longitudinal
progress from actual calibrated XY path distance for lane changes, and compute
distance/time on matching valid observed intervals. The user supplied candidate
stop rules for assessment: stop <=0.3 m/s for 1 s; resume >=0.5 m/s for 0.5 s;
0.5 s speed smoothing; valid-observation gap <=0.2 s; confirmed transition
times backdated to candidate starts, with hysteresis and censored track ends.
These are proposed validation settings, not implemented defaults or a claim
of validated accuracy. Unknown gaps must not silently become running time in
first-to-last duration minus stopped-time arithmetic. Ordinary travel space-
mean speed includes stops; running speed excludes them and must be named
clearly. No frontend-scope exception was granted.

### Previous-day carry-over

Site deletion UUID and calibration-dataset/source-Artifact ordering fixes were
deployed through migrations 050/051, with 40 focused checks and committed
calibration fixtures passing real deletion verification. The user then broadened
the quality concern to the whole SSAS process: local checks were insufficient,
and complete reference cases and upstream/downstream regression evidence are
needed. Existing no-hardcoding, backend-only, no-Base44 and single-current-result
rules remain. The earlier Site IDs/Run counts in deletion notes are historical:
the current inspected Site is a later record, and the current committed source
baseline was 8b635f2 (`1002 update`) with a clean worktree before this notebook
update. Do not silently reuse old case UUIDs or assumed directory names.

### Today's objective

Trace the three suspicious displayed values from the current Project/Run through
persisted observations, kinematics publication, traffic summaries and display
conversion, separating measured facts from proposed repair scope.

### Completed work

- Resolved the supplied Site/project through PostgreSQL and original video
  Artifact metadata. Current Site is f5fd2b75-2ce3-4482-91db-d2a429e3c600,
  casename site-c12f14f7; Project dd8c071a-9841-4e74-b113-6aae058bdbd6;
  current Run 115bdb08-4b83-4e9d-9628-e9d47ad733a0. Original filename is
  ShixianRoadSection.mp4. These are observed identifiers, never runtime defaults.
- Current traffic result ac26cf2d-8a75-4bae-b03f-788db4140a34 is succeeded/v1;
  its source physical kinematics is 6772f40a-40e2-4501-9934-0ad45fa65196.
  Processing Run is qa_required. All listed pipeline stages, including audit,
  are marked succeeded; that stage state does not establish result plausibility.
- Traffic geometry has no row for this Site. Calibration exists and is active
  with 778 x 2424 grid / 0.03 m grid spacing; road_type is road_section.
  Calibration presence and traffic entry/exit configuration are different facts.
- All 198 vehicle summaries have NULL travel time and reference distance,
  no entry/exit line IDs, eligibility false and incomplete_reference_traversal.
  Running/travel space-mean summaries are NULL/count 0, with availability false.
- Read frontend source only: TrafficAnalysis.jsx's kmh/number helpers call
  Number(null), producing 0 and displaying 0 km/h for the missing result.
  No frontend source/dist change was made; that display repair requires an
  explicit exception to the current frontend restriction.
- Physical calculation computes both magnitude and signed longitudinal
  acceleration, but its carlist UPDATE persists sample.acceleration_mps2
  (the magnitude). traffic_analysis.load_samples aliases that same scalar as
  longitudinal_acceleration_mps2. Thus the negative sign is lost before event
  detection. Vehicle-summary and conflict API consumers also interpret that
  scalar as longitudinal, so this is an upstream shared-data semantic issue.
- Outlier flags are appended during physical calculation without changing
  derivative_valid. The traffic loader uses that flag for acceleration_valid,
  allowing values beyond the configured physical bounds into candidate events.
- Follow-up inspected geocord's actual corner mapping: top y=0, bottom
  y=(height-1)*grid, so this calibration's exact border is 72.69 m, not
  height*grid=72.72 m. Valid tracks comprise 88 direction=0 and 110 direction=1;
  none spans both exact boundaries. Direction=0 endpoints range 23.16–72.63 m
  at the beginning and 0.03–44.01 m at the end; direction=1 endpoints range
  0–48.81 m at the beginning and 29.52–72.69 m at the end. Tracker discards
  detections outside the calibrated mask; invalid carlist rows are also inside.
  Do not interpret absent exact line crossings as proof these vehicles never
  traversed the real road. A quarter-length-valid observed trajectory and a
  fully observed boundary-to-boundary trip remain different populations.

### Code/data/service changes

Only this continuous notebook was updated. Inspected PostgreSQL with SELECT and
source files read-only; no new API request test, recalculation, worker Job,
deployment, source/auth/schema/service/frontend change or production data write.

### Verification evidence

- Run carlist: 55,576 observations; 198 verified vehicle flags; 44,829 valid
  derivative observations; negative stored acceleration count zero.
- Stored acceleration range: approximately 8.09e-15 to 472.901524 m/s².
  21,490 valid observations exceed the configured 10 m/s² magnitude limit;
  50 valid observations exceed configured 30 m/s speed limit. These checks
  describe the existing configuration, not proposed replacement thresholds.
- Consecutive valid speed pairs with positive dt <= 0.75 s: 44,630;
  decreasing 22,001; increasing 22,525. Decreasing sampled speed demonstrates
  the stored positive-only acceleration cannot describe signed speed change;
  it does not independently certify every noisy sample as real deceleration.
- Persisted hard-acceleration events: 938 involving 197 distinct vehicles,
  peak range 6.662141 to 472.901524 m/s²; hard-braking event rows: zero.
  Event count is episode count, not the number of continuously accelerating
  vehicles; zero hard-braking candidates does not by itself mean no deceleration.
- Traffic speed population: complete trips 0, eligible trips 0, all 198 excluded.
  Sample-exposure mean speed is 5.314764 m/s (~19.13 km/h), a diagnostic sample
  average and not a substitute for the missing complete-trip space-mean speed.
- Stop-rule assessment: video FPS=18, duration=600.055556 s. Positive-flag
  adjacent observations: 45,819 pairs, median/p95 dt approximately 0.0555607 s;
  derivative-valid pairs: 44,631, same median/p95. Both populations have three
  dt>0.2 s gaps, maximum 0.944532 s. Thus the proposed 0.2 s continuity rule
  does not reject normal sampling in this case. At grid=0.03 m, a one-grid
  frame-to-frame coordinate shift corresponds to about 0.54 m/s; smoothing
  and manually labeled stationary/crawling/start/occlusion QA remain essential.
  Current stop_metrics/interval_exposure accumulate threshold-based stopped
  seconds separately from minimum-duration episodes; they do not implement
  the proposed single hysteresis state machine or unknown-gap accounting.

### Known issues and risks

Current traffic acceleration/braking counts cannot be interpreted as trustworthy
driving behavior. Correcting only the sign cannot resolve the large valid
outlier population. Missing entry/exit geometry prevents complete travel-time
calculation; assigning an arbitrary road length or replacing the missing metric
with a different average would hide the missing calculation population.
Frontend null-to-zero conversion is a separately confirmed presentation bug.
Do not infer that every other safety metric is wrong; assess the consumers of
the shared acceleration scalar before changing its semantics or republishing.

### Next ordered tasks

1. Report concrete backend repair scope and obtain specific direction: define
   canonical signed longitudinal acceleration, fix publication/readers, and
   establish which existing outlier/continuity evidence disqualifies a sample
   from acceleration/braking event detection. Do not tune thresholds for counts.
2. Resolve travel-time entry/exit geometry using approved authoritative
   calibration/window rules, preserving direction=0 LB-RB -> LT-RT and
   direction=1 LT-RT -> LB-RB. Valid quarter-length trajectories and complete
   reference traversals are separate populations; do not fabricate crossings.
3. Before deployment, add analytic constant-speed/acceleration/deceleration and
   stop/outlier tests through publication/read-back/event detection, plus
   complete/incomplete journeys. Recalculate the specifically directed current
   Run and compare distributions and manually verifiable tracks.
4. For NULL display, require explicit frontend-scope direction before changing
   the converter; retain numeric/null API types rather than returning a string
   or fabricated zero as a backend workaround.

### Restrictions for the next session

This turn authorized examination, not a new backend/frontend repair. Follow
specific backend change-control and frontend prohibition. No hardcoded case
defaults, invented travel geometry, silent threshold changes, secret output or
unrequested recalculation. Preserve current results until an authorized,
validated current-state replacement is published. All observations above refer
to the explicitly resolved current Run, not historical Shixian/songshan data.
The later running-speed instruction was interrupted by the user's explicit
stop for discussion; do not resume edits or recalculation until directed.
Discuss the speed population and observed-distance/time definition first.

## Daily record — 2026-10-02 (Site DELETE calibration Artifact order repaired)

### Status

The user reported frontend DELETE 500 for 「嘉義市世賢路一段」 and directed
repairing the calibration/Artifact deletion order with a populated test Site.
Confirmed the actual FK failure in the deployed API log and applied migration
051. Calibration datasets and their grid cells are now deleted before any
Run/Project deletion can cascade to their source Artifacts. A real local API
test with this dependency returned 204/empty in 0.014696 s, then 404 and list
absence; all seeded child rows were removed. No DELETE was sent to the original
嘉義 Site by the agent. It still exists after the interrupted turn resumed.

### Previous-day carry-over

Migration 050 corrected four UUID-to-text review-task comparisons, and an
empty API fixture plus a populated UUID/review/carlist database test passed.
Those fixtures omitted calibration datasets referencing source Artifacts, so
they did not cover this subsequently reported failure. The username-only CLI
runs in earth as the normal user without login, sudo or a production auth
bypass. Earlier inspection had two original Sites; this turn's actual database
baseline contains only the 嘉義 Site. Do not repeat the older two-Site state as
current or attribute the intervening Site removal to this agent's tests.
The user's no-Trash/restore/no-retry policy and rejection of a new deletion
queue/Worker remain in force, but those separately identified implementation
issues were not part of the narrowly approved UUID repair. Existing authorized
analysis/hardcoding work and unrelated source changes remain preserved.

### Today's objective

Repair the confirmed source-Artifact dependency order and verify it through
both the normal local API request flow and committed PostgreSQL fixtures,
including other-Site isolation.

### Completed work

- API service log at 20:07:24 identifies
  `aerialdata_dataset_source_artifact_id_fkey`: an Artifact was still referenced
  by a calibration dataset during `DELETE FROM core.project`. Project deletion
  cascades to its Artifacts; the old function cleared the dataset afterward.
- Moved the existing Site-scoped dataset DELETE before Run/Project deletion in
  migration 045 and added migration 051 for the installed database. Dataset
  ownership remains Calibration -> Camera -> Site. Grid cells cascade from
  their dataset. No FK, column type, schema or permission was loosened.
- Applied migration 051 with BEGIN / CREATE FUNCTION / COMMIT. The installed
  function retains postgres ownership, SECURITY DEFINER and ssas_api EXECUTE.
  No service restart or frontend/API payload/status change was needed.
- Added `--with-calibration` to the existing API test program, only with
  `--create-site`. The new test helper commits Calibration, Project, Run,
  source Artifact, dataset and one grid cell for the API-created random Site.
  It creates no media files or worker Jobs and verifies every seeded row is
  absent after the normal name-selection/detail/DELETE/postcondition flow.
- Extended the PostgreSQL regression with both Run-owned and Project-only
  source Artifacts, referencing datasets and grid cells. It verifies full
  target cleanup, the other Site's intact dependency chain and original Site
  preservation before deleting the separate isolation fixture once.
- Updated tests/README.md and this notebook. Resumed after the user interruption
  without reapplying the migration, rerunning deletion or restarting services.

### Code/data/service changes

Updated migration 045's dataset DELETE placement; added
`migrations/051_fix_site_delete_calibration_artifact_order.sql` and
`tests/api_site_calibration_fixture.py`. Updated `tests/api_delete_site.py`,
its offline tests, `tests/site_delete_review_uuid.sql` and tests/README.md.
Migration 050 remains the recorded UUID-only repair. The existing activation
script replays corrected migration 045, so future activation retains both fixes.
Production API/analysis/authentication source, workers, service/deployment
configuration, frontend and shared database data were not changed. Three new
fixture Sites were actually deleted; no existing Site or media was selected.

### Verification evidence

- Focused offline API runtime/program/deletion tests: 40 passed in 0.28 s.
  Added coverage of fixture targeting, post-DELETE verification, failed DELETE
  without retry or fixture verification, and rejection of fixture seeding for
  an existing target.
- Actual command using `--create-site --with-calibration`: POST 201, list/detail
  200, DELETE 204/empty in 0.014696 s, detail 404, list absence and
  `calibration_fixture_removed=true`; exit code 0. Normal-user execution,
  no login/Cookie/sudo inside the test program and no DELETE retry.
- Actual PostgreSQL regression: PASS for UUID review cleanup, calibration/
  source-Artifact cleanup, carlist cascade, other-Site isolation and fixture
  cleanup. Fixtures were committed before deletion; no test rollback was used.
- Installed function checks confirm the dataset DELETE precedes both Run and
  Project deletion and owner/security/execute permissions remain unchanged.
- Live Site baseline/final state: original 嘉義 Site remains with one Project.
  User reported its case and HLS directories still present after the failure;
  this repair/test turn did not move or delete either original directory.
- `git diff --check` passed. Existing Starlette/httpx deprecation warning was
  not suppressed or treated as the FK failure.

### Known issues and risks

The 15 ms measurement is for a small committed fixture, not a large Site/media
deletion. TestClient verifies real route/database behavior with local test
identity, not Nginx or the production login flow. Physical media deletion was
not exercised because fixtures create no files. Existing Trash/restore,
filesystem isolation and calibration worker cancellation defects remain
outside this repair; do not claim permanent media removal is now implemented.

### Next ordered tasks

1. The user can repeat the intended frontend DELETE for 嘉義 against the
   corrected installed function. Record the actual outcome without claiming
   that the agent already deleted the original Site.
2. Reuse `api_delete_site.py --user <account> --create-site --with-calibration`
   and the populated SQL regression for future Site deletion changes.
3. Address the separately requested media deletion policy in its explicitly
   directed scope, preserving other-Site isolation and without adding a queue,
   Worker, retry or recovery mechanism.

### Restrictions for the next session

No new hardcoded case/account/ID defaults, secret output, frontend/Base44 work,
unrequested auth/schema/service changes or retries/test rollback. Do not delete
the original 嘉義 Site solely to diagnose or benchmark. Preserve unrelated
working changes. Both UUID and dataset-before-cascade fixes are now deployed;
fixtures must retain the actual source-Artifact FK so this dependency stays
covered.

## Daily record — 2026-10-02 (Site DELETE UUID repair deployed)

### Status

The user explicitly directed modifying the diagnosed deletion function after
confirming the repair scope. Removed the four incorrect UUID-to-text casts in
Site-owned review-task cleanup and deployed migration 050 successfully. The
existing frontend-style CLI deleted a newly created Site: 204/empty in 0.013170 s,
then detail 404 and list absence. A populated database regression also passed
as `ssas_api`. Both original Sites remain; no agent DELETE was sent to songshan13.

### Previous-day carry-over

The user ran the username/name CLI against songshan13: list and detail returned
200, but DELETE returned 500 in 0.006332 s. Diagnosis confirmed
`review.review_task.object_id` is uuid while installed migration 045 compared
it to text, producing SQLSTATE 42883. Site/media remained present. The local
test runtime runs as ordinary eric in earth, uses existing API configuration
without sudo/login/Cookie, and had 37 passing offline checks. Backend deletion
still uses recoverable Trash/restore, which the user rejects; the separate
deletion queue/Worker proposal was also rejected. Authorized analysis
hardcoding removal passed 416 tests; songshan13's existing result/media and
unrelated working changes remain preserved, with raw ID 3 exit geometry still
unresolved.

### Today's objective

Apply only the specifically directed UUID comparison correction, preserve
the function/API contract, and verify real database deletion with disposable
fixtures rather than claiming mocked HTTP tests prove cleanup.

### Completed work

- Corrected the four review-task comparisons in migration 045 for repeat
  deployment/fresh installation; the existing activation script replays 045.
  Added migration 050 with the same corrected function for existing databases.
  Other cleanup statements/order and the function signature are unchanged.
- Applied migration 050 to ssas as the existing postgres database administrator:
  BEGIN / CREATE FUNCTION / COMMIT. No API/worker/service restart was needed.
  PostgreSQL row data was not deleted by the migration itself.
- Executed `tests/api_delete_site.py --user <existing-account> --create-site`
  as ordinary eric. The tool created a random-name/ID Site, selected it from
  the API list, read detail, deleted it and checked detail/list disappearance.
  No login, sudo inside the test program, retry or test rollback was used.
- Added an explicitly runnable PostgreSQL regression under tests/: two random
  Sites with Camera, Calibration, Project, Run, carlist, Conflict Event and
  Run/Event review tasks. Fixtures are committed before deletion. The actual
  function is called under SET ROLE ssas_api, with owned-row removal, other-Site
  isolation, original-Site preservation and final fixture cleanup assertions.
- Updated tests/README.md with the database regression's invocation and scope.

### Code/data/service changes

- Changed only the four casts in `migrations/045_permanent_site_deletion.sql`.
- Added `migrations/050_fix_site_delete_review_uuid.sql` and
  `tests/site_delete_review_uuid.sql`; updated tests/README.md and this notebook.
- Installed database function body corrected. Owner postgres, SECURITY DEFINER
  and existing ssas_api execute permission remain unchanged; no schema/column
  type or database grants changed. Backend API/authentication/analysis source,
  test CLI arguments, frontend, worker/service and deployment configuration
  were not changed.
- One API-created fixture Site and two SQL-created fixture Sites were really
  deleted. No existing Site, media directory or production result was selected
  for deletion. Only normal audit evidence of the API fixture's creation and
  deletion remains; no recoverable fixture copy or auth session was created.

### Verification evidence

- Existing focused offline tests: 37 passed in 0.27 s.
- Actual local CLI: POST 201, list 200, detail 200, DELETE 204/empty in
  0.013170 s, detail 404, list 200 without the deleted ID; exit code 0.
- Populated SQL regression passed: each deletion reported one Run, one Project,
  one conflict Event and zero Artifacts. Target carlist and both review tasks
  were absent; the separate Site's complete fixture chain remained before its
  own single cleanup deletion. Original Site rows remained identical.
- SQL regression initialization initially referenced nonexistent
  core.project.camera_id. That is a test-fixture mistake: Project ownership
  uses calibration_id in the installed schema. Corrected the fixture INSERT;
  its first setup failed before COMMIT or any DELETE and left no persistent
  fixtures. The corrected run committed then deleted its fixtures successfully;
  no failed DELETE was retried.
- Installed metadata: owner postgres, SECURITY DEFINER true, ssas_api EXECUTE
  true, incorrect Site-to-text cast absent. Final Site count is two, matching
  the original baseline. `git diff --check` passed.

### Known issues and risks

The measured 13 ms is for an empty API-created fixture, not songshan13's large
data/media deletion. The populated SQL regression exercises the function and
selected dependencies, not every analysis table or physical media removal.
Existing Trash/restore, filesystem isolation and calibration worker cancellation
defects are outside this narrowly approved cast repair and remain unresolved.
Starlette's existing httpx TestClient deprecation warning remains unrelated.

### Next ordered tasks

1. The original username/name CLI can now use the repaired installed function;
   record the user's subsequent selected-Site result without claiming it has
   already been deleted by this repair.
2. Keep the separately requested permanent media-deletion policy visible:
   remove Trash/restore only within the appropriate specifically directed
   implementation scope, without inventing a queue/Worker or retry mechanism.
3. Use the same per-API test-program convention for further requested APIs;
   retain the populated UUID/database regression for future deletion changes.

### Restrictions for the next session

No hardcoded target/account/ID in programs, no secret output, no frontend or
Base44 work, and no unrequested schema/auth/worker/service changes. No retry
or test rollback to mask deletion errors. Preserve unrelated work and valuable
Sites/media unless explicitly selected for deletion. The UUID repair is deployed;
do not reintroduce text casts or conflate fixture timing with large-Site timing.

## Daily record — 2026-10-02 (live Site DELETE 500 diagnosis)

### Status

The user executed the username/name CLI against the existing road Site. Name
selection and detail returned 200; DELETE returned 500 in 0.006332 s. The Site
was not deleted. Read-only inspection found a definite SQL type error in the
installed `core.delete_site_owned_data(uuid)` function: review-task object IDs
are UUIDs, but the function casts the compared Site/Project/Run/Event IDs to
text. The original predicate fails planning with SQLSTATE 42883,
`operator does not exist: uuid = text`; UUID comparisons pass planning.
No backend repair has been deployed. The backend change-control rule requires
specific direction before changing the installed deletion function.

### Previous-day carry-over

The username-only test runtime now runs as the normal development user in
earth, discovers the same-user API's database configuration, and performs Site
name list selection, detail, DELETE and disappearance checks without login,
sudo, retries or test rollback. Its 37 offline checks passed, and an actual
read-only GET found the entered name. Those checks did not execute the installed
database deletion function. Existing backend deletion still moves owned case
and HLS directories to Trash and restores them on failure; the user rejects
that behavior, automatic retries and an additional deletion queue/Worker.
Analysis hardcoding cleanup passed 416 tests. songshan13's previous current Run
had 485 valid vehicles / 63,591 observations, refreshed media, and unresolved
raw ID 3 exit geometry; existing unrelated changes and backups are preserved.

### Today's objective

Diagnose the user's actual 500 without resending DELETE on the valuable Site,
identify a concrete repair, and distinguish SQL validation from a successful
end-to-end deletion.

### Completed work

- Confirmed the named Site still exists. Its original case and HLS directories
  exist, and neither exact casename/Site-ID Trash destination exists. No DELETE
  or media move was performed by the agent during this diagnosis.
- Inspected the installed function's owner (postgres), SECURITY DEFINER flag,
  API execute permission, and live review-task column type. The installed
  function contains the same incorrect text cast as migration 045.
- With the database transaction explicitly read-only, EXPLAIN without ANALYZE
  accepted the Site lock query and three initial job/Run cancellation queries.
  A SELECT using the function's review-cleanup predicate reproduced the type
  error; no UPDATE/DELETE statement was executed.
- EXPLAIN accepted the proposed complete UUID predicate covering Site,
  Projects, Runs and conflict Events after removing all four text casts.
- Verified every referenced table exists. The API role lacks reporting schema
  USAGE, but the installed deletion function runs as postgres; that discovery
  is not a reason to broaden API-role permissions.

### Code/data/service changes

Only this notebook was updated. A task-specific temporary read-only diagnostic
script was used outside the sandbox as ordinary eric; it neither prints
connection settings nor writes data. No canonical backend/test program,
database function/schema/permissions, worker, service or frontend was changed.

### Verification evidence

- User's actual CLI: Site-list 200, Site-detail 200, DELETE 500; exact name
  resolved to the existing songshan13 Site. This supersedes prior statements
  that no manual live deletion attempt had been made.
- Live `review.review_task.object_id` type: uuid.
- Original predicate: UndefinedFunction / SQLSTATE 42883 /
  `operator does not exist: uuid = text`.
- Corrected UUID predicate: valid SQL plan. This verifies the proposed type
  correction, not subsequent foreign-key cleanup or successful API deletion.
- No production DELETE, fixture creation, retry or automatic restore was
  executed during this diagnosis. No packages were changed; the Starlette
  deprecation warning does not explain the SQL failure.

### Known issues and risks

The database deletion function remains broken; rerunning the same CLI cannot
fix it. The existing Trash/restore behavior, filesystem isolation defects and
calibration worker cancellation issue are still unresolved. Other dependency
errors may appear after the confirmed type error is corrected; offline mocked
HTTP tests cannot prove database cleanup works. Do not claim the 6 ms failure
is a completed deletion or that UUID planning alone proves permanent cleanup.

### Next ordered tasks

1. Obtain specific direction for the concrete database-function repair:
   compare `object_id=p_site_id`, and use UUID `id` values (without `::text`)
   in the Project/Run/Event arrays. Record the deployed correction in a new
   migration rather than silently editing only an already-installed file.
   This affects Site-owned review-task cleanup; no API payload/status contract,
   authentication change, service restart or wider database grants are needed.
2. After direction, validate using a newly created fixture and representative
   child dependencies: DELETE 204/empty, detail 404, list absence, owned-row
   removal and other-Site isolation. Do not use rollback/retry to mask failure.
3. Address the separately identified Trash/restore mismatch within the user's
   explicit permanent-deletion direction; do not invent a queue or recovery
   mechanism. Do not resend DELETE on songshan13 solely to diagnose the error.

### Restrictions for the next session

Follow the explicit backend change-control rule and the existing username-only,
normal-user local test convention. No hardcoded target, secret output, frontend
edits, Base44, unrequested permission expansion, retries or test rollback.
Preserve unrelated work and data. Existing valuable Site deletion has failed;
do not report success until an actual completed deletion is verified.

## Daily record — 2026-10-02 (username-only local API test identity)

### Status

The user explicitly corrected the test-program design: pass username without
login because this is a local test program, not deployment code. Site DELETE
now uses the local FastAPI TestClient and an identity override confined to that
test process. It resolves an existing account from username, then performs the
same name-list-selection/detail/DELETE/postcondition flow. No login/password,
Cookie or auth session is needed; production authentication is unchanged.
No Site deletion or other production data mutation was executed in this turn.
The subsequent execution-instructions check found TestClient's default
`testclient` peer name would be invalid for the backend's nullable audit inet
column. The local test runtime now passes `client=None`, accurately representing
the lack of a network peer and allowing audit writes to use NULL without a
hardcoded address. Offline tests confirm this request context. Supplied runnable
instructions initially loaded the installed API environment in a sudo shell;
the agent did not execute those deletion instructions. The user rejected that
design and unnecessary protection steps. Those sudo instructions are superseded.
The preferred command is now `python api_delete_site.py --user <account>
--sitename <name>` from tests/ with the earth Python environment. No login,
sudo or manual environment sourcing is needed. Missing explicit test DSN is
resolved from the running same-user local API process without printing/copying
credentials or changing configuration/file permissions. A real read-only lookup
as UID 1000 succeeded and found the supplied road name; no DELETE was sent.

### Previous-day carry-over

songshan13's current Run remains `qa_required`, with 485 verified vehicles /
63,591 observations, corrected directions, refreshed valid-only MP4/HLS and
18 images. Raw ID 3's near-exit calibration and traffic entry/exit geometry
remain unresolved; existing media rollback files are preserved. Authorized
analysis hardcoding removal passed 416 tests and recorded the user's rule that
new hardcoding needs approval. The DELETE review confirmed permanent owned-row
database cleanup but recoverable case/HLS Trash, plus partial restore, sibling
symlink and calibration cancellation defects. The user rejects Trash/restore,
automatic retries and a separate deletion queue/Worker. Prior TEMP-only SQL
benchmarks were 71.653 ms direct and 82.929 ms cascading at songshan13's row
counts, not full API timings. Initial API test tools required login; subsequent
name input implemented the full Site-list selection flow and passed 24 focused
checks. This entry supersedes the earlier login-required test invocation.

### Today's objective

Accept username as the test identity without credentials or login, retain real
API request/role behavior, and keep the identity override entirely in tests.
Support the user's exact `--user` / `--sitename` CLI and normal-user execution
without privileged configuration loading or additional protection workflows.
Preserve Site name input, error reporting, measured request durations and the
no-retry/no-test-rollback policy.

### Completed work

- Added `tests/api_test_runtime.py`: loads the canonical backend in a separate
  local test process, looks up username by existing account email or exact
  display_name with parameterized SELECT, requires one active account, and
  overrides only `current_user` for the local app. Original dependency overrides
  are restored on success, lookup failure or test failure.
- Actual Site membership and owner/admin checks remain route/database checks;
  the helper does not fabricate an admin identity, create accounts, issue tokens,
  create auth sessions or add a username header accepted by deployment.
- `tests/api_client.py` can wrap TestClient as its HTTP client without closing
  a client owned by the enclosing test context. Existing network support remains
  available as a helper; Site DELETE's default execution is now in-process.
- `api_delete_site.py` requires `--user` and the existing name/ID/create
  choice. Removed email/password/session login, auth/me, logout and timeout CLI
  requirements. Optional request origin comes from backend configuration by
  default; no server port is opened or remote request made. Reports include
  `mode=local_test_client`, username, selected name/ID and request durations.
- Preferred name option is `--sitename`; `--username` / `--site-name` remain
  compatible aliases. No account or case value is a runtime default.
- The runtime prefers explicitly configured `SSAS_DATABASE_DSN`; otherwise it
  queries the canonical API service's MainPID and reads only database/public
  origin settings from that process's environment using normal OS access.
  It invokes no sudo, changes no permissions, and writes no secret file. Both
  caller and API service are eric on this host; normal-user access was verified.
  Missing/stopped/unreadable service settings are reported as setup errors.
  If signing secrets are omitted, initialization
  uses random ephemeral values only in the test app, restoring its environment
  afterward. No production secret/configuration file is rewritten.
- The in-process TestClient explicitly has no network peer, avoiding the invalid
  `testclient` hostname in audit inet writes. No fabricated client IP was added.
- Replaced the former sudo/sourcing command in tests/README.md with the direct
  normal-user Python command and the preferred CLI names. Read-only lookup found
  one active application
  account with no display_name, so its email is the usable username. No credential
  or session was read/printed; a sudo metadata command required a password, while
  the existing postgres peer-read command succeeded. Do not infer unrestricted
  passwordless sudo from that peer-read permission.
- Updated tests/README.md and AGENTS.md with the username-only test convention.

### Code/data/service changes

- Added `tests/api_test_runtime.py` and `tests/test_api_test_runtime.py`;
  updated shared client, Site DELETE program and its regression tests.
- Updated AGENTS.md, tests/README.md and this continuous notebook. No changes
  to backend API source/authentication, schemas, services, deployment or frontend.
- Offline validation fixtures used fake account pools/in-memory apps or mock
  HTTP responses. An additional normal-user live read-only GET used the existing
  API database settings. No database user/session/Site or media data was changed.
  Existing unrelated authorized changes and production backups remain preserved.

### Verification evidence

- Focused test-program/runtime/existing deletion tests: 35 passed in 0.26 s.
  Verified parameterized username lookup, missing/ambiguous/inactive account
  rejection, no Cookie/login in CLI requests, default configured origin,
  permission-denial response propagation, full name-selection/deletion flow,
  and identity restoration on success/failure. Outside the override, the test
  app's protected route returned 401 again.
- `api_delete_site.py --help` passed: username required, no email/password/
  session options, base URL optional. `git diff --check` passed.
- Sandbox AnyIO cross-thread TestClient startup stalled. Stopped that test
  process and a bounded diagnostic run; re-ran the same offline fixtures outside
  the sandbox successfully. No real database connection was used in that rerun.
- Existing Starlette emitted a deprecation warning for its httpx TestClient
  integration. Tests passed without suppressing it or installing/replacing
  runtime packages. This is not a new API failure.
- After the no-peer/audit correction, the same 35 focused tests passed in 0.26 s;
  the local request-client fixture returns NULL instead of the non-IP default.
  Production account inspection was SELECT-only. No real DELETE was timed or run.
- Read-only Site name lookup confirmed the entered example exactly matches the
  deployed name 「臺北市松山路一段」 (songshan13); the other Site is
  「嘉義市世賢路一段」. These are observed data, not test-program defaults. Only
  execution instructions were supplied; the agent did not delete either Site.
- After normal-user configuration discovery and the new CLI aliases: 37 focused
  tests passed in 0.28 s. Added runtime setting selection/filtering and environment
  restoration coverage; the Chinese-name CLI success test uses --user/--sitename.
- Actual in-process read-only test from tests/ as eric: UID 1000, one GET Site
  list request, HTTP 200, supplied road name found. No sudo, login, Cookie,
  environment sourcing or DELETE. Installed service metadata confirms User=eric.
- Default `/usr/bin/python` lacks FastAPI; use the existing earth Python
  environment (activate it once) for the literal `python` command. Do not install
  another runtime or make the program silently change the interpreter.

### Known issues and risks

- This tool exercises local FastAPI routes with test identity, not Nginx or
  production login/session validation. Its request timing excludes network and
  Nginx overhead. It is not evidence that deployment accepts only username.
- Automatic settings discovery needs the local API running under a user whose
  process environment is accessible to the caller. This was verified on this
  host; an explicitly configured SSAS_DATABASE_DSN remains available for other
  test environments. No privileged-read fallback or credential storage was added.
- Manual execution uses the configured database and normal media operations:
  DELETE really performs the existing backend deletion, not a test rollback.
  No manual live run has been made; an explicitly selected/created test Site
  and existing account are still needed for that run.
- Site name matching still uses the current API-default latest 200 visible
  Sites and rejects partial/ambiguous names. API disappearance checks do not
  prove every child row or file was physically removed. Existing Trash and
  filesystem/calibration defects remain unresolved; this tool does not fix them.

### Next ordered tasks

1. In earth's Python environment, invoke from tests/
   `api_delete_site.py --user <existing-account> --sitename <name>`
   or `--create-site`; record actual local request results/duration without
   retrying, restoring or inventing a fixed target. The named road remains an
   input example, not a direction to execute deletion of a valuable Site.
2. Reuse the local username runtime and one explicitly runnable program for
   each additional API the user directs to test.
3. Keep any subsequent backend deletion repair within explicit direction:
   real deletion, no new queue/Worker, no Trash/restore or automatic retries,
   safe Site isolation and authoritative directory configuration.

### Restrictions for the next session

Username identity bypass must remain in the independently invoked local test
process; never add it to deployed auth, HTTP headers, workers or services.
Do not reintroduce sudo, manual privileged sourcing or additional approval/
protection/backup workflows for the local test command.
Automatic pytest remains offline. No hardcoded account/case/ID/database path
or credentials; no secret logging. Preserve valuable Sites/media/backups unless
explicitly selected by the user for deletion. Canonical backend-only local SSAS;
no frontend changes, Base44 or unrequested service/schema/backend behavior work.

## Daily record — 2026-10-02 (frontend-style Site DELETE test program)

### Status

The user explicitly directed writing a Site DELETE test program under the test
directory, with one frontend-style request program for every API tested in
future work. Added an explicitly invoked HTTP program and reusable client in
`tests/`. Deployment origin, credentials and target Site are supplied at runtime;
there is no fixed case, Site UUID, database connection or data-directory default.
The program performs real API deletion when invoked with valid credentials,
without rollback, restore, automatic retry or Site recreation. No authenticated
live deletion was executed in this implementation turn.
The user's follow-up explicitly requires entering a Site name (example:
「臺北市松山路一段」) and following the whole frontend flow rather than requiring
prior knowledge of a UUID. `--site-name` now fetches the authenticated Site list,
selects its unique exact visible name, reads its returned ID, verifies detail
name/ID, deletes and checks disappearance. The example is runtime input/test
fixture data, not a case-specific program default or a live deletion instruction.

### Previous-day carry-over

The prior carried work keeps songshan13's current Run in `qa_required`, with
485 verified vehicles / 63,591 observations, corrected directions, refreshed
valid-only MP4/HLS and 18 images. Raw ID 3's near-exit calibration concern and
traffic entry/exit geometry remain unresolved. Existing media rollback files
are preserved. Authorized analysis hardcoding removal passed 416 tests and
added the user's requirement for explicit approval of new hardcoding.
The subsequent DELETE review confirmed the deployed Site endpoint permanently
removes owned database rows but still moves case/HLS files to recoverable Trash;
Project DELETE remains archive-only. Partial filesystem restore, sibling-symlink
acceptance and calibration cancellation defects remain unresolved. The user
rejects Trash/restore, automatic retries and the proposed separate deletion
queue/Worker. A SQL benchmark on disposable TEMP copies measured 71.653 ms for
direct deletion and 82.929 ms for parent cascades at songshan13's 192,541 carlist
and 520,815 aerialdata rows; these are not full production API timings.

### Today's objective

Implement a runnable HTTP Site DELETE test matching the frontend request
contract, including input by Site name and API-list selection before deletion,
record request duration and validate the API-visible deletion result.
Establish the requested per-API test-program convention without changing the
backend deletion behavior, schema, workers, services or frontend.

### Completed work

- `tests/api_client.py` shares actual HTTP requests, session Cookie handling,
  same-origin mutation headers, status checks and per-request duration logging.
  Request bodies, server payloads, cookies and credentials are not printed.
- `tests/api_delete_site.py` requires an explicit deployment origin and one of
  `--site-name`, `--site-id` or `--create-site`. Name input resolves a unique
  exact match from the API Site list, excluding archived Sites like the frontend.
  No match, partial-only matches and duplicate names stop before DELETE; duplicate
  candidates are reported with visible selection fields. Names are not normalized
  into aliases or used for direct database lookups.
- `--create-site` POSTs a uniquely named disposable Site, then selects its returned
  name through the same list flow and checks the selected ID equals the created
  ID. A separate `created_site_id` stays in the report if selection fails.
  The explicit-ID mode remains available without a fixed UUID default.
- Login uses the existing email/password API or a supplied runtime session.
  Passwords are entered through getpass or injected via runtime environment,
  never command-line values. Only sessions created by the program are logged
  out; an externally supplied browser session is not revoked.
- The test checks authenticated access, list name selection, the target detail/ID
  and unchanged selected name before deletion,
  DELETE `204` with empty body, subsequent detail `404`, and absence from an
  authenticated Site list. It reports HTTP durations and exits 0/1 for pass/fail;
  invalid arguments exit 2. Failures are not retried, restored or polled away.
- `tests/README.md` documents disposable/existing Site invocation, credentials,
  report format and the API-only verification scope. `AGENTS.md` records the
  user's per-API runnable-program convention and separation from pytest.

### Code/data/service changes

- Added `tests/api_client.py`, `tests/api_delete_site.py`,
  `tests/test_api_delete_site_program.py` and `tests/README.md`.
- Updated `AGENTS.md` and this continuous notebook. No runtime API source,
  PostgreSQL schema/data, migration, installed service or frontend changes.
  The existing backend Trash/transaction behavior remains as deployed.
- No live Site was created/deleted and no production rollback was performed.
  Prior unrelated authorized source/test changes remain untouched.

### Verification evidence

- Initial focused pytest: 17 passed in 0.23 s; after the name-flow correction,
  24 passed in 0.24 s (21 test-program checks and 3 existing Site-deletion tests).
  HTTP transport fixtures cover Cookie/Origin,
  actual method/path/body contract, API-returned target IDs, CLI success/failure,
  missing target rejection, secret-free output, one-attempt errors/timeouts and
  false `204` success when detail/list postconditions fail.
- Added successful Chinese-name CLI flow with full request order and another
  partially matching Site left untouched; no DELETE on missing, partial-only,
  duplicate, archived, renamed or blank name. Disposable creation also exercises
  list selection before deletion.
- `python tests/api_delete_site.py --help` passed and documents required origin/
  target arguments. `git diff --check` passed.
- Live CLI connection check through local Nginx used a randomly generated
  invalid session and a fresh nonexistent UUID. GET `/api/auth/me` returned
  `401` in 0.003131 s; the program emitted failure JSON and exited 1 before
  making any DELETE or other mutation. This verifies connectivity/auth failure
  handling, not successful live deletion.

### Known issues and risks

- Successful authenticated deletion remains unmeasured against the running
  backend; an API login/session and an explicitly selected or newly API-created
  disposable target are needed for that run. Do not confuse mock transport
  coverage with a successful deployed deletion.
- Name selection uses the current API list defaults, equivalent to the frontend's
  latest 200 visible Sites. An older Site outside that returned list fails as
  not found; no automatic expanded search or direct database fallback was added.
  Exact full-name selection avoids silently choosing among partial search hits.
- API detail/list disappearance does not prove every PostgreSQL child or
  physical file was permanently removed. The existing backend Trash behavior
  and earlier filesystem/cancellation defects are not repaired by this tool.
- `--create-site` creates an empty Site/camera and does not populate carlist,
  projects, results or media. A realistic child-data deletion test needs an
  explicitly populated disposable target. If creation succeeds but deletion
  fails, its returned ID stays in the report; no hidden cleanup retry occurs.

### Next ordered tasks

1. Invoke the new program with an authorized API login/session and explicit
   origin, using `--create-site` or an explicitly selected Site via `--site-name`.
   Record real DELETE duration and any backend failure without restoring data.
2. Use the same client/convention for each additional API the user directs to
   test; provide one explicitly runnable program per API operation.
3. Follow the prior real-deletion policy when separately implementing backend
   changes: no new deletion queue/Worker, Trash/restore or automatic retries.
   Preserve Site isolation and authoritative directory configuration.

### Restrictions for the next session

Do not choose songshan13 or another valuable existing Site as a test target.
The live program must be invoked explicitly; automatic pytest must remain
offline and must never start live deletion. No new hardcoding without approval;
no credentials in commands, source, reports or notes. Preserve prior data and
backups. Backend-only canonical SSAS; no frontend modification/rebuild, Base44
or unrequested service/schema/API behavior changes.

## Daily record — 2026-10-02 (read-only DELETE API review)

### Status

The user requested inspecting DELETE APIs. Inspected the canonical source,
running OpenAPI, installed service restrictions and deployed PostgreSQL
function without deleting or archiving any production object. Site DELETE is
now deployed as permanent database deletion plus recoverable case/HLS Trash;
Project DELETE remains archival. Confirmed two filesystem defects with isolated
temporary-directory fault reproduction and a calibration-cancellation defect
with mocked database state. No API/Worker implementation was made in this review.
The user's follow-up now defines the desired Site policy: no rollback, no
recoverable Trash or restore mechanism; deletion must really delete. They first
asked for the complete inventory beyond carlist, so this step enumerated the
existing scope without deleting a Site or changing runtime behavior. Preserve
that explicit policy for the subsequent implementation; do not assume it permits
deleting any particular production Site without a target instruction.
The subsequent response-time discussion requests fast `204` and rejects
retry-based design. The latest direction explicitly rejects the proposed new
deletion queue/Worker and asks how long a few SQL commands actually take. That
proposal is withdrawn: do not add a task table, Worker or service from this
discussion. Measured direct DELETE and parent-cascade DELETE on session-local
TEMP copies at songshan13's actual row counts, without mutating production data
or using a production rollback test. Current DELETE remains synchronous; no
API implementation or service activation has occurred.

### Previous-day carry-over

songshan13's current Run remains `qa_required`, with Job attempt 7 succeeded,
485 verified vehicles / 63,591 observations, corrected directions and valid-only
tracking/aerial MP4/HLS plus 18 published images. Original raw ID 3 now displays
flag 1; its physical near-exit calibration concern and missing traffic entry/
exit geometry remain unresolved. Media rollback files are preserved at the
Run's `media-rollback/20261002T063033Z/`. The user subsequently directed removing
case/input hardcoding and requires approval for any new hardcoding; analysis
tools were repaired, the rule added to `AGENTS.md`, and 416 tests passed.
The older September 30 deletion note said activation was pending; the live
evidence below supersedes that deployment-status statement, without claiming
a successful destructive production smoke test.

### Today's objective

Check the DELETE routes' actual deployment, access checks, deletion scope,
filesystem handling and Worker cancellation, then measure SQL deletion on
disposable TEMP copies after the user rejected adding a deletion queue/Worker.

### Completed work

- Live OpenAPI exposes `DELETE /api/sites/{site_id}` as `delete_site` and
  `DELETE /api/projects/{project_id}` as `archive_project`. API service is
  active from canonical `/var/www/ssas/backend`, started 09:41:05 CST today.
- PostgreSQL contains `core.delete_site_owned_data(uuid)` with the migration
  045 cleanup body and `ssas_api` execute permission. Three supporting deletion
  indexes are present. API's installed write allowances include the case-data
  and HLS roots. Permanent Site deletion is loaded, not merely drafted.
- Both routes require a valid current session, workspace membership and
  owner/admin role. Source returns 404 for an inaccessible/missing object and
  403 for insufficient role. Mutating requests have the existing origin check.
- Site deletion cancels relevant queue records, moves exact case/HLS folders,
  deletes child-first in a transaction and writes `site.deleted` audit evidence.
  Project deletion cancels its analysis Jobs/Runs, sets `status='archived'`
  and retains database results/media, with `project.archived` audit evidence.
- Confirmed filesystem rollback defect: if the second root move fails,
  `_move_site_directories_to_trash` raises before returning its local `moved`
  list. The caller's list remains empty, so its exception handler restores
  nothing. In a disposable reproduction, the first case directory remained in
  Trash while the HLS directory stayed in place. The same path occurs if the
  second Trash destination already exists.
- Confirmed Site-isolation defect: `_site_directory` resolves the supplied
  child before checking its parent. A link from the selected case to a sibling
  case passes that check and returns the sibling directory. The move would
  affect another case's directory. A disposable symlink reproduction confirmed
  the wrong sibling is accepted; no production symlink was followed or moved.
- Calibration `_heartbeat` does not check UPDATE rowcount. A cancelled/deleted
  Job updating zero rows returns normally; `_heartbeat_loop` does not stop
  computation. Publication checks the Job lease later, after creating the
  staged-image directory. Analysis Worker cancellation does detect rowcount
  zero and terminates its running subprocess; the calibration path differs.
- Site DELETE still has hardcoded `/home/eric/data` / `trans` fallback settings
  and a fixed HLS root. The fallback should be replaced by validated authoritative
  directory configuration during an explicitly directed backend repair.
- Follow-up inventory checked the actual deployed FK graph: besides carlist,
  owned Site/Camera/Calibration/Project/Video/Run rows, legacy tracking chains,
  jobs/stages, kinematics, all traffic/safety results and geometry, aerialdata,
  artifacts/manifests, reporting and relevant review records are in the direct
  or cascade deletion scope. Shared account/workspace/system configuration and
  metric definitions are outside that scope. Audit evidence is retained as
  logs, not a recoverable Site copy. Most children cascade, but physical-track
  and video-time RESTRICT relationships require child-first cleanup.
- Read-only latency review found songshan13 has 3 Projects, 8 Runs and
  192,541 carlist rows across those Runs, with approximately 25 GB of case data
  and 9.4 GB of HLS. This is an inventory, not a measured DELETE duration; the
  user's three-minute example is not a benchmark result. Installed Nginx has
  a 3600-second API proxy read timeout; the frontend request helper has no
  explicit AbortController timeout.
- Checked existing durable queues: analysis Jobs are linked to a Run and only
  execute full analysis; calibration Jobs execute calibration. Neither can
  retain a Site deletion task after the Site/Run is removed. A separate queue/
  Worker was proposed and explicitly rejected by the user. Do not implement it.
- SQL benchmark used only session-local TEMP copies of the selected case's
  carlist/aerialdata, matching the existing column layouts and indexes, plus
  TEMP Run/dataset parents with ON DELETE CASCADE relationships. Direct bulk
  deletion and parent-cascade deletion both left zero scoped TEMP rows.

### Code/data/service changes

- Only this notebook entry and a disposable `/tmp` benchmark script were
  changed for the review. No API, Worker, migration,
  installed service configuration, authentication, schema or production data
  modification; no DELETE request against production, requeue or restart.
- Reproduction fixtures used self-cleaning `TemporaryDirectory` and mocked
  connections. SQL benchmark tables expired with their PostgreSQL session; the
  agent-created benchmark script was removed after recording the results.
  Preserve all prior authorized uncommitted source/test changes.

### Verification evidence

- Focused existing Site-deletion/analysis-Worker tests: 7 passed. They cover
  happy-path move/restore, traversal rejection and cleanup SQL, but not the
  reproduced partial-move failure or sibling-symlink cases.
- Partial-move reproduction: caller retained 0 moved entries, first case path
  absent, one recoverable Trash directory present, HLS path unchanged.
- Symlink reproduction: selected-case lookup resolved to another direct-child
  case rather than rejecting the link.
- Calibration heartbeat mock: cursor rowcount 0, no cancellation exception.
- Current `tracking.carlist.run_id` has an ON DELETE CASCADE Run foreign key.
  Installed cleanup covers restrictive physical/analysis dependencies and
  retains audit evidence; no destructive transaction was run to verify it.
- Production has no duplicate global casenames and no current case name that
  fails the deletion helper's lowercase-name pattern. Both analysis and
  calibration active/queued Job counts are zero at review time.
- One source-video Artifact is stored below `videos/` instead of the case's
  `trans/` directory. The database record is in the cleanup scope, but that
  source file is outside the current exact-directory Trash move. Treat source
  retention as an explicit deletion-scope question, not permission to move it.
- SQL benchmark: 192,541 carlist rows deleted in 26.087 ms; 520,815 aerialdata
  rows in 45.566 ms; combined 71.653 ms. After refilling only the TEMP tables,
  deleting 8 TEMP Run parents cascaded to all carlist rows in 37.355 ms, and
  deleting 1 TEMP dataset parent cascaded to all aerialdata rows in 45.574 ms;
  combined 82.929 ms. All remaining TEMP counts were zero in both cases.
- Production counts after the benchmark remained exactly 192,541 carlist and
  520,815 aerialdata rows for songshan13. No production DELETE or rollback was
  executed. Benchmark parameters supplied the user-selected case explicitly;
  no per-case runtime default was added.
- These are warm-cache TEMP-table SQL measurements, not full production Site
  deletion latency. TEMP writes omit production WAL/fsync costs and this fixture
  does not reproduce the entire Site FK graph, custom triggers, lock contention,
  HTTP handling or filesystem cleanup. Do not promise a 0.083-second production
  API response from this benchmark. The three-minute figure was not measured.
- `git diff --check` passed. Production inspection used SELECT, service metadata
  or GET OpenAPI; mutations were restricted to session-local TEMP benchmark data.

### Known issues and risks

- Existing happy-path tests do not establish safe deletion under failure.
  Partial filesystem rollback and sibling-directory symlink acceptance need
  repair before relying on the endpoint for important Site data.
- Calibration cancellation can leave computation running until late lease
  validation; source and stage-directory handling need a cancellation test.
- Site and Project DELETE intentionally have different current semantics.
  Changing Project from archive to permanent deletion is a separate behavior
  change requiring explicit direction.
- Trash is retained without automatic expiration. Source files outside the
  case/HLS directories are not moved by the current Site handler.
- No complete production Site deletion has been timed. The SQL-only TEMP
  benchmark does not measure filesystem deletion or the entire deployed cleanup
  function. Authorization to inspect and benchmark does not select a production
  Site to delete. Never claim successful removal merely after receiving a command.
- The user rejected adding a separate deletion queue/Worker. Keep the next change
  focused on their direct SQL deletion policy; do not reintroduce that rejected
  design or automatic retries/restore copies. Tests cannot guarantee that every
  possible environmental failure is impossible.

### Next ordered tasks

1. Report the measured SQL timing with its TEMP-table limits. Do not add the
   rejected queue/Worker. Any next implementation must follow the user's real
   deletion policy without recoverable Trash/restore copies or automatic retries;
   the earlier filesystem-rollback repair proposal is superseded. Reject symlinks
   or aliases that would delete a different case. Obtain specific direction for
   backend changes not already explicitly within the authorized scope.
2. Validate directory configuration without hardcoded case/data fallbacks;
   make missing configuration fail before any move or database deletion.
3. Repair calibration cancellation so losing a Job lease stops work before
   filesystem publication. Affected code is the Site API and calibration
   Worker; add fault, Site-isolation and cancellation coverage, then run health
   checks before any separately authorized service activation.
4. After fixes, use an explicitly disposable Site for the deployment smoke
   test, verifying 204, 403/404, database cleanup and actual disappearance of
   owned files without Trash or restore copies, matching the user's policy.
   Never use songshan13 or another valuable Site for that test.

### Restrictions for the next session

The follow-up directs the Site deletion policy but does not select a production
Site to delete. Do not execute production deletion from this timing/scope
discussion. Do not add a deletion queue/Worker or rollback/Trash/restore behavior
against the user's explicit instruction. Project/source-file scope changes require
their own direction. No new hardcoding without approval. Preserve unrelated
production data and backups; backend-only canonical SSAS, no frontend rebuilds
or Base44, and no credentials in commands, code or notes.

## Daily record — 2026-10-02 (authorized case hardcoding removal)

### Status

The user directed removing the identified hardcoded values and requires their
explicit approval before introducing hardcoding in future work. This restriction
is now recorded in `AGENTS.md`. The analysis tools no longer silently choose
songshan13, songshan12 or ShixianRoadSection. Case identity and storage roots
come from database/configuration or explicit arguments; media sampling and
clock extraction no longer assume songshan13's frame numbers or clock layout.
Current published media and calculation data are unchanged by this source-only
repair. Full backend/analysis validation: 416 passed.

### Previous-day carry-over

The songshan13 Run `10000000-0000-0000-0000-000000000029` remains `qa_required`,
with Job attempt 7 succeeded, 485 valid merged vehicles / 63,591 observations,
60,681 valid derivatives and four candidate events. Direction was repaired:
0 = upward / decreasing Y (223 vehicles), 1 = downward / increasing Y
(262 vehicles), and rejected rows remain NULL. The quarter-road check applies
to complete merged flags between LT–RT and LB–RB; the stored 75.57 m span gives
18.8925 m for a quarter. Current stored trajectories pass, but physical
calibration and the near-exit concern for original raw ID 3 still require QA.
The verified-only tracking/aerial MP4/HLS and 18 images were published with
stable artifact identities, an additional succeeded render stage (22 total),
and production backups at the Run's `media-rollback/20261002T063033Z/`.
Tracking media now uses final flags (original raw ID 3 is flag 1). Actual
traffic entry/exit geometry is missing; travel-time/space-mean-speed results
remain NULL. Frontend work remains prohibited outside earlier narrow exceptions.

### Today's objective

Remove identified case-specific runtime defaults and fixed media inspection
inputs, preserve the working songshan13 publication, and persist the user's
hardcoding approval requirement for future sessions.

### Completed work

- `sumo_road_section.py`: removed the songshan13 case-name default. Load
  `site.casename` for the selected Run, with an explicit `--case-name` filename
  override still supported and validated. Artifact storage-root calculations
  now read `_systeminfo.root_path`; missing settings fail explicitly.
- `replaytrajectory.py`: removed the fixed (-2, -2, 29.5, 77.5) GUI boundary
  and `songshan13_ids` schema override. SUMO uses its network view and the
  explicitly supplied `--gui-settings` file without overriding that file.
- `verified_tracking_video.py`: removed six fixed snapshot-frame defaults.
  Automatic images use the actual earliest/latest valid observation frames;
  repeated `--snapshot-frame` arguments can explicitly select other frames.
  Out-of-source frame selections are rejected before video processing.
- `compare_speed_estimators.py`: clock ROI and BGR color bounds are required
  inputs (`--clock-roi LEFT TOP WIDTH HEIGHT`, `--clock-bgr-min B G R`,
  `--clock-bgr-max B G R`). Optional `--clock-cyan-contrast` preserves an
  explicitly requested color contrast condition. Removed the fixed padding
  and 3–6-frame clock-gap assumptions; padding is derived from video FPS or
  `--clock-padding`, and gap bounds apply only with `--clock-gap-range MIN MAX`.
  Published comparison JSON records the selected detection settings, including
  effective padding. This diagnostic utility is outside the current main
  traffic/safety calculation pipeline.
- `full_analysis.py`: removed `/home/eric/data` / `trans` fallback values from
  Run-context loading. Both `_systeminfo` directory settings are required.
- Follow-up case audit found other silent legacy defaults. `detect.py` and
  `track.py` now require the source video; tracking also requires either an
  explicit SQLite database or an explicit `--data-root` for case-name lookup.
  `drawroad.py` requires a video plus explicit database, or root and case.
  `drawaerial.py` requires `--json`; `load_ini()` requires a configuration path.
  Removed unused Shixian-specific constants from `geocord.py` and the
  songshan-specific help example. These changes do not alter calibration math.
- Added the explicit future-approval rule to the project's change-control
  instructions. Never satisfy it by relocating a case literal into a shared
  default or silently substituting another case when input is missing.

### Code/data/service changes

- Sources: `aerialdata/{sumo_road_section,replaytrajectory,
  verified_tracking_video,compare_speed_estimators,full_analysis,geocord,
  detect,track,drawroad,drawaerial}.py`; rules: `AGENTS.md`.
- Regression coverage: updated media, full-analysis, SUMO, replay and clock
  tests; added `tests/test_drawroad.py` for explicit-case resolution and rejecting
  missing database/case settings before drawing.
- No database writes, migrations, recalculation, requeue, media publication,
  frontend changes, API contract/source changes or service configuration edits.
  Preserve the earlier media/direction source edits and all production backups.
- No service restart was needed: worker PID 79146 imports `full_analysis`
  lazily inside `process_job`. Its start was 16:50:57 CST; the latest Job
  started 11:06:16 and finished 11:12:58 CST, and no queued/running Jobs exist.
  It has not processed a Job since starting, so its next import reads the new
  canonical source. Other modified analysis tools execute as fresh processes.

### Verification evidence

- Full suite: 416 passed in 3.94 s; `git diff --check` passed.
- `workers/analysis_healthcheck.py` passed with the earth runtime after all
  source changes. New clock CLI, verified-video CLI and SUMO CLI help rendered
  correctly.
- Direct CLI checks: detection with no source, tracking without database/data
  root, and aerial rendering without configuration all returned usage error 2,
  before opening or changing case files.
- Regression tests exercise another case's Site identity/storage root, a red
  clock at a different screen location and with 2-frame transitions, retaining
  explicit GUI settings, automatic/explicit snapshot selection, missing root
  configuration, and explicit SQLite/case selection.
- `_systeminfo.root_path` and `trans_directory` are populated in production.
  Worker is active/running; the pre-existing `NeedDaemonReload=yes` remains
  unchanged. No daemon-reload was issued.
- A targeted search of all ten modified analysis sources found no songshan13,
  songshan12, ShixianRoadSection or `/home/eric/data` runtime literals.

### Known issues and risks

- Legacy invocations relying on an omitted video, database/case or config file
  must now provide the required inputs. Speed comparison also requires the
  video's actual clock region/color; it no longer guesses another video's
  layout. User-approved calculation rules, including the quarter threshold,
  remain in force.
- Explicit per-case configuration files, test fixtures, historical examples
  and demo captions can still name a case; they are not implicit case selection
  in the repaired analysis tools. This repair does not claim that every numeric
  algorithm constant or deployment default across the entire repository has
  been removed. Do not introduce new hardcoded values without approval.
- Existing traffic-line geometry, physical coordinate QA and candidate-event
  QA remain unresolved. Previously published snapshot images remain available;
  a future render uses data-derived endpoints unless frames are explicitly set.

### Next ordered tasks

1. Continue songshan13 visual review using final flags, beginning with flag 1
   near the intended exit; align the LT–RT / LB–RB calibration bounds and
   actual traffic entrance/exit geometry before proposing recalculation.
2. When running a legacy inspection tool, supply explicit video/database/config
   inputs and actual clock settings rather than restoring a silent default.
3. Apply the user's hardcoding approval rule to subsequent implementation and
   document any proposed exception before adding the value.

### Restrictions for the next session

Obtain explicit user approval before adding hardcoding. Use authoritative data
or explicit configuration for site identity, paths, geometry, video regions and
frame choices. Preserve published media, raw anchors, merged IDs, calibration,
current-state calculation results and rollback backups. Backend-only local SSAS;
no frontend edits/rebuilds or Base44. No new geometry/system change without
specific user direction, and never store or disclose credentials.

## Daily record — 2026-10-02 (authorized songshan13 media redraw)

### Status

The user explicitly requested regenerating the video and images using the
verified vehicle IDs after the visual validity audit. The songshan13 tracking
and aerial MP4/HLS videos and 18 images are now published from the current
`tracking.carlist` observations with `flag >= 0`. Tracking labels use the merged
verified `flag`, matching the vehicle list. The current 485 vehicles / 63,591
valid observations were preserved; no validity or calculation result was
changed by this media repair. The Run remains `qa_required`.

### Previous-day carry-over

The songshan13 carlist-only Run completed 21 stages before this repair, with
485 vehicles, 63,591 physical observations, 60,681 valid derivatives and four
candidate events. Job attempt 7 succeeded. Direction was subsequently repaired
for all valid observations: 0 = up / decreasing calibrated Y (223 vehicles,
46,172 rows), 1 = down / increasing Y (262 vehicles, 17,419 rows). Rejected
rows remain NULL. The user's quarter-road rule applies to complete merged
flags between LT–RT and LB–RB, with strictly below one quarter invalid. The
stored grid span is 75.57 m and its quarter is 18.8925 m; all current flags
pass using stored coordinates, whose physical calibration is still subject
to visual QA. The old tracking video used raw IDs before verification, so it
displayed already rejected tracks. Actual traffic entrance/exit geometry and
travel-time plausibility remain unresolved. The earlier narrowly authorized
calibration-navigation frontend exception does not authorize further frontend
changes.

### Today's objective

Regenerate songshan13 tracking/aerial video and images using final valid merged
IDs, publish them at the current media paths with recoverable backups, and
ensure future full analyses render tracking media after verification.

### Completed work

- Added a renderer that reads valid carlist rows, labels each observation with
  its final `flag`, preserves the raw ID for audit lineage, and excludes rejected
  observations. It uses measured bounding boxes; 162 generated observations
  without boxes receive a point and ID instead of an invented box. The original
  source video is unchanged.
- The former raw IDs 2, 5, 6, 7, 8, 9 and 93 are absent from the valid render.
  Raw ID 3 now displays verified ID 1; raw ID 4 displays verified ID 2. Numeric
  verified IDs such as 2 or 6 can denote other accepted vehicles, so they must
  not be compared directly with the old raw labels.
- Regenerated both full-length MP4s, both HLS streams, 12 existing report images
  and six tracking snapshots (frames 0, 2, 180, 205, 650 and 7000). Existing
  report calculation inputs were retained; fresh trajectory samples use the
  same 63,591 valid rows. DOCX/PDF documents were not regenerated in this media
  task.
- Published at the existing paths and kept existing artifact identities and
  compatibility version 1. Registered six new snapshot artifacts, refreshed
  the manifest, and recorded the succeeded `verified_tracking_video` stage.
  There are now 22 succeeded stages for the current Run.
- Added the post-verification render to the normal/resumed analysis path so
  later tracking MP4/HLS assets use valid flags. Restarted the idle analysis
  worker after health verification to activate its updated imported code.

### Code/data/service changes

- New source: `aerialdata/verified_tracking_video.py`. Updated
  `aerialdata/full_analysis.py` for the render stage and current artifact
  metadata replacement, plus `workers/analysis_healthcheck.py` for the required
  renderer. Tests are in `tests/test_verified_tracking_video.py` and
  `tests/test_full_analysis.py`. Preserve the prior direction repair in
  `aerialdata/verify.py` and `tests/test_verify.py`.
- Run: `10000000-0000-0000-0000-000000000029`; Project:
  `10000000-0000-0000-0000-000000000024`; Site:
  `10000000-0000-0000-0000-000000000001`. Current Job
  `10000000-0000-0000-0000-000000000030` remains succeeded at attempt 7.
- Updated 23 artifact records: two MP4s, two HLS playlists, 12 existing images,
  six snapshots and the existing manifest. MP4s are under
  `/home/eric/data/trans/songshan13/projects/runs/10000000-0000-0000-0000-000000000029/videos/`;
  images are under that Run's `report/figures/`. The tracking audit is retained
  as `videos/tracking-summary.json`.
- HLS remains under
  `/var/lib/nginx/hls/songshan13/10000000-0000-0000-0000-000000000029/`, with
  `tracking/index.m3u8` and `aerial/index.m3u8`. No URL or frontend change.
- Old media, images and manifest are preserved under the Run's
  `media-rollback/20261002T063033Z/`, including a publication plan mapping the
  backup paths. Preserve this production rollback directory. File publication
  checked prior artifact hashes and carlist state, used a database transaction,
  and restored files on publication failure.
- `ssas-analysis-worker.service` restarted successfully with PID 79146 using
  the canonical worker and earth runtime. No active Jobs preceded the restart.
  No API, Nginx, frontend, schema, calibration, traffic/safety result, service
  configuration or vehicle flag change; no analysis requeue. No secrets were
  written to source, task files or this notebook.

### Verification evidence

- Full backend/analysis suite: 405 passed. `workers/analysis_healthcheck.py`,
  `git diff --check` and the published manifest validator passed.
- Both MP4s contain 13,443 frames at 3.75 fps, duration 3,584.8 s. Tracking is
  1920 × 1080; aerial replay is 912 × 2520. Both HLS playlists have 359 segments
  and a VOD end marker with matching total duration.
- Both HLS URLs returned HTTP 200 through Nginx and the served playlists matched
  disk. Decoded and visually checked the actual served tracking first frame;
  its valid vehicle labels are 1 and 2, with rejected roadside/person IDs absent.
  Also inspected frame 650 and the regenerated trajectory image.
- All 23 published artifact checksums and byte sizes matched PostgreSQL.
  Existing media artifact IDs remain stable, with one current artifact each.
  The valid render audit contains flags 1–485 and 510 accepted raw fragment IDs.
- Before/after fingerprint of all 95,701 carlist rows (including flags,
  directions and coordinates) is identical:
  `6c59cd6194851986fd498f307e2b1202`. Run/Job states are unchanged.
- Worker is active/running, NRestarts 0, and its command uses
  `/var/www/ssas/workers/full_analysis_worker.py`, canonical analysis source
  and `/home/eric/anaconda3/envs/earth/bin/python`.

### Known issues and risks

- This resolves misleading raw-ID media, not the physical accuracy of the
  calibrated coordinates. The original ID 3 / current flag 1 near-exit concern
  still needs visual review of the intended study boundaries.
- No traffic geometry-version or detection-line rows are configured. Current
  complete-trip/travel-time/space-mean-speed results remain unavailable (NULL;
  frontend formatting displays zero). Media regeneration does not repair them.
- systemd reports the pre-existing `NeedDaemonReload=yes` for the worker unit.
  No unit/configuration file was changed here and no daemon-reload was issued,
  to avoid activating unrelated pending changes. The restarted worker uses the
  currently loaded canonical configuration and is healthy. Inspect the pending
  unit differences before any separately authorized service-config activation.
- Existing documents can contain their prior embedded pictures; this task
  updated the standalone images and media. Other cases were not backfilled.

### Next ordered tasks

1. Review the new songshan13 media with the user using verified flags. Begin
   with current ID 1 (formerly raw ID 3) and the LT–RT / LB–RB calibration
   boundaries, keeping raw-fragment and merged-vehicle identities distinct.
2. Establish the actual study entrance/exit lines and traffic segment length;
   report concrete coordinates and verification before any separately directed
   geometry or travel-time recalculation change.
3. Continue the current result-plausibility and safety/calibration QA. Do not
   treat this media publication or the stored-coordinate coverage audit as
   approval of physical calibration or candidate safety events.

### Restrictions for the next session

Use only the canonical local SSAS stack. Preserve current raw detection anchors,
merged IDs, calibration, database results and production rollback files. No
frontend source/public/dist edits or rebuilds; no Base44. Obtain explicit
direction for any newly proposed backend-system or geometry change outside the
authorized media/direction repair. Keep calculations as transactional current
state with compatibility version 1, and never store or disclose credentials.

## Daily record — 2026-10-02 (authorized carlist direction repair)

### Status

The user explicitly requested filling the missing direction field after the
songshan13 result audit and authorized autonomous operation. The current
songshan13 valid observations now persist `direction=0` for upward travel
(decreasing calibrated Y), `direction=1` for downward travel (increasing Y).
All 485 verified vehicles / 63,591 valid observations are populated and checked.
The verify publisher is corrected for future Runs. Invalid/unverified or
indeterminate trajectories retain NULL; do not equate NULL with upward/0.
The user subsequently confirmed that the quarter-road coverage rule is applied
to whole merged vehicle IDs (`flag`), never individual raw fragments. A fresh
read-only audit of all 485 flags / 63,591 observations found zero additional
tracks below the LT–RT / LB–RB quarter threshold using the stored Y coordinates.

### Previous-day carry-over

The songshan13 carlist-only Run completed 21 stages, with 485 vehicles,
63,591 physical observations, 60,681 valid derivatives and four candidate
events. Job attempt 7 succeeded; the Run remains `qa_required`. MP4/HLS,
report assets, thumbnails and existing trajectory/conflict/traffic APIs were
verified. The separately authorized Site calibration navigation exception was
deployed and tested; all other frontend work remains prohibited. Human
calibration/event QA and traffic travel-time plausibility remain unresolved.

### Today's objective

Repair the omitted carlist direction publication and backfill the existing
songshan13 verified tracks, using their complete calibrated Y trajectory.
Retain existing vehicle identities, tracking inputs, motion and safety results.

### Completed work

- Diagnosed the omission: `tracking.carlist.direction` is integer but neither
  the accepted-row UPDATE nor generated-observation INSERT published it.
  All 95,701 songshan13 observations previously had NULL direction.
- Defined the integer encoding: 0 = up / legacy `u`, 1 = down / legacy `d`.
  This matches the existing traffic direction geometry: LB–RB toward LT–RT
  decreases Y. No geographic north/south assumption is involved.
- Classify each complete verified vehicle by its chronological first/last
  finite calibrated Y, then write the same value for all its merged fragments
  and interpolated samples. Zero displacement or insufficient positions stays
  NULL. Rejected trajectories retain NULL when flags are reset.
- Previewed the scoped data repair in a transaction and rolled it back.
  Submitted the same checked repair in a second transaction, then independently
  compared the persisted values with the repaired Python classifier.
- Continued read-only result diagnosis: video labels use raw tracker IDs,
  while the vehicle list uses renumbered verified IDs. Video ID 3 is verified
  vehicle 1; video ID 6 is rejected (`flag=-1`). Do not confuse them with
  V0003 / V0006.

### Code/data/service changes

- Source: `aerialdata/verify.py`; regression tests: `tests/test_verify.py`.
- Data: only `tracking.carlist.direction` for Run
  `10000000-0000-0000-0000-000000000029`, 63,591 observations.
  223 upward vehicles / 46,172 observations now have 0; 262 downward vehicles
  / 17,419 observations now have 1. The other 32,110 rejected observations
  retain NULL.
- No schema, API contract, frontend, calibration, media, traffic/safety result,
  Job state, worker configuration or service change. No analysis was requeued.
  The worker launches `verify.py` as a new subprocess, so future execution reads
  the canonical corrected source without a worker restart.
- No credentials were stored in code, task files or this notebook. Used the
  existing local PostgreSQL peer connection for the data repair.

### Verification evidence

- Focused verify, traffic-analysis and carlist API tests: 46 passed, including
  three new regression tests for whole-track direction, unknown motion, and
  the UPDATE / inserted interpolation publication paths.
- `workers/analysis_healthcheck.py` passed with the earth runtime.
- Both data-repair transactions checked that all 95,701 rows' fields other
  than direction have exactly the same ordered JSON-derived fingerprint.
  The repair rolls back on count, state, direction or fingerprint mismatch.
- Fresh read-only verification checked all 485 vehicles / 63,591 observations:
  zero direction mismatches, zero missing valid directions, one direction per
  vehicle. Original video ID 3 has direction 0 on all 206 rows; ID 6 remains
  rejected and NULL on its 6,729 rows.
- `git diff --check` passed. Run remains `qa_required`, Job remains succeeded.

### Known issues and risks

- Filling direction does not supply the missing traffic entry/exit geometry.
  Read-only inspection found no `analysis.traffic_geometry_version` or
  `analysis.traffic_detection_line` rows. The current traffic publication has
  no complete entry/exit trips and NULL travel-time/space-mean-speed statistics;
  existing frontend numeric formatting displays NULL as zero.
- Retracted the earlier claim that zero valid vehicles travel less than 1/4
  or 1/5 of the study section. That audit used the entire 75.6 m calibration
  extent and complete observed trajectories without clipping to the actual
  study entrance/exit. Video ID 3 already starts near the exit signal; its
  23.31 m observed Y displacement includes travel beyond that exit into the
  intersection and cannot establish study-section coverage.
- The exact study entrance/exit stop lines and section length must be aligned
  with the user's intended traffic segment before recomputing those counts.
  No exit geometry, coverage threshold or acceptance policy was changed here.
- Later clarification: the user explicitly defines this trajectory-coverage
  check by LT–RT / LB–RB, with direction 0 upward and direction 1 downward;
  progress strictly below one quarter is invalid (`flag=-1`). Traffic complete-
  trip stop-line geometry remains separate. Read-only coverage audit using the
  actual grid endpoint span, `(2520-1)*0.03 = 75.57 m`, gives a quarter of
  18.8925 m. All 223 upward and 262 downward verified vehicles pass; minimum
  ordered detected/merged endpoint progress is 23.31 m up and 20.61 m down.
  Existing verification already filters the merged vehicle chain by a quarter
  (using robust endpoint medians); its smallest accepted median progress is
  18.9 m. No flags or calculation results were changed by this audit.
- ID unit resolved by explicit user clarification: use the complete merged
  vehicle ID (`flag`) to calculate distance and decide invalidity. Among all
  1,542 raw video IDs, 1,031 have endpoint
  Y progress below the quarter. Of the 510 raw IDs supplying currently valid
  rows, 26 short fragments remain within 21 merged verified vehicles (1,390
  valid observations). Those whole verified vehicles pass. Raw-fragment length
  does not independently invalidate a fragment or its merged vehicle under the
  user's rule; do not describe 26 fragments as 26 invalid cars.
- Final whole-flag audit includes all valid observations, including merged and
  interpolated samples: 485 vehicles / 63,591 rows, zero direction conflicts,
  zero below-quarter vehicles, 485 retained, minimum first/last directed Y
  progress 20.61 m. Per-vehicle metadata and valid flags both count 485. No
  `flag` update or downstream recalculation is needed for these persisted
  coordinates. This is not independent approval of their physical accuracy;
  the user's ID 3 signal/calibration-boundary concern still needs visual QA.
- The user supplied additional visual counterexamples: original video IDs
  2, 5, 7, 8, 6, 9 and 93. Read-only exact ID/mapping checks show all seven
  already have `flag=-1` and rejected identity mappings with
  `insufficient_road_coverage` (some additionally `not_motor_vehicle` or too
  few observations). Their chronological first/last observed Y differences
  are respectively 2.19, 3.09, 0.96, 17.28, 0.27, 6.96 and 0.06 m; all below
  18.8925 m. These examples are correctly excluded from the 485 valid vehicles.
  Numeric verified flags 2/5/6/7/8/9/93 identify different accepted vehicles.
- Confirmed misleading media lineage: `track_oc.py` calls
  `draw_tracking_frame`/`writer.write` before final alias resolution and verify;
  its labels are raw stable IDs and it cannot filter the later `flag=-1` rows.
  `full_analysis.py` runs tracking -> verify -> aerial_replay, and does not
  rerender the existing tracking MP4/HLS after verification. The displayed
  tracking video therefore includes rejected IDs and is not a valid-only video.
  No media or source correction was authorized/made in this diagnostic turn.
- The current repair is scoped to songshan13. Earlier Runs in other cases were
  not backfilled or recalculated. Frontend typecheck baseline remains unchanged.

### Next ordered tasks

1. Continue the user's result-plausibility review of songshan13. Align the
   actual entrance and exit stop lines with the signal locations, distinguishing
   them from image-calibration bounds; report concrete coordinates/verification
   before any separate geometry or traffic recalculation change.
2. The LT–RT / LB–RB quarter check is complete for the current stored values:
   485 merged flags pass, with no additional invalidation. Keep this established
   whole-flag unit, strict `<1/4` rejection, `flag=-1`, and 0/1 direction encoding.
   Next verify calibration and Y-coordinate physical plausibility for the
   user's original-video ID 3 concern; preserve the raw-ID-to-flag mapping.
   If separately directed, repair the backend tracking-video publication to
   render after verification from valid `flag>=0` rows with the final vehicle
   labels; update the corresponding MP4/HLS together and verify all seven
   rejected examples are absent and displayed accepted IDs match carlist.
   Keep the actual-stop-line travel-time audit distinct. Original video ID 6
   is already rejected; keep it excluded from the valid-vehicle population.
3. Address complete-trip travel-time and space-mean-speed calculation under a
   separately directed scope. Do not claim the direction repair resolves it.
4. Retain human calibration/candidate-event QA on the existing completed Run.

### Restrictions for the next session

- Backend-only remains in force; the prior frontend exception was only for
  restoring Site calibration navigation. Do not edit/build frontend assets.
- Use only `/var/www/ssas` and the local SSAS stack; Base44 remains prohibited.
- The direction repair is complete. The user subsequently directed the
  LT–RT / LB–RB quarter-coverage rule and confirmed the whole merged `flag` unit.
  No new signal stop-line definition, calibration publication or requeue is
  authorized by this clarification alone.
- Retain the existing 485 identities and raw anchors; safety pose, clocks and
  current traffic/safety publications were not changed or approved by this task.
- Never store or print credentials provided in the conversation.

## Daily record — 2026-10-02 (authorized Site calibration entry restored; session close)

### Status

The user explicitly authorized only restoring the Site calibration entry:
“允許只恢復這個入口”. That narrow frontend exception is implemented and
deployed. Actual authenticated headless-Chrome navigation, refresh, coordinates
and image rendering passed. No backend API, database, Worker or service change
was made for this entry.

End-of-session checkpoint: the user requested “做筆記，明天繼續”. Stop
implementation here and resume with the user on 2026-10-03 (Asia/Taipei).
This records the next-session handoff, not a scheduled or automatic analysis.

### Previous-day carry-over

The songshan13 carlist-only Run completed all 21 stages with 485 vehicles,
63,591 physical observations, 60,681 valid derivatives and four candidate
events. Its Job succeeded at attempt 7; the Run remains `qa_required` for human
review. Both MP4/HLS roles and report images were verified; test thumbnails and
the shared Site-camera calibration JSON were repaired. Backend trajectory,
conflict and traffic readers now use carlist with the existing API contract
unchanged; all 485 vehicle sample reads passed. The remaining requested issue
was that frontend Site calibration navigation redirected to Projects.

### Today's objective

Restore only the Site-level calibration tab and overview entry using the
existing shared-camera calibration editor and API. Opening the entry must not
enqueue an analysis or change calibration ownership.

### Completed work

- Restored the `地點校正` Site tab, direct `?tab=calibration` URL and overview
  card. A refresh retains the selected calibration tab.
- Added a small entry wrapper that selects an existing Project source matching
  the Site's calibration, then reads the unchanged Project-addressed API. The
  Project ID is only the existing transport path; calibration remains shared
  by the Site's camera, not owned by the Project.
- Reused the existing editor with automatic analysis requests disabled for
  this Site entry. Existing Project editor defaults and explicit save behavior
  are preserved. No save or calibration publication was triggered in testing.
- Added safe loading/error/empty states, role-based read-only presentation and
  a read-only saved-Site snapshot when no matching Project is available. It
  does not select another camera's calibration or request an undefined Project.
- Preserved unrelated dirty Dashboard/Sites files and the pre-existing Site
  deletion UI changes.
- Saved the end-of-session checkpoint in this continuous notebook. No further
  code, data or deployment change was made for the note-taking request.

### Code/data/service changes

- Frontend source: `SiteDetail.jsx`, `SiteOverviewTab.jsx`,
  `SiteCalibrationTab.jsx`; new `SiteCalibrationEntry.jsx`,
  `siteCalibrationEntry.js` and `siteCalibrationEntry.test.js`.
- Built the narrowly authorized frontend change into `frontend/dist`; Nginx
  already serves this directory, so no service reload was needed.
- Generated entry source files and the served index are owned by `eric:eric`.
- No backend source/API contract, PostgreSQL data/schema, analysis result,
  media, authentication, service configuration or Worker was changed.

### Verification evidence

- Seven new entry tests passed. The entry, Run streams and analysis-status
  Node test files all passed. `npm run lint`, `npm run build` and
  `git diff --check` passed.
- `npm run typecheck` still fails on the documented existing JSX typing
  baseline. The final output contains no errors in the new entry component
  or helper; baseline errors were not suppressed.
- Nginx-served index and JS bundle match their local built files by SHA-256.
  The deployed bundle is `index-C70STZg6.js`.
- A separate headless Chrome instance logged in through the normal form and
  opened Site `10000000-0000-0000-0000-000000000001` directly. All sixteen
  original image/geographic coordinate values and `4/4` completion matched.
  Refresh, the overview card and the Site tab each displayed calibration.
- The video thumbnail, loaded satellite map with four control points and
  registered bird's-eye image rendered successfully. The final 1440-pixel
  screenshot was visually inspected; no new clipping or overlap was found.
- Every local API request observed after login was GET, including existing
  project-video and calibration reads. Opening/navigating the entry issued no
  PUT, POST or analysis enqueue. No browser runtime exceptions were observed.
- The isolated Chrome instance was closed after verification; its agent-owned
  temporary profile is removed so test session cookies are not retained.

### Known issues and risks

- The existing repository-wide typecheck baseline and large build-chunk
  warning remain; this entry did not attempt unrelated typing/build refactors.
- Explicit calibration saving was intentionally not exercised because it
  would change the existing shared calibration and invalidate completed work.
  The existing save API/If-Match behavior is unchanged.
- The completed Run still needs human QA. Successful entry/browser checks do
  not approve candidate safety events automatically.

### Next ordered tasks

1. At tomorrow's session start, read this handoff completely, preserve the
   dirty working tree and inspect current service/Job/Run state read-only.
   Resume the existing songshan13 case, not a newly created test fixture:
   Site `10000000-0000-0000-0000-000000000001`,
   Project `10000000-0000-0000-0000-000000000024`,
   Run `10000000-0000-0000-0000-000000000029`,
   Job `10000000-0000-0000-0000-000000000030`.
2. No implementation remains for the narrowly authorized entry restoration.
   Continue from the user's next stated priority; the outstanding review is
   human calibration/candidate-event QA on the completed Run. Retain its
   existing media and do not approve events or requeue analysis automatically.
3. Keep explicit calibration-save verification marked as unperformed and the
   existing typecheck failures marked as baseline. Neither is authorization
   to mutate calibration or expand tomorrow's frontend work.

### Restrictions for the next session

- The user's frontend exception covered only this Site calibration entry.
  The backend-only restriction resumes for all other work; do not infer
  authorization for further frontend edits or rebuilds.
- Keep shared Site-camera calibration ownership and existing frontend-facing
  API paths, parameters and fields. Do not introduce Project-owned calibration.
- Obtain specific direction before expanding backend-system changes. Do not
  add old per-frame writers, requeue the Worker or regenerate verified media.
- Never retain credentials/session tokens in scripts or notebook entries.

## Daily record — 2026-10-02 (API internal carlist reader repair)

### Status

The user explicitly directed continuation after the proposal to repair backend
queries while retaining the existing frontend-facing API contract. The repair
is deployed and normal authenticated real-Run verification passed, including
all 485 vehicle sample endpoints. Existing API paths/parameters/field names
are preserved; the complete OpenAPI contract is identical before/after.

### Previous-day carry-over

The songshan13 carlist-only Run completed all 21 stages, with 485 vehicles,
63,591 physical observations, 60,681 valid derivatives and four candidate
events. MP4/HLS, thumbnails, calibration JSON and report images were verified.
The API implementation reversion still used empty retired per-frame tables,
so vehicle eligibility excluded every physical vehicle and conflict/detail
motion data remained unreadable. The Site calibration UI entry still needs
a separately authorized frontend exception.

### Today's objective

Restore existing trajectory, conflict and traffic reads from the sole current
observation table, without changing API paths, parameters, response field names,
frontend assets, data/schema, calculation results or the Worker.

### Completed work

- Vehicle eligibility and physical motion summaries read `tracking.carlist`;
  retained `normalized_track` rows are per-vehicle metadata, not observations.
- Vehicle samples keep media `time_seconds`, physical time and timestamp,
  speed/acceleration validity, bounding-box aliases, summaries and downsampling.
  Physical timestamps are reconstructed from the unchanged time basis start
  and persisted physical elapsed seconds.
- Conflict geometry reads canonical persisted vehicle centres and physical
  time via the selected physical publication's Run. Participant responses keep
  media/seek `time_seconds` but select their window using the calculation clock.
- Traffic event critical-speed/validity reads use Run/vehicle/frame carlist keys.
- Added ten regression tests covering response shapes, pagination/search,
  downsampling, clocks, fallback, 404, canonical conflict pose and traffic reads.

### Code/data/service changes

- Source: `backend/ssas_api/main.py`, `conflict_routes.py`, `traffic_routes.py`;
  tests: `tests/test_carlist_api_reads.py`.
- No schema, PostgreSQL result, new duplicate observation table, calculation
  requeue, frontend edit/build or Worker reload was made.
- Reloaded only `ssas-api.service` at 00:47:43 CST. It is active on PID
  113516 with zero restarts. The Worker and frontend were not modified/reloaded.

### Verification evidence

- Focused API tests: 41 passed. Canonical `ssas-backend.sh --verify`: 396
  passed; compilation, runtime healthcheck and dependency checks passed.
- No active backend API module refers to the six retired raw/normalized/
  physical per-frame tables. `git diff --check` passed.
- Independent PostgreSQL read confirms 485 vehicles, 63,591 physical samples,
  and 60,681 valid derivatives. Vehicle 1 has 206 samples, valid mean speed
  0.4095454470397464 m/s and maximum 4.687657299228989 m/s.
- Saved the existing public OpenAPI contract before the change for exact
  deployed before/after comparison. Protected frontend tree fingerprint before
  reload: `4b488c439deff884989fc27c22345d9f8f10b618817474cda7087427169ff53e`.
- After reload, API/Nginx health and normal demo login returned HTTP 200.
  Exact deployed OpenAPI equality passed. Frontend source/public/dist grouped
  SHA-256 is unchanged at the same fingerprint.
- Authenticated Project results report the existing succeeded Job, 485 vehicles
  and 63,591 observations. Vehicle pagination returned 200 + 200 + 85 unique
  IDs. Every one of the 485 vehicle sample endpoints passed per-vehicle count
  and mean/max speed/acceleration agreement with its list summary; their full
  sample counts total 63,591. V0001's values match the independent SQL audit.
- Both media/physical clocks, physical timestamps, bbox aliases and 100-point
  downsampling passed. All four conflict details have two nonempty canonical
  centre participant trajectories, with existing response keys preserved.
- Traffic event reads return zero hard-braking events and 67 acceleration
  events with non-null critical speeds. Unauthenticated reads remain 401;
  absent Run/vehicle reads remain 404.
- Final PostgreSQL read confirms the original Job is still succeeded at
  attempt 7, the Run remains `qa_required`, all 21 stages remain succeeded and
  four conflict events remain. No analysis/media was recalculated.

### Known issues and risks

- No browser/mouse-driven UI verification is claimed. Existing Site calibration
  navigation still requires explicit permission for a frontend change.
- Current-state carlist is not a source for historical retired-table samples;
  do not add dual per-frame writers to accommodate historical data.

### Next ordered tasks

1. Obtain explicit permission for the separate frontend change only if the
   user wants the Site-level calibration entry restored.
2. Preserve pending human QA; do not approve the Run automatically. The
   completed pipeline/media and deployed API reader repairs need no requeue.

### Restrictions for the next session

- API URLs, parameter names and response field names must remain unchanged.
- Keep frontend/source/public/dist untouched without a specific exception.
- Do not regenerate analyses/media, alter calibration ownership, add schema,
  write old observation tables or restart/requeue the Worker for this repair.
- Never store credentials or session tokens in scripts or notebook entries.

## Daily record — 2026-10-02 (media verification and test-fixture data repair)

### Status

The completed songshan13 Run has both MP4 files, both complete HLS streams,
eleven report PNG figures and the report cover JPEG. Its shared Site-camera
calibration map also exists. The missing test-video thumbnails were generated
and registered. Normal demo-account login and existing calibration, image,
Run-artifact and HLS HTTP read checks passed. No frontend source, public asset,
dist file, API source,
service or schema was changed during this repair.

### Previous-day carry-over

The carlist-only real Run `10000000-0000-0000-0000-000000000029` completed
all 21 stages; Job `10000000-0000-0000-0000-000000000030` succeeded and the
Run remains `qa_required`. It has 485 verified vehicles and four candidate
events. The earlier API implementation reversion left trajectory readers
using retired sample tables. Separately, manually created test fixtures had
empty calibration JSON and source-video artifact types inconsistent with
the unchanged project-video listing contract.

### Today's objective

Verify generated media independently of the table cutover and repair the
already-authorized test-case data without changing the frontend or API.

### Completed work

- Verified tracking MP4 (2,103,647,726 bytes; 1920x1080) and aerial replay
  MP4 (523,340,115 bytes; 912x2520), each with 13,443 frames and 3,584.8 s
  duration. Both are MPEG-4 Part 2; web playback uses their existing HLS.
- Verified both HLS playlists have ENDLIST and 359 nonempty segments each,
  with total duration 3,584.8 s.
- Verified eleven nonempty report PNG figures. The cover JPEG and the
  registered calibration aerial map also exist; the latter was reused, not
  newly recalculated by this Run.
- Populated the existing calibration's empty image/geographic JSON from its
  already-correct scalar control points. Site-camera ownership, coordinates,
  calibration ID and processing results remain unchanged.
- Repaired the three test source artifacts from `source_video` to the
  existing upload contract's `project_source_video`, including filenames.
- Generated and registered three missing first-frame thumbnail artifacts.

### Code/data/service changes

- PostgreSQL: one calibration JSON representation repair, three source
  artifact metadata/type repairs and three new thumbnail artifact rows.
- New thumbnails are under `trans/songshan13/projects/thumbnails/`, owned
  by `eric:eric`, mode 0644.
- Corrected `trans/songshan13/aerialmap.jpg` from mode 0777 to 0644;
  ownership was already `eric:eric`. Its payload was not changed.
- No frontend edits/build, API source/contract edits, schema changes or
  service reload occurred. Pre-existing dirty frontend files were untouched.

### Verification evidence

- Read-only ffprobe and full playlist/segment existence checks passed.
- Thumbnail byte counts and SHA-256 checksums were computed as eric and
  stored in the three artifact records; file ownership and modes were read
  back with stat.
- A grouped ownership/mode audit of all 793 files under this Run, its two
  HLS directories and the test-thumbnail directory found only `eric:eric 644`.
- The calibration/source repairs committed atomically (UPDATE 1, UPDATE 3).
  Thumbnail registration committed INSERT 3.
- The first registration attempt tried reading exact thumbnail files as the
  PostgreSQL OS user and failed on filesystem permissions; it committed no
  rows. Registration then used the independently verified checksum/size
  values without broadening database-user filesystem permissions.
- After the user directed continuation, normal demo-account login returned
  HTTP 200. Site and project-video reads returned HTTP 200 with the real
  songshan13 Project visible and a valid thumbnail. The already-archived
  30-second Project was correctly excluded and was not unarchived.
- The unchanged Project-addressed calibration GET returned HTTP 200 with
  four image and four geographic control points from the shared Site-camera
  calibration. Two visible thumbnails and the aerial map returned HTTP 200
  with matching registered SHA-256 checksums.
- The Run Artifact GET returned HTTP 200 with 51 available artifacts. All
  eleven report PNGs and the cover JPEG returned HTTP 200 with matching
  checksums. Both registered HLS playlist URLs and their first TS segments
  returned HTTP 200; segment MIME type is `video/mp2t`.
- The initial diagnostic expected three visible Projects; database read-back
  showed that the 30-second fixture had already been archived. The check was
  corrected to preserve this state and the fresh diagnostic passed. No API
  code or Project archive status was changed to make the check pass.
- No mouse-driven browser/UI verification is claimed.

### Known issues and risks

- The Site-level calibration entry is still absent in the current frontend;
  its navigation redirects calibration to Projects. Restoring that UI needs
  explicit permission lifting the frontend restriction for that change.
- The legacy trajectory API reader issue recorded below remains unresolved.
  Correcting fixture metadata does not fix retired-table trajectory reads.
- HTTP media and image reads are verified, but no browser player decode or
  mouse-driven UI verification was performed. Do not claim that was completed.

### Next ordered tasks

1. Resolve the requested trajectory reader direction without changing the
   frontend-facing response contract or adding duplicate per-frame writes.
2. Restore a Site calibration UI entry only after a specific frontend exception
   is explicitly authorized. Retain the completed Run for human event QA.

### Restrictions for the next session

- Do not edit/rebuild frontend source/public/dist without explicit permission.
- Keep calibration shared by the Site's camera; do not make it Project-owned.
- Do not regenerate existing MP4/HLS/maps solely because the trajectory table
  changed. Preserve the completed Run, media and current result rows.
- Never put credentials or session tokens in scripts, commands or this notebook.

## Daily record — 2026-10-02 (songshan13 carlist full-pipeline verification complete)

### Status

The single-table `tracking.carlist` pipeline completed a real local songshan13
Run successfully.  The Job is `succeeded` (attempt 7) and the Run is
`qa_required`, which is the expected post-calculation review state, not a
failure.  All 21 pipeline stages, including every safety calculator, report,
manifest and audit stage, succeeded.

### Previous-day carry-over

The 2026-10-01 cutover had switched writers/readers to carlist but had not
completed a clean real Job.  The first songshan13 attempts exposed three
legacy-contract defects: a retired `track_sample_source` write, a stale Worker
module after source edits, and safety paths that still named or referenced the
retired normalized per-frame sample table.

### Today's objective

Complete the user-authorized real local songshan13 test, correct defects found
by the running pipeline, and verify that current observations are written only
to carlist.

### Completed work

- Restarted the idle `ssas-analysis-worker.service` after focused tests so it
  loaded the repaired source; no active Job was interrupted.
- Corrected the physical safety CSV/TTC/publisher lineage contract to use
  `postgres_carlist_physical_csv_v1` consistently.
- Added and applied migration 049, removing seven obsolete per-frame foreign
  keys to `tracking.normalized_track_sample`.  Run-level foreign keys remain
  the lifecycle boundary; the retired per-frame rows cannot represent
  unverified carlist detections sharing flag `-1`.
- Corrected conflict-geometry's carlist ordering column from `frame_number` to
  `sample.frameid`.
- Reverted the carlist-specific implementation changes in the frontend-facing
  API routes (`main.py`, `conflict_routes.py`, `traffic_routes.py`) and
  restarted `ssas-api.service` at the user's direction.  The API contract is
  again its original implementation; no frontend source was changed.
- Completed Run `10000000-0000-0000-0000-000000000029` for Project
  `10000000-0000-0000-0000-000000000024` using the supplied songshan13 video
  and calibration.  Job `10000000-0000-0000-0000-000000000030` succeeded.

### Code/data/service changes

- Changed `verify.py`, `rebuild_physical_safety.py`, `fhwa_ttc.py`,
  `safety_lineage.py`, `conflict_geometry.py`, focused tests, migration 049,
  and both deployment migration lists.
- The runtime Worker was restarted and remains active.  Output files for this
  Run were created by `eric` with owner/group `eric:eric` and mode 0644.
- `ssas-api.service` was restarted after the API reversion and is active.
- The disposable test Run has 95,701 carlist rows: 63,591 verified
  observations across 485 vehicles, 60,681 valid physical derivatives, and
  no rows in `normalized_track_sample`, `track_sample_source`,
  `physical_track_sample`, or `physical_kinematics_sample` for this Run.

### Verification evidence

- Focused regression checks passed: 67 tracking/physical/full-analysis Worker
  tests, 48 physical-safety/TTC/publish checks, and 25 conflict-geometry,
  publication and orchestration checks.
- `analysis_healthcheck.py`, Python compilation of changed modules,
  `bash -n` for deployment scripts, and `git diff --check` passed.
- Database read-back confirms all 21 stages succeeded, 51 registered available
  artifacts, 6 published TTC samples, 4 candidate events, and 485 traffic
  vehicle summaries.  No foreign key remains to
  `tracking.normalized_track_sample`.

### Known issues and risks

- This Run is deliberately `qa_required`: a reviewer must inspect the 4
  candidate events before treating it as approved analysis.  Do not silently
  change it to approved.
- The restored legacy API implementation reads the retired per-frame tables,
  while this Run intentionally writes no such rows.  It therefore cannot show
  this carlist-only Run.  Resolving that requires an explicit choice: preserve
  the API response contract while reading carlist internally, or add a
  compatibility data layer for the old readers.  Do not choose or implement
  either without user direction.
- The report and replay artifacts are large; retain them while QA is in
  progress.  The older failed-attempt history is intentionally retained in the
  same durable Job audit trail.

### Next ordered tasks

1. Perform the normal human QA review of the four candidate events and either
   approve or reject the Run through the authorized workflow.
2. Exercise authenticated API reads for the completed Run once the requested
   demo-account login verification is explicitly in scope.
3. Retire or isolate historic compatibility utilities only after any required
   legacy data migration plan is approved.

### Restrictions for the next session

- Do not reset or delete the completed songshan13 Run or its artifacts while
  QA is pending.
- Keep frontend sources/dist untouched; this was backend-only work.
- Do not add a second per-frame trajectory writer or reintroduce foreign keys
  to `normalized_track_sample` for current carlist results.

## Daily record — 2026-10-01 (single-table carlist cutover in progress)

### Status

The source tree now has the carlist writer and the main verify, physical-time,
physical-kinematics, safety-export, API trajectory, conflict and traffic
readers switched to `tracking.carlist`.  This is not deployed and no new Job
has been run, so end-to-end operation is not yet verified.

On 2026-10-01 a real local songshan13 test case was created from the supplied
video path.  After the first real Run exposed an obsolete per-frame audit FK,
the carlist verify writer was corrected to stop writing that duplicate audit
table.  The replacement full analysis Job is running under the existing
`eric` Worker; do not restart the Worker while this Job is active.

### Previous-day carry-over

The reset repair restored the eight immutable metric definitions and created
the 27-column `tracking.carlist` schema.  At the final read-only check the
database had zero `core.analysis_job`, `core.processing_run` and
`core.video_asset` rows, and zero carlist rows; the formerly reported failed
Job has therefore already been removed by external test-data cleanup.  The
prior per-frame sample tables may still exist as schema, but the requested new
pipeline must no longer depend on them for current data.

### Today's objective

Complete the single-table source cutover, eliminate active old per-frame-table
reads, and establish a safe end-to-end Job verification path.

### Completed work

- `track_oc.py` writes initial detections directly to carlist.
- `verify.py` reads/writes carlist and retains only per-track summaries and
  identity/audit tables; it no longer requires `normalized_track_sample`.
- Physical time and kinematics now enrich the same carlist rows rather than
  copy per-frame rows to later-stage tables.
- Full-analysis exports, traffic, conflict geometry, reports, replay, and the
  main trajectory API read carlist fields for their per-frame input.
- TTC, PET, PPET, DRAC, MDRAC, BR, SGAP and TGAP provenance/publisher checks
  name carlist as their persisted trajectory source.  Pose rebuild and
  frame-interval utilities also use carlist.
- Created the requested road-section Site `臺北市松山路一段`, using the existing
  songshan13 active calibration and the supplied four image/geographic control
  point pairs.  Its Project references `videos/songshan13.mp4` below the
  configured `/home/eric/data` root (1920×1080, 3.75 fps, 13,443 frames).
- Queued the full local analysis Job for that Project.  At handoff time it had
  passed preflight and was running `track_oc`; replacement Run ID ends in
  `0029`, Job ID ends in `0030`.

### Code/data/service changes

- Source and regression tests changed only; migrations 046–048 had already
  been applied.  No service was restarted and no Job was queued or requeued.
- The carlist per-row contract is: raw detection/bbox and bottom-centre input,
  verified `flag`, calibrated metres, optional physical time, and canonical
  pose/speed/acceleration.  `normalized_track`, run metadata and qualification
  tables remain run/per-vehicle support data, not duplicate observations.

### Verification evidence

- Python compilation passed for API and changed pipeline modules.
- The combined focused suite passed 161 tests: Full Analysis, Worker, API,
  tracking/verify, physical time/kinematics, traffic/conflict, pose, and all
  eight safety calculators/publishers.
- `git diff --check` passed.

### Known issues and risks

- No clean new Job has passed all stages, so real PostgreSQL COPY/update,
  Worker execution, artifact output and current safety publication remain
  unverified together.  There is currently no Site/Project/Run/video in the
  database from which to create a legitimate disposable Job.
- Remaining old-table references are confined to historic/auxiliary utilities
  (road-section/SUMO helpers, historic conflict/TTC helpers and acceleration
  validation) and Worker failed-run cleanup.  The latter only deletes old
  failed-Run leaf rows required by their old foreign keys; it does not read or
  write current pipeline observations.
- The deployed service still runs the previous source until an approved
  verification/deployment step; do not describe this as live completion.
- The supplied demo email already existed as an active local account.  Do not
  record or expose its password; verify its login through the normal auth path
  separately if needed.
- The original real Run exposed `track_sample_source`'s foreign key to the
  retired `normalized_track_sample`.  `verify.py` now keeps only carlist
  observations and per-vehicle/segment identity metadata, and does not write
  the duplicate per-frame source audit rows.  Focused 67-test regression
  coverage passed before replacement Run `0029` was queued.

### Next ordered tasks

1. Convert or isolate the remaining active auxiliary readers and make Worker
   failed-run cleanup carlist-aware without retaining old-table dependencies.
2. Run the complete focused regression suite and inspect SQL parameter/order
   paths.
3. Once a test Site/Project/video and calibration exist, queue one disposable
   short Job and verify all stages, carlist counts, safety results, API reads
   and file ownership before service activation.

### Restrictions for the next session

- Do not requeue the old failed Job or reset data without direct instruction.
- Do not deploy/restart services until a clean disposable Job has passed the
  full pipeline.
- Keep all generated files owned by the runtime user (`eric`) and do not put
  secrets in source, commands or this record.

## Daily record — 2026-10-01 (reset reference-data repair)

### Status

The development-data reset script now preserves and idempotently restores the
eight required analysis metric definitions.  Recovery migration 046 has
restored the eight missing definitions to the live database; no Job was
requeued or otherwise altered.

The first safe phase of the single-table trajectory migration is also applied:
`tracking.carlist` exists but no writer or reader has been switched yet.  This
keeps the running pipeline on its fully verified legacy path until the complete
atomic cutover is ready.

### Previous-day carry-over

A newly queued analysis Job failed during TTC publication because the current
`analysis.metric_definition` table is empty.  Investigation identified the
untracked development reset script as the only repository source that directly
deletes this required reference table without reseeding it.

### Today's objective

Repair the reset script so future development resets cannot remove required
metric definitions.

### Completed work

- Removed `DELETE FROM analysis.metric_definition` from
  `sql/reset_ssas_table_data.sql`.
- Removed reset handling for both `analysis.metric_definition` and
  `analysis.metric_version`; they are immutable metric registry data, not
  per-Run calculation output.
- Moved the non-cascading `core.aerialdata_dataset.source_artifact_id` nulling
  to the beginning of the reset, before any Artifact-dependent cleanup.
- Added and applied migration 046, which restores those same definitions in a
  single transaction without overwriting existing codes.
- Added migration 046 to the normal deployment verification and activation
  sequence, so a later activation remains safe and repeatable.

### Code/data/service changes

- Changed the untracked development reset SQL, migration 046, deployment
  migration lists, and this handoff.
- Inserted exactly eight rows into `analysis.metric_definition`.  No existing
  definition was overwritten; no reset, Job, Worker, service, permission, or
  other production configuration was changed.
- Added and applied migration 047 to create an empty `tracking.carlist` with a
  non-frame-unique technical row identity, canonical/raw pose fields, and
  run/frame and run/flag indexes.  Existing pipeline data was not copied or
  deleted, and active source continues to use legacy sample tables.
- Added and applied migration 048 to remove unused generic QA JSON, synthetic,
  per-row publication-lineage, and redundant pose columns before any carlist
  row was written.  The table now has 27 calculation-focused columns.

### Verification evidence

- Static SQL inspection confirms reset no longer deletes or reseeds either
  metric registry table; migration 046 remains the idempotent repair source
  for the eight baseline definitions.
- Read-only foreign-key inventory confirms all ten references to
  `storage.artifact`; `aerialdata_dataset.source_artifact_id` is now cleared
  before the eventual Artifact delete.
- `bash -n deploy/activate-integrated-layout.sh deploy/ssas-backend.sh` and
  `git diff --check` passed.
- `psql -v ON_ERROR_STOP=1 -f migrations/046_restore_metric_definitions.sql`
  committed successfully with `INSERT 0 8`; read-back verified exactly the
  eight expected codes.
- Failed Job `484c8e10-9f4c-42b9-b101-ef15ea23de26` remains `failed`, attempt
  1, with its original completion time.
- Migration 047 committed successfully; PostgreSQL reports all 37 intended
  columns before the controlled simplification.  Migration 048 committed
  successfully; PostgreSQL reports the final 27-column schema.  The focused
  `track_oc` regression suite passed (13 tests) after
  confirming no partially switched writer was left active.
- `physical_time._load_verified_samples()` now prefers verified `carlist`
  observations when present and otherwise reads the legacy normalized tables;
  Python compilation and `git diff --check` passed.  No current Run uses the
  new branch because carlist is empty.
- `publish_physical_tracks()` now updates physical time and calibrated
  bottom-centre metres in carlist when a Run uses carlist; legacy Runs retain
  the old physical-track sample publication path.  Focused physical-time tests
  passed (12 tests).

### Known issues and risks

- The TTC publisher still reports an unhelpful `NoneType` exception if a
  required reference definition is absent.  Add an explicit guard and
  regression test before treating that failure mode as robustly handled.

### Next ordered tasks

1. On explicit direction, add publisher guard coverage for a missing metric
   definition, then run a
   deliberately authorized Job verification.
2. Complete the single-table cutover as one deployment: update all three
   writers, provide a read-compatible layer for every downstream query, then
   compare an isolated short Run before retiring duplicate sample writes.
3. Review the case/HLS root permission policy separately; active services and
   current output run as `eric`, but legacy `www-data` uploads remain.

### Restrictions for the next session

- Do not run `sql/reset_ssas_table_data.sql` against a non-disposable database.
- Do not requeue the failed Job without explicit authorization.
- Preserve runtime output ownership as the activation-selected Ubuntu user.

## Daily record — 2026-10-01 (first Site creation entry point)

### Status

The empty-dashboard action now opens the existing Site creation form directly.
This is a frontend-only navigation fix; no Site was created during verification.

### Previous-day carry-over

The Site list and detail pages already show owner/admin-only actions labelled
`刪除`; the running backend's actual deletion behavior is documented separately
and is outside this UI-navigation change.  The user is independently cleaning
database data and did not authorize backend or database changes for this task.

### Today's objective

Make `建立第一個調查地點` from an otherwise empty dashboard take the user
straight to the existing new-Site dialog instead of the empty Site list.

### Completed work

- Changed the empty-dashboard link to pass an explicit `create=1` navigation
  intent to the Site list.
- Made the Site list consume that intent, immediately open its existing
  `新增調查地點` dialog, then remove only that one query parameter from the URL.
- Preserved other possible query parameters and preserved the regular
  `/sites` navigation behavior.

### Code/data/service changes

- Changed only `frontend/src/pages/Dashboard.jsx` and
  `frontend/src/pages/Sites.jsx`.
- Rebuilt the existing frontend distribution.  No backend source, API,
  database schema/data, worker, service, or Nginx configuration was changed.

### Verification evidence

- `npm run lint` passed.
- `npm run build` passed (existing Browserslist-age and bundle-size warnings
  only).
- `git diff --check` passed.
- With a fresh zero-Site test account, clicking `建立第一個調查地點` navigated
  to `/sites`, automatically displayed the `新增調查地點` dialog, and did not
  submit or create a Site.

### Known issues and risks

- The compiled frontend files are cacheable for a year by Nginx.  A browser
  that previously cached the old hashed bundle must receive the rebuilt asset;
  the new build has a new asset hash.
- This does not change the backend's delete/archive semantics.

### Next ordered tasks

1. Continue frontend-only Site UI work only when explicitly requested.
2. Keep the permanent-delete backend activation and trajectory-storage redesign
   as separate, explicitly approved backend tasks.

### Restrictions for the next session

- Do not alter backend APIs, PostgreSQL, workers, services, or Nginx for this
  UI behavior without explicit user direction.
- Do not submit a Site-creation form merely to test this navigation path.

## Daily record — 2026-09-30 (single-table trajectory redesign proposal)

### Status

The user requested a design manual before authorizing any tracking schema or
pipeline change.  The review draft is available at
`docs/tracking-carlist-redesign.md`; no migration, Worker, API, service, or
database data was changed for this proposal.

### Previous-day carry-over

The current analysis pipeline persists overlapping per-frame trajectory data
in `tracking.raw_track_sample`, `tracking.normalized_track_sample`,
`tracking.physical_track_sample`, and
`tracking.physical_kinematics_sample`.  This duplication produced an
unacceptable number of rows from a short video.  The permanent Site-delete
source work remains separately documented below and requires live smoke
testing before being relied on for important data.

### Today's objective

Document a lean, single-table trajectory model for user review, without
silently imposing unique constraints or changing the running system.

### Completed work

- Added a review-only design for `tracking.carlist` as the sole per-frame
  vehicle-observation table.
- Recorded the requested meanings: `frameid` is not unique, `flag` is the
  OC-SORT vehicle ID, and `flag=-1` represents an invalid trajectory.
- Specified integer `direction` and why raw pixel bottom-centre and canonical
  metre centre coordinates have separate purposes.

### Code/data/service changes

- Added only `docs/tracking-carlist-redesign.md`.
- No source, schema, migration, service configuration, live table, or data
  change was made.

### Verification evidence

- Cross-checked the proposal against the existing initial tracking schema and
  documented pipeline table references.
- The document explicitly avoids a primary key and unique constraint on the
  proposed observation table.

### Known issues and risks

- Existing traffic, kinematics, safety, report, video and API readers still
  depend on the current multi-table schema.  They must be changed together in
  an explicitly approved implementation before the new table can be used.
- The exact valid-flag starting value (`0` or `1`) and whether off-road YOLO
  detections need durable retention remain user decisions.

### Next ordered tasks

1. User reviews `docs/tracking-carlist-redesign.md` and confirms the two
   remaining data rules.
2. On explicit direction, prepare a migration and a concrete source-file
   change list; do not alter the live pipeline before that review.
3. Verify old/new output equivalence on a short disposable video before
   retiring the old per-frame writes.

### Restrictions for the next session

- Do not add a unique constraint to `(run_id, frameid)` or otherwise prevent
  multiple cars in one frame.
- Do not modify database schema or pipeline implementation from this design
  draft without explicit user approval.

## Daily record — 2026-09-30 (permanent Site deletion in progress)

### Status

User explicitly authorized changing `DELETE /api/sites/{site_id}` from logical
archival to permanent database deletion with Site-specific files moved to a
recoverable server Trash. Source implementation and verification are complete;
activation is pending the normal administrator deployment.

### Previous-day carry-over

Site UI labels use `刪除`, but the backend still performed logical archival.

### Today's objective

Implement the existing DELETE contract with owner/admin authorization, safe
active-job cancellation, child-to-parent deletion, audit evidence, and exact
casename-only Trash handling.

### Completed work

- Added validated, same-filesystem atomic move/restore helpers for the exact
  case-data and HLS directories into `.Trash-ssas` below each respective root.
- Replaced the Site DELETE handler with owner/admin-only permanent deletion.
  It locks the Site, cancels queued/running Calibration and Analysis Jobs,
  moves only exact casename-owned directories to Trash, calls the child-first
  database cleanup procedure, and writes `site.deleted` audit evidence.
- Added migration 045: run-scoped physical-trajectory cleanup indexes and a
  security-definer `core.delete_site_owned_data(uuid)` procedure. It removes
  restrictive physical-track dependencies first, then Run results/jobs,
  Project/video/time data, calibration/aerialdata, Artifacts, Camera, and Site.
- Updated API service write allowances and the activation script so the HLS
  Trash and migration are included in a normal deployment.
- Updated the analysis Worker heartbeat: cancellation/deletion now causes the
  running subprocess to stop rather than continue toward publication.

### Code/data/service changes

- Changed `backend/ssas_api/main.py`, `workers/full_analysis_worker.py`,
  `deploy/ssas-api.service`, `deploy/activate-integrated-layout.sh`, and
  `deploy/ssas-backend.sh`; added migration 045 and focused tests.
- No Site, database row, media/HLS directory, or currently installed service
  configuration was changed during source verification.

### Verification evidence

- Focused deletion/Worker/template tests: 9 passed.
- Full `./deploy/ssas-backend.sh --verify`: 386 passed; analysis runtime
  healthcheck passed.
- Python compilation, shell syntax checks, and `git diff --check` passed.

### Known issues and risks

- The running API still archives until the administrator activation loads this
  source and migration.
- Files moved to `.Trash-ssas` are intentionally retained; this task does not
  add automated Trash expiration or irreversible filesystem deletion.

### Next ordered tasks

1. During the next administrator deployment, run the standard activation,
   confirm migration 045 succeeds, and verify API/Worker health.
2. On a deliberately created disposable Site, test owner/admin 204, non-owner
   403, unknown/no-access 404, database absence, and exact data/HLS Trash
   presence.
3. Inspect the database delete plan and elapsed time on representative large
   tracking data before using permanent deletion on an important Site.

### Restrictions for the next session

- Do not use permanent Site deletion on non-disposable data until the live
  deployment smoke test confirms Worker cancellation and child-first cleanup.
- Trash only exact `<casename>` direct-child directories; never use globs.

## Daily record — 2026-09-30 (Site delete labels and dashboard entry)

### Status

The user-facing Site action is now consistently labelled `刪除` and available
from both the Site list and Site dashboard.  Each entry uses a confirmation
dialog with `取消` and `確認刪除`.  The existing backend remains intentionally
unchanged: its DELETE endpoint currently performs logical archival only.

### Previous-day carry-over

The Site list already called the existing owner/admin DELETE endpoint, but
called the action `封存` and did not provide the equivalent control from the
Site dashboard.  The user explicitly requested frontend-only wording and UI
improvements; physical deletion is deferred.

### Today's objective

Use the user-facing term `刪除`, provide a clear confirm/cancel interaction,
and expose the same operation from the Site dashboard without changing backend
behavior.

### Completed work

- Replaced user-visible archive action labels, toast copy, iconography, and
  confirmation text with `刪除`.
- Removed archived Sites from the frontend's normal loaded list and removed
  the user-facing archived filter, so a successfully deleted Site leaves the
  normal Site list immediately.
- Added an owner/admin-only `刪除` button to the Site dashboard header.  It
  opens the same clear confirm/cancel pattern; successful completion returns
  to the Site list.
- Retained role gating: analysts and other non-owner/admin members receive no
  delete control, and already archived Sites receive none.

### Code/data/service changes

- Changed only `frontend/src/pages/Sites.jsx`,
  `frontend/src/pages/SiteDetail.jsx`, rebuilt `frontend/dist`, and updated
  this handoff under the user's explicit frontend-only authorization.
- The backend DELETE endpoint, database retention, physical media, access
  control, Worker, Nginx, and all analysis behavior remain unchanged.

### Verification evidence

- `npm run lint`: passed.
- `npm run build`: passed.
- `git diff --check`: passed.
- Vite retained its non-failing informational warnings about stale Browserslist
  data and a main bundle above 500 kB.

### Known issues and risks

- The UI term is `刪除`, but current backend behavior is logical archival.
  No physical Site/Project/Calibration/Artifact/media deletion occurs in this
  work; changing that requires a separately authorized backend retention and
  cleanup design.

### Next ordered tasks

1. With a deliberately selected non-production Site, visually verify delete
   confirmation/cancel from both list and dashboard as an owner/admin.
2. Verify an analyst/non-owner account sees no delete control.
3. Do not implement physical deletion until separately directed.

### Restrictions for the next session

- This task authorizes frontend wording and interaction only; do not change
  the backend DELETE semantics.
- Keep the confirmation dialog and owner/admin visibility check in both UI
  locations.
- Do not delete Site data, media, or database rows as part of this work.

## Daily record — 2026-09-30 (Site archive action clarity)

### Status

The Site list now presents the existing logical-deletion capability as a clear,
role-gated frontend archive action.  It calls the existing Site DELETE API;
no backend, database, worker, service, or authorization policy was changed.

### Previous-day carry-over

The aerial-replay renderer source was updated with larger visual markers,
thicker trails, and red/white ID badges.  It is verified but awaits an
administrator restart of `ssas-analysis-worker.service` before future Jobs
load it.  The first-video draft Calibration bootstrap and runtime Ubuntu-user
ownership alignment remain in place.

### Today's objective

Make Site deletion safe, understandable, and visually clear in the frontend,
while retaining the established recoverable archive semantics and existing
owner/admin backend authorization.

### Completed work

- Confirmed the existing `DELETE /api/sites/{site_id}` API archives rather
  than physically deletes a Site and already restricts it to workspace
  owner/admin members with an audit event.
- Changed the Site-list selected-item action from an icon-only destructive
  control to an explicit `封存` button with an archive icon and calm amber
  styling.
- The archive action is rendered only for owner/admin members and never for
  an already archived Site, avoiding a predictable 403 and preventing a
  misleading repeat action.
- The existing confirmation dialog and API call are retained.  After a
  successful archive, selection moves to the next non-archived Site so the
  page does not leave a misleading actionable archived selection.

### Code/data/service changes

- Changed `frontend/src/pages/Sites.jsx`, rebuilt `frontend/dist`, and
  updated this handoff under the user's explicit frontend-only authorization.
- No backend source/API behavior, database row/schema, Artifact, media,
  analysis calculation, Worker, Nginx, or service configuration changed.

### Verification evidence

- `npm run lint`: passed.
- `npm run build`: passed.  Vite emitted its pre-existing informational
  warning that the main bundle exceeds 500 kB and its Browserslist data is
  seven months old; neither is a build failure.

### Known issues and risks

- Site deletion remains recoverable archival, not physical data/media purge.
  A hard-delete workflow would require separately approved retention and
  cleanup design.
- The existing analysis Worker restart for the prior aerial-replay renderer
  source is still pending an administrator credential; this Site UI change
  does not depend on it.

### Next ordered tasks

1. As an owner/admin, visually verify the Site list's archive confirmation and
   post-archive selection with a deliberately selected non-production Site if
   a real archive is desired.
2. As an analyst/non-owner member, verify the archive action is absent.
3. Do not physically purge a Site, Project, Calibration, media, or historical
   result without a separately explicit retention/deletion instruction.

### Restrictions for the next session

- Preserve `DELETE /api/sites/{site_id}` as an owner/admin logical archive;
  do not reinterpret it as physical deletion.
- Keep archive confirmation in the frontend and retain the backend as the
  authorization authority.
- No backend change is authorized by this Site UI task.

## Daily record — 2026-09-29 (aerial replay overlay legibility)

### Status

The source for future calibrated aerial-replay MP4/HLS media now renders a
larger, canvas-proportional measured-position marker, thicker trajectory line,
and a red ID badge with a white border and white text.  The calibrated canvas
remains 912 × 2520 where that is the active Calibration size.  The analysis
Worker restart required to load this source was not completed because this
session does not have the required administrator credential.

### Previous-day carry-over

All case-data writing services run as the non-root Ubuntu account that starts
activation.  The newly created Site's failed Calibration Job remains failed
and must not be retried without explicit direction.  The first-video flow
creates the Camera's sole draft Calibration and later uploads require its
active state.

### Today's objective

Improve the readability of visual-only calibrated aerial replay overlays in a
fitted tall player, without changing calibrated positions, the background
image dimensions, pipeline order, artifact access, safety calculations, or
existing media.

### Completed work

- Added a reference-canvas overlay scale using the Calibration's smaller image
  dimension; a 912 × 2520 canvas has scale 1.0.
- Increased the visual position-marker radius from the retired fixed 8 px to
  14 px at that reference size, and increased trajectory-line thickness in
  the same proportion.
- Replaced the unboxed white ID text with a clipped-to-canvas red badge,
  white outer border, and white text.  The marker's centre remains the exact
  measured calibrated coordinate; no lane snapping or coordinate conversion
  is performed.
- Added renderer coverage for the scaled marker, red/white badge, and canvas
  scale.  No existing MP4, HLS playlist, Artifact row, Job, Processing Run,
  database data, API, Nginx configuration, or frontend file was changed.

### Code/data/service changes

- Changed only `aerialdata/aerial_replay.py`,
  `tests/test_aerial_replay.py`, and this handoff.
- The `aerial_replay` stage, `aerial_replay_video` and `aerial_replay_hls`
  Artifact types, HLS paths, manifest contract, ownership model, and all
  calculation inputs are unchanged.
- An attempted `ssas-analysis-worker.service` restart was not performed:
  `sudo` requested an administrator password unavailable to this session.
  Therefore the currently running Worker has not yet loaded the source change.

### Verification evidence

- Focused aerial-replay tests: 4 passed.
- `git diff --check`: passed.
- `./deploy/ssas-backend.sh --verify`: 383 passed; analysis runtime healthcheck
  passed.

### Known issues and risks

- A privileged administrator must restart only
  `ssas-analysis-worker.service` before the renderer affects a future Job.
- Existing HLS remains direct Nginx static media by the user's explicit
  decision; this visual-only task does not change the established access
  model.

### Next ordered tasks

1. From an administrator terminal, run
   `sudo systemctl restart ssas-analysis-worker.service` and confirm it is
   active.
2. On a deliberately selected future analysis Job, verify the generated
   aerial MP4/HLS uses the larger marker, thicker trail, and red/white badge
   while its output dimensions and calibrated positions remain unchanged.
3. Do not overwrite an existing Run merely to preview this visual-only change
   without explicit direction.

### Restrictions for the next session

- Do not modify `frontend/src`, `frontend/public`, or `frontend/dist`.
- Do not change HLS authorization, Nginx, Artifact ownership/access level,
  dimensions, coordinates, pipeline order, safety calculations, or SUMO use
  as part of this visual overlay task.
- Services that write output must continue to run as the activation-selected
  non-root Ubuntu account; Nginx remains read-only for case media.

Last updated: 2026-10-01 Asia/Taipei (empty-dashboard first-Site action now opens the existing creation dialog; no backend or database change)

## Daily record — 2026-09-29 (runtime Ubuntu-user ownership alignment)

### Status

All SSAS services that create or write case data now run as the Ubuntu backend
user that initiated activation, rather than mixing a web-service account with
the analysis account.  The affected new-Site case directory has been retargeted
to that same owner, resolving the Calibration Worker's directory-creation
failure.  PostgreSQL administration and service database access remain under
the user's declared `postgres` policy.  No frontend file was changed.

### Previous-day carry-over

The restored first-video flow created a new Project and draft Camera
Calibration successfully, but its Calibration Worker failed with
`PermissionError` when creating `calibration/`.  The Site data directory had
been created by a differently configured API service account while the
Calibration Worker ran as the Ubuntu backend user.

### Today's objective

Unify runtime file-writing identity with the Ubuntu backend user selected at
activation, repair only the confirmed failing Site directory, and keep the
frontend and unrelated case data untouched.

### Completed work

- Replaced hard-coded systemd `User=`/`Group=` values in the API, analysis
  Worker, Calibration Worker, and thumbnail-backfill service templates with
  activation-time placeholders.
- The activation procedure now resolves the invoking Ubuntu account, primary
  group, and home directory, renders the installed units from those values,
  and uses the same home-derived paths for the analysis environment and case
  data.  It stores no new runtime configuration file or account secret.
- Updated the active alternative API template and the installed Nginx
  data-video alias to avoid a hard-coded home directory in future activation.
- Activated the rendered service units and changed ownership only of the
  affected `site-e0540a49` data tree to the active Ubuntu backend account.
- Did not retry or alter the failed Calibration Job; the user must explicitly
  resubmit it from the existing Calibration workflow when ready.

### Code/data/service changes

- Changed only deployment/runtime-user templates, deployment activation logic,
  the narrow template regression test, and this handoff.  No frontend source,
  frontend build artifact, database schema/data, analysis result, or media
  payload was changed.
- Changed ownership only under the confirmed failing
  `/home/eric/data/trans/site-e0540a49` directory.  No other case directory
  was recursively changed.
- Activated `ssas-api.service`, `ssas-analysis-worker.service`,
  `ssas-calibration-worker.service`, thumbnail backfill, and Nginx through the
  recoverable deployment procedure.  Backup:
  `deploy/backups/20260929-092818-before-activation/`.

### Verification evidence

- Deployment-template and first-video focused tests: 9 passed.
- Complete `./deploy/ssas-backend.sh --verify`: 381 passed; analysis runtime
  healthcheck passed.
- Activation repeated the 381-test verification and passed `nginx -t`.
- Read-only post-activation check: API, analysis Worker, Calibration Worker,
  and Nginx are active; direct API health returned HTTP 200 with database
  `ssas`.
- The affected Site root, Project directory, and upload directory now have the
  same Ubuntu backend user and group as the active writing services.
- `git diff --check` passed.

### Known issues and risks

- The previously failed Calibration Job remains failed by design.  Ownership
  repair does not fabricate success or rerun it automatically.
- Activation must be initiated by the intended non-root Ubuntu backend user;
  root-only invocation without that identity is rejected to avoid silently
  assigning case data to root.

### Next ordered tasks

1. With explicit user direction, resubmit the selected Project Calibration
   from the existing UI and verify it creates the Calibration output directory
   and reaches a terminal state.
2. Verify one later new-Site upload creates its Site data tree under the same
   active Ubuntu backend user without any manual ownership correction.

### Restrictions for the next session

- Do not hard-code a particular Ubuntu user or group in service templates,
  case-data paths, or activation logic.
- Keep PostgreSQL under the declared `postgres` policy and do not expose its
  credential.
- Do not modify `frontend/src`, `frontend/public`, or `frontend/dist`.
- Do not alter other Site/Project directories, failed Jobs, or database rows
  without explicit user direction.

### Runtime identity decision — 2026-09-29

The user clarified the operating rule: SSAS is administered as a local Ubuntu
backend system.  Every service that writes case files must run as the Ubuntu
account that starts backend activation, and all generated case files must be
owned by that same account and its primary group.  This is unrelated to web
application login identities, which remain authorization records only.

Do not hard-code an account name.  At activation, resolve the invoking
non-root Ubuntu account from the system account database and render the API,
analysis Worker, Calibration Worker, and thumbnail service units with that
user, group, and home directory.  The home-derived runtime paths are
`<runtime-home>/anaconda3/envs/earth/bin/python` and
`<runtime-home>/data/trans`.  Do not add a separate runtime-account settings
file or retain account secrets.  Activation without a non-root initiating
Ubuntu account must fail rather than assigning file ownership to root.

PostgreSQL is a separate service identity and follows the user's declared
`postgres` policy; do not conflate it with Linux file ownership.  Nginx may
retain its read-only web-serving account because it is not a case-data writer.

The selected new-Site Calibration remains failed solely from the earlier
directory permission error.  Its directory ownership has been repaired, but
the Job was intentionally not retried.  Re-submit only with explicit user
direction.

## Daily record — 2026-09-29 (new-Site first-video Calibration bootstrap restored)

### Status

The local backend once again accepts the first Project video for a newly
created Site/Camera.  In the same upload transaction it creates the Camera's
sole `draft` Calibration v1, creates the Project and Video Asset, and returns
the Calibration status for the existing Project-Calibration workflow.  No
existing Site, Project, Camera, Calibration, media file, Job, or service was
modified.

### Previous-day carry-over

The Camera-single-Calibration model requires one Camera-owned Calibration to
be shared by later Projects.  The intended first-video flow was: create a Site
and Camera without a Calibration; upload the first video; create that Camera's
sole draft Calibration and Project; submit the Project's control points;
publish the Calibration as active after successful worker conversion; and only
then queue analysis.  Later videos use the now-active Calibration directly.

### Today's objective

Restore only the missing first-video bootstrap path that had made a new Site
return HTTP 409 before creating its first Project.

### Completed work

- Changed `create_project_upload()` to lock the Camera and inspect its sole
  Camera-owned Calibration rather than requiring an already-active one.
- When none exists, it now creates draft Calibration v1, records it on the
  Camera, and attaches it to the new Project in the same transaction.
- When a Calibration exists but is not active, later uploads remain rejected;
  this preserves the requirement that only the initial Project can establish
  the Camera calibration.
- Added `calibration_status` to the first-video upload response and added a
  regression test for draft Calibration creation.  The established active
  Calibration upload test remains covered.

### Code/data/service changes

- Changed only `backend/ssas_api/analysis_jobs.py`,
  `backend/ssas_api/main.py`, and `tests/test_analysis_jobs.py`.
- No frontend source/build artifact, migration, PostgreSQL data, runtime media,
  Worker, Nginx, or service configuration was changed.  The normal backend
  activation was completed after verification; its recoverable backup is
  `deploy/backups/20260929-081050-before-activation/`.

### Verification evidence

- Focused upload/schema tests: 7 passed.
- `./deploy/ssas-backend.sh --verify`: 379 passed; analysis runtime healthcheck
  passed.
- `git diff --check`: passed.
- Activation re-ran the 379-test verification, passed `nginx -t`, and completed
  successfully.  `ssas-api.service`, `ssas-analysis-worker.service`,
  `ssas-calibration-worker.service`, and `nginx.service` are active; direct
  API health returned HTTP 200 with database `ssas`.

### Known issues and risks

- A real first-video upload is intentionally not exercised by this source
  verification because it creates a Project, Calibration, Artifacts, and media
  data.  Perform it only with a deliberately selected new Site/video.
- Do not modify the Camera's existing active Calibration or any existing
  Project merely to test this path.

### Next ordered tasks

1. With explicit authorization and a selected new Site/video, verify one real
   first upload returns HTTP 201 with `calibration_status: "draft"`, then use
   the existing Project Calibration flow to publish it.
2. Verify a second video for that Camera attaches the active Calibration and
   does not create another Calibration row.

### Restrictions for the next session

- Backend-only: do not edit `frontend/src`, `frontend/public`, or
  `frontend/dist`.
- Do not alter unrelated application code, existing Sites/Projects/Camera
  Calibrations, database rows, media, Jobs, or services without explicit user
  direction.
- Keep one Camera-owned Calibration v1 per Camera; do not create or clone a
  Calibration for later Projects.

## Daily record — 2026-09-25 (end-of-day aerial replay pipeline handoff)

### Status

The backend aerial replay pipeline and its manifest contract are implemented,
verified, and loaded by the active analysis worker. The selected retry Job
`8d480ff4-6f29-405d-8fc2-102ec189d0b0` and its Run
`1f6e3cd8-4cb0-4989-a58c-a17e70ab8e95` remain failed from the earlier manifest
schema error; they were intentionally not requeued or manually finalized.

### Previous-day carry-over

The complete-analysis pipeline produced tracking overlay HLS but had no
reliable bird's-eye replay stage or registered `aerial_replay_hls` Artifact.
The API already supported valid registered aerial HLS paths, so the missing
work was a backend renderer, managed HLS publication, Artifact registration,
and final audit requirement.

### Today's objective

Implement and activate a calibration-based aerial replay Artifact pipeline,
then repair any pipeline-contract failure it exposed without modifying the
frontend or inventing a retry outcome.

### Completed work

- Added `aerialdata/aerial_replay.py`: it reads only the Run's verified
  `tracking.normalized_track_sample` calibrated positions, maps them with the
  active Calibration grid scale onto its aerial map, and produces one MP4 frame
  per source frame.
- Added the resumable `aerial_replay` pipeline stage after tracking
  verification. It atomically replaces replay MP4/HLS outputs on recovery,
  validates the HLS VOD through the existing publisher, and registers
  `aerial_replay_video` plus `aerial_replay_hls` with a managed
  `/hls/<casename>/<run-id>/aerial/index.m3u8` path.
- Added `aerial_replay_hls` as a required final-audit Artifact and recorded
  replay in Run Manifest generation/runtime health checks.
- Diagnosed the 21:24 failure: HLS and both aerial replay Artifact rows were
  successfully produced, but Run Manifest validation rejected the newly added
  stage/type because its schema enums had not been updated.
- Added `aerial_replay` to permitted manifest stage names/stages and
  `aerial_replay_video` to permitted Artifact types, with schema regression
  coverage.
- Restarted `ssas-analysis-worker.service` after each verified source update;
  it is active and now loads the renderer and manifest correction.

### Code/data/service changes

- Added `aerialdata/aerial_replay.py` and `tests/test_aerial_replay.py`.
- Changed `aerialdata/full_analysis.py`,
  `aerialdata/contracts/run-manifest.schema.json`,
  `tests/test_run_manifest.py`, and `workers/analysis_healthcheck.py`.
- The analysis worker was restarted. No frontend, API stream contract,
  PostgreSQL schema/data/result, Nginx, SUMO, or existing media file was
  changed deliberately. No Job/Run was requeued, reset, deleted, or marked
  successful.

### Verification evidence

- Renderer/HLS/pipeline/API-route focused tests: 28 passed before the schema
  repair.
- Manifest/replay/HLS/pipeline focused tests: 27 passed after the repair.
- `./deploy/ssas-backend.sh --verify`: 378 passed; analysis runtime healthcheck
  passed.
- `git diff --check`: passed.
- Read-only PostgreSQL inspection confirms the failed Run has available
  `aerial_replay_video` and `aerial_replay_hls` Artifacts; its HLS playlist is
  `/var/lib/nginx/hls/site-4eaa3e31/1f6e3cd8-4cb0-4989-a58c-a17e70ab8e95/aerial/index.m3u8`.

### Known issues and risks

- Job `8d480ff4-6f29-405d-8fc2-102ec189d0b0` and Run
  `1f6e3cd8-4cb0-4989-a58c-a17e70ab8e95` remain failed because the old attempt
  encountered the now-fixed schema error. The source repair does not publish a
  Run Manifest retroactively.
- A same-Run retry must use the established safe recovery workflow. Do not
  manually create a manifest, mark the Job/Run successful, or infer success
  from the existing HLS files.

### Next ordered tasks

1. Obtain explicit direction before requeueing the failed Run through the
   safe same-Run recovery workflow.
2. After terminal success, verify `run_manifest`, final audit, authenticated
   Artifact API `aerial_replay_hls.stream_path`, playlist/segments, and the
   Analysis Overview playback.
3. Keep the frontend unchanged: it must consume only the registered API path
   and retain an honest unpublished state when absent.

### Restrictions for the next session

- Backend-only: do not edit `frontend/src`, `frontend/public`, or
  `frontend/dist`.
- Do not restore a SUMO/network replay path; bird's-eye media must use active
  Calibration geometry and verified calibrated tracking positions.
- Do not retry, reset, delete, or manually finalize the failed Job/Run without
  explicit user authorization for that recovery action.

## Daily record — 2026-09-25 (aerial replay manifest schema repair)

### Status

The 21:24 analysis attempt for Run `1f6e3cd8-4cb0-4989-a58c-a17e70ab8e95`
correctly rendered and published the aerial replay media, but failed only when
validating its Run Manifest because the versioned schema did not permit the
new `aerial_replay` stage and `aerial_replay_video` Artifact type. That schema
gap is repaired and the analysis worker has been restarted. The failed Job
`8d480ff4-6f29-405d-8fc2-102ec189d0b0` was not requeued automatically.

### Previous-day carry-over

The newly implemented aerial replay pipeline creates a calibrated tracked MP4,
converts it to managed HLS, registers `aerial_replay_hls`, and requires that
Artifact before final audit. The manifest schema remained on its prior enum set.

### Today's objective

Make the Run Manifest contract recognize the already-implemented aerial replay
pipeline outputs, without changing existing calculated results or retrying a
failed Job without a deliberate recovery decision.

### Completed work

- Added `aerial_replay` to the permitted manifest stage names and Artifact
  stages.
- Added `aerial_replay_video` to the permitted manifest Artifact types.
- Added a schema regression test proving a manifest containing both values is
  accepted.
- Restarted `ssas-analysis-worker.service`; it is active and loads the schema
  correction.
- Read-only PostgreSQL verification confirms the failed Run already has
  available `aerial_replay_video` and `aerial_replay_hls` Artifacts alongside
  its tracking, report, and safety Artifacts. The missing item is the manifest,
  not the HLS media or HLS Artifact registration.

### Code/data/service changes

- Changed `aerialdata/contracts/run-manifest.schema.json` and
  `tests/test_run_manifest.py`.
- Restarted the analysis worker. No frontend, API contract, schema migration,
  database result/data, Nginx, or media file was changed by this repair.
- No failed Job or Processing Run was requeued, reset, or deleted.

### Verification evidence

- Focused manifest/replay/HLS/pipeline tests: 27 passed.
- `./deploy/ssas-backend.sh --verify`: 378 passed; runtime healthcheck passed.
- `git diff --check`: passed.
- Read-only PostgreSQL check: Job and Run remain `failed`, while both aerial
  replay Artifact types are available for Run
  `1f6e3cd8-4cb0-4989-a58c-a17e70ab8e95`.

### Known issues and risks

- The failed Run cannot receive a Run Manifest or terminal success merely from
  this source correction; it needs an explicitly selected same-Run recovery or
  other approved retry workflow.
- Do not manually mark its Job/Run successful or fabricate a manifest outside
  the pipeline's normal validation/publication path.

### Next ordered tasks

1. Decide whether to requeue this same failed Run through the established safe
   recovery workflow.
2. After a successful retry, verify `run_manifest`, the final audit, the
   authenticated Artifact API `stream_path`, and HLS playlist segments.
3. Confirm the authenticated Analysis Overview consumes only the returned
   `aerial_replay_hls.stream_path`.

### Restrictions for the next session

- Backend-only. Do not modify frontend source, generated assets, or infer an
  aerial HLS URL in the frontend.
- Keep the replay derived solely from active Calibration geometry and verified
  calibrated tracked positions; do not restore SUMO/network replay.
- Do not retry, reset, delete, or manually finalize the failed Job/Run without
  an explicit recovery instruction.

## Daily record — 2026-09-25 (aerial replay HLS Artifact pipeline implemented)

### Status

The complete-analysis source now generates a calibrated bird's-eye replay MP4,
publishes it as HLS, registers `aerial_replay_hls`, and requires that Artifact
in the final pipeline audit. Source verification is complete and
`ssas-analysis-worker.service` has been restarted successfully, so future Jobs
load this pipeline.

### Previous-day carry-over

The tracking overlay MP4/HLS was published by `track_oc`, but the pipeline had
no stage that rendered calibrated tracked positions onto the Calibration aerial
map or registered the API-consumed `aerial_replay_hls` Artifact.

### Today's objective

Implement the missing backend-only aerial replay Artifact pipeline without
restoring SUMO/network replay or changing the frontend Artifact API contract.

### Completed work

- Added `aerialdata/aerial_replay.py`, which reads only the Run's verified
  `tracking.normalized_track_sample` calibrated positions, maps ground metres
  using the active Calibration grid scale, and writes one bird's-eye MP4 frame
  per source-video frame on the active Calibration aerial map.
- Added the resumable `aerial_replay` pipeline stage after track verification.
  It atomically replaces the MP4/HLS outputs on retry, validates the HLS output
  through the existing `video_hls.py` publisher, and records both replay MP4
  and HLS Artifacts.
- Registered `aerial_replay_hls` with its stored, traversal-safe
  `/hls/<casename>/<run-id>/aerial/index.m3u8` `metadata.path_url`.
- Added `aerial_replay_hls` to the final artifact audit and added the replay
  stage to the Run Manifest and runtime healthcheck inputs.
- Added renderer regression tests for calibrated pixel conversion and source
  frame-count preservation.

### Code/data/service changes

- Changed `aerialdata/full_analysis.py` and `workers/analysis_healthcheck.py`.
- Added `aerialdata/aerial_replay.py` and `tests/test_aerial_replay.py`.
- No frontend, API contract, database schema/data, Nginx, or SUMO component was
  changed. No existing Run was requeued or modified. The analysis worker was
  restarted after verification and is active.

### Verification evidence

- Focused replay/HLS/pipeline/API-route tests: 28 passed.
- `workers/analysis_healthcheck.py`: passed.
- `./deploy/ssas-backend.sh --verify`: 377 passed; runtime healthcheck passed.
- `git diff --check`: passed.

### Known issues and risks

- Existing already-completed Runs are intentionally not backfilled by this
  source change. A deliberate same-Run recovery or a new analysis Job is
  required to publish their new replay Artifact.
- The HLS Artifact is published only after the completed playlist exists; a
  failed rendering/transcode leaves the stage failed and prevents final audit.

### Next ordered tasks

1. Run one explicitly selected analysis/recovery, then verify its registered
   `aerial_replay_hls` API `stream_path`, playlist/segments, and final audit.
2. Confirm the authenticated Analysis Overview loads the API-returned stream
   path; do not add a frontend fallback.

### Restrictions for the next session

- Backend-only. Do not modify frontend source, generated assets, or the
  API-only aerial stream contract.
- Render from the active Calibration aerial map and verified calibrated tracked
  positions only; do not restore a SUMO/network replay path.
- Do not mark a Run successful unless its `aerial_replay_hls` Artifact is
  available with a valid managed `/hls/.../index.m3u8` path.

## Daily record — 2026-09-24 (deferred aerial replay Artifact pipeline repair)

### Status

No implementation was made for this item. Source inspection confirms that the
complete-analysis pipeline publishes the tracking overlay MP4/HLS but does not
yet reliably create the required bird's-eye replay Artifact
`aerial_replay_hls`. This is a backend pipeline gap, not a frontend issue.

### Previous-day carry-over

The Analysis Overview consumes an aerial replay only from the registered Run
Artifact API path. A missing `aerial_replay_hls.stream_path` must remain an
honest unpublished state; it must never be inferred in the frontend.

### Today's objective

Identify whether the bird's-eye replay requirement is already implemented in
the current full-analysis pipeline and, if not, record the exact backend work
for the next session.

### Completed work

- Inspected `aerialdata/full_analysis.py`, `track_oc.py`, `video_hls.py`, the
  Artifact API whitelist, and related tests.
- Confirmed `aerial_replay_hls` is accepted by the Artifact API, but the
  normal pipeline currently creates only tracking overlay media/HLS and does
  not register the aerial HLS Artifact.

### Code/data/service changes

- Documentation and source inspection only for this deferred item.
- No pipeline, worker, database, frontend, Nginx, or media change was made.

### Verification evidence

- The pipeline's tracking stage supplies `--hls-output` for tracking media.
- The final Artifact audit currently requires `tracking_overlay_video` and
  report/safety Artifacts, but not `aerial_replay_hls`.
- `backend/ssas_api/run_artifacts.py` already whitelists
  `aerial_replay_hls` for an API-returned HLS stream path when its registered
  metadata is valid.

### Known issues and risks

- An analysis cannot truthfully make the Analysis Overview's bird's-eye pane
  available until the aerial MP4, HLS playlist, and Artifact registration are
  all complete.
- Do not add a frontend path fallback or construct a playlist URL from a Run
  ID, case name, or filename.

### Next ordered tasks

1. Render a bird's-eye MP4 from tracked, calibrated vehicle positions using
   the active Calibration homography.
2. Convert that MP4 through `video_hls.py` to an `index.m3u8` playlist under
   the managed HLS root.
3. Register one available `storage.artifact` of type `aerial_replay_hls` with
   a valid `metadata.path_url` pointing to that playlist.
4. Require `aerial_replay_hls` in final Artifact audit before the Run can be
   marked successful; add focused tests and run an end-to-end worker check.

### Restrictions for the next session

- Backend-only. Do not modify frontend source, generated frontend assets, or
  the API-only aerial-stream contract.
- Use the Calibration homography and tracked positions; do not restore any
  SUMO/network replay path.
- Publish the Artifact only after the playlist exists and has a valid,
  traversal-safe `/hls/.../index.m3u8` `metadata.path_url`.

## Daily record — 2026-09-24 (report conversion repair, cleanup status, and API note)

### Status

LibreOffice report conversion was repaired for the headless analysis worker and
the worker was restarted. The failed Project cleanup for
`67fa5875-80c8-49c6-9ba9-97f321419ddb` is not complete: long deletion
transactions were deliberately terminated before commit after unexpectedly
slow physical-tracking cleanup. No partial deletion was committed.

### Previous-day carry-over

A newly uploaded Project completed its analysis stages but failed in report
generation because LibreOffice attempted to open an X11 display. The browser
must refresh to load its current Job polling bundle.

### Today's objective

Repair headless report conversion, document the frontend API contract, and
remove the failed Project only through a safe, verifiably complete database
operation.

### Completed work

- Replaced LibreOffice's X11 `gen` VCL setting with headless `svp`, removed
  inherited `DISPLAY`, and selected explicit Writer DOCX/PDF export filters.
- Added report-converter environment regression coverage; focused report plus
  full-analysis tests passed (17 tests), runtime healthcheck passed, and an
  isolated no-display DOCX/PDF smoke conversion succeeded.
- Restarted `ssas-analysis-worker.service`; it reported active.
- Added root `api.md`, a Chinese frontend-facing summary of authentication,
  Project upload, explicit analysis start, Job polling, result, Run, and
  health APIs.
- Attempted Project cleanup revealed slow existing physical-tracking foreign
  key cleanup. All attempts were terminated before commit; the Project is
  still present. Two targeted cleanup indexes were created:
  `tracking.physical_track_sample(run_id)` and
  `tracking.safety_track_qualification(run_id)`.

### Code/data/service changes

- Changed `aerialdata/report_artifacts.py` and
  `tests/test_report_artifacts.py`.
- Added `api.md`.
- Added the two PostgreSQL cleanup indexes above; no API contract, frontend,
  Nginx, or completed analysis result was changed.

### Verification evidence

- `pytest tests/test_report_artifacts.py tests/test_full_analysis.py -q`: 17
  passed.
- `workers/analysis_healthcheck.py`: passed.
- Actual isolated LibreOffice conversion with no `DISPLAY` created both DOCX
  and PDF files.
- `git diff --check`: passed.

### Known issues and risks

- Do not claim Project `67fa5875-80c8-49c6-9ba9-97f321419ddb` or its Run
  `48a73b25-3ee8-4dc9-918a-ec67db56936e` deleted until a post-commit database
  query proves their absence.
- The current deletion path is too slow for ordinary cleanup despite its small
  row count; inspect its execution plan and remaining foreign-key indexes
  before another destructive retry.

### Next ordered tasks

1. Diagnose the exact slow physical-tracking cleanup query with PostgreSQL
   execution-plan evidence.
2. Delete the failed Project transactionally and verify Project, Run, Job,
   stage, and Artifact row absence after commit.
3. Re-upload the replacement Project video and let the normal upload workflow
   issue the analysis request.

### Restrictions for the next session

- Do not leave an active destructive transaction running without an explicit
  completion or rollback outcome.
- Do not use table-wide `TRUNCATE`, disable foreign keys, or delete shared
  Site/Camera/Calibration data to accelerate Project cleanup.
- Do not modify frontend source or generated frontend assets.

## Daily record — 2026-09-24 (headless LibreOffice report conversion repair)

### Status

The analysis worker's report conversion is repaired and the worker has been
restarted. The failed Job `aef3d807-25dd-4129-bb83-d016266101a5` remains
failed; it was not automatically requeued.

### Previous-day carry-over

A newly created Project successfully queued and ran complete analysis, but
failed only at report generation because LibreOffice attempted to use X11 from
the systemd worker environment.

### Today's objective

Make DOCX and PDF report conversion reliably headless in the analysis worker,
without changing frontend behavior or automatically repeating a failed Run.

### Completed work

- Diagnosed the root cause: the report converter forced LibreOffice's `gen`
  VCL plugin, which requires an X11 `DISPLAY`.
- Changed report conversion to remove inherited `DISPLAY`, use the headless
  `svp` VCL plugin, and select explicit Writer DOCX/PDF export filters.
- Added regression coverage for the isolated converter environment.
- Restarted `ssas-analysis-worker.service`; it reported `active` after the
  restart.

### Code/data/service changes

- Changed `aerialdata/report_artifacts.py` and
  `tests/test_report_artifacts.py`.
- No frontend, database schema, API contract, Nginx, or result row changed.
- No failed Job or Processing Run was retried or deleted.

### Verification evidence

- Focused report plus full-analysis tests: 17 passed.
- `workers/analysis_healthcheck.py`: passed.
- A real no-`DISPLAY` smoke conversion using `svp` and isolated XDG paths
  produced both DOCX and PDF files.
- `git diff --check` passed.

### Known issues and risks

- The failed Job must be deliberately requeued only after confirming its
  existing Run's publication state; do not blindly create a duplicate Run.
- Browser sessions that still issue high-frequency Project-result requests
  have an older frontend bundle loaded. A browser refresh loads the current
  one-minute polling behavior; no frontend change is part of this repair.

### Next ordered tasks

1. Inspect the failed Run's current rows and stage state.
2. Requeue that same Run under the existing safe recovery workflow.
3. Confirm report-artifact generation completes and the Job reaches a terminal
   succeeded state.

### Restrictions for the next session

- Keep LibreOffice conversion headless and independent of X11/desktop state.
- Do not automatically retry failed analysis Jobs solely because worker source
  changed.
- Do not modify frontend source or generated frontend assets.

## Daily record — 2026-09-24 (failed draft Project database cleanup)

### Status

The user-authorized database cleanup for failed draft Project
`597eaee9-32c7-482e-b89e-9d5adfccf700` is complete. The Project and all of
its database-only dependent rows were deleted; its shared Camera Calibration
was retained.

### Previous-day carry-over

The current Camera model has one active Calibration/homography shared by its
Projects. A failed newly created Project must not delete that shared record.

### Today's objective

Remove the failed Project's database records without affecting shared Site,
Camera, Calibration, or any other Project.

### Completed work

- Read-only inventory confirmed the Project was a draft with no Processing
  Run, analysis Job, or Calibration Job.
- Deleted the Project in one PostgreSQL transaction.
- The database cascade removed its one video asset and two Project Artifacts.

### Code/data/service changes

- Deleted only the specified Project and its database dependencies.
- No source, schema, migration, service, Nginx, shared Calibration, or
  filesystem media was changed.

### Verification evidence

- PostgreSQL reported `DELETE 1` and committed successfully.
- Post-commit checks confirm zero remaining Project, video-asset, Artifact,
  and Processing Run rows for the UUID.
- The shared Calibration `1fb99da0-675f-4a3b-89b9-645cd4011f04` still exists.

### Known issues and risks

- This was database-only cleanup. Any orphaned on-disk upload files were not
  inspected or removed.

### Next ordered tasks

1. Recreate/upload the Project only when a replacement source video and
   calibration workflow are ready.
2. If storage reclamation is needed later, inspect Project-specific media
   paths first and remove only confirmed orphan files under a separate
   authorization.

### Restrictions for the next session

- Do not delete shared Site, Camera, or Calibration rows when removing a
  Project.
- Keep Project cleanup transactional and verify dependent-row absence after
  commit.

## Daily record — 2026-09-24 (frontend-triggered analysis interaction)

### Status

The SSAS frontend and local backend source now implement the agreed workflow:
the frontend requests a Project analysis only after its own Calibration/upload
decision, and the backend queues durable work and writes results. The built
frontend is ready. The live API already serves the authenticated POST route,
but an administrator restart is still required to load this entry's tightened
role check and current v4/v6 Job metadata.

### Previous-day carry-over

The local API had `POST /api/projects/{project_id}/analysis`, and Calibration
completion no longer auto-enqueued analysis. The frontend had not called that
route, so neither an initial Calibration completion nor a later video upload
could initiate analysis through the agreed contract.

### Today's objective

Connect the Project Calibration/upload frontend workflow to the authenticated
analysis API without reintroducing backend-driven automatic enqueue.

### Paused design — resume next session

The user identified a regression in the first-video bootstrap workflow and
asked that the following design be retained for implementation tomorrow. Do
not change the backend until the backend owner takes this work.

Required first-video workflow:

```text
create Site + Camera with no video and no Calibration
→ upload first video
→ create first Project + that Camera's sole draft Calibration
→ open Project Calibration
→ user chooses a usable, non-black reference frame (not a fixed first frame)
→ user supplies four image/geographic control-point pairs
→ 儲存並轉換 publishes homography, calibration aerialmap, and aerialdata
→ frontend explicitly POSTs Project analysis after Calibration success
```

Required backend contract/behavior:

- `PUT /api/sites/{site_id}/project-video` must create the first Project even
  when Camera has no active Calibration. It must create/attach the Camera's
  sole `draft` Calibration and return `project_id`, `calibration_id`, and
  `calibration_status: "draft"`; it must not reject the first upload with 409.
- A later same-Camera video must attach the one active Calibration and go
  directly to frontend-requested analysis, without opening Calibration or
  cloning Calibration.
- Replace the fixed upload thumbnail at FFmpeg `-ss 0.04` as the Calibration
  reference. Calibration submission must carry a user-selected
  `reference_time_seconds` or `reference_frame`; backend extracts/persists the
  matching reference image and validates control-point pixels against it.
- Calibration worker must atomically change draft to active only after
  homography/aerialmap/aerialdata publish succeeds; first Project analysis is
  still only frontend-triggered by `POST /api/projects/{project_id}/analysis`.
- Preserve session authorization, Project lock/single pending Run, and durable
  queue rules. No long analysis in the HTTP request.

Acceptance sequence: a brand-new Site accepts its first video and opens draft
Project Calibration; the user selects a nonzero reference frame; conversion
publishes one active Camera Calibration; the first Project can then POST
analysis; a second video skips Calibration and queues analysis directly.

### Completed work

- After a Calibration Job succeeds, the Project Calibration page requests
  `POST /api/projects/{project_id}/analysis` once when the Project has no
  current/pending Run.
- A newly uploaded later video checks the shared Camera Calibration. When it
  is active, the frontend stays on the Project list and immediately requests
  its one analysis Job; the thumbnail/result link remains disabled until the
  Job completes. It opens the Calibration page only when the homography is not
  active. Existing non-stale Project results are not requeued merely by
  reopening the Calibration page.
- A recalibrated Project with `analysis_stale=true` is eligible for one new
  frontend-triggered analysis request.
- While Calibration or complete analysis is queued/running, the Calibration
  page disables point editing, clearing, and **儲存並轉換**. It re-enables only
  after the Job reaches a terminal state (including a displayed failure).
- A Job created in this browser is polled through
  `GET /api/analysis-jobs/{id}`. A Job created in another tab/browser is still
  detected through `pending_run_id`; the backend Project lock remains the
  authoritative cross-session duplicate-prevention mechanism. An otherwise
  idle Calibration page refreshes its shared state every 30 seconds so it also
  becomes disabled without requiring a failed click.
- During complete analysis, the frontend polls once per minute until it reads a
  terminal Job state, then re-enables the relevant controls. It does not infer
  timing from duration, FPS, or frame count.
- A new Project's locked thumbnail now presents a high-contrast analysis card:
  an indeterminate cyan pulse until stages arrive, then checkpoint progress and
  the current stage. A terminal failure uses the existing error presentation,
  not a perpetual spinner.
- Fixed Project deletion UI error `Unexpected end of JSON input`: the shared
  frontend API client now returns `null` for HTTP 204/205 without attempting
  JSON parsing. Project archive remains a backend-owned operation.
- New same-site Project upload now checks the shared Calibration: when active,
  it stays on the Project list and POSTs analysis directly; only a non-active
  Calibration redirects to the Calibration page. The thumbnail/result entry is
  locked while the new Project is checking, queued, or running.
- The API source now restricts analysis-start requests to owner/admin/analyst
  members and aligns newly queued Job metadata with
  `full-analysis-v4-physical-no-sumo` and the v6 zone-independent Conflict
  Point policy.
- Renamed the Calibration page's copy to describe the Camera's fixed
  homography rather than the retired Project-owned Calibration invariant.

### Code/data/service changes

- Changed `frontend/src/components/sites/SiteCalibrationTab.jsx`,
  `frontend/src/components/sites/SiteProjectsTab.jsx`,
  `frontend/src/pages/ProjectCalibration.jsx`,
  `backend/ssas_api/analysis_jobs.py`, `backend/ssas_api/main.py`, and the
  current analysis-job metadata test.
- Rebuilt `frontend/dist` under the user's explicit frontend authorization.
- No database schema, database result, Nginx configuration, or Worker service
  configuration was changed.

### Verification evidence

- `./deploy/ssas-backend.sh --verify`: 372 passed; analysis runtime healthcheck
  passed.
- Frontend `npm run lint` and production Vite build passed.
- Focused backend API helper tests: 13 passed.
- `git diff --check` passed.
- Live unauthenticated POST to the registered analysis route returns HTTP 401;
  `/api/health` returns HTTP 200 with database `ssas`.
- Frontend lint/build passed after the one-minute polling, locked-thumbnail,
  direct-new-Project POST, and analysis pulse-card changes.

### Known issues and risks

- `sudo -n systemctl restart ssas-api.service` requires an administrator
  password in this session. Until that restart, the already-running API has
  the route but not this entry's latest source-level role check and v4/v6
  metadata constants.
- The first real authenticated Project flow remains to be exercised after API
  reload. Do not use the historical failed Songshan Run as a blind retry test.
- Diagnosed 2026-09-24 live upload/analysis failures; do not treat a frontend
  spinner as evidence of a running worker:
  - Initial `songshan12.mp4` upload failed before Project creation because
    `analysis_jobs.create_project_upload()` queried unqualified `status` after
    joining Camera and Calibration (`AmbiguousColumn`). Backend fix: qualify
    Camera and Calibration columns.
  - A subsequent upload successfully created a Project, but its analysis POST
    initially failed because source queried nonexistent
    `calibration.homography_image_to_ground`; schema uses
    `calibration.homography_matrix`.
  - Once that API issue was corrected/restarted by the backend owner, an
    analysis Job was claimed and later failed at report conversion because
    LibreOffice was invoked without a usable headless/display configuration
    (`soffice.bin X11 error: Can't open display`).
  - The current `songshan14` Run started normally and is producing the
    tracking HLS playlist and segments. The Analysis Overview right pane needs
    `aerial_replay_hls`, not `tracking_overlay_hls`. Its required aerial HLS
    Artifact is not produced or registered: `video_hls.py` is preflighted but
    no aerial replay generation/publication stage is called by
    `FullAnalysis.run()`.

### Next ordered tasks

1. From an administrator terminal, restart `ssas-api.service`.
2. Verify owner/admin/analyst POST returns HTTP 202 with exactly `project_id`,
   `run_id`, `analysis_job_id`, and `status=queued`; verify unauthorized role
   receives 403 and incomplete Calibration/source-video conditions return 409.
3. In the UI, exercise one new Project through Calibration completion and one
   later same-site video upload; confirm each starts exactly one Job and that
   `GET /api/analysis-jobs/{id}` progresses through queued, running, and a
   terminal state. Confirm save/convert remains disabled for that whole
   interval; repeat from a second session and confirm it receives 409 while
   the first Project Job is active.
4. Backend owner: add the missing aerial replay pipeline stage: render the
   homography-based bird's-eye MP4, convert it to HLS, and publish one
   `aerial_replay_hls` Artifact with valid `metadata.path_url`. Verify the
   Analysis Overview right player receives it through `/api/runs/{run_id}/artifacts`.
5. Backend owner: fix headless LibreOffice report conversion, then retry a
   clean Project Run and verify terminal failure state is surfaced by the
   frontend rather than an indefinite spinner.

### Restrictions for the next session

- Keep the frontend as the trigger of analysis intent. Do not restore implicit
  Calibration-success auto-enqueue.
- Do not modify SSAS backend source, API contracts, database, workers, or
  services unless the user separately provides the backend change; the backend
  owner makes those changes.
- Keep backend authentication, role checks, readiness validation, durable Job
  creation, and single-active-Job protection.
- Keep the single Camera homography architecture; do not recreate per-Project
  Calibration records.

## Daily record — 2026-09-24 (single Camera homography restored)

### Status

One fixed Camera now has exactly one active Calibration/homography.  The
duplicate Project-owned Calibration rows introduced by migration 042 have been
removed from PostgreSQL.  Project creation and the existing Project-addressed
Calibration API now use the Camera-owned canonical row; no frontend change was
made.

### Previous-day carry-over

The prior deployed model incorrectly created one Calibration v1 per Project,
including cloned Calibration datasets and artifacts for later videos from the
same fixed Camera.  The active Songshan Calibration was the intended canonical
homography.

### Today's objective

Restore the fixed-installation invariant: one Site Camera, one current
Calibration/homography, shared by all of that Camera's Projects.

### Completed work

- Added and applied `migrations/044_camera_single_calibration.sql`.
- Retained active Calibration `1fb99da0-675f-4a3b-89b9-645cd4011f04` as the
  sole canonical Songshan Camera Calibration; deleted the two duplicate rows.
- Retargeted all three Projects and four Processing Runs to that UUID.
- Removed Project-owned Calibration triggers/indexes and replaced them with
  one-Calibration-per-Camera and one-active-Calibration-Job-per-Camera
  indexes.
- Changed Project upload creation to attach the existing active Camera
  Calibration rather than insert a draft/clone.
- Fixed Project-upload Camera lookup to qualify `camera.site_id` and
  `camera.status`, preventing PostgreSQL's ambiguous `status` 500 when a
  second video such as `songshan12.mp4` is uploaded.
- Fixed the analysis-start query to read `calibration.homography_matrix` under
  the pipeline-compatible `homography_image_to_ground` snapshot alias;
  `songshan12`'s earlier POST 500 created no Run or Job and is ready for a
  frontend-triggered retry.
- Changed Calibration publishing to update the one Camera row in place and
  mark affected Projects stale; analysis remains explicitly frontend-triggered.

### Code/data/service changes

- Changed `backend/ssas_api/analysis_jobs.py`,
  `backend/ssas_api/project_calibrations.py`, `workers/calibration_job.py`,
  `workers/full_analysis_smoke.py`, and `deploy/ssas-backend.sh`; added
  targeted coverage in `tests/test_analysis_jobs.py` and
  `tests/test_analysis_route_schema.py`.
- Added migration 044 and applied it to local PostgreSQL.
- Historical Calibration Job output Artifacts were retained for foreign-key
  lineage, but obsolete calibration aerialmaps are unavailable and no longer
  represent usable Calibration records.
- No frontend, Nginx, or media payload change was made.

### Verification evidence

- PostgreSQL query confirms one Camera, one active Calibration, three Project
  references, four Processing Run references, and the new Camera-scoped
  uniqueness indexes.
- Focused tests: 15 passed.
- Project-upload SQL regression coverage and Calibration API tests: 14 passed.
- Analysis-route schema regression plus focused upload/Calibration tests:
  15 passed.
- Python compilation, `git diff --check`, and
  `workers/analysis_healthcheck.py` passed.
- Restarted `ssas-api.service` and `ssas-calibration-worker.service`; both are
  active, and `http://127.0.0.1:8000/api/health` returned HTTP 200.
- Restarted `ssas-api.service` after the upload SQL repair; its health endpoint
  again returned HTTP 200.
- Restarted `ssas-api.service` after the analysis-start schema repair; it is
  active and its health endpoint returned HTTP 200.

### Known issues and risks

- The historical Songshan downstream analysis failure remains separate; do not
  retry it merely because Calibration ownership has been corrected.

### Next ordered tasks

1. Add authenticated route coverage for shared Camera Calibration behavior.
2. Verify the existing Calibration GET/PUT contract with a non-mutating
   authenticated request.
3. Separately inspect the failed retained Songshan Run before any retry.

### Restrictions for the next session

- Never create, clone, or version a Calibration per Project.
- A recalibration updates the one Camera Calibration in place; do not create
  an old/new homography history chain.
- Do not modify frontend source or generated assets without separate explicit
  authorization.

## Daily record — 2026-09-23 (frontend-triggered analysis API implemented)

### Status

Frontend controls whether to calculate. The authenticated local API now queues
one complete analysis on request; calibration completion does not auto-enqueue.
Work is paused at the user's direction.

### Previous-day carry-over

Calibration previously auto-enqueued a full analysis. The user required the
frontend to own that business decision and the backend to only execute a
requested calculation.

### Today's objective

Provide one frontend-triggered backend analysis API and remove calibration's
implicit analysis trigger.

### Completed work

- Added `POST /api/projects/{project_id}/analysis` with no request body.
- It verifies access/readiness, creates a Processing Run and durable Job, and
  returns `project_id`, `run_id`, `analysis_job_id`, and `queued`.
- Removed automatic enqueue from calibration completion.
- Frontend polls `GET /api/analysis-jobs/{analysis_job_id}`.

### Code/data/service changes

- Changed `backend/ssas_api/main.py` and `workers/calibration_job.py`.
- Restarted `ssas-api.service` and `ssas-calibration-worker.service`; both
  were active. No frontend, schema, Nginx, or media change was made.

### Verification evidence

- API/worker compilation passed.
- Focused analysis-job and worker tests: 8 passed.
- `git diff --check` passed.

### Known issues and risks

- The historical Songshan recalculation failure remains separate from this API
  contract and must not be retried blindly.

### Next ordered tasks

1. Add authenticated route coverage for the new POST endpoint.
2. Have the frontend call it after its own coordinate-conversion decision.
3. Separately inspect the historical Run before any retry.

### Restrictions for the next session

- Do not restore calibration-completion auto-enqueue.
- Do not edit frontend code without separate authorization.


## Daily record — 2026-09-23 (Project analysis trigger and concurrency decision)

### Status

The agreed future interaction is that the frontend decides when to request a
Project analysis and calls `POST /api/projects/{project_id}/analysis` without
a body. The backend returns the queued Project/Run/Job identifiers; the
frontend polls `GET /api/analysis-jobs/{analysis_job_id}` until the Job is
terminal. Implementation is deferred to the next session.

### Previous-day carry-over

The current calibration-success workflow automatically queues complete
analysis. A Project-result page can poll Job status and already exposes
durable stage records, but the desired product contract makes the frontend the
explicit trigger for analysis after the appropriate user workflow.

### Today's objective

Agree the division of responsibility before changing the automatic
Calibration-to-analysis handoff or frontend workflow.

### Completed work

- Defined the requested POST response:
  `project_id`, `run_id`, `analysis_job_id`, and `status: "queued"`.
- Defined `409 Conflict` for incomplete Calibration or unavailable source
  video; the frontend displays the backend-provided reason.
- Confirmed the intended lifecycle is `queued → running → succeeded`, with
  the existing authenticated Job endpoint used for polling.
- Confirmed that the frontend controls *when to request* analysis, while the
  backend retains authentication, authorization, input validation, durable
  queue creation, transactional publication, and concurrency protection.
- Confirmed the backend must reject duplicate simultaneous requests for one
  Project. UI disabling is helpful but cannot protect against double clicks,
  retries, multiple tabs/devices, or direct authenticated API calls.

### Code/data/service changes

- Documentation only in this entry. No frontend, backend, schema, service, or
  result change was made for this deferred workflow conversion.

### Verification evidence

- Existing source already provides durable analysis Job status, heartbeats,
  stage records, and authenticated Job polling data.
- The Project model remains one Project-owned Calibration v1 per video. A
  later same-site video does not silently share the first video's homography.

### Known issues and risks

- The current automatic Calibration-success enqueue must be deliberately
  changed if analysis is to be triggered solely by the frontend POST; otherwise
  the frontend call would receive a duplicate-work 409.
- Reusing a first video's homography for a later same-site video requires a
  separately designed Project-Calibration copy feature. It is not authorized
  or implemented by this decision.

### Next ordered tasks

1. Implement and test the POST contract, including authorization, 409 reasons,
   idempotent/duplicate-request behavior, and durable notification.
2. Change the Calibration-success handoff so it does not automatically enqueue
   analysis when the frontend-triggered contract is active.
3. Add the narrowly scoped frontend call and polling behavior at the chosen
   user workflow point; keep current results visible during recalculation.
4. Keep automatic report generation after successful analysis/recalculation;
   do not add a report-generation button.

### Restrictions for the next session

- Do not make the backend a blind calculator: preserve authorization,
  validation, queue durability, transactional writes, and one active Job per
  Project.
- Do not silently reuse a Calibration across Projects.
- Do not implement this deferred workflow conversion until resuming with the
  above contract and relevant regression coverage.

## Daily record — 2026-09-23 (automatic report-generation decision)

### Status

Analysis reports remain automatically generated by the successful analysis or
recalculation pipeline. There is no user-facing manual `生成報告` / regenerate
button, and none is required or authorized.

### Previous-day carry-over

The current report generator combines the selected Run's persisted traffic and
safety outputs into registered HTML, DOCX, PDF, data, and figure Artifacts.
The report view reads the latest successfully published Artifact; it does not
calculate a report during a page request.

### Today's objective

Confirm whether report generation should be user-triggered or remain pipeline
triggered after the Conflict Point/downstream recalculation work.

### Completed work

- Confirmed the product decision: a successful analysis/recalculation
  generates the current report automatically; users consume the completed
  current Artifact.
- Confirmed no manual report-generation button or new report-generation API is
  to be added.

### Code/data/service changes

- Documentation only. No source, database, Artifact, service, Nginx, or
  frontend change was made.

### Verification evidence

- Source inspection confirms `full_analysis.py` invokes `report_artifacts.py`
  as the `report_artifacts` pipeline stage and registers the generated report
  Artifact types.
- The report template is generic and fixed in presentation;
  `report_artifacts.py` supplies per-Run data at generation time.

### Known issues and risks

- A page can only show the latest completed report Artifact. During a pending
  or failed recalculation it must not attempt to render uncommitted or
  partially recalculated data.

### Next ordered tasks

1. Complete the authorized same-Run downstream recalculation safely.
2. Let the successful pipeline regenerate and register its report Artifacts.
3. Verify the generated report uses the resulting current TTC v6 and
   downstream safety values.

### Restrictions for the next session

- Do not add a manual report-generation button or API unless the user later
  explicitly changes this product decision.
- Keep report generation coupled to successful, transactionally consistent
  analysis publication; do not generate reports from partial results.

## Daily record — 2026-09-23 (downstream-safety resume and QA snapshot alignment)

### Status

The retained Run `09d5d9e4-a14c-4c9c-a748-b3ff396f0189` was requeued after
the worker loaded the latest backend repairs, but is now failed at final audit
because the required `tracking_overlay_video` Artifact is absent.  The worker
service itself is active.  Do not call PET, PPET, SGAP, TGAP, DRAC, MDRAC, or
BR consistent with current TTC until the durable job succeeds and the
PostgreSQL current-result rows are checked.

### Previous-day carry-over

Conflict Zone v2 and TTC v6 were the only verified current results.  Multiple
resume-path defects had prevented downstream publication: stale successful
stage records skipped absent results, a durable normalized-track audit input
was missing, report lane SQL used an ambiguous `name` reference, and a
pipeline PET QA snapshot did not match the persisted Event QA state.

### Today's objective

Complete one same-Run, current-state recalculation of Conflict Point and PET,
PPET, SGAP, TGAP, DRAC, MDRAC, and BR without creating a result history or
deleting the current Zone/TTC rows.

### Completed work

- Aligned the full-analysis audit with the zone-independent Conflict Point
  contract: canonical vehicle pose, 1.0 m observed geometry, and no Conflict
  Zone dependency.
- Restored missing durable safety audit inputs from persisted normalized-track
  and physical-kinematics lineage during a resume.
- Made downstream metric stages recompute when their required current-result
  row is absent, even if a historical stage row says succeeded.
- Qualified report lane fields to remove the ambiguous `name` SQL reference.
- Aligned the PET calculation QA snapshot with the persisted
  `needs_review` Event status.
- Restarted the worker to load verified source changes and requeued the same
  retained Run without invoking failed-Run derived-row purging.

### Code/data/service changes

- Changed `aerialdata/full_analysis.py`, `aerialdata/report_artifacts.py`,
  and focused full-analysis/Conflict Point/worker tests.
- Restarted `ssas-analysis-worker.service`; it is running the queued job.
- No frontend, schema, Nginx, media, or authentication change was made.

### Verification evidence

- Latest complete backend verification: 372 passed.
- Latest focused tests passed, `git diff --check` passed, and the analysis
  runtime healthcheck passed.
- The QA snapshot protection is pre-existing publication validation.  It
  prevents PET calculated against one Event QA state from publishing after the
  Event's QA state changes; it was aligned to existing `needs_review` data,
  not removed.

### Known issues and risks

- The job failed at final audit because `tracking_overlay_video` is absent;
  inspect and repair the existing Artifact relationship or regenerate it only
  if source evidence proves it is genuinely missing.  Do not retry blindly.
- Current-result policy remains mandatory: compatibility versions stay 1 and
  recalculation replaces rather than accumulates rows.

### Next ordered tasks

1. Read the durable job result and worker logs after completion.
2. Verify one succeeded current-result row each for Conflict Point, PET,
   PPET, SGAP, TGAP, DRAC, MDRAC, and BR, including current methods and TTC
   physical lineage.
3. Verify the final audit and report artifacts, then report the result to the
   user.

### Restrictions for the next session

- Do not disable QA snapshot validation; repair input/state alignment instead.
- Do not use a stale stage status as evidence that a current metric exists.
- Do not delete or create history for current Zone v2 or TTC v6 rows.

## Daily record — 2026-09-22 (resumed safety pipeline state diagnosis)

### Status

The missing durable normalized-track audit input is now regenerated by the
resumed pipeline, but the same Run still cannot complete safely.  Its old
successful stage records cause PET, PPET, SGAP, TGAP, DRAC, MDRAC, and BR to
be skipped even though no current-result rows exist.  A later report query
also fails on an ambiguous `name` column.  No downstream metric is claimed
current or consistent.

### Previous-day carry-over

The worker recovery, Conflict Point zone-independence repair, and audit-policy
alignment all passed source verification.  Earlier requeues had failed first
on a missing `normalized-tracks.csv`, and the worker was restarted to load the
resume-path fix.

### Today's objective

Resume the existing Run without deleting current Zone/TTC rows and publish the
seven downstream current-state safety metrics only after their dependencies
are recomputed.

### Completed work

- Added a resume helper that regenerates durable normalized-track and physical
  kinematics audit inputs from persisted PostgreSQL lineage before the
  description/Artifact stage.
- Restarted the existing analysis worker to load the verified source changes.
- Requeued the retained Run and inspected its actual stage/result state.

### Code/data/service changes

- Changed `aerialdata/full_analysis.py` and `tests/test_full_analysis.py` for
  durable safety audit-input restoration.
- Restarted `ssas-analysis-worker.service`; it is active.
- The Run is failed at report generation.  No schema, frontend, or Nginx
  change was made.

### Verification evidence

- Focused suite: 24 passed.
- Full backend verification: 372 passed.
- Analysis runtime healthcheck: passed.
- The resumed job passed the former missing-input stage and then failed in
  report generation: ambiguous SQL reference `name`.
- `core.run_stage` shows historical successful safety-stage rows, while the
  current database has no PET, PPET, SGAP, TGAP, DRAC, MDRAC, or BR result row.
  The Run metadata already records the current pipeline name, so ordinary
  resume does not force those stale stages to recalculate.

### Known issues and risks

- The current resume decision is unsound: stage success alone is treated as
  sufficient despite absent current-result rows.  A targeted reconciliation
  must force the missing downstream metrics before publication.
- Report generation cannot complete until its ambiguous lane `name` reference
  is qualified.  Requeueing before both issues are addressed would repeat a
  partial pipeline run.

### Next ordered tasks

1. Authorize a focused pipeline-resume repair that re-runs a downstream metric
   when its current-result row is absent, regardless of a stale successful
   stage record.
2. Authorize the focused report SQL qualification repair.
3. Requeue the same Run, verify all seven metric rows and final audit, then
   verify report artifacts.

### Restrictions for the next session

- Do not delete or supersede into history the current Zone v2 or TTC v6 rows.
- Do not mark downstream metrics current from stage status alone.
- Do not weaken report data checks simply to avoid the SQL error.

## Daily record — 2026-09-22 (zone-independent audit alignment and resumed-run result)

### Status

The pipeline audit now accepts the single current-state zone-independent
Conflict Point contract.  Source and full backend verification pass.  The
resumed Run stopped later because its durable safety directory lacks
`normalized-tracks.csv`; PET, PPET, SGAP, TGAP, DRAC, MDRAC, and BR are not
published and must not be represented as consistent with current TTC.

### Previous-day carry-over

Conflict Point source had been changed to the v6 zone-independent geometry
method, but the full-analysis audit still required the retired zone-dependent
method label.  The worker was recovered from its Unicode SQL-pattern startup
failure and the existing Run was safely requeued without invoking the
derived-row-purging failed-Run auto-recovery path.

### Today's objective

Align the final pipeline audit with the zone-independent geometry policy,
add end-to-end candidate coverage, and resume the current Run's downstream
safety calculation.

### Completed work

- Updated `full_analysis.py` audit policy to require the current
  zone-independent Conflict Point method, canonical vehicle-pose reference,
  1.0 m tolerance, explicit `conflict_zone_dependency=false`, and the
  safety-track → TTC → observed-Conflict-Point ordering.
- Added audit-policy tests accepting the correct contract and rejecting a
  zone-dependent contract.
- Strengthened the geometry regression test to load and evaluate a real
  two-participant TTC candidate with physical lineage and no Zone lineage.
- Requeued the existing failed Run without deleting its current derived rows.

### Code/data/service changes

- Changed `aerialdata/full_analysis.py` and `tests/test_full_analysis.py`.
- Updated the existing Conflict Point regression test in
  `tests/test_conflict_geometry_publish.py`.
- No frontend, schema, Nginx, media, or service configuration change was made.
- The analysis worker remains active.  The resumed job is failed after finding
  a missing durable safety audit input file.

### Verification evidence

- Focused geometry, pipeline, and worker suite: 23 passed.
- Full backend verification: 371 passed.
- Analysis runtime healthcheck: passed.
- Database check after the resumed job: Zone v2 and TTC v6 remain succeeded;
  no PET, PPET, SGAP, TGAP, DRAC, MDRAC, or BR current-result row was
  published.  The current Conflict Point row has not been replaced.
- Job failure: required safety audit file
  `safety/fhwa-video-obb-v1/normalized-tracks.csv` is absent under the Run's
  data-root directory.

### Known issues and risks

- The resumed pipeline cannot complete its artifact/description stage until
  the required normalized-track audit file is regenerated from the persisted
  physical lineage or the stage is otherwise made resumable without weakening
  its audit-input requirement.
- Requeueing again before resolving this artifact condition repeats the same
  failure.

### Next ordered tasks

1. Authorize a focused backend repair of the missing normalized-track audit
   input/resume path, preserving physical-lineage and artifact audit rules.
2. Requeue this same Run without failed-Run row purging.
3. Verify one current successful result each for Conflict Point, PET, PPET,
   SGAP, TGAP, DRAC, MDRAC, and BR.

### Restrictions for the next session

- Do not reintroduce Zone lineage as a TTC or Conflict Point prerequisite.
- Do not delete current Zone/TTC results or invoke automatic failed-Run purge
  for this resume.
- Do not claim downstream metric consistency until the durable audit inputs
  and all current-result publications are verified.

## Daily record — 2026-09-22 (Conflict Point geometry independent of Conflict Zone lineage)

### Status

The authorized backend repair is complete and verified in source.  Conflict
Point geometry now evaluates every current TTC v6 candidate from its persisted
physical vehicle-pose lineage, TTC-predicted seed, and observed canonical
vehicle-centre trajectories.  It no longer requires a Conflict Zone lineage.
The affected Run remains failed until an authorized database operation requeues
that same Run; no downstream result is claimed current for TTC v6 yet.

### Previous-day carry-over

TTC v6 intentionally removed Conflict Zone pair allowlisting and published
three TTC events while the conservative v2 Conflict Zone result published zero
zones.  The next full calculation then failed in `conflict_geometry.py` because
that older stage still called the pre-TTC-zone-only loader and rejected the
absence of `conflict_zone_run_id` before it could publish PET, PPET, SGAP,
TGAP, DRAC, MDRAC, or BR.

### Today's objective

Make Conflict Point validation compatible with zone-independent TTC without
weakening its independent observed-geometry checks, add regression coverage,
then safely resume the exact same Processing Run.

### Completed work

- Changed `publish_geometry()` to use `load_candidates()` and
  `evaluate_candidates()` rather than the legacy pre-TTC Conflict Zone-only
  loader/evaluator.
- Retained the required physical time/track/kinematics lineage check, the
  canonical vehicle-centre sample query, the TTC-predicted-position seed, the
  1.0 m observed geometry tolerance, and independent temporal reporting.
- Updated geometry metadata to state
  `observed_vehicle_center_conflict_point_v6` and
  `conflict_zone_dependency=false`; a Conflict Point is not inferred from an
  absent or present Zone.
- Added regression coverage proving a TTC candidate with valid physical lineage
  and no Conflict Zone lineage loads without issuing a Conflict Zone query.

### Code/data/service changes

- Changed `aerialdata/conflict_geometry.py` and
  `tests/test_conflict_geometry_publish.py` only for this repair.
- No frontend, migration, service configuration, Nginx, media, or database
  result was changed in this source-verification step.

### Verification evidence

- Focused Conflict Point/Pipeline/physical-lineage tests: 21 passed.
- `./deploy/ssas-backend.sh --verify`: 369 passed; analysis runtime healthcheck
  passed.
- `git diff --check` passed.

### Known issues and risks

- The failed Run must be requeued without the automatic failed-Run cleanup
  path: that recovery path intentionally purges derived rows and is unsafe here
  because the already-published TTC v6 and Conflict Zone v2 current-state rows
  must be retained for the resumed downstream calculation.
- The local non-administrator session cannot access the protected Worker
  database environment or perform the required controlled queue mutation.

### Next ordered tasks

1. From an authorized administrator/database context, requeue only Processing
   Run `09d5d9e4-a14c-4c9c-a748-b3ff396f0189` for downstream completion while
   retaining its current TTC v6 and Conflict Zone v2 rows.
2. Verify `conflict_geometry` succeeds with the v6 observed-centre method.
3. Verify PET, PPET, SGAP, TGAP, DRAC, MDRAC, and BR each have exactly one
   succeeded current-state version-1 result with TTC v6 physical lineage.

### Restrictions for the next session

- Do not restore Conflict Zone allowlisting or require `conflict_zone_run_id`
  for TTC or Conflict Point computation.
- Do not weaken independent observed Conflict Point geometry validation, its
  1.0 m rule, or physical-lineage checks to make the Run complete.
- Do not invoke failed-Run auto-recovery for this Run, because its deliberate
  derived-row purge would erase currently published TTC v6 / Zone v2 results.

## Daily record — 2026-09-22 (worker recovery and downstream-recalculation blocker)

### Status

The analysis worker startup failure is fixed and the service is active.  The
authorized current-Run downstream recalculation was queued, but the pipeline
stopped at conflict geometry because that stage still requires TTC candidates
to have a prior Conflict Zone lineage, contradicting the deployed TTC
zone-decoupling rule.  The downstream metric set is therefore not yet
consistent with TTC v6.

### Previous-day carry-over

The new conflict-zone rule published zero fixed zones for the inspected Run,
and TTC v6 published three events independently of zones.  PET, PPET, SGAP,
TGAP, DRAC, MDRAC, and BR still needed recalculation against that result.

### Today's objective

Run complete backend verification, restore the durable worker, and recalculate
the downstream current-state safety metrics for Run
`09d5d9e4-a14c-4c9c-a748-b3ff396f0189`.

### Completed work

- Corrected the worker's startup recovery query: its non-ASCII LIKE patterns
  are now bound parameters instead of inline psycopg format strings.
- Added a regression test for the startup recovery query's bound patterns.
- Queued the existing Run in the durable analysis queue; the repaired worker
  claimed it and reached conflict-geometry processing.

### Code/data/service changes

- Changed `workers/full_analysis_worker.py` and
  `tests/test_full_analysis_worker.py`.
- The worker service resumed automatically and is active/running.
- The queued recalculation job failed at conflict geometry.  No downstream
  PET, PPET, SGAP, TGAP, DRAC, MDRAC, or BR publication is claimed.

### Verification evidence

- Focused worker tests: 4 passed.
- Full backend verification: 368 passed.
- Analysis runtime healthcheck: passed.
- The worker's prior restart loop was caused by a `UnicodeDecodeError` while
  psycopg parsed the inline Chinese percent patterns; it no longer occurs.
- The claimed job then failed with: `TTC 候選缺少先行 Conflict Zone lineage`.

### Known issues and risks

- `conflict_geometry.py` has not yet been made consistent with the newer TTC
  contract.  Requeueing without that focused backend correction would repeat
  the same failure.
- The Run is currently failed after the interrupted calculation.  Determine
  the precise current-result rows before requeueing after the fix; do not
  represent the untouched downstream rows as current for TTC v6.

### Next ordered tasks

1. Obtain authorization for a focused `conflict_geometry.py` change that
   permits zone-independent TTC candidates while preserving separate observed
   Conflict Point validation.
2. Add regression coverage for TTC candidates with no zone lineage.
3. Requeue this same Run, verify durable completion, and audit the seven
   downstream current-state metric results.

### Restrictions for the next session

- Do not restore Conflict Zone allowlisting as a TTC prerequisite.
- Do not bypass or weaken observed Conflict Point geometry validation merely
  to make the job complete.
- Do not publish or call downstream metrics consistent until the corrected
  pipeline completes and PostgreSQL current-result rows are verified.

## Daily record — 2026-09-22 (conflict-zone and TTC decoupling implementation)

### Status

The backend source now prevents fixed Conflict Zones from being created by
near-parallel or single-pair trajectory evidence, and TTC no longer requires a
prior Conflict Zone pair allowlist. The new results have replaced the current
database result for the inspected Run: zero zones and three TTC events.

### Previous-day carry-over

Read-only diagnosis found that the prior current result had 108 zones from 185
vehicle-pair observations: 169 were longitudinal or parallel safety evidence,
16 were unclassified, and none was proven to be a canonical physical zone.
The published TTC calculation also excluded 66,996 simultaneous pairs because
they lacked the prior zone allowlist.

### Today's objective

Replace the incorrect car-pair zone gate with conservative repeatable crossing
evidence, and make TTC independent from zone membership.

### Completed work

- Changed TTC method to `fhwa-ssam-path-obb-ttc-v6` and removed the
  Conflict-Zone pair allowlist from its calculation and publication contract.
- Removed the obsolete `--conflict-zone-dir` TTC dependency from the normal
  full-analysis and rebuild callers.
- Changed zone discovery to reject non-exact, near-parallel interactions and
  require a 45–135 degree crossing angle.
- Required two disjoint vehicle pairs before publishing a zone. Observations
  sharing one vehicle do not constitute repeated corridor evidence.
- Added regression coverage for same-direction rejection and reused-vehicle
  rejection.
- Dry-run result for the current Run: 4 raw transverse observations, 0
  publishable zones. The apparent two-observation cluster shared vehicle 117
  and was correctly rejected as non-independent evidence.

### Code/data/service changes

- Changed `aerialdata/conflict_zones.py`, `aerialdata/fhwa_ttc.py`,
  `aerialdata/publish_fhwa_ttc.py`, the normal/rebuild callers, TTC metadata,
  and focused conflict-zone tests.
- No migration was introduced: the conservative v2 rule currently publishes
  only the existing `transverse_conflict_zone` database kind.
- Published the v2 current Conflict Zone result for the inspected Run,
  transactionally replacing the old 108-zone result with zero zones.
- Published TTC v6 for the same Run, transactionally replacing the old one
  event with three events and six samples.
- No service restarted and no frontend, Nginx, or media change was made.

### Verification evidence

- Focused regression suite: 35 passed.
- `git diff --check` passed.
- Dry-run was transactionally rolled back and wrote only `/tmp` output.
- Published database verification: `qualified-movement-corridor-conflict-zones-v2`
  is succeeded with zero zones; `fhwa-ssam-path-obb-ttc-v6` is succeeded with
  three events, six samples, and minimum TTC 0.479375 seconds.

### Known issues and risks

- This v2 rule is deliberately conservative. It does not yet infer and persist
  Movement Corridor polygons or merge/weave polygons; such a feature requires
  a separately reviewed schema and publication change.
- The next TTC publication will replace the current-state TTC and conflict
  event rows for the Run, as required by the current-result policy.

### Next ordered tasks

1. Run the relevant full backend verification.
2. Recalculate downstream PET, PPET, SGAP, TGAP, DRAC, MDRAC, and BR before
   treating their prior current-state values as consistent with TTC v6.
3. Design corridor polygon persistence separately before enabling merge/weave
   zones.

### Restrictions for the next session

- Do not reintroduce zone gating into TTC.
- Do not create `shared_corridor_zone` from same-direction or close parallel
  vehicle trajectories.
- Do not publish the current Run's replacement safety results without verifying
  downstream PET, PPET, SGAP, TGAP, DRAC, MDRAC, and BR implications.

## Daily record — 2026-09-22 (read-only conflict-zone diagnostic)

### Status

The current geometry-first Conflict Zone result for Run
`09d5d9e4-a14c-4c9c-a748-b3ff396f0189` is diagnosed as unsuitable for a road
segment: it contains 108 published zones built largely from longitudinal or
parallel vehicle-pair interactions. No calculation, database schema, result
row, worker, service, media, Nginx, or frontend change was made by this
diagnostic.

### Previous-day carry-over

The current zone algorithm compares individual qualified vehicle trajectories,
accepts paths within the declared 1.0 m observed-path rule, labels non-
transverse cases `shared_corridor_zone`, and clusters representative points at
the same radius. The system needed evidence separating dynamic TTC interactions
from physical road conflict zones before authorizing any replacement.

### Today's objective

Classify the current 108 zones and their vehicle-pair observations using only
existing trajectory and calibrated lane-geometry data; determine whether any
current zone is a defensible fixed conflict zone.

### Completed work

- Read the succeeded current zone result: 415 qualified paths, 185 accepted
  pair observations, 100 `shared_corridor_zone` rows, and 8 transverse rows.
- Performed a read-only classification of all 185 observations using nearest
  physical-kinematics headings and configured lane polygons.
- Recorded the results and limitations in `docs/conflict_zone_readonly_diagnostic.md`.

### Code/data/service changes

- Added only `docs/conflict_zone_readonly_diagnostic.md`.
- No PostgreSQL row or schema was written or migrated. No analysis was rerun.

### Verification evidence

- 168 observations are same-lane longitudinal interactions.
- 1 observation is a same-direction parallel pass.
- 16 observations are unclassified because lane or stable-corridor evidence is
  insufficient.
- No observation met the diagnostic requirement for a proven canonical-zone
  candidate: exact intersection, distinct corridor evidence, and a 45–135
  degree heading difference.
- 98 of 108 zones contain only safety-event evidence; the other 10 contain
  at least one unclassified observation. Ten zones include a point outside the
  currently configured lane polygons, which may indicate incomplete geometry
  rather than a physical-road exclusion.

### Known issues and risks

- Current `shared_corridor_zone` output must not be treated as physical road
  zones or used to gate TTC results.
- The 1.0 m rule is an observed-path validation threshold; it must not become
  the canonical-zone clustering radius.
- No stable movement corridor or zone footprint is currently stored, so a
  replacement algorithm needs an explicit data-model and publication plan.

### Next ordered tasks

1. If authorized, perform a read-only movement-corridor inference from the
   415 qualified trajectories and calibrated road geometry.
2. Review whether any finite, connected, jointly occupied corridor overlap
   exists; do not create zones from a single trajectory or a vehicle pair.
3. Only after that review, propose the exact backend, schema, migration, and
   current-result replacement changes.

### Restrictions for the next session

- Do not modify the current conflict-zone algorithm, PostgreSQL schema/data,
  calculations, workers, services, Nginx, or frontend without new explicit
  authorization.
- Keep TTC interactions independent from zones; a road-segment TTC event may
  have no zone association.

## Daily record — 2026-09-22 (frontend aerial Artifact error-state contract)

### Status

Project Result now distinguishes a failed Run Artifact request from a
successful response without a published aerial replay, without presenting a
retry button.  The aerial player
receives the API-returned `aerial_replay_hls.stream_path` verbatim as its
relative HLS source.  No backend, database, media, Nginx, or service change was
made.

### Previous-day carry-over

Analysis Overview had regained its two-pane layout and API-only aerial stream
selection, but `ProjectResult` still converted every Artifact API error to an
empty array with `.catch(() => [])`.  That incorrectly presented backend or
network failures as `鳥瞰圖尚未發布`.

### Today's objective

Remove the silent Artifact failure, consume the current Run's registered
`aerial_replay_hls.stream_path` directly, and provide honest unpublished and
API-error states without changing the backend.

### Completed work

- Removed the silent `.catch(() => [])` from the Run Artifact request.
- Added explicit `success` and `error` Artifact-catalog state to the Project
  Result view model.
- Added a right-pane `無法載入播放清單` state without a retry button; only a
  successful response without a usable aerial stream shows
  `鳥瞰圖尚未發布`.
- Changed aerial URL selection to pass the exact API `stream_path` to HLS.js;
  tracking retains its existing stream-origin and standard-Run fallback.
- Rebuilt the deployed frontend bundle.

### Code/data/service changes

- Changed frontend source in `ProjectResult.jsx`, `ProjectWorkspace.jsx`,
  `AnalysisOverview.jsx`, `SynchronizedHlsPlayer.jsx`, `runStreams.js`, and
  `runStreams.test.js`.
- Updated `frontend/README.md` and `frontend/AGENTS.md` with the direct-path and
  honest error-state contract.
- Rebuilt generated `frontend/dist` through `npm run build`.
- No backend source, PostgreSQL data/schema, migration, Worker, media file,
  Nginx configuration, or systemd service was changed.

### Verification evidence

- `node --test src/lib/runStreams.test.js`: 5 passed.
- `npm run lint`: passed.
- `npm run build`: passed; production now serves
  `frontend/dist/assets/index-BRtVs-2b.js` and
  `frontend/dist/assets/index-DLVhNwM5.css`.
- `npm run typecheck` still reports the repository's documented broad JSX
  baseline failures.
- The authenticated localhost Project Result rendered two video elements.  The
  right element's literal `src` is the exact API value
  `/hls/songshan13/songshan13-replay/index.m3u8`; no casename, Run ID, or
  filename was reconstructed by the frontend.  The deployed page contains no
  `重試` button.

### Known issues and risks

- The API/Artifact integration is now correct, but the right video currently
  reports `影片無法載入`: the relative `/hls/...` request reaches port 80,
  where the installed Nginx server returns the SPA HTML instead of the HLS
  playlist.  Do not hide this serving-contract failure with a frontend path
  fallback or a hard-coded port.
- The repository-wide JSX typecheck baseline remains unresolved.

### Next ordered tasks

1. Have the infrastructure/backend owner make the registered `/hls/...` URL
   serve the playlist with MIME type `application/vnd.apple.mpegurl` on the
   application's origin.
2. Reload the authenticated Project Result and verify the aerial video reaches
   a nonzero ready state.
3. Exercise play, pause, seek, and playback-rate synchronization across both
   videos.

### Restrictions for the next session

- Do not infer, prefix, or hard-code any aerial HLS path in frontend code.
- Preserve the distinction between Artifact API failure and successful absence;
  do not add a retry button.
- Do not change backend, database, Nginx, media, or services without explicit
  user direction for that separate scope.

## Daily record — 2026-09-22 (existing aerial Artifact repair scope)

### Status

The attempted new aerial-rendering/Pipeline/backfill implementation was
withdrawn before activation. The existing Run Artifact relationship was then
repaired in place; no media processing was introduced.

### Previous-day carry-over

The frontend correctly requests the selected Run's authenticated Artifact list
and uses only `aerial_replay_hls.stream_path`. It reports the aerial replay as
unpublished because the actual current API response has not yet supplied that
field.

### Today's objective

Determine whether the specified historical Artifact exists and restore the
current Run's existing HLS Artifact mapping without creating a new version.

### Completed work

- Restored the scope to existing Artifact data repair. No Pipeline stage,
  renderer, HLS file operation, Worker tool, or new Artifact version remains.
- Added `docs/api_flow.md`, recording the actual Artifact/API contract,
  read-first diagnostic boundary, and minimal repair procedure.
- The specified historical Artifact UUID did not exist. A separate existing
  version-1 Artifact for the Run was found with a nonexistent standardized HLS
  path and repaired in place to the verified legacy playlist path.

### Code/data/service changes

- `backend/ssas_api/run_artifacts.py` recognizes `aerial_replay_hls` as a
  generic HLS Artifact type and returns a valid stored `metadata.path_url` as
  `stream_path`.
- Updated the existing Run Artifact's `storage_key`, `relative_path`, and
  `metadata.path_url`; it remains version 1 and available.
- Restarted `ssas-api.service` successfully to load the HLS Artifact whitelist.
- No migration, Worker, analysis result, HLS file, Nginx configuration, or
  frontend file was changed by this repair.

### Verification evidence

- The restored Artifact is `aerial_replay_hls`, version 1, available, and
  returns the actual legacy path through its `metadata.path_url`.
- `ssas-api.service` is active after restart.

### Known issues and risks

- Do not infer the legacy playlist from a Run ID: existing Run-to-HLS linkage
  must be represented by `storage.artifact`.
- The HLS playlist must be served by Nginx on the application's origin before
  a same-origin browser player can load it; this remains infrastructure work.

### Next ordered tasks

1. Verify the authenticated Artifact API response and browser player after the
   serving contract for `/hls/...` is available on the application origin.

### Restrictions for the next session

- Do not render, transcode, copy, move, or scan HLS media.
- Do not add a Pipeline stage or Worker tool for this repair.
- Do not modify frontend, Nginx, migrations, analysis results, or create an
  unnecessary Artifact version.

## Daily record — 2026-09-22 (Analysis Overview synchronized aerial video restoration)

### Status

The deployed frontend Analysis Overview now consumes the bird's-eye video only
from the Run Artifact API's `aerial_replay_hls.stream_path`; it never constructs
an aerial HLS path.  When that Artifact is absent, the right pane remains
visible and honestly reports `鳥瞰圖尚未發布`.  Once present, the two HLS videos
use the existing shared play, pause, seek, playback-rate, and drift correction.
No backend source, database, or service was changed by this frontend task.

### Previous-day carry-over

The frontend regression left Analysis Overview with only the vehicle ID
tracking video after the former SUMO/network replay was removed.  The backend
Run Artifact contract has since been repaired separately to authorize the
existing `aerial_replay_hls` Artifact type.  The bird's-eye replay is a physical
video and must be restored independently of the removed SUMO/network replay.

### Today's objective

Restore the original two-video Analysis Overview using the backend-provided
tracking and bird's-eye HLS Artifact paths, without modifying any backend code,
API behavior, database data, Worker, analysis result, or service configuration.

### Completed work

- Restored the `aerial` frontend stream role and mapped it to
  `aerial_replay_hls` in `frontend/src/lib/runStreams.js`.
- Added the aerial stream URL list to the Project Result view model.
- Restored the right-hand `鳥瞰圖` input to `SynchronizedHlsPlayer`; the left
  input is labeled `車輛 ID 影片`.
- Kept the deleted SUMO/network replay role disabled.
- Removed the inferred aerial `/hls/{casename}/{run_id}/aerial/index.m3u8`
  fallback.  Aerial playback now accepts only the API-returned
  `aerial_replay_hls.stream_path`, resolved against `window.location.origin`.
- Kept the right bird's-eye pane visible without an Artifact and added the
  explicit `鳥瞰圖尚未發布` empty state.
- Preserved the dedicated HTTP streaming origin for tracking Artifacts while
  keeping aerial Artifact paths same-origin, and made the two panes occupy
  equal rows below the desktop side-by-side breakpoint so the aerial empty
  state cannot collapse to a header-only strip.
- Added frontend URL-resolution regression coverage proving that a registered
  aerial path is used alone and that a missing Artifact produces no URL.
- Rebuilt `frontend/dist`; Nginx is serving the new production bundle.

### Code/data/service changes

- Frontend source changed:
  `frontend/src/lib/runStreams.js`,
  `frontend/src/lib/runStreams.test.js`,
  `frontend/src/pages/ProjectResult.jsx`, and
  `frontend/src/components/sites/project/AnalysisOverview.jsx`, plus the shared
  `SynchronizedHlsPlayer.jsx` empty-state support.
- Generated `frontend/dist` was rebuilt only through `npm run build`; it was
  not edited directly.
- Updated `frontend/README.md` and `frontend/AGENTS.md` to preserve the
  API-only aerial contract for future frontend work.
- No backend, PostgreSQL, migration, Worker, Nginx configuration, analysis
  result, Artifact row, or systemd service was changed or restarted.

### Verification evidence

- `node --test src/lib/runStreams.test.js`: 5 passed, including the separation
  between the HTTP tracking stream origin and same-origin aerial Artifact URL.
- `npm run lint`: passed.
- `npm run build`: passed (2,559 modules transformed); the emitted bundle is
  `frontend/dist/assets/index-BTy05R5-.js` with stylesheet
  `frontend/dist/assets/index-DLVhNwM5.css`.
- `npm run typecheck`: retains the repository's documented broad JSX typing
  baseline failures; no new failure was reported for `runStreams.js` or
  `AnalysisOverview.jsx`, and the reported `ProjectResult.jsx` Button/ref
  failures pre-exist this stream restoration.
- The Nginx-served `/` references the new bundle; the served JavaScript bundle
  is byte-identical to the built file and contains `aerial_replay_hls` and
  `鳥瞰圖尚未發布`, with no literal inferred aerial playlist path.
- Both the existing tracking HLS manifest and
  `/hls/songshan13/songshan13-replay/index.m3u8` return HTTP 200 through the
  deployed HLS server.
- The in-app browser successfully reloaded the rebuilt localhost site.  Its
  authenticated session opened the protected Analysis Overview.  The tracking
  video reported readyState 4, duration 3584.8 seconds, no media error, and
  advanced to 1.41 seconds during a play/pause smoke test.  With no aerial
  Artifact currently returned, the right pane displayed
  `鳥瞰圖尚未發布` and emitted no inferred aerial request.

### Known issues and risks

- The current Run still needs the backend's Artifact backfill and the repaired
  API process must be restarted before the frontend can receive a non-null
  `aerial_replay_hls.stream_path`.
- A final signed-in visual smoke test should confirm the protected Analysis
  Overview changes from `鳥瞰圖尚未發布` to the synchronized aerial video after
  those two backend activation steps.
- The repository-wide JSX typecheck baseline remains unresolved and must not be
  hidden or disabled.

### Next ordered tasks

1. Complete the backend's current-Run `aerial_replay_hls` Artifact backfill and
   restart the API, as recorded in the backend entry above.
2. In an authenticated user session, confirm the Artifact API returns the
   non-null `stream_path` and both Overview videos render side by side.
3. Play, pause, seek, and change playback speed once to confirm the two videos
   remain synchronized for that Run.

### Restrictions for the next session

- Keep the frontend on same-origin API and HLS URLs resolved through
  `frontend/src/lib/runStreams.js`.
- Never infer an aerial path from casename, Run ID, tracking URL, or filename;
  missing `aerial_replay_hls.stream_path` must remain an unpublished state.
- Keep `aerial_replay_hls` (physical bird's-eye video) separate from the
  permanently removed SUMO/network replay.
- Do not modify backend source, API behavior, PostgreSQL data/schema, Workers,
  Nginx, or services for frontend work without a new explicit user direction.

## Daily record — 2026-09-22 (aerial HLS Artifact whitelist)

### Status

The backend Run Artifact HLS whitelist again recognizes `aerial_replay_hls`.
The source change and focused route tests are complete; API activation remains
pending an administrator terminal because sudo requires an interactive password.

### Previous-day carry-over

The canonical `/var/www/ssas` source is tracked in the private GitHub
repository. The 2026-09-15 same-Run worker recovery source remains unactivated
unless separately confirmed; no Worker, database, or media operation is part
of this HLS whitelist correction.

### Today's objective

Restore `aerial_replay_hls` to the authorized Run Artifact HLS stream-path
whitelist, without changing database data, migrations, Workers, analysis
results, or Nginx.

### Completed work

- Added `aerial_replay_hls` to `HLS_ARTIFACT_TYPES` in
  `backend/ssas_api/run_artifacts.py`.
- Extended the route regression test to prove that both
  `tracking_overlay_hls` and `aerial_replay_hls` return a registered, valid
  `/hls/.../index.m3u8` stream path.

### Code/data/service changes

- Changed only `backend/ssas_api/run_artifacts.py` and
  `tests/test_run_artifact_routes.py`.
- No PostgreSQL data/schema/migration, Worker, analysis result, Artifact row,
  or Nginx configuration was changed.

### Verification evidence

- `/home/eric/anaconda3/envs/earth/bin/python -m pytest
  tests/test_run_artifact_routes.py -q`: 9 passed.
- The regression retains rejection of non-HLS Artifact types and path traversal.

### Known issues and risks

- The running API has not loaded this source change. An attempted
  `sudo systemctl restart ssas-api.service` stopped before service mutation
  because sudo requires an interactive terminal password.

### Next ordered tasks

1. From an authorized interactive administrator terminal, run
   `sudo systemctl restart ssas-api.service`.
2. Confirm `systemctl is-active ssas-api.service` and
   `curl --fail http://127.0.0.1:8000/api/health` succeed.
3. Verify an authorized Run Artifact response for an existing
   `aerial_replay_hls` row contains its valid registered `stream_path`.

### Restrictions for the next session

- Do not change the HLS path validation: it must still require a whitelisted
  Artifact type and a traversal-free `/hls/.../index.m3u8` path.
- Do not modify database data, migrations, Workers, analysis results, Nginx,
  or frontend files for this correction.

## Daily record — 2026-09-20 (private GitHub source repository)

### Status

The canonical SSAS source tree is now tracked by the private GitHub repository
`jj6066/ssas`.  The initial source import is committed locally and the
repository's GitHub-created README has been safely merged before publishing.

### Previous-day carry-over

The earlier physical no-SUMO recovery work and Songshan-only data cleanup are
recorded in the 2026-09-14/15 entries below.  Their source changes remained in
the canonical `/var/www/ssas` tree and were included in the initial import.

### Today's objective

Create a private remote repository for the canonical source tree without
committing runtime secrets, database data, local deployment backups, or user
credentials.

### Completed work

- Initialized Git on `/var/www/ssas` with the `main` branch and created the
  initial source import commit `bba26cf`.
- Configured the private remote repository `git@github.com:jj6066/ssas.git`.
- Added repository-specific ignores for `.env` files, deployment backups,
  Codex local state, temporary files, Python bytecode, and test cache.
- Used a temporary read/write deploy key rather than storing a GitHub password
  or personal access token in Git configuration, source, or documentation.
- Safely merged GitHub's initial README commit with the local application
  README before the first publish.

### Code/data/service changes

- Added Git metadata and a root `.gitignore`; application code, PostgreSQL
  data, services, and deployed runtime configuration were not changed by this
  repository setup.

### Verification evidence

- The remote's only pre-existing commit was inspected and contained only its
  two-line README; it was merged rather than overwritten.
- The local Git status was inspected before publish; ignored secret and local
  runtime paths are excluded from the initial source import.

### Known issues and risks

- The temporary deploy key must be removed from GitHub and its two local
  `/tmp` key files deleted immediately after the final push is verified.
- The GitHub repository intentionally contains source models needed for local
  analysis; all individual tracked files are below GitHub's per-file limit.

### Next ordered tasks

1. Push the merge commit and verify `origin/main` resolves to it.
2. Remove the temporary deploy key from GitHub and delete its exact local
   temporary key files after user confirmation at deletion time.
3. Use normal authenticated GitHub access for any future repository updates;
   never place credentials in source, Git remotes, shell history, or handoff
   notes.

### Restrictions for the next session

- Treat `/var/www/ssas` as the only canonical source tree.
- Never commit `.env`, database dumps, case-video data, deployment backups, or
  access credentials.
- Follow the existing backend change-control rules for application work; this
  Git setup does not authorize unrelated code or service changes.

## Daily record — 2026-09-15 (failed analysis retry correction — paused)

### Status

The `Run status 不允許重算安全指標: queued` source defect is corrected in the
Worker source and verified, but not yet activated.  Failed Songshan analyses
will retain their original Run IDs: the Worker now physically clears only each
failed Run's derived rows, recreates its Job, and atomically transitions that
same Run to `processing` when the Job is claimed.  The original first-frame
thumbnail backfill succeeded.  Recovery is now event-driven: immediately after
a known recoverable Job failure it performs this same-Run reset once; it does
not continuously scan failed jobs.

### Previous-day carry-over

The physical no-SUMO Pipeline required a confirmed time basis for a newly
uploaded Project.  Automatic container-time basis source code and the initial
thumbnail backfill were deployed.  The old retry code incorrectly reused a
failed Run by changing its status, which is incompatible with safety
publication requirements.

### Today's objective

Keep the original Project/Site/Run identity while deleting only the failed
Run's derived database data and restarting analysis from YOLO.

### Completed work

- Confirmed from Worker logs that two jobs reached the former time-basis error,
  were retried, then failed on stop parameters and later on queued safety
  publication.
- Confirmed thumbnail backfill succeeded for source Artifact
  `f56b4760-7562-4a2e-a464-56be4cb978e2`.
- Added default stop-and-go values in source (0.8 m/s, 3 s, 1 s, 1.5 m/s,
  2 s), with non-null manually configured observation-window values taking
  precedence.  This source change has verification evidence but must not be
  represented as having repaired the failed jobs yet.
- Replaced the incorrect failed-Run delete/new-Run recovery code.  The new
  recovery reads the deployed PostgreSQL catalog for all current tables with a
  `run_id`, physically clears their derived rows in FK-safe savepoint passes,
  clears the physical-time RESTRICT dependency chain explicitly, retains the
  Processing Run row, and creates one new queued Job for that same Run ID.
  `claim_job` changes the claimed Run to `processing` before Pipeline code
  runs, which makes safety publication valid.
- Added one-shot automatic recovery at the point `fail_job` records a known
  recoverable error (missing physical time basis, missing stop/go parameters,
  or the obsolete queued safety-state error).  The replacement Job records its
  source Job ID in private Job parameters and is deliberately excluded from
  further automatic recovery, preventing an infinite retry loop.  The Worker
  startup check remains only for legacy failures that existed before this code
  was deployed.

### Code/data/service changes

- `workers/full_analysis_worker.py` now contains the same-Run cleanup
  transaction.  It deliberately does not delete the Project, Site,
  Calibration, source Artifact, or `core.processing_run` row, and does not use
  a logical delete mark.  It has not yet been loaded by the service.

### Verification evidence

- Recent source verification passed `./deploy/ssas-backend.sh --verify` with
  366 tests and the analysis runtime healthcheck.  That does not prove the
  failed-Run database cleanup workflow.
- The database rejected the attempted physical deletion because
  `tracking.physical_track_run` still references the Processing Run.  This is
  expected referential protection and identifies that all derived child rows
  must be removed first in the same transaction.
- `python -m py_compile workers/full_analysis_worker.py`: passed.
- `pytest tests/test_full_analysis_worker.py tests/test_publish_safety_result.py -q`:
  8 passed.
- `./deploy/ssas-backend.sh --verify`: 366 passed; analysis runtime healthcheck
  passed.
- The live service journal confirms its currently loaded, older Worker is the
  one still trying to delete `core.processing_run`; it has not loaded this
  same-Run/event-driven implementation yet.
- A direct activation attempt reran those checks successfully, then stopped
  before changing services because this agent session has no interactive sudo
  terminal.  No database or service mutation occurred in that attempt.

### Known issues and risks

- A Run is briefly `queued` only between recovery and Job claim; it is changed
  to `processing` in the claim transaction before Pipeline/safety code starts.
- Do not reuse or create a new Run for recovery.  The required operation is a
  single transaction that deletes all derived rows for the existing failed
  Run and recreates its Job on that same Run.
- Existing successful current results must remain untouched.  Only the two
  failed Songshan Run IDs are in scope.

### Next ordered tasks

1. Activate once from an administrator terminal to load the corrected Worker
   source: `sudo ./deploy/ssas-backend.sh --activate`.
2. Verify the two retained Run IDs enter `processing`, start YOLO, and do not
   fail with a queued safety status.
3. Verify that no Project, Site, Calibration, source Artifact, or Processing
   Run row was deleted and that only generated Run data was replaced.

### Restrictions for the next session

- Backend-only: do not edit `frontend/src`, `frontend/public`, or
  `frontend/dist`.
- Do not use logical archive/delete marks for the failed analysis cleanup.
- Do not delete Projects, Sites, Calibrations, source videos, or an existing
  successful current result.

## Daily record — 2026-09-15 (automatic Project time basis and thumbnail recovery — activation pending)

### Status

Source changes are ready and fully verified for the post-upload failure where a
new Songshan Project reached the Worker but stopped with `來源影片尚未有已確認的
physical time basis`.  The Pipeline now atomically creates a confirmed,
provenance-labelled linear container timeline before preflight when a Project
video has no existing confirmed basis.  Migration 043 permits the two new
explicit source kinds.  A dry-run-first thumbnail backfill tool is also ready
for legacy Project videos whose first-frame Artifact is missing.  No migration,
database write, thumbnail backfill, or service restart has yet occurred in this
entry.  Migration 043 was subsequently applied successfully.  The two already
failed time-basis jobs still need a Worker restart to be requeued; thumbnail
backfill is now deployed as a dedicated Worker-environment oneshot service.

### Previous-day carry-over

The local SSAS pipeline was converted to physical tracking/kinematics without
SUMO, keeping only the Songshan result data.  After restart, the API, analysis
Worker, calibration Worker, and Nginx were expected to run from
`/var/www/ssas`; the next real Project upload then showed that new source videos
were still blocked because only manually confirmed physical-time bases were
accepted.  Existing Project cards also showed that the older completed source
video had no visible thumbnail while newer uploaded Project videos did.

### Today's objective

Allow a newly calibrated Project video to proceed automatically through the
physical analysis pipeline without losing time-basis provenance, and recover
missing legacy Project thumbnails.

### Completed work

- Added automatic confirmed container time-basis publication in
  `aerialdata/full_analysis.py`.  It uses validated FFprobe duration and frame
  count, retains a capture-metadata origin when available, otherwise records
  the upload-timestamp origin, and writes the origin plus uncertainty to the
  basis evidence.  Existing confirmed bases are never replaced.
- Added migration `043_automatic_container_time_basis.sql`, allowing only the
  new `container_capture_interval` and `container_upload_interval` source
  kinds with the existing `linear_interval` mapping rule.
- Added `workers/backfill_project_thumbnails.py`.  It defaults to read-only
  dry-run mode; `--apply` generates a first-frame JPEG only for missing Project
  thumbnails and inserts an idempotent `video_thumbnail` Artifact linked to
  its source video.
- Added startup recovery in `workers/full_analysis_worker.py` that requeues
  only old jobs which failed before tracking with the former missing-time-basis
  error.  The current Pipeline then creates their basis during preflight.
- Added `deploy/ssas-thumbnail-backfill.service`, a dedicated oneshot service
  running as the analysis Worker account with its existing database and
  case-data access; activation starts it after restarting the Workers.
- Confirmed the Songshan data directory has two current upload thumbnails but
  the legacy completed Project source is outside that current upload location,
  consistent with its missing card thumbnail.

### Code/data/service changes

- Changed `aerialdata/full_analysis.py`, `tests/test_full_analysis.py`, and
  added migration 043 plus the thumbnail recovery worker.  No frontend source
  or generated frontend asset was touched.
- Migration 043 is applied.  The currently running Worker predates the new
  recovery code until the next successful activation; no thumbnail rows have
  been written yet.

### Verification evidence

- `python -m pytest tests/test_full_analysis.py -q`: 11 passed.
- `./deploy/ssas-backend.sh --verify`: 366 passed; requirements and analysis
  runtime healthcheck passed.
- Python compilation passed for the Pipeline and thumbnail recovery worker;
  the worker's `--help` command passed.
- A final `./deploy/ssas-backend.sh --verify` again passed all 366 tests and
  the runtime healthcheck.  Activation then stopped before making changes
  because this execution environment has no interactive sudo terminal.
- The first administrator activation attempt reached migration 043 and failed
  before any schema change because its information-schema query selected an
  ambiguous `constraint_name` column.  The query is now qualified as
  `constraints.constraint_name`; bash syntax and the full 366-test verification
  pass again.
- A second administrator activation applied migration 043 successfully, then
  stopped because a PostgreSQL peer account could not execute Python below the
  private `/home/eric` directory.  The thumbnail action was removed from that
  context and replaced by the Worker-account oneshot service.
- Recovery initially put failed runs back into `queued`, but the Worker did
  not transition a claimed Processing Run to `processing`; the safety rebuild
  correctly rejected that invalid state.  `claim_job` now makes the queued to
  processing transition atomically before Pipeline stages run.  Recovery also
  includes the former missing stop-parameter error.
- Recovery was then revised at explicit user direction: matching failed Jobs
  and Processing Runs are physically deleted inside one transaction and fresh
  queued Run/Job rows are created from the same immutable source video,
  Calibration, model, tracker, and parameters.  Failed Runs are never reused;
  their partial result rows are removed by database referential cleanup.

### Known issues and risks

- Migration 043 must be applied before the new Pipeline code can insert a
  container-origin basis.  The API and analysis Worker then require a restart
  so the active processes load the new source.
- Thumbnail backfill must run through the analysis Worker environment so it
  has both service database credentials and case-data access.  The dedicated
  oneshot unit now provides that context.
- The automatic time basis preserves provenance but a basis rooted at upload
  time is not a camera wall-clock observation; consumers must retain that
  distinction in evidence and interpretation.
- The standard activation command was attempted after verification but did not
  run its privileged portion; sudo required a terminal.  No password was
  printed, stored, or passed through source control or a command.

### Next ordered tasks

1. Activate the current source to restart the Worker, requeue the two failed
   time-basis Jobs, and start the thumbnail backfill unit.
2. Confirm the thumbnail backfill service completed, then
   confirm the legacy Songshan Project returns a thumbnail Artifact and its
   authenticated content endpoint returns HTTP 200.
3. Requeue the two failed new Project analysis jobs (or create a fresh Project
   upload), then verify automatic basis creation, tracking HLS, physical
   kinematics, traffic/safety results, report artifacts, and the Project card.

### Restrictions for the next session

- Do not use unlabelled FPS as an implicit physical time source.  Preserve the
  automatic basis origin and uncertainty evidence.
- Do not touch frontend source or `frontend/dist`; the repair is backend/data
  only.
- Do not restore a SUMO input, fallback, replay, or prerequisite.

## Daily record — 2026-09-15 (Project and Site deletion API)

### Status

The backend now exposes a Project DELETE endpoint alongside the existing Site
DELETE endpoint. Both are intentionally logical deletion (archiving), so
current lists no longer expose removed objects while audit, completed analysis,
and referenced storage remain recoverable.

### Previous-day carry-over

Automatic container time-basis recovery and thumbnail backfill remain pending
the next successful activation of the Worker source.

### Today's objective

Provide backend-only Project and Site deletion APIs without a frontend change.

### Completed work

- Added `DELETE /api/projects/{project_id}`. Owner/admin users can archive a
  Project; queued/running analysis Jobs and their nonfinal Runs are cancelled,
  the Project is archived, and an audit event is written.
- Retained `DELETE /api/sites/{site_id}` as the Site archive API. It already
  requires owner/admin permission and writes a Site audit event.
- Excluded archived Projects from `GET /api/sites/{site_id}/project-videos`.

### Code/data/service changes

- Changed only `backend/ssas_api/main.py` and this handoff. No frontend,
  schema, database row, artifact, or service change has been made.

### Verification evidence

- `./deploy/ssas-backend.sh --verify`: 366 tests passed and the analysis
  runtime healthcheck passed.

### Known issues and risks

- These endpoints archive rather than irreversibly purge database rows or
  media. A separate purge workflow would need explicit retention policy and
  filesystem cleanup safeguards.

### Next ordered tasks

1. Activate the verified backend source to expose the new endpoint.
2. Verify owner/admin 204, analyst 403, not-found 404, and archived-Project
   omission from the active Project list.

### Restrictions for the next session

- Do not turn logical deletion into irreversible media/database purge without
  a separate explicit retention and recovery decision.

## Daily record — 2026-09-14 (SUMO removal and Songshan-only recovery — pending service reload)

### Status

The on-disk local SSAS application is converted to a SUMO-independent primary
analysis pipeline: Tracking → Verify → Physical Time → Physical Kinematics →
Traffic → Conflict Zones/TTC/SSMs → Report.  The retained primary UI consumes
only the tracking HLS stream and the Calibration aerial map; it no longer
requests a SUMO/network replay.  Test/test-site data was reduced to the
Songshan `songshan13.mp4` Project and its current result.  Source and frontend
build verification pass.  The analysis Worker was restarted and is running
the new source.  The remaining activation action is a privileged restart of
`ssas-api.service`, which this non-interactive session cannot perform because
sudo requires a terminal password.

### Reboot handoff

The user is restarting the machine now.  Before the restart, Nginx was already
serving the rebuilt `index-CLQ5stux.js` bundle byte-for-byte, `/api/health`
returned HTTP 200, and protected API paths correctly returned HTTP 401 without
a session.  The analysis Worker was restarted at 20:10 CST and had loaded the
new pipeline.  The API process was still its 18:24 CST pre-change process only
because non-interactive sudo cannot provide the host password.  A normal reboot
should start both services from the current `/var/www/ssas` source; after boot,
verify rather than assume that this occurred.

### Previous-day carry-over

Project-owned Calibration v1 was deployed with one source Video Asset,
one Project Calibration, durable calibration jobs, and atomic current-run
switching.  The newly exercised Project path then revealed that the historical
full-analysis orchestrator still required SUMO network inputs even though the
formal traffic and safety methods use canonical physical tracking/kinematics.

### Today's objective

Remove SUMO from the required analysis and display path, retain only the
Songshan `songshan13.mp4` test Project, and restore its readable current
frontend result.

### Completed work

- Removed SUMO network, GUI, executable, stage, replay-media, and audit
  requirements from the primary Pipeline; its declared version is now
  `full-analysis-v4-physical-no-sumo`.
- Added the missing automatic Physical Time and Physical Kinematics stages
  between verification and traffic/safety work.  Traffic now requires the
  succeeded physical-kinematics publication rather than falling back to legacy
  kinematics/SUMO rows.
- Updated report speed data to read physical kinematics and changed current
  conflict trajectory reads to prefer persisted physical vehicle-pose data.
- Removed network replay candidates from the frontend stream helper and from
  the overview/conflict workspace layouts; tracking HLS and the Calibration
  aerial image remain the supported visual evidence.
- Removed non-Songshan test Projects/Sites, their failed/obsolete jobs, and
  their associated test tracking/result rows.  The intended retained scope is
  one Songshan Site, one `songshan13.mp4` Project, Calibration v1, and its
  current Run.  Per the user direction, no database backup was created.

### Code/data/service changes

- Updated `aerialdata/full_analysis.py`, `aerialdata/traffic_analysis.py`,
  `aerialdata/report_artifacts.py`, API result/trajectory routes, analysis
  Worker/healthcheck, focused Pipeline tests, Project result status, stream
  helper, and the affected workspace views.
- Rebuilt `frontend/dist`; current assets are
  `assets/index-CLQ5stux.js` and `assets/index-wRwA_nTi.css`.
- No SUMO calculation is part of new Project execution.  Historical SUMO
  modules/schema columns remain only as inactive compatibility/audit material;
  they are not required by preflight, Worker execution, artifact validation,
  or the retained UI.

### Verification evidence

- `./deploy/ssas-backend.sh --verify` passed: 364 tests passed, source
  compilation/dependency checks passed, and `analysis_healthcheck.py` passed.
- `frontend/`: `npm run lint`, production Vite build, and Node stream/status
  tests passed.
- `/api/health` returned HTTP 200 with `status=ok` and database `ssas` after
  the machine restart.

### Known issues and risks

- The API process was started before this source change.  The Worker was
  safely restarted after verification and has a new 2026-09-14 20:10 CST
  process; `ssas-api.service` still needs its privileged restart.  The combined
  systemctl command was attempted but could not authenticate non-interactively;
  no password or secret was read or exposed.
- The old SUMO source/tests and nullable legacy database columns have not been
  destructively deleted.  They are deliberately inactive so historical schema
  compatibility remains intact while the current product does not depend on
  SUMO.

### Next ordered tasks

1. From an authorized host terminal, restart `ssas-api.service`.
2. After reboot, verify `ssas-api.service`, `ssas-analysis-worker.service`,
   `ssas-calibration-worker.service`, and `nginx.service` are active; then
   verify `/api/health`, signed-in Songshan Project result, traffic,
   trajectories, Conflict Zones, Conflict, and report views; confirm the
   served bundle is `index-CLQ5stux.js`.
3. Submit a new Project only after a confirmed physical-time basis is present;
   its full analysis must proceed without any SUMO file or executable.

### Restrictions for the next session

- Do not restore a SUMO prerequisite, SUMO fallback, network replay, or
  SUMO artifact requirement to the primary analysis flow.
- Keep only Songshan test data unless the user explicitly asks for a new Site
  or Project.
- The user has authorized frontend repair for this recovery; continue to keep
  data/API/service changes tightly scoped to the SUMO removal and readable
  Songshan result.

## Daily record — 2026-09-14 (Project-owned Calibration v1 backend and frontend)

### Status

The approved invariant is implemented and active in production: one Project
owns one source Video Asset, one Calibration fixed at version 1, and one
explicitly selected current analysis result. Calibration inputs are staged in
a durable Project-scoped Job and are published only after geocord succeeds.
ETag stale writes, per-Project concurrency, worker leases, failure rollback,
pending analysis, and atomic current-run switching are deployed. Migration 042
is applied, and the dedicated Calibration Worker is enabled and running. Under
the user's one-time frontend exception, the production React UI now follows
the same Project-first contract; the retired Site-shared Calibration screen and
upload flow are no longer exposed.

### Previous-day carry-over

The prior Calibration flow belonged to the Site/Camera: it could create later
Calibration versions, modified live control-point columns before conversion
succeeded, started a detached one-shot process, and rejected any second job for
the same camera. A process restart left a queued/processing row without a live
worker, while the frontend displayed a contradictory conversion failure. The
user then replaced the architecture decision: Calibration and analysis scope
must be Project-local, Calibration has no history chain, and a separate Project
will represent another LT/RT/LB/RB analysis range. Project copying remains a
future feature.

### Today's objective

Implement and deploy the Project-owned single-Calibration backend model, then
use the user's explicit one-time frontend exception to connect the existing
React UI to that contract. Project copy remains out of scope.

### Completed work

- Changed Project video creation to create the Project, its one Video Asset,
  and a draft Project-owned Calibration v1; no analysis run is queued before
  Calibration succeeds.
- Added `GET/PUT /api/projects/{project_id}/calibration`. GET returns an HTTP
  ETag; PUT requires exact `If-Match`, returns 412 for stale editors, 409 for a
  Project already converting/analysing, and queues an immutable control-point
  snapshot without modifying the working Calibration.
- Disabled the old Site-shared Calibration mutation endpoint with `410 Gone`.
- Converted the calibration worker into a durable lease/heartbeat worker. It
  stages output under a unique path, transactionally replaces the same v1,
  current aerialdata Dataset and current Artifact, and preserves the old file
  and database state on failure.
- Made successful Calibration publication enqueue one pending complete
  analysis. A failed analysis clears only pending state; a successful analysis
  atomically marks its Job succeeded, switches `project.current_run_id`, clears
  stale/pending state, and supersedes the old run.
- Added migration logic that splits a legacy Calibration shared by several
  Projects into independent v1 rows. Existing mapping rows, aerial-map Artifact
  references, road/lane geometry and Processing Run links are cloned/repointed;
  source video bytes are not copied.
- Added a dedicated `ssas-calibration-worker.service` definition and deployment
  activation handling. Project-copy behavior was intentionally not added.
- Took and validated a full production PostgreSQL backup, stopped the API and
  analysis worker for the migration transaction, applied migration 042, then
  installed and activated the API, analysis worker and Calibration worker.
- Split the one shared production Calibration into Project-owned rows. The
  migration copied 520,815 mapping rows for the extra Project, repointed its
  Processing Run, and left source video bytes untouched.
- Cancelled the one unsafe queued legacy job connected to a current Project.
  The three remaining queued jobs belonged only to unowned historical
  Calibrations; the new worker drained them without creating Project analysis
  jobs. No Calibration job remains queued or processing.
- Replaced the Site-first frontend flow with Project-first navigation. Uploading
  a source video creates a Project and opens that Project's Calibration v1
  editor; Project cards distinguish Calibration-required, converting, failed,
  analysing, ready, and replacement-result states.
- Added a dedicated Project Calibration route. It reads the Project Calibration
  and ETag, sends `PUT /api/projects/{project_id}/calibration` with `If-Match`,
  polls the durable job, and offers an explicit reload when a 412 stale-editor
  conflict prevents an overwrite.
- Kept the previous bird's-eye Artifact visible beneath converting/error
  status. A failed conversion now says the previous successful result remains
  usable, while a successful conversion shows the automatic analysis-rebuild
  state until the pending Run finishes.
- Added Calibration access from an existing analysis workspace, removed the
  Site-level Calibration tab/status badges, and updated Project/result status
  handling to use pending replacement analysis jobs without hiding the current
  result.

### Code/data/service changes

- Added `migrations/042_project_single_calibration.sql`,
  `backend/ssas_api/project_calibrations.py`,
  `deploy/ssas-calibration-worker.service`, and
  `tests/test_project_calibrations.py`.
- Updated `backend/ssas_api/analysis_jobs.py`, `backend/ssas_api/main.py`,
  `workers/calibration_job.py`, `workers/full_analysis_worker.py`,
  `workers/full_analysis_smoke.py`, `aerialdata/full_analysis.py`, deployment
  scripts, the backend README, and the full-analysis contract documents.
- Applied PostgreSQL migration 042 to production. There are now three Projects
  and three distinct Project-owned Calibration v1 rows; two Projects retain
  their selected current Runs, with no pending or stale Project.
- Installed and enabled `/etc/systemd/system/ssas-calibration-worker.service`;
  restarted the API and analysis worker and reloaded Nginx through the standard
  activation script. Source video and case-data files were not changed.
- Added `frontend/src/pages/ProjectCalibration.jsx` and
  `frontend/src/lib/projectAnalysis.js`; updated the router, API error parsing,
  Site/Project pages, Calibration workspace, analysis status model, upload
  worker, and focused status tests.
- Rebuilt `frontend/dist`; Nginx now serves `assets/index-DP9DnaHv.js` and
  `assets/index-Cq6uwktZ.css`. The pre-change frontend source backup is
  `deploy/backups/20260914-before-project-calibration-frontend/`.
- The verified database backup is
  `deploy/backups/20260914-182400-before-project-calibration-v1-production/`.
  Installed-service configuration rollback files are in
  `deploy/backups/20260914-182417-before-activation/`.

### Verification evidence

- `./deploy/ssas-backend.sh --verify` passed: 364 tests passed, Python source
  compiled, dependency checks passed, and the analysis healthcheck passed.
- A fresh isolated PostgreSQL 16/PostGIS database successfully applied the full
  001–042 migration chain. A fixture with two Projects sharing Calibration v7
  finished with two distinct owned Calibrations, both `version=1`, no
  supersession, cloned mapping/Artifact/road geometry, and every old Run
  repointed to its Project Calibration.
- Rollback-only role tests passed for Project/Calibration creation and pending
  analysis enqueue using `SET ROLE ssas_api`.
- Integration checks passed for one active Calibration Job per Project, expired
  lease reclaim, automatic ETag bump, atomic v1/Dataset/Artifact publication,
  automatic analysis enqueue, successful current-run swap, and failure
  preservation of the previous current result.
- FastAPI TestClient verified Calibration GET/ETag, stale PUT 412, accepted PUT
  202, and concurrent PUT 409. The production API runtime imported the new
  route into OpenAPI successfully. `systemd-analyze verify` accepted the new
  Calibration Worker unit.
- The production custom-format dump is 131,282,121 bytes, mode `0600`, owned by
  root, passed `sha256sum -c`, and can be listed by `pg_restore`.
- Post-migration production checks found zero invalid Project/Calibration
  links, zero Processing Runs linked to another Project Calibration, zero
  active Calibration jobs, and zero Project jobs lacking an immutable
  ETag/input snapshot.
- `ssas-api.service`, `ssas-analysis-worker.service`,
  `ssas-calibration-worker.service`, and `nginx.service` are active; the new
  worker is enabled. `/api/health` returned database `ssas`, OpenAPI includes
  `/api/projects/{project_id}/calibration`, and all three backend service logs
  had zero error-priority lines after activation.
- Frontend ESLint passed. Twelve focused Node tests passed, including first
  Calibration, pending replacement analysis, current-result preservation, and
  Calibration failure states. The Vite production build completed with 2,559
  transformed modules.
- The Nginx-served deep Project Calibration route returned byte-identical
  `frontend/dist/index.html`; the same-origin health endpoint remained HTTP
  successful. The production bundle contains the Project Calibration API and
  route strings and contains neither the retired Site Calibration mutation URL
  nor its reference-video upload path.
- The served index SHA-256 is
  `2767086d9926fd5ceebb068307a392d2d9c1edcd9e1fcbfe65bfee78c8acb59a`;
  the JavaScript bundle SHA-256 is
  `5f54bf8dd2780bfebf00af7871ed343023c46985314d0b645b74cf98f9ba2fc8`.
- A production read-only audit confirmed all three Project Calibrations contain
  the four image-point keys, the four geographic-point keys, and a current
  bird's-eye Artifact. `npm run typecheck` was run and retains the documented
  baseline JSX inference failures; configuration was not weakened or disabled.

### Known issues and risks

- Old superseded Processing Runs remain for audit/recovery, but only
  `project.current_run_id` is served as the current result. Project copying is
  not implemented.
- Three unowned historical Calibrations were processed while the new durable
  worker drained the pre-migration queue. They do not point to a Project and
  produced no analysis Run; they remain only as legacy data.
- No real Calibration PUT was submitted during frontend verification because
  that would intentionally change control points and start a full production
  analysis. The API transaction and UI states are covered by isolated backend
  integration tests, frontend status tests, and read-only production audits;
  the first user-directed conversion remains the live end-to-end check.

### Next ordered tasks

1. Exercise one real Project Calibration update through the deployed UI
   and confirm staged publication plus automatic analysis current-run swap.
2. Monitor the first real Project job in `ssas-calibration-worker.service` and
   `ssas-analysis-worker.service`; retain the current result on any failure.
3. Design the no-video-copy Project clone feature separately; it is not part of
   this implementation.

### Restrictions for the next session

- Do not expose or copy `/etc/ssas` credentials; run migration and activation
  only through an authorized administrator context.
- Do not restore Site/Camera-shared Calibration versions, `max(version)+1`,
  `supersedes_id`, or detached one-shot processing for Project Calibration.
- Preserve the validated pre-migration database backup until at least one real
  Project Calibration and replacement analysis complete successfully.
- Keep Calibration and analysis concurrency Project-scoped; do not introduce a
  Workspace-global or camera-global queued/processing guard.
- The one-time frontend exception has been consumed. Return to the 2026-09-12
  backend-only rule unless the user gives another explicit exception; do not
  implement Project copy without separate direction.

## Daily record — 2026-09-14 (Calibration status presentation)

### Status

The local Calibration page now distinguishes active processing from a terminal
failure.  A camera-wide HTTP 409 whose detail says the Calibration is already
being converted is presented as processing, not as `鳥瞰圖轉換失敗`.  The page
also restores processing/error state from the Site API after reload and polls
the Site until an aerial-map artifact appears or the Calibration is rejected.

### Previous-day carry-over

The Minsheng South Road camera had an existing non-active Calibration version
1.  The backend was subsequently changed by the user to allocate a later
camera-local version and to return HTTP 409 for a queued/processing job.  The
frontend still treated every non-2xx response as a terminal error, producing a
contradictory failure heading above the backend message `正在轉換中`.

### Today's objective

Make the Calibration output pane state unambiguous without changing backend,
database, Worker, or case data.

### Completed work

- Derived the initial output state from `calibration_status` and the aerial-map
  artifact returned by the Site API.
- Treated the intentional 409 `正在轉換中` response as processing.
- Added Site polling every three seconds when no job id is available, stopping
  on an aerial-map artifact or rejected Calibration.
- Replaced the contradictory warning with a spinner, `Calibration 正在轉換中`,
  and a note that the result appears automatically and must not be resubmitted.

### Code/data/service changes

- Updated `frontend/src/components/sites/SiteCalibrationTab.jsx`.
- Rebuilt `frontend/dist`; the generated JavaScript bundle is
  `assets/index-C9mP0ZG_.js`.
- No backend source, PostgreSQL row, Worker, service, configuration, case file,
  or remote host was changed in this frontend correction.

### Verification evidence

- ESLint passed.
- Vite production build passed.
- Signed-in localhost verification for the Minsheng South Road Site showed
  only `Calibration 正在轉換中` and the automatic-result message in the aerial
  output pane.
- `npm run typecheck` still reports the documented project-wide JSX inference
  baseline, including pre-existing `SiteCalibrationTab.jsx` typing warnings.

### Known issues and risks

- At diagnosis time, the API returned HTTP 409 for an existing queued or
  processing Calibration, but no `calibration_job.py` process was running.  The
  backend job may be stale rather than actively converting and requires a
  separate backend/job-state investigation.
- Site polling can identify completed and rejected states, but cannot display a
  job-specific failure reason unless the frontend has a Calibration job id.

### Next ordered tasks

1. Inspect and recover the exact Minsheng South Road Calibration job if the
   processing state does not advance.
2. Consider returning the existing job id/status in the backend 409 response so
   the frontend can resume job-specific polling and show its terminal error.

### Restrictions for the next session

- Do not infer that HTTP 409 proves a Worker process is active; confirm the job
  and process state separately.
- Preserve the user's backend retry changes and all Calibration versions,
  control points, reference-video artifacts, and case files.
- Keep Base44 and the remote host outside this workflow.

## Daily record — 2026-09-14 (Calibration retry version allocation)

### Status

The Calibration create API now supports retrying a camera whose earlier
Calibration attempt exists but never became active.  It allocates the next
camera-local version instead of attempting to insert `version=1` again.  The
API service was restarted successfully so the user can validate the fix from
the frontend.  At the user's explicit direction, no automated or direct API
verification was performed after this change.

### Previous-day carry-over

The geometry-first safety pipeline, current-result TTC publication, and the
Project Workspace Conflict Zones API/frontend were already deployed and
verified for the Songshan project.  A newly created Chiayi Minsheng South Road
site then exposed a separate Calibration retry defect: an earlier non-active
Calibration version 1 remained in PostgreSQL while the camera had no
`active_calibration_id`, causing every retry to collide with the unique
`(camera_id, version)` constraint and return HTTP 500 before geocord started.

### Today's objective

Allow the Minsheng South Road Calibration to be submitted again without
deleting the failed attempt or changing its control-point data, and leave the
functional confirmation to the user's frontend workflow.

### Completed work

- Changed Calibration creation to lock and read the latest version for the
  camera before allocating a new attempt.
- A camera with no active Calibration now creates version 1 only when it has no
  prior version; otherwise it creates `latest version + 1` and records the
  latest attempt as `supersedes_id`.
- Added a camera-wide queued/processing-job guard that returns HTTP 409 instead
  of allowing concurrent Calibration submissions.
- Restarted `ssas-api.service`; the restart command exited successfully.

### Code/data/service changes

- Updated `backend/ssas_api/main.py` in `create_calibration()`.
- Restarted `ssas-api.service`.
- No PostgreSQL row, migration, frontend file, generated frontend asset,
  Calibration control point, reference video, case file, or Worker was changed
  by this implementation.

### Verification evidence

- Pre-change production logs identified three HTTP 500 responses caused by
  `calibration_version_camera_id_version_key` for the same camera/version 1.
- The service restart command completed with exit status 0.
- Per explicit user instruction, no tests, health request, Calibration POST,
  database audit, Worker observation, or browser verification was run after
  the edit.

### Known issues and risks

- Frontend submission is the first functional verification of this change.
- If the earlier version-1 job is unexpectedly still queued or processing,
  the retry will now return the intentional HTTP 409 message rather than 500.
- The existing project-wide JSX typing baseline remains unrelated and open.

### Next ordered tasks

1. User resubmits Minsheng South Road Calibration from the frontend.
2. If it fails, inspect the new response and corresponding Calibration job log
   without deleting the prior failed version.
3. After user confirmation, add focused Calibration retry regression coverage
   if authorized.

### Restrictions for the next session

- Do not alter or delete the earlier Minsheng South Road Calibration version
  or job without resolving its exact state and obtaining explicit direction.
- Preserve Calibration history, reference-video artifacts, control points, and
  current active Calibration semantics.
- Keep TTC at 1.5 seconds and do not publish the prior 2/3-second dry runs.
- Keep Base44 and the remote host outside this workflow.

## Daily record — 2026-09-14 (Conflict Zones frontend contract and visible totals)

### Status

The local Project Workspace Conflict Zones page now matches the current
`GET /api/runs/{run_id}/conflict-zones` contract and keeps the two primary
survey totals visible at the normal signed-in desktop viewport.  The live
localhost API route is loaded and the complete Zone 99 / V0113 / TTC navigation
flow passed signed-in browser verification.  No backend or PostgreSQL change
was made.

### Previous-day carry-over

The geometry-first safety rebuild had published 108 pre-TTC Conflict Zones and
185 supporting pair observations.  A read-only API and `衝突區域` frontend were
added on 2026-09-14, but the earlier handoff could not verify the live route or
signed-in interaction and recorded that the 108/185 summary badges were hidden
below the `xl` breakpoint.

### Today's objective

Reconcile the frontend with the current Run-based API contract, verify Zone and
vehicle filters against the newest analysed Songshan project, verify the linked
formal TTC event navigation, and correct any frontend-only presentation gap.

### Completed work

- Confirmed the page calls `/api/runs/{project.run}/conflict-zones` with
  `limit=8`, `offset`, and the optional exact `zone_number`, `vehicle_id`,
  `geometry_kind`, and `measurement_status` parameters.
- Confirmed the Project Workspace route remains
  `/sites/{siteId}/projects/{projectArtifactId}` and the `衝突區域` tab is local
  UI state without an independent query parameter.
- Made the primary `全體 Zones` and `配對觀測` badges visible below the `xl`
  breakpoint; the four detailed category badges remain wide-screen details.
- Verified Zone 99 returns V0113/V0117 and the linked TTC event; clicking the
  event switches to `安全衝突` and selects CF-21940329.
- Verified vehicle filter value `113` returns Zones 98, 99, and 100 without a
  `V` prefix.

### Code/data/service changes

- Updated `frontend/src/components/sites/project/ConflictZones.jsx`.
- Rebuilt `frontend/dist`; Nginx now serves `assets/index-GvDdMPlF.js` and the
  existing `assets/index-BGFQ6Xw9.css`.
- No backend source, API behavior, PostgreSQL row, Worker, service, Nginx
  configuration, safety result, Artifact, case data, or remote host changed.

### Verification evidence

- Frontend ESLint passed.
- Vite production build passed.
- `npm run typecheck` still reports the documented project-wide JSX inference
  baseline; it reports no error in `ConflictZones.jsx`.
- Nginx index references the rebuilt bundle and the bundle returns HTTP 200.
- Signed-in localhost verification showed 108 total Zones and 185 pair
  observations at the normal viewport, 108 filtered map points, eight rows on
  page 1, and 14 pages.
- Zone 99 showed one supporting V0113/V0117 observation and TTC 1.431 s; the
  linked action opened the exact Safety Conflict event at physical time
  00:11:00.115.

### Known issues and risks

- The precision envelope remains a smoothing-residual proxy, not absolute
  camera accuracy or a statistical confidence interval.
- Conflict Zones remain per-video geometric survey candidates; 108 must not be
  described as crashes or TTC events.
- The existing project-wide TypeScript/JSX inference baseline remains outside
  this scoped frontend correction.

### Next ordered tasks

1. Continue frontend work from the user's next specified page or interaction.
2. Keep any newly discovered API, data, authorization, Worker, service, or
   schema deficiency as a proposed backend requirement until the user gives
   explicit direction for that specific backend change.

### Restrictions for the next session

- Frontend work is authorized for the user's current frontend program, but
  backend and database behavior remain proposal-only until explicitly directed.
- Do not recalculate or replace Conflict Zone, TTC, Conflict, or dependent SSM
  results for UI work.
- Keep Base44 and the remote host outside this workflow.

## Daily record — 2026-09-14 (Conflict Zones frontend exposure)

### Status

At the user's explicit direction, the prior backend-only restriction was lifted
for this specific Conflict Zone exposure.  The existing 108 pre-TTC Conflict
Zones and 185 supporting vehicle-pair observations now have an authenticated,
read-only FastAPI contract and a new Project Workspace `衝突區域` frontend.
The production frontend bundle is built and served.  The on-disk API source is
complete and fully tested, but the running API process has not loaded it because
both systemd restart attempts timed out at the host authorization layer and a
direct Uvicorn HUP was denied by operating-system permissions.

### Previous-day carry-over

The 2026-09-13 geometry-first rebuild retained 415 automatically qualified
trajectories, published Conflict Zone run
`b3d47eb5-c143-4067-9631-bd1aede4b375` with 108 zones and 185 pair
observations, and restricted formal TTC publication to one V0113/V0117 event
at 1.430625 seconds.  The two raw TTC interactions below 0.3 seconds remained
audit-only.  The zones were stored in PostgreSQL but no API or frontend read
path exposed them, so the existing Safety Conflict and Surrogate Safety pages
could display only the one later TTC-linked event.

### Today's objective

Expose the existing pre-TTC Conflict Zone result to authorized project users
without recalculating safety data: provide searchable backend reads, show all
zones on the aerial map, display their pair evidence, and link a zone to any
formal TTC event derived from it.

### Completed work

- Added authenticated `GET /api/runs/{run_id}/conflict-zones` using the normal
  Processing Run/workspace authorization boundary.
- Added exact filters for Zone number, vehicle ID, geometry kind, and
  measurement status, plus pagination, global totals, complete filtered map
  points, per-Zone observations, and linked current TTC events.
- Added the Project Workspace `衝突區域` tab with aerial-map markers, precision
  envelopes, global 108/185 summaries, query controls, paginated Zone rows,
  pair-observation details, and a direct jump to a linked formal TTC event.
- Built the production frontend.  Nginx serves JavaScript
  `assets/index-C3SjALzD.js` and stylesheet `assets/index-BGFQ6Xw9.css`.

### Code/data/service changes

- Backend source: `backend/ssas_api/conflict_routes.py`.
- Frontend source: new
  `frontend/src/components/sites/project/ConflictZones.jsx` and updated
  `frontend/src/components/sites/ProjectWorkspace.jsx`.
- Regression coverage: `tests/test_conflict_routes.py`.
- Generated `frontend/dist` was rebuilt from source as explicitly authorized.
- No migration, PostgreSQL row, safety result, Artifact, case file, Worker,
  Nginx configuration, or remote host was changed.
- `ssas-api.service` remains active on its prior process and still serves the
  old in-memory route set; the on-disk endpoint needs one privileged reload.

### Verification evidence

- Conflict route focused tests: 16 passed.
- Canonical backend verification: 355 tests passed; analysis runtime
  healthcheck passed.
- Frontend ESLint passed and the Vite production build passed.
- `npm run typecheck` still reports the documented pre-existing JSX inference
  baseline; after correction it reports no error in `ConflictZones.jsx`.
- Nginx serves the newly built JS/CSS bundle and `/api/health` returns HTTP 200
  with database `ssas`.
- Source OpenAPI generation contains the new route.  Live OpenAPI/data-path
  verification is pending the API reload.
- Browser discovery found no connected in-app or external browser instance, so
  no signed-in visual interaction is claimed.

### Known issues and risks

- Until an administrator runs `sudo systemctl restart ssas-api.service`, the
  newly served `衝突區域` tab will receive 404 from the old API process.
- The live 108/185 response, Zone 99 vehicle filter, and Zone-to-event jump
  still require a signed-in browser/API verification after that reload.
- Precision radius remains a track-fit proxy, not absolute camera accuracy or
  a statistical confidence interval; the UI labels it as a precision envelope.

### Next ordered tasks

1. Privileged-restart `ssas-api.service`, then verify the route appears in live
   OpenAPI and `/api/health` remains HTTP 200.
2. With an authorized session, verify the unfiltered response reports 108
   zones/185 observations and `zone_number=99` or `vehicle_id=113` returns the
   V0113/V0117 evidence plus the 1.430625-second TTC link.
3. Perform signed-in visual QA of map selection, filters, pagination, and the
   direct jump to the formal Safety Conflict event.

### Restrictions for the next session

- The user's frontend authorization applies to completing and correcting this
  Conflict Zone exposure only; do not use it for unrelated frontend work.
- Do not recalculate or replace the current Conflict Zone, TTC, conflict, or
  dependent metric rows for API/UI verification.
- Preserve workspace authorization, current-result policy, raw sub-0.3-second
  audit evidence, the 1.0 m observed-path rule, and Base44 exclusion.

## Daily record — 2026-09-13 (end-of-day pause)

### Status

Work stopped at the user's direction after the geometry-first safety rebuild
and its result counts were confirmed.  The current survey result contains 108
pre-TTC Conflict Zones, not 108 crashes or 108 TTC events.  They comprise 100
shared-corridor zones and 8 transverse zones, supported by 185 qualified
vehicle-pair observations.  No program, database, frontend, or service change
was made after the user asked to stop; this entry is the final documentation
change for the day.

### Previous-day carry-over

The 2026-09-12 safety result began from 475 tracks selected by a road-Y traffic
counting rule and then produced 40 TTC interactions, 11 observed Conflict
Points, and 29 PET zeroes.  That ordering and source qualification were not
acceptable for unattended, long-term traffic surveying: Conflict Point
geometry needed to precede TTC, ineffective trajectories needed automatic
exclusion, sub-0.3-second TTC could not enter operational results, and known
false PET zeroes had to be removed at the upstream measurement cause rather
than hidden by a PET-specific patch.

### Today's objective

Make the unattended safety chain suitable for traffic-flow investigation and
road-improvement planning: automatically qualify effective trajectories,
establish shared-road Conflict Zones before TTC, retain measurement failures
for audit without publishing them as safety values, and rebuild the current
PostgreSQL safety results transactionally without depending on manual review.

### Completed work

- Added automatic safety-trajectory qualification using class/dimension
  evidence, observation continuity, valid motion, pose stability, and anchor
  ground-role consistency.
- Added geometry-first Conflict Zones using the unchanged 1.0 m observed-path
  rule and separated transverse zones from shared-corridor zones.
- Restricted TTC to pairs supported by current Conflict Zone evidence.  Two
  raw solver interactions below 0.3 seconds are audit-only; only the 1.430625
  second event is formally published and available downstream.
- Rebuilt Conflict, PET, PPET, SGAP, TGAP, DRAC, MDRAC, and BR in the same
  current-result transaction chain.  Current observed PET is 0.518125 seconds
  and there are no PET zeroes.
- Confirmed the final count to the user: 108 pre-TTC Conflict Zones.  The one
  formal TTC-linked Conflict event is a later-stage subset and must not be
  mistaken for the Conflict Zone count.

### Code/data/service changes

- Current physical kinematics:
  `1bda6b24-def5-4725-9394-0e51cdc0218c`; 557 candidate paths, 415 safety
  eligible and 142 ineligible.
- Current Conflict Zone run:
  `b3d47eb5-c143-4067-9631-bd1aede4b375`; 108 zones and 185 supporting pair
  observations.
- Current TTC result: `f7cc96f8-c15e-4f50-bd71-dde06e365ba0`; one formal
  event and two sub-0.3-second audit-only interactions.
- Current Conflict result: `1d79de2f-b7c8-475f-b3a0-60838b03ac55`; one formal
  TTC-linked event.
- Current PET result: `eacf055f-251b-40a0-874f-ad531d47ce25`; one positive
  result and zero PET zeroes.
- The durable calculation bundle is under the Run's
  `safety/qualified-conflict-zones-v1` directory and its 30 files are
  registered with checksums.  This pause added documentation only.

### Verification evidence

- Complete backend/analysis verification passed 353 tests and the integrated
  runtime healthcheck.
- A forced-rollback rebuild preserved all prior working result IDs; the
  committed rebuild left exactly one current compatibility version-1 result
  for every safety metric.
- PostgreSQL audits confirmed 108 zones, 185 pair observations, one published
  TTC event, TTC minimum 1.430625 seconds, PET 0.518125 seconds, and no PET
  zeroes.
- `ssas-analysis-worker.service` is active with the final analysis source, and
  Nginx `/api/health` returned HTTP 200 with database `ssas`.

### Known issues and risks

- The 108 zones are per-video geometric survey candidates, not yet a
  cross-video site hotspot catalogue and not collision events.
- The existing Conflict-event API/UI is post-TTC and can therefore show only
  the one formal TTC-linked event.  The 108 pre-TTC zones are stored in the
  new Conflict Zone tables.  Do not change the frontend under the current
  backend-only restriction; any new backend API exposure also requires the
  user's explicit direction under project change control.
- The smoothing-residual envelope is a relative precision proxy, not absolute
  homography accuracy or a statistical confidence interval.  Camera-region
  calibration evidence is still needed.
- The API process remains healthy but has not been privileged-restarted to
  load the new on-disk enqueue metadata constants.  The restarted Worker
  replaces those labels with v3 metadata when a Job begins, so current results
  and new calculations are not blocked.

### Next ordered tasks

1. Build site-level, cross-video movement and Conflict Zone aggregation so
   road-improvement ranking is based on repeated long-term observations.
2. Establish a camera-region error model from independent road and
   vehicle-ground checkpoints, replacing the present relative precision proxy.
3. Measure automatic effective-trajectory coverage by region, class,
   direction, and exclusion reason without tuning the 1.0 m rule to obtain a
   preferred count.

### Restrictions for the next session

- Resume from the current database results; do not rerun or replace them
  without evidence of a specific defect or a new user direction.
- Keep Conflict Zone geometry before TTC and distinguish 108 pre-TTC zones
  from one formal TTC-linked event.
- Backend-only: do not edit or rebuild frontend files, and do not use Base44.
- Do not make manual review a calculation dependency.  Preserve raw
  `bottom_center`, automatic eligibility reasons, raw sub-0.3-second TTC audit
  evidence, and transactional current-result replacement.
- Keep the observed-path rule at 1.0 m unless the user explicitly changes it.

## Daily record — 2026-09-13 (effective trajectories and geometry-first conflict zones)

### Status

The safety pipeline now treats this product as unattended traffic-survey
measurement, not crash reconstruction.  It automatically qualifies whether a
trajectory can support the complete surrogate-safety chain, calculates shared
road geometry before TTC, excludes TTC below 0.3 seconds from publication and
all downstream metrics, and no longer publishes the known false PET zero for
the Songshan Run.  Manual review remains optional QA and is not a calculation
dependency.  No frontend source or generated frontend asset was changed.

### Previous-day carry-over

On 2026-09-12 the Run had 475 physical tracks inherited from a traffic-counting
Y-axis coverage rule, 40 TTC interactions, 11 observed Conflict Points, and 29
PET zeroes.  The physical pose work retained detector `bottom_center`, added
canonical vehicle centres and stable headings, and preserved raw solver TTC,
but candidate generation still began with TTC and the source-track gate did not
prove that class dimensions, observation continuity, or bottom-centre ground
role were adequate for downstream OBB metrics.  The carried requirement was to
move measurement validity ahead of Conflict Point/TTC without relying on human
review or tuning counts to a desired answer.

### Today's objective

Create an automatic effective-trajectory gate, calculate Conflict Zones from
qualified observed paths before TTC, enforce the 0.3-second operational TTC
floor at publication and downstream boundaries, remove false PET zeroes at
their upstream measurement cause, and transactionally rebuild the current
PostgreSQL result chain.

### Completed work

- Replaced the safety source's road-Y-quarter filter with two-dimensional
  observed-progress qualification; the old rule remains only for explicit
  traffic-counting callers.
- Added confidence-weighted vehicle-class evidence, dimension ambiguity,
  observation-gap, valid-motion, smoothing-residual, pose, and anchor-role
  checks in `tracking.safety_track_qualification`.
- Corrected stopped-pose propagation so a sample without a reliable motion
  chord cannot continue rotating an OBB.
- Detects when one fixed bottom-centre half-length transform changes its
  image-facing front/rear ground role within a track.  Such a track is retained
  for lineage/traffic QA but is not an effective surrogate-safety trajectory.
- Added geometry-first Conflict Zones and vehicle-pair observations using the
  unchanged 1.0 m observed-path rule.  The 5-second temporal window is only a
  recall window, not a risk threshold.
- TTC now evaluates only pairs supported by the current Conflict Zone lineage.
  Raw events below 0.3 seconds go to `rejected-events.json` only and cannot be
  published or used by PET, PPET, SGAP, TGAP, DRAC, MDRAC, or BR.
- Conflict event geometry links to the prior zone evidence; TTC predicted
  position and observed shared-road position remain separate fields.
- Reworked the targeted rebuild entry points so Conflict Zones, TTC, current
  conflict events/geometry, and dependent metrics replace the prior working
  result in one outer transaction.  A publication failure rolls the entire
  group back.
- Applied migrations 040 and 041, published physical-track version 2 and
  physical-kinematics version 2, performed forced-rollback rebuilds, and then
  published the corrected current safety chain.

### Code/data/service changes

- Physical track: `755ba539-0361-40b6-ac3a-8664a937617b`, version 2.
- Current physical kinematics: `1bda6b24-def5-4725-9394-0e51cdc0218c`, version
  2, `canonical_vehicle_pose_v3`.
- Qualification model: `automatic-safety-track-qualification-v2`; 415 eligible
  and 142 ineligible tracks.  Ineligibility reasons are persisted and may
  overlap: 81 observation gaps, 47 ambiguous dimensions, 15 insufficient valid
  motion tracks, and 13 bottom-centre ground-role changes.
- Current Conflict Zone run: `b3d47eb5-c143-4067-9631-bd1aede4b375`; 108 zones
  from 185 qualified pair observations (100 shared-corridor and 8 transverse
  zones), with 60 stable and 48 boundary-sensitive zones.
- Current TTC: `f7cc96f8-c15e-4f50-bd71-dde06e365ba0`, method
  `fhwa-ssam-qualified-conflict-zone-path-obb-ttc-v5`.  Three raw interactions
  were found; two solver minima below 0.3 seconds are audit-only and one event
  at 1.430625 seconds is published.
- Current Conflict result: `1d79de2f-b7c8-475f-b3a0-60838b03ac55`; its one
  event retains both TTC prediction and observed Conflict Zone geometry.
- Current downstream IDs: PET `eacf055f-251b-40a0-874f-ad531d47ce25`, PPET
  `e68ef60a-94f4-4491-b82f-ff18784ff023`, SGAP
  `f16b02cf-fe8a-4176-9c7b-edcbbd7aa772`, TGAP
  `8267a450-b605-42f4-964a-aaefd4d9f46c`, DRAC
  `261a23c5-ede5-434b-96b4-768a8e422cc2`, MDRAC
  `b37dd21d-f9b7-4b26-bf25-1373b3b45095`, and BR
  `3232e80c-4477-414f-acfe-6838cf0f74d4`.
- Current PET has one computed value, 0.518125 seconds, and no zero or NULL.
- New schema files: `migrations/040_safety_track_qualification.sql` and
  `migrations/041_conflict_zones_before_ttc.sql`.

### Verification evidence

- Independent data diagnosis found that the former Y-axis gate rejected 97
  tracks, including 24 with at least 20 m of actual two-dimensional progress.
- For the removed V245/V246 false PET zero, raw bottom centres were about 8 m
  apart at the critical frame, while the invalid fixed-role centre transform
  moved their estimated centres toward one another and produced the false OBB
  overlap.  V246 is now rejected automatically for changing anchor ground role.
- Focused pose, qualification, physical, Conflict Zone, TTC, publication,
  pipeline, and BR tests: 56 passed after the final pose correction.
- Complete backend/analysis suite: 353 passed; analysis runtime healthcheck
  passed.
- Python compile verification passed for `aerialdata`, `backend/ssas_api`, and
  `workers`.
- Forced-rollback full publication completed with 415 effective tracks, 108
  zones, 185 pair observations, one TTC event, and left every prior database ID
  unchanged.
- Committed rebuild created exactly one current version-1 result per safety
  metric.  Published TTC minimum is 1.430625 seconds; PET is 0.518125 seconds;
  neither current TTC nor PET contains zero.
- The complete calculation bundle is stored below the Run at
  `safety/qualified-conflict-zones-v1`; 30 files are registered with checksums.
  `ttc/rejected-events.json` is explicitly marked audit-only and
  `downstream_eligible=false`.
- `ssas-analysis-worker.service` was cycled after the final source update and is
  active on PID 93870 with the
  new analysis source.  Nginx `/api/health` returned HTTP 200 with database
  `ssas`.

### Known issues and risks

- The per-track residual envelope is an observed smoothing-precision proxy,
  not absolute homography accuracy or a statistical confidence interval.
  Independent calibration checkpoints are still unavailable.
- Anchor-role-changing tracks are conservatively unavailable for surrogate
  safety under the current half-length centre model.  They remain usable for
  traffic-flow outputs and remain stored for future camera-specific ground-body
  modelling.
- Conflict Zones are current-Run geometry.  A cross-video, site-level movement
  catalogue for multi-day hotspot aggregation remains future work.
- PPET may legitimately be zero when its counterfactual predicted occupancies
  overlap; this is distinct from observed PET=0 and is labelled as a prediction.
- `ssas-api.service` remained healthy on PID 29283 but could not be cycled from
  this non-interactive session because host sudo rejected the available service
  credential.  Current result APIs are database-driven and already return the
  new rows; the on-disk new-job metadata constants require the next privileged
  API restart.  The worker overwrites run pipeline/registry metadata at job
  start, so an upload queued before that restart still executes the v3 pipeline.

### Next ordered tasks

1. Add site-level, cross-video movement and Conflict Zone aggregation so road
   improvement ranking uses repeated observations rather than one video alone.
2. Validate homography and vehicle-ground localisation with independent
   checkpoints by camera region, then replace the precision proxy with a
   calibrated error model.
3. Add automatic long-run evaluation of effective-measurement rate by region,
   class, direction, and exclusion reason; do not tune the 1.0 m rule to counts.

### Restrictions for the next session

- Backend-only; do not edit or rebuild frontend source or `frontend/dist`.
- Keep Base44 outside the project.
- Do not use human review as a prerequisite for safety calculation.
- Preserve raw `bottom_center`, class evidence, continuous solver TTC, rejected
  sub-0.3-second audit rows, and current-result transactional replacement.
- Keep the observed-path spatial rule at 1.0 m unless the user explicitly
  changes it; do not treat the precision proxy as an absolute confidence bound.

## Daily record — 2026-09-13

### Status

BR was recalculated from current persisted physical speed/time and current
TTC interactions, independently audited, rollback-tested, and published
successfully after PPET. All seven dependent safety metrics have now been
rebuilt against the corrected current physical lineage.

### Previous-day carry-over

On 2026-09-12, detection `bottom_center` was retained as the raw positioning
anchor while all formal safety geometry was moved to persisted physical
vehicle-center coordinates and stable safety heading. TTC was rebuilt as
`fhwa-ssam-stable-vehicle-pose-path-obb-ttc-v4`, producing 40 continuous
vehicle-pair interactions and interval-censoring sub-frame solver estimates.
Conflict Point was rebuilt from the same physical lineage as
`observed_vehicle_center_shared_location_v4`, with 11 spatially valid points at
the unchanged 1.0 m tolerance. The automatic pipeline fallback to normalized
CSV/legacy kinematics was removed. Current TTC is
`a72a751f-ec32-40ea-b8c3-36eb41764e9b`; current Conflict Point is
`75708802-444e-4808-aca1-75c96f72ac19`. The unresolved work carried into today
was recalculation of the seven remaining safety metrics, one metric at a time.

### Today's objective

Rebuild and publish SGAP, TGAP, DRAC, MDRAC, PET, PPET, and BR one metric at a
time without modifying TTC, Conflict Point geometry, or any frontend file.

### Completed work

- Replaced the zero-producing SGAP logic with physical vehicle-center OBB
  longitudinal bumper clearance.
- Required matching persisted physical lineage across SGAP JSON, current
  Conflict Point, and current TTC.
- Treated modeled OBB overlap and ambiguous longitudinal order as
  non-applicable instead of SGAP 0.
- Applied 0.03 m spatial interval censoring while retaining the raw value.
- Recalculated, independently audited, rollback-tested, and published SGAP.
- Rebuilt TGAP as current physical SGAP divided by the same-frame persisted
  physical follower speed.
- Required matching TGAP, SGAP, Conflict, and TTC physical lineage and removed
  the TGAP normalized-track path.
- Preserved the raw and formal TGAP derived from the one interval-censored SGAP
  sample, with an explicit QA flag.
- Recalculated, independently audited, rollback-tested, and published TGAP.
- Rebuilt DRAC from current physical vehicle-center position, stable safety
  heading, physical speed/time, and bounded future yaw.
- Required matching DRAC, SGAP, Conflict, and TTC physical lineage while using
  SGAP only for lineage consistency, never as a numeric shortcut.
- Retained TTC raw solver, observation-resolution, and interval-censoring
  fields in every DRAC sample and avoided false sub-frame precision in event
  descriptions.
- Recalculated, independently audited, rollback-tested, and published DRAC.
- Rebuilt MDRAC with a fixed 1-second PRT, persisted physical pose/speed/time,
  and the same bounded-yaw OBB model as current TTC/DRAC.
- Required matching MDRAC, DRAC, SGAP, Conflict, and TTC physical lineage;
  current DRAC is the same-sample immediate-reaction lower bound and SGAP is
  lineage-only.
- Preserved reaction-before-complete, unavailable immediate DRAC, and
  no-feasible-delayed-deceleration as distinct NULL causes.
- Recalculated, independently audited, rollback-tested, and published MDRAC.
- Rebuilt PET from persisted physical vehicle-center position, stable safety
  heading, physical time, and current TTC-predicted contact seeds.
- Made PET occupancy applicability explicitly independent of the observed
  Conflict Point and stopped fabricating PET path separation as 0 m.
- Fixed FastAPI conflict QA so it reads only current published Conflict Point
  geometry and never derives Conflict Point validity from PET.
- Interval-censored six positive PET values below the 0.265487-second physical
  observation interval while retaining raw values; modeled occupancy overlap
  remains PET zero with an explicit video-QA warning.
- Recalculated, independently audited, rollback-tested, and published PET.
- Rebuilt PPET from current physical pose/speed/time and PET-selected TTC
  reference seeds, with class-bounded future yaw.
- Kept PPET availability independent of observed Conflict Point validity and
  removed fabricated PPET path separation.
- Retained raw sample/model values while interval-censoring two positive event
  minima below the 0.265487-second physical observation interval.
- Recalculated, independently audited, rollback-tested, and published PPET.
- Rebuilt BR from both participants' persisted physical speed and physical
  time, using the exact previous/following timestamps for the central
  difference.
- Required matching BR, Conflict, and TTC physical lineage, removed the BR
  normalized-track fallback, and strengthened publication-time formula and
  aggregation validation.
- Recalculated, independently audited, rollback-tested, and published BR.
- Updated the SGAP, TGAP, DRAC, MDRAC, PET, PPET, and BR specifications plus
  full-analysis pipeline documentation.

### Code/data/service changes

- Current method:
  `physical-vehicle-center-obb-longitudinal-bumper-gap-sgap-v5`.
- Current SGAP version 1:
  `6cc73235-ef01-4338-b041-0c59cd10f105`.
- Current TGAP method:
  `physical-vehicle-center-space-gap-over-follower-speed-tgap-v3`.
- Current TGAP version 1:
  `1bf43e5f-1a47-4060-b286-f0e397ef9c48`.
- Current DRAC method:
  `physical-stable-vehicle-pose-path-obb-immediate-deceleration-drac-v3`.
- Current DRAC version 1:
  `1a893b37-bce5-4e48-bb55-6ffe0a9122c2`.
- Current MDRAC method:
  `physical-stable-vehicle-pose-path-obb-delayed-deceleration-mdrac-v3`.
- Current MDRAC version 1:
  `ae5d8d71-3572-4d4d-a192-166489780f89`.
- Current PET method:
  `fhwa-ssam-physical-vehicle-center-observed-obb-occupancy-pet-v3`.
- Current PET version 1:
  `4549b193-88ed-4c44-bfd3-b4913c6562f9`.
- Current PPET method:
  `physical-stable-vehicle-pose-path-obb-ppet-v3`.
- Current PPET version 1:
  `49412599-6c5f-46f3-92eb-9e2f08458982`.
- Current BR method:
  `physical-two-participant-central-speed-br-v3`.
- Current BR version 1:
  `142920a6-746f-4128-b726-15ca9b92ffaa`.
- PostgreSQL result: 40 interactions, 20 finite values, 20 NULL values, zero
  zero/negative values, and 1,327 samples for both SGAP and TGAP.
- Event applicability: 20 computed, 14 without a follower-leader relation, and
  6 held NULL because the interaction contains modeled OBB overlap.
- Published min/median/mean/max:
  SGAP 0.03/0.563957/0.931182/3.752359 m and TGAP
  0.019152/0.224999/0.260163/0.632716 s.
- DRAC published 40 finite event maxima and 259 samples: 233 finite and 26
  `no_feasible_single_vehicle_deceleration`. Event min/median/mean/max are
  0.166016/4.513672/8.473975/72.155273 m/s²; five events carry the ≥15 m/s²
  QA flag.
- DRAC retains 36 interval-censored source-TTC samples; 18 are selected event
  maxima, including all five extreme events.
- MDRAC published 40 event rows: 35 finite and 5 NULL. Its 259 samples contain
  81 finite values, 163 reaction-before-complete NULLs, 4 source-immediate-DRAC
  unavailable NULLs, and 11 no-feasible-delayed-deceleration NULLs.
- MDRAC finite-event min/median/mean/max are
  0.613281/9.993164/23.574107/167.158203 m/s². The maximum occurs only 0.00875
  seconds after the fixed 1-second PRT and is explicitly QA-flagged.
- PET published 40 event rows: 39 values and 1 NULL. Applicability is 10
  computed, 29 reconstructed OBB occupancy overlaps, and 1 without shared
  occupancy at any TTC seed. Six positive raw values are interval-censored.
- PET formal min/median/mean/max are
  0/0/0.134194/1.690000 seconds; raw mean is 0.105721 seconds.
- PET has zero non-NULL `path_separation_m` rows and does not use the observed
  Conflict Point 1.0 m rule. PostgreSQL separately retains 11/40 valid observed
  Conflict Points and 39/40 applicable PET rows.
- PPET published 40 event rows: 26 values and 14 NULLs. Applicability is 19
  predicted OBB occupancy overlaps, 7 computed positive values, 13 insufficient
  predictions, and 1 unavailable source-PET reference seed.
- PPET formal min/median/mean/max are
  0/0/0.257922/2.621250 seconds; raw mean is 0.249736 seconds. Two positive
  event minima are interval-censored.
- PPET has 133 raw model samples: 81 zeros and 19 positive sub-observation
  samples carrying the censoring QA flag. All PPET path separations are NULL.
- BR published 40 finite event maxima and 1,327 finite samples. Three event
  maxima and 329 samples are valid zeroes; 998 samples show positive braking.
- BR event min/median/mean/max are
  0/1.156197/1.197678/3.231546 m/s². Two event maxima carry the ≥3.0 m/s² QA
  search flag; that value is not a formal risk threshold.
- Of 2,654 participant evaluations, 2,650 are computable and four are explicit
  track-edge unavailability. Every event still has at least one finite sample.
- Analysis worker restarted successfully and is active on PID 36781 with zero
  restarts.
- No frontend file or generated frontend asset was changed.

### Verification evidence

- Focused SGAP/lineage/publication tests: 25 passed.
- Complete Python suite: 323 passed.
- `workers/analysis_healthcheck.py`: passed.
- Forced-rollback PostgreSQL publication: passed.
- Committed PostgreSQL publication audit: 40 event rows, 20 finite values,
  zero zeros, 1,327 samples, and 40 descriptions.
- All 20 finite minima were independently reconstructed from the persisted
  selected-sample centers, headings, lengths, and widths.
- TGAP-focused SGAP/lineage/pipeline tests: 26 passed.
- Complete Python suite after TGAP: 325 passed.
- TGAP forced-rollback PostgreSQL publication: passed; the database retained
  zero TGAP rows before the committed publication.
- Committed TGAP audit: 40 event rows, 20 finite values, zero zeros, 1,327
  samples, 81 finite samples, and 40 descriptions.
- All TGAP samples were independently joined to the source SGAP artifact and
  physical follower speed; SGAP, speed, formula, raw formula, and event-minimum
  maximum error were all zero.
- Post-restart analysis healthcheck passed and `/api/health` returned HTTP 200.
- DRAC focused physical-lineage/pipeline tests: 32 passed.
- Complete Python suite after DRAC: 327 passed.
- DRAC forced-rollback publication passed and left zero DRAC rows before the
  committed publication.
- A second replacement dry-run after commit proved rollback preserves the
  original current DRAC ID and leaves exactly one version-1 succeeded row.
- Committed DRAC audit: 40 event rows and values, zero zero/NULL event values,
  259 samples, 233 finite values, 26 NULL values, and 40 descriptions.
- Independent DRAC reconstruction matched all TTC source fields and persisted
  physical speeds exactly. All 240 feasible participant deceleration boundaries
  were non-colliding at the published value and colliding 0.001 m/s² below it;
  candidate selection, event maxima, interval counts, and descriptions had zero
  mismatches.
- MDRAC focused physical-lineage/pipeline tests: 25 passed.
- Complete Python suite after MDRAC: 330 passed.
- MDRAC forced-rollback publication passed and left zero MDRAC rows before
  commit; a post-commit replacement dry-run preserved the original current ID
  and exactly one version-1 succeeded row.
- Independent MDRAC reconstruction matched all 259 TTC/DRAC source samples and
  persisted physical speeds exactly. All 82 feasible participant boundaries
  were non-overlapping at the result and overlapping 0.001 m/s² below it;
  applicability, candidate selection, DRAC lower bound, event aggregation,
  interval descriptions, and summary counts had zero mismatches.
- PET-focused lineage/API/pipeline tests: 34 passed.
- Complete Python suite after PET: 333 passed.
- PET initial forced-rollback and post-commit replacement rollback both passed;
  the latter preserved current PET ID `4549b193-88ed-4c44-bfd3-b4913c6562f9`
  and exactly one version-1 row.
- Independent PET reconstruction matched all 40 event outcomes, 39 values, 29
  zeros, 6 interval-censored results, 1 NULL, and 78 participant occupancy
  intervals. Committed SQL audit confirmed no PET path separation and kept
  Conflict Point validity at 11/40.
- Post-restart analysis healthcheck passed; both backend services are active,
  their startup logs contain no error, and Nginx `/api/health` returned HTTP
  200.
- PPET-focused calculator/lineage/pipeline/publisher tests: 28 passed.
- Complete Python suite after PPET: 335 passed.
- PPET initial forced-rollback and post-commit replacement rollback both
  passed; the latter preserved current PPET ID
  `49412599-6c5f-46f3-92eb-9e2f08458982` and exactly one version-1 row.
- Independent bounded-yaw PPET reconstruction matched all 40 event outcomes,
  all 133 samples, 26 values, 19 event zeros, 2 interval-censored results, and
  14 NULLs, and verified 266 participant projected-occupancy intervals.
- Final service verification found Nginx, `ssas-api.service`, and
  `ssas-analysis-worker.service` active; ports 80 and 8000 were listening and
  Nginx `/api/health` returned HTTP 200 with `status=ok` and `database=ssas`.
- BR/full-analysis/physical-lineage focused tests: 20 passed.
- Complete Python suite after BR: 338 passed.
- BR initial forced-rollback left zero BR rows. Committed publication created
  one current version-1 row, and the post-commit replacement rollback preserved
  current BR ID `142920a6-746f-4128-b726-15ca9b92ffaa`.
- An independent BR implementation reconstructed all 2,654 participant
  evaluations, 1,327 frame samples, and 40 event maxima with zero numeric or
  selection mismatch. A separate PostgreSQL audit matched every value, time,
  QA flag, description, and calculation input to the saved JSON.
- Post-publication analysis healthcheck passed. The restarted Worker is active
  on PID 36781 with zero restarts, and Nginx `/api/health` returned HTTP 200
  with `status=ok` and `database=ssas`.

### Known issues and risks

- Modeled OBB overlap is only a QA condition; it must not be described as an
  observed real-world collision.
- Future recalculation must not silently use normalized CSV, legacy kinematics,
  old dependent metrics, or stale TTC/Conflict provenance.
- BR ≥3.0 m/s² is a QA search flag only, not a validated risk threshold.

### Next ordered tasks

1. Run one final read-only eight-metric lineage/API audit without recalculating
   any current result.

The final audit should verify that all eight current metric IDs, compatibility
versions, source dependencies, physical-lineage fields, NULL/zero semantics,
database counts, generic API registry entries, and event/sample retrieval agree
with the saved artifacts. It must remain read-only unless it proves a specific
defect that the user then directs us to change.

### Restrictions for the next session

- Backend only; do not modify or rebuild the frontend.
- Do not recalculate completed TTC, Conflict Point, SGAP, TGAP, DRAC, MDRAC,
  PET, PPET, or BR unless a specific source defect is demonstrated.
- Keep only one current result per Run and metric; use transactional replace,
  not calculation-result version accumulation.
- Do not ask routine confirmation for already authorized in-scope work and do
  not place passwords or other secrets in commands, source, notes, or output.

## 2026-09-13 BR physical-time rebuild (current)

At the user's direction, BR was processed as the final metric after PPET. This
was backend-only work; no frontend source, public asset, generated dist file,
or frontend build was touched.

BR method is now `physical-two-participant-central-speed-br-v3`. For every
synchronized frame in a current TTC interaction, each participant's central
acceleration is `(next physical speed - previous physical speed) / (next
physical time - previous physical time)`. Participant BR is the nonnegative
braking magnitude, the frame value is the maximum across both participants,
and the event value is the maximum frame BR. The calculation uses persisted
`tracking.physical_kinematics_sample.speed_mps` and
`physical_time_seconds`, including exact previous/following timestamps. It
does not use normalized CSV, SUMO, TraCI acceleration, lane/network fields,
`minGap`, or TTC numeric values. TTC supplies only current interaction and
time-window provenance.

BR is an observed rate over an explicit two-interval central-difference window,
not a predicted sub-frame duration, so TTC/PET/PPET interval censoring does not
apply. A valid zero means no speed decrease was observed; unavailable source
triplets remain NULL. The ≥3.0 m/s² flag is retained only for QA searching and
is not a validated risk threshold.

Current BR is compatibility version 1
`142920a6-746f-4128-b726-15ca9b92ffaa`, sourced from Conflict
`75708802-444e-4808-aca1-75c96f72ac19`, TTC
`a72a751f-ec32-40ea-b8c3-36eb41764e9b`, physical kinematics
`2c769b75-2c67-4626-936f-7d9678428c32`, physical track
`f658b26e-9017-4a22-97fe-e7e41e088a8a`, and time basis
`65b61c72-01be-443d-b5ca-7ad7ead6b6ac`. All 40 interactions have finite BR;
three are valid zero. Event min/median/mean/max are
0/1.156197/1.197678/3.231546 m/s². Of 1,327 finite frame values, 998 are
positive braking and 329 are zero. Two frames/events meet the QA search flag.
Of 2,654 participant evaluations, 2,650 are computable and four are explicit
track-edge unavailability.

Publication first passed in a forced-rollback transaction and left zero BR
rows, then committed transactionally. A post-commit replacement dry-run
restored the same BR ID and exactly one version-1 row. Focused tests pass 20
cases and the complete suite passes 338. An independent implementation,
without importing production BR functions, reconstructed all participant,
frame, and event values with zero formula, selection, value, or time error. A
separate SQL comparison matched all 40 event values and all 1,327 samples,
including QA flags, descriptions, and calculation inputs. Analysis healthcheck
passes. The Worker was restarted and is active on PID 36781 with zero restarts;
Nginx `/api/health` returned HTTP 200 with `status=ok` and `database=ssas`.

Persistent artifacts are under
`/home/eric/data/trans/songshan13/projects/runs/09d5d9e4-a14c-4c9c-a748-b3ff396f0189/safety/current-physical-br/`.
Implementation and detailed methodology are in `aerialdata/video_br.py`,
`aerialdata/publish_video_br.py`, `aerialdata/rebuild_br.py`, and `docs/br.md`.
The next safe task is one read-only cross-metric lineage/API audit; do not
recalculate any completed metric without evidence of a specific source defect.

## 2026-09-13 PPET physical stable-pose rebuild (current)

At the user's direction, PPET was processed as the next metric after PET. This
was backend-only work; no frontend source, public asset, generated dist file,
or frontend build was touched.

PPET method is now `physical-stable-vehicle-pose-path-obb-ppet-v3`. PPET remains
a project draft predictive surrogate and is not an FHWA SSAM output. For each
synchronized observation in the three physical seconds before the first PET
occupancy, both participants retain their persisted current speed and advance
along their realized physical vehicle-center paths. Their future OBB headings
start from persisted `safety_heading_rad` and are bounded by class yaw rate and
travelled-distance turn radius, matching current TTC/DRAC/MDRAC. This prevents
future-path lookup from applying an instantaneous heading change. The maximum
projection horizon is 10 seconds; a vehicle below 0.5 m/s is not projected to a
distant seed unless its current OBB already occupies that seed.

The source position is current PET's TTC-predicted reference seed, not the
observed Conflict Point. PPET does not use observed Conflict Point validity,
coordinates, 1.0 m tolerance, or path separation; all PPET
`path_separation_m` values are NULL. Legacy result columns named
`geometry_valid`, `effective_conflict`, and `conflict_x/y` are retained for
schema compatibility but explicitly mean source-PET seed availability,
availability plus non-rejected QA, and the PET/TTC reference seed. Current
Conflict Point remains 11/40 valid, PET remains 39/40 applicable, and PPET has
26/40 values.

Raw per-sample PPET is retained for formula and audit compatibility. Nineteen
positive sample values below the 0.265487-second physical observation interval
are QA-flagged. At event level, the raw minimum is retained separately and two
positive sub-observation minima are interval-censored to the formal observation
boundary. Descriptions state the interval and do not claim millisecond
precision. Predicted OBB occupancy overlap remains PPET zero and is explicitly
described as a model/QA result rather than an actual collision.

Current PPET is compatibility version 1
`49412599-6c5f-46f3-92eb-9e2f08458982`, sourced from Conflict
`75708802-444e-4808-aca1-75c96f72ac19`, TTC
`a72a751f-ec32-40ea-b8c3-36eb41764e9b`, PET
`4549b193-88ed-4c44-bfd3-b4913c6562f9`, and physical kinematics
`2c769b75-2c67-4626-936f-7d9678428c32`. Of 40 interactions, 26 have values and
14 are NULL. Applicability is 19 predicted occupancy overlaps, 7 computed, 13
insufficient predictions, and 1 unavailable PET seed. Formal event
min/median/mean/max are 0/0/0.257922/2.621250 seconds; raw mean is 0.249736
seconds. There are 133 sample rows, including 81 zeros.

Publication first passed in a forced-rollback transaction and left no PPET
row, then committed transactionally. A post-commit replacement dry-run restored
the same PPET ID and exactly one version-1 row. Focused tests pass 28 cases and
the complete suite passes 335. An independent implementation, without importing
the production PPET functions, reconstructed all 40 event outcomes and all 133
samples, matched 26 values, 19 event zeros, 2 censored values, and 14 NULLs,
and verified 266 participant projected-occupancy intervals. Analysis
healthcheck passes. Worker PID 32458 is active with zero restarts. Final service
verification found Nginx, API, and Worker active, ports 80 and 8000 listening,
and Nginx `/api/health` returned HTTP 200 with `status=ok` and `database=ssas`.

Persistent artifacts are under
`/home/eric/data/trans/songshan13/projects/runs/09d5d9e4-a14c-4c9c-a748-b3ff396f0189/safety/current-physical-stable-pose-ppet/`.
Implementation and detailed methodology are in `aerialdata/fhwa_ppet.py`,
`aerialdata/publish_fhwa_ppet.py`, `aerialdata/rebuild_ppet.py`, and
`docs/ppet.md`. Next process BR separately without recalculating completed
metrics unless a specific source defect is demonstrated.

## 2026-09-13 PET physical vehicle-center rebuild (current)

At the user's direction, PET was processed as the next metric after MDRAC. The
read-only diagnosis first exposed an independent backend defect: the conflict
QA review endpoint selected `analysis.conflict_pet_result.geometry_valid` and
used it as observed Conflict Point validity. The user explicitly authorized
fixing that backend behavior before PET publication. The endpoint now reads the
current Conflict analysis's published `metadata.conflict_point_geometry`; its
legacy fallback recalculates only from current Conflict trajectories. It never
queries PET validity. This matters because 28 current events have applicable
PET occupancy but an invalid observed Conflict Point.

PET method is now
`fhwa-ssam-physical-vehicle-center-observed-obb-occupancy-pet-v3`. It evaluates
each current TTC-predicted first-contact position as a reference seed, then
reconstructs both participants' occupancy intervals from persisted physical
`center_x_m`, `center_y_m`, `safety_heading_rad`, vehicle dimensions, and
physical timestamps. PET is the nonnegative gap from the first OBB's exit to
the subsequent OBB's entry, minimized over the interaction's TTC samples. No
SUMO/network field is used. A zero means reconstructed OBB occupancy intervals
overlap and is flagged for video QA; it is not described as an observed real-
world collision.

PET occupancy applicability is independent of observed Conflict Point
validity. The calculation does not use the Conflict Point 1.0 m threshold and
all PET `path_separation_m` values are NULL. Legacy PET columns named
`geometry_valid` and `effective_conflict` are retained only for schema
compatibility and are explicitly declared as PET occupancy applicability and
PET applicability plus non-rejected QA. They are not fed back into Conflict
Point status, totals, map coordinates, or review text.

The raw continuous PET value is retained. Positive values below the physical
0.265487-second observation interval are interval-censored to that formal
reporting boundary; descriptions state the interval instead of presenting
millisecond false precision. Occupancy overlap remains the semantically valid
PET zero. Current PET is compatibility version 1
`4549b193-88ed-4c44-bfd3-b4913c6562f9`, sourced from Conflict
`75708802-444e-4808-aca1-75c96f72ac19`, TTC
`a72a751f-ec32-40ea-b8c3-36eb41764e9b`, and physical kinematics
`2c769b75-2c67-4626-936f-7d9678428c32`.

Of 40 interactions, 39 have PET and 1 is NULL because neither vehicle pair OBB
jointly occupied any evaluated TTC seed. Applicability is 10 computed, 29
overlapping occupancy, and 1 legacy-labelled `geometry_invalid`; this label is
PET occupancy non-applicability, not Conflict Point geometry. Six positive raw
values are below observation resolution and interval-censored. Formal PET
min/median/mean/max are 0/0/0.134194/1.690000 seconds; raw mean is 0.105721
seconds. The separate current Conflict Point result remains 11/40 valid.

Initial forced-rollback publication passed. Committed publication left exactly
one succeeded version-1 PET with 40 rows, 39 values, 29 zeros, six censored
values, and zero PET path separations. A post-commit replacement dry-run
restored the same PET ID and one current row. Independent reconstruction,
without importing production PET functions, matched all 40 event outcomes and
39 values and verified 78 participant occupancy intervals. Focused tests pass
34 cases, the complete suite passes 333, analysis healthcheck passes, and
Nginx health returns 200. Both backend services restarted cleanly; worker PID
29420 is active with zero restarts. Persistent artifacts are under
`/home/eric/data/trans/songshan13/projects/runs/09d5d9e4-a14c-4c9c-a748-b3ff396f0189/safety/current-physical-pet-v3/`.

Implementation and detailed methodology are in `aerialdata/fhwa_pet.py`,
`aerialdata/publish_fhwa_pet.py`, `aerialdata/rebuild_pet.py`,
`backend/ssas_api/conflict_routes.py`, and `docs/pet.md`. No frontend file or
asset was changed. Publishing current PET transactionally removed stale PPET,
as required by its dependency; next process PPET separately, then BR.

## 2026-09-13 MDRAC physical stable-pose rebuild (current)

At the user's direction, MDRAC was processed as the next metric after DRAC.
This was backend-only work; no frontend source, public asset, generated dist
file, or frontend build was touched.

MDRAC method is now
`physical-stable-vehicle-pose-path-obb-delayed-deceleration-mdrac-v3`. For each
of the 259 current TTC samples, both counterfactuals retain observed physical
speed for a fixed 1-second perception-reaction time, then one participant uses
constant deceleration while the other continues at its observed-frame speed.
Both vehicle-center OBBs follow persisted physical paths, and future heading is
bounded by the same vehicle-class yaw-rate and travelled-distance turn-radius
policy as current TTC/DRAC. The smaller feasible delayed participant value is
bounded below by same-sample current DRAC, and the event stores the maximum
finite sample. The PRT is a model assumption, not an observed individual-driver
reaction time.

Current MDRAC is compatibility version 1
`ae5d8d71-3572-4d4d-a192-166489780f89`, sourced from Conflict
`75708802-444e-4808-aca1-75c96f72ac19`, TTC
`a72a751f-ec32-40ea-b8c3-36eb41764e9b`, SGAP
`6cc73235-ef01-4338-b041-0c59cd10f105`, and DRAC
`1a893b37-bce5-4e48-bb55-6ffe0a9122c2`. SGAP values are not used. Of 40
interactions, 35 have finite MDRAC and 5 are NULL because all samples predict
overlap before the one-second reaction completes. There are 259 samples: 81
finite, 163 reaction-before-complete, 4 with unavailable immediate DRAC, and 11
with no feasible delayed single-vehicle deceleration. No event value is zero.
Finite-event min/median/mean/max are
0.613281/9.993164/23.574107/167.158203 m/s².

Thirty-seven interactions contain at least one reaction-before-complete sample;
32 of them also have a finite event maximum and therefore carry
`contains_collision_before_reaction_complete`. Ten samples and nine selected
event maxima are within 0.1 seconds of the PRT boundary. The overall maximum is
at physical time 472.794643 seconds, where source TTC is 1.00875 seconds; its
167.158203 m/s² result is retained with `mdrac_near_reaction_boundary` and must
not be interpreted as actual vehicle capability. Source TTC raw solver,
observation interval, and censoring state are retained; interval-censored NULL
descriptions do not claim millisecond observed precision.

Publication first passed in a forced-rollback transaction and left zero MDRAC
rows, then committed transactionally. A post-commit replacement dry-run rolled
back to the same current ID and exactly one version-1 row. Focused tests pass 25
cases; the complete suite passes 330 tests; analysis healthcheck passes. An
independent audit matched all 259 samples to TTC/DRAC and persisted physical
speed with zero error, validated all 82 feasible participant deceleration
boundaries at and 0.001 m/s² below the result, and found zero applicability,
selection, lower-bound, aggregation, description, or summary mismatches. Worker
PID 22748 is active with zero restarts and Nginx `/api/health` returns HTTP 200.
Persistent artifacts are under
`/home/eric/data/trans/songshan13/projects/runs/09d5d9e4-a14c-4c9c-a748-b3ff396f0189/safety/current-physical-stable-pose-mdrac/`.

Detailed formula, lineage, applicability, result statistics, and audit evidence
are in `docs/mdrac.md`. Next process PET separately; do not recalculate TTC,
Conflict Point, SGAP, TGAP, DRAC, or MDRAC without a demonstrated source defect.

## 2026-09-13 DRAC physical stable-pose rebuild (current)

At the user's direction, DRAC was processed as the next metric after TGAP. This
was backend-only work; no frontend source, public asset, generated dist file, or
frontend build was touched.

DRAC method is now
`physical-stable-vehicle-pose-path-obb-immediate-deceleration-drac-v3`. Each of
the 259 current TTC collision-course samples is replayed twice: one participant
immediately applies constant deceleration while the other retains its persisted
physical speed. Both vehicle-center OBBs move on their persisted physical paths,
and future heading is constrained by the same class yaw-rate and travelled-
distance turn-radius bounds as current TTC. The lower feasible participant
deceleration is the sample value; the maximum finite sample is the event value.
The model uses no SUMO/network field. Current SGAP is required only to prove the
same physical lineage and its numeric values are explicitly unused.

Current DRAC is compatibility version 1
`1a893b37-bce5-4e48-bb55-6ffe0a9122c2`, sourced from Conflict
`75708802-444e-4808-aca1-75c96f72ac19`, TTC
`a72a751f-ec32-40ea-b8c3-36eb41764e9b`, and SGAP
`6cc73235-ef01-4338-b041-0c59cd10f105`. All 40 interactions have a finite event
maximum; 259 samples contain 233 finite results and 26 cases where neither
participant alone can eliminate predicted overlap under the model. No event
value is zero or NULL. Event min/median/mean/max are
0.166016/4.513672/8.473975/72.155273 m/s²; five events and six samples are
flagged at the ≥15 m/s² QA level.

Every DRAC sample now retains source TTC formal value, raw continuous solver
value, observation resolution, and interval-censoring state. Thirty-six samples
have a source TTC below the 0.265487-second physical observation interval; 18
become selected event maxima and all five extreme events are in this group.
Descriptions call this an observation interval rather than reporting the raw
millisecond estimate as observed precision. The DRAC numerical result remains
the model output and carries both `source_ttc_interval_censored` and, when
applicable, `extreme_drac` for QA.

Publication first passed inside a forced-rollback outer transaction and left
zero DRAC rows, then committed transactionally. A second replacement dry-run
after commit rolled back to the same current ID and exactly one version-1 row,
proving failed replacement preserves the working result. The complete Python suite passes
327 tests and analysis healthcheck passes. An independent audit matched all 259
samples to TTC and persisted physical speed with zero error, checked 240 feasible
participant thresholds at and 0.001 m/s² below their published boundaries, and
found zero candidate-selection, event-aggregation, interval-count, or description
mismatches. The worker was restarted and is active on PID 17113 with zero
restarts; Nginx `/api/health` returns HTTP 200. Persistent artifacts are under
`/home/eric/data/trans/songshan13/projects/runs/09d5d9e4-a14c-4c9c-a748-b3ff396f0189/safety/current-physical-stable-pose-drac/`.

Detailed formula, lineage, interval-censoring policy, result statistics, and
audit evidence are in `docs/drac.md`. Next process MDRAC separately; do not
recalculate TTC, Conflict Point, SGAP, TGAP, or DRAC without a demonstrated
source defect.

## 2026-09-13 TGAP physical follower-speed rebuild (current)

At the user's direction, TGAP was processed as the next metric after SGAP. This
was backend-only work; no frontend source, public asset, generated dist file, or
frontend build was touched.

TGAP method is now
`physical-vehicle-center-space-gap-over-follower-speed-tgap-v3`. Each applicable
current SGAP v5 sample is divided by the same vehicle/frame follower speed from
`tracking.physical_kinematics_sample`. The calculator requires the same
time-basis, physical-track, and physical-kinematics lineage as current SGAP,
Conflict Point, and TTC. It rejects normalized-track input and does not use SUMO
or TTC values. The automatic pipeline now passes physical kinematics to SGAP and
TGAP; pending later metric paths must still be reviewed in their ordered tasks.

Current TGAP is compatibility version 1
`1bf43e5f-1a47-4060-b286-f0e397ef9c48`, sourced from SGAP
`6cc73235-ef01-4338-b041-0c59cd10f105`, Conflict
`75708802-444e-4808-aca1-75c96f72ac19`, and TTC
`a72a751f-ec32-40ea-b8c3-36eb41764e9b`. Of 40 interactions, 20 have finite
TGAP and 20 remain NULL: 14 have no SGAP follower-leader relation and six carry
the SGAP modeled-OBB-overlap not-applicable state. There are 1,327 sample rows,
81 finite sample values, no zero values, and no stationary or missing-speed
cases. Event min/median/mean/max are
0.019152/0.224999/0.260163/0.632716 seconds.

The one interval-censored SGAP sample uses the formal 0.03 m numerator and
produces formal TGAP 0.0234086600 s while retaining raw SGAP 0.0269777439 m and
raw TGAP 0.0210504278 s. The result carries
`tgap_derived_from_interval_censored_sgap`; this is source-resolution lineage,
not a TGAP risk threshold.

Publication first passed in a forced-rollback outer transaction, which left
zero TGAP current rows, then committed transactionally. Independent full-
artifact reconstruction matched all 1,327 SGAP samples and physical follower
speeds with zero formula/raw/minimum error. A committed PostgreSQL reconstruction
of all 20 finite selected events also had zero speed, time, and formula error.
Focused tests pass 26 cases; the complete suite passes 325 tests; the analysis
healthcheck and HTTP health check pass. The Worker was restarted and is active
on PID 11577 with zero restarts. Persistent artifacts are under
`/home/eric/data/trans/songshan13/projects/runs/09d5d9e4-a14c-4c9c-a748-b3ff396f0189/safety/current-physical-vehicle-center-tgap/`.

Detailed formula, lineage, applicability, result, function map, and audit
evidence are in `docs/tgap.md`. Next process DRAC separately; do not recalculate
TTC, Conflict Point, SGAP, or TGAP without a demonstrated source defect.

## 2026-09-13 SGAP physical vehicle-center rebuild (current)

The user selected SGAP as the first metric after TTC/Conflict Point. This was a
backend-only change; no frontend source, public asset, `frontend/dist` file, or
frontend build was touched.

SGAP method is now
`physical-vehicle-center-obb-longitudinal-bumper-gap-sgap-v5`. It reads only the
persisted physical kinematics lineage and uses `center_x_m/center_y_m`,
`safety_heading_rad`, physical timestamps, and class dimensions to build each
vehicle OBB. The publisher requires the SGAP JSON, current Conflict result, and
current TTC result to have the same time-basis, physical-track, and
physical-kinematics IDs. Normalized/legacy kinematics fallback is rejected.

The previous calculation converted every non-positive longitudinal projection
to SGAP 0, even when the vehicle OBBs overlapped or their longitudinal order was
ambiguous. That produced 14 zero-valued events and 712 zero-valued samples in a
read-only diagnostic calculation. The corrected model never reports modeled OBB
overlap as observed zero clearance. An event containing an observed OBB overlap
is SGAP-not-applicable with a QA flag, rather than selecting a convenient
positive frame from the same interaction. A positive raw gap below the calibrated
0.03 m/pixel spatial resolution is interval-censored to 0.03 m while retaining
the raw value in `calculation_inputs`.

For Processing Run `09d5d9e4-a14c-4c9c-a748-b3ff396f0189`, current SGAP is
version 1 `6cc73235-ef01-4338-b041-0c59cd10f105`, sourced from Conflict
`75708802-444e-4808-aca1-75c96f72ac19` and TTC
`a72a751f-ec32-40ea-b8c3-36eb41764e9b`. Of 40 interactions, 20 have an
applicable finite SGAP, 14 have no follower-leader relation, and 6 contain
modeled OBB overlap and are held as NULL for QA. There are no zero or negative
published SGAP values. Published min/median/mean/max are
0.03/0.563957/0.931182/3.752359 m; the sole interval-censored raw minimum is
0.026978 m. PostgreSQL contains 40 event values, 20 finite values, 1,327
samples, and 40 calculation descriptions.

The publication was first exercised in a forced-rollback transaction, then
committed through the current-result publisher. All 20 finite event minima were
independently reconstructed from the persisted selected-sample center poses and
dimensions. The complete Python suite passes 323 tests and
`workers/analysis_healthcheck.py` passes. The analysis worker was restarted and
is active on PID 104276. Detailed SGAP formula, flow, applicability, functions,
and database mapping are in `docs/sgap.md`.

Work paused by user direction after SGAP publication. Do not recalculate or
publish another metric in this session. Six metrics remain, in this dependency
order: (1) TGAP, (2) DRAC, (3) MDRAC, (4) PET, (5) PPET, and (6) BR. TTC,
Conflict Point, and SGAP are complete and must not be recalculated unless a
later metric exposes a specific source defect.

Handle each remaining metric separately. First inspect its formula,
applicability, and coordinate/time lineage without publishing; require the
current persisted physical vehicle-center/time lineage and reject normalized or
legacy fallbacks. Diagnose implausible values, independently reconstruct the
calculation inputs, run focused and complete tests plus the analysis
healthcheck, exercise the PostgreSQL publication in a forced-rollback
transaction, then publish exactly one current compatibility version-1 result
and verify the committed row/sample counts. Update this handoff after each
metric. Continue to leave all frontend source and built assets untouched.

## 2026-09-12 stable vehicle pose, TTC, and interaction rebuild (current)

The user authorized a backend-only rewrite of TTC pose/heading handling and
Conflict Point semantics. No frontend source, public file, generated dist asset,
or frontend build was touched.

`aerialdata/vehicle_pose.py` is now the shared canonical pose model. Detection
`bottom_center` remains persisted lineage. Reliable body heading requires speed
at least 0.5 m/s and a local chord of at least 0.75 m; low-speed/stopped samples
inherit a reliable heading. Sequential heading change is bounded by both a
vehicle-class yaw-rate limit and distance travelled. Vehicle center is then the
stable heading projection of the anchor by half vehicle length. Migration
`039_stable_vehicle_pose_and_ttc_resolution.sql` adds
`safety_heading_rad/pose_quality_flags` and explicit TTC solver/resolution/
censor fields. It was rollback-tested and applied. The current physical
kinematics run `2c769b75-2c67-4626-936f-7d9678428c32` was rebuilt in place:
63,218 samples across 475 vehicles, maximum realised yaw rate 45 deg/s, 1,858
rate-limited samples, and 46,575 samples inheriting heading without reliable
local motion.

TTC method is now `fhwa-ssam-stable-vehicle-pose-path-obb-ttc-v4`, prediction
model `current-speed-along-path-bounded-yaw-v2`. Future OBB heading is bounded
again by elapsed time and travelled distance, eliminating the prior instant
rotation along tiny path segments. Continuous solver output is retained in
`solver_ttc_seconds`; a solver result below the physical frame interval is
published at that observation resolution with `ttc_interval_censored=true`, so
the application no longer presents 0.001/0.004 seconds as observable precision.

Vehicle-pair events now mean the same unordered pair remains continuously
observed inside the TTC broad-phase engagement envelope. A temporary TTC-
negative gap caused by braking/noise stays in the same interaction; actual
separation, loss of continuous observations, or a distinct conflict region
ends it. This reduced the prior fragmented 200 events to 40 interactions across
39 pairs (259 TTC-positive samples). The current TTC result is version 1
`a72a751f-ec32-40ea-b8c3-36eb41764e9b`. Published TTC minimum is the physical
frame interval 0.26548699999989367 s. Thirty-six samples are interval-censored;
their minimum retained solver estimate is 0.000625 s.

Conflict Point method is now `observed_vehicle_center_shared_location_v4`.
Spatial shared-location validity remains the declared 1.0 m rule. Observed
arrival-time gap is calculated and stored independently; the 1.5 s temporal
reference does not erase a spatial point because realised braking/avoidance can
increase arrival separation after a TTC warning. Geometry is also classified
as a unique transverse intersection, transverse closest approach, or shared/
parallel-corridor representative. The current Conflict result is version 1
`75708802-444e-4808-aca1-75c96f72ac19`: 40 candidates, 11 spatially valid,
29 spatially invalid, and 2 of the 11 with observed arrival gap at most 1.5 s.
Ten valid markers are shared/parallel-corridor representatives and one is a
transverse closest approach; none is mislabeled as a unique exact intersection.

The complete publication was first exercised inside a forced-rollback outer
transaction, which preserved the old current result, then committed as one
transaction. PostgreSQL audit confirms one TTC result and one Conflict result,
both compatibility version 1; 259 TTC rows, 40 events, 11 published observed
positions, and 39 distinct pairs. The full Python suite passes 316 tests and
`workers/analysis_healthcheck.py` passes. The analysis worker was explicitly
restarted again after the automatic physical-lineage fix and now runs PID 95610. Direct
systemd API restart timed out because the execution environment could not
complete the privileged bus operation; the existing API stayed healthy and
served the new PostgreSQL result with HTTP 200. At the next privileged service
maintenance, restart `ssas-api.service` so its two small fallback method-label
literal changes are also loaded; this does not block the current published data.

The detailed program architecture, data flow, database fields, formulas, and
function index are documented in
`docs/ttc-conflict-backend-architecture-2026-09-12.md`. The automatic pipeline
lineage gap found while writing that document is now fixed. `Pipeline.ttc_and_geometry()`
atomically exports the Run's succeeded persisted physical kinematics and passes
that CSV to TTC. It compares both cached TTC JSON and the current PostgreSQL
candidate against the selected time-basis/physical-track/physical-kinematics
IDs; a mismatch forces TTC recomputation even when older stages are marked
complete. The physical CSV is registered as a safety input Artifact.

`publish_fhwa_ttc.publish()` now rejects normalized-track or otherwise missing
physical lineage. `conflict_geometry.load_candidates()` verifies that lineage
belongs to the same Run and reads only
`tracking.physical_kinematics_sample.center_x_m/center_y_m`; its legacy
`analysis.kinematics_sample` fallback was removed. A Run without succeeded
physical-time/kinematics data therefore stops explicitly before formal TTC
publication instead of silently switching coordinate systems. No frontend,
PostgreSQL result, schema, or case data was changed for this fix. Focused tests
pass 32/32, the complete Python suite passes 319 tests, and the analysis
healthcheck passes. The local API health endpoint returned HTTP 200 before the
final worker reload. The idle analysis Worker was restarted to load the new
pipeline source and is active on PID 95610 with zero restarts; the API and Nginx
services remain active. The post-interruption command sandbox could not connect
to host loopback, so no second HTTP-health claim is made after that reload.

The immediately following canonical vehicle-centre section describes the
superseded v3 heading/TTC implementation and its 200 -> 7 result.

## 2026-09-12 canonical vehicle-centre correction (superseded by stable pose)

The user corrected the prior bottom-center-only decision. Calibrated detection
`bottom_center` remains the raw localization anchor for tracking lineage and QA,
but safety geometry now uses persisted `center_x_m/center_y_m`, derived using the
trajectory direction, camera front/rear rule, and half vehicle length. TTC OBB
and observed Conflict Point both consume that same vehicle-centre trajectory.
No frontend source or built asset was changed.

Migration `038_canonical_vehicle_center_coordinates.sql` was applied locally. It
populates all 63,218 physical-kinematics samples; every displacement from the
retained bottom-center anchor equals the applicable half vehicle length (2.25 m
passenger car through 6.0 m bus), with zero mismatches. Direction is estimated
from the same 60,368 derivative-valid sample population exported to TTC, which
reproduces the expected 200-candidate TTC population.

At the unchanged 1.0 m observed-path tolerance and +/-3 second window, the
current result is 200 TTC candidates -> 7 valid Conflict Points and 193 invalid.
Current TTC is `5107f8d4-2502-47c0-b2fc-8b0f454f6d51`, method
`fhwa-ssam-vehicle-center-path-obb-ttc-v3`, version 1. Current Conflict result is
`191ea792-25d5-489c-941c-46882779aefd`, method
`observed_vehicle_center_polyline_closest_approach_v3`, version 1. All 200
events retain TTC predicted positions; exactly 7 have independently validated
observed positions. Publication transactionally replaced the previous current
result; no calculation-version history was added.

The complete backend verification passes 309 tests and the integrated runtime
healthcheck. The local API health endpoint returns HTTP 200. The immediately
following bottom-center-only section is superseded and retained only as the
record of the rejected intermediate correction.

## 2026-09-12 TTC and Conflict Point canonical bottom-center correction

The user rejected the incorrect PET-to-Conflict-Point mapping and explicitly
selected calibrated detection-box `bottom_center` as the sole coordinate
reference for TTC and Conflict Point. No frontend source or built asset was
changed. The wrong 169-point OBB/PET publication was replaced and must not be
used.

Migration `037_canonical_bottom_center_coordinates.sql` adds non-null
`bottom_center_x_m/bottom_center_y_m` to all 63,218 physical-kinematics samples,
constrained equal to their smoothed calibrated tracking position. TTC no longer
applies the former direction-dependent half-vehicle-length shift. Both TTC and
Conflict Point now consume exactly the same bottom-center coordinates.

TTC predicted positions and observed Conflict Points are now distinct database
fields: `conflict_event.ttc_predicted_position` is protected by an immutable
update trigger, while `observed_conflict_position` is written only by geometry
publication. `aerial_position` remains a compatibility projection of the
observed result. A missing observed point never clears the TTC prediction.

The current TTC result is `250f0fd2-c461-49ce-a6f2-0e29ed89bb84`, method
`fhwa-ssam-bottom-center-path-obb-ttc-v2`, version 1. It contains 165 candidates.
The current Conflict result is `a38a51ef-edfa-428a-ade5-dbebc3cd4f64`, method
`observed_bottom_center_polyline_closest_approach_v2`, version 1. Keeping the
declared 1.0 m and +/-3 second geometry policy unchanged gives 6 valid and 159
invalid observed Conflict Points. All 165 events retain an immutable TTC
position; 6 independently have an observed position.

The result summary records the complete path-distance distribution by encounter
type. No threshold was enlarged to influence the count. The user scoped this
recalculation to TTC and Conflict Point only, so dependent PET, PPET, SGAP,
TGAP, DRAC, MDRAC, and BR current results were removed and not recalculated.
The Processing Run is `qa_required`, all 308 backend tests and the runtime
healthcheck pass, and `/api/health` returns HTTP 200.

## 2026-09-12 backend-only instruction

The user explicitly directed that all future Codex work on SSAS is backend-only.
Do not edit `frontend/src`, `frontend/public`, or generated `frontend/dist`, and
do not run a frontend build that changes deployed assets. Read-only frontend
inspection remains allowed only when needed to diagnose an API contract. If a
future request requires a frontend change, stop and obtain a new explicit user
direction lifting this restriction for that specific change. This rule is
recorded as non-negotiable in the root `AGENTS.md`.

## 2026-09-12 current-result policy and project-video navigation repair

The user explicitly superseded the former immutable calculation-version policy.
Traffic and safety calculations are now current-state data: each Processing Run
keeps at most one traffic, TTC, conflict, PET, PPET, SGAP, TGAP, DRAC, MDRAC,
and BR result. Recalculation replaces that result transactionally and writes it
directly to PostgreSQL; a failed publication rolls back to the previous working
result. Compatibility `version` columns remain fixed at 1. Formula definitions
in `analysis.metric_version`, system audit events, uploaded source media, and
physical tracking lineage are not calculation-result history and were not
deleted by this change.

Migration `036_current_analysis_results.sql` pruned the local calculation
history and installed one-current-result constraints plus replacement triggers.
The local database now has exactly one row, with `max_per_run=1`, for each of
the nine safety result families. It retained Conflict result
`1f6ae97a-df1b-4ba5-98eb-ccb68523344e`, normalized its compatibility version to
1, and retained its 200 physical-time candidates. Five older conflict results,
two older TTC results, and two review tasks referring only to removed historical
events were deleted. Before that destructive migration, a protected 116,868,892
byte custom-format database backup was saved at
`/tmp/ssas-current-results-backup-20260912/ssas-before-current-results.dump`
with SHA-256
`4748f858f3fae68254fc0617c5b9e2c373ed3a77e72361f32fdb8603126d57e5`.

The current safety publishers now write compatibility version 1. TTC
publication replaces the complete prior safety graph in one transaction;
subsequent metric publishers replace their own current rows. Conflict geometry
now updates the current conflict events and analysis row in place instead of
copying events into a superseding version. `AGENTS.md` records this as the new
non-negotiable rule. The existing traffic publisher already used transactional
single-result replacement and remains aligned.

The reported project-video navigation failure was a frontend state regression,
not an unavailable route or media file. Saving the observation window requeues
a dependent background calculation and temporarily moves the existing Run to
`processing`; `analysisViewStatus()` treated that as a first analysis and
blocked access to the existing workspace. It now recognizes a queued/running
dependent recalculation when tracks/results already exist, keeps the project
workspace open, and reports that the currently displayed result is being
recalculated. A failed dependent recalculation likewise leaves the last working
result accessible. Initial analyses with no result still show the progress page.

Frontend status and stream tests pass, as do ESLint and the Vite production
build. Nginx serves `assets/index-COg9hur9.js`; local API health and the tracking
HLS playlist return HTTP 200. Focused safety tests pass 49/49 and the complete
backend verification passes 308 tests plus the integrated runtime healthcheck.
`npm run typecheck` still reports the documented pre-existing JSX component
typing baseline; it was run and was not suppressed. The analysis Worker was
restarted after the queue was confirmed empty and is active on PID 48921.
An authenticated dependency-overridden TestClient read against local PostgreSQL
confirmed project-result, Artifact, traffic, and conflict endpoints all return
HTTP 200 with 475 tracks and 200 current candidates. The in-app Browser runtime
was unavailable, so no mouse-driven signed-in screenshot is claimed. No remote
host or remote database was changed.

The formal Chinese algorithm note for the current physical-time conflict-point
calculation is `docs/conflict-point-physical-time-algorithm-2026-09-12.md`.
It records the finite observed-polyline formula, 1.0 m acceptance rule,
physical-time arrival interpolation, TTC-seed limitation, publication/display
semantics, current Conflict v6 result, and immutable-version requirements.

## NEXT SESSION — unresolved physical-time traffic work

Stop here for 2026-09-11. The user explicitly deferred the remaining work to
the next day. Do not deploy or synchronize anything to remote
`118.163.207.42`; continue and verify locally first.

The physical-time conflict geometry and all eight surrogate-safety measures
were rebuilt locally on 2026-09-12 as recorded below. Do not rerun them unless
their source lineage, method, or user-approved parameters change; if recalculated,
replace the current result under the current-result policy above. The
current traffic result must still not be treated as final for a
safety-improvement report. Resolve these traffic items:

1. **Free-flow baseline and delay are not validated.** The formula
   `delay = actual physical travel time - free-flow travel time` follows the
   normal FHWA definition, but this case's 50 km/h baseline was inherited from
   the old SUMO lane speed, not measured from low-flow field/video trips and
   not confirmed as the posted speed. Consequently 3.96 seconds for 55 m and
   the displayed 30.38-second mean delay are conditional on an unsupported
   assumption. Review low-flow, unimpeded complete physical trips and establish
   a defensible case-specific baseline; until then publish delay as unavailable
   or explicitly provisional rather than formal.
2. **Stop-go count needs video validation and likely recalculation.** The user
   reports that the displayed result is visibly inconsistent with the source
   video and states there is certainly more than one stop-go event. Audit what
   the page is actually displaying versus the current database summary (the
   latest traffic calculation reported 210 aggregate stop-go events), then
   inspect representative video/trajectory intervals. Verify the stop-speed,
   resume-speed, minimum-duration, maximum-gap, event-merging, and population
   rules. Do not assume either the UI value or the current aggregate is correct.

The latest local traffic calculation is useful only as an intermediate state:
475 tracks, 444 counting-line crossings, 286 eligible complete trips, 34.339 s
mean eligible travel time, 5.766 km/h travel space-mean speed including stops,
and 20.076 km/h running space-mean speed excluding classified stops. The UI
now distinguishes travel and running speed, but delay and stop-go remain open
QA items as described above. Do not generate a final report from these values.

## 2026-09-12 physical-time conflict bird-eye publication correction

The physical-time safety rebuild itself was already complete and remains
unchanged: Conflict v6 `1f6ae97a-df1b-4ba5-98eb-ccb68523344e` has 200 TTC
candidates and seven published observed conflict points at the retained 1.0 m
tolerance. The Safety Conflict API nevertheless returned zero geometry-valid
points because v6 inherited the candidate version's older
`position_semantics=predicted_collision_position` parameter. That stale seed
semantic took precedence over v6's newer
`conflict_point_method=observed_polyline_closest_approach_v1`, causing the API
to ignore the immutable geometry stored in each event's
`metadata.conflict_point_geometry` and to attempt legacy-kinematics validation.

`backend/ssas_api/conflict_routes.py` now gives an explicit published
conflict-point method precedence over inherited seed-position semantics and
uses the immutable event geometry directly. Recalculation remains only a
compatibility fallback for older publications without stored geometry, and
that fallback can now load `tracking.physical_kinematics_sample` from the
analysis parameter lineage. `aerialdata/conflict_geometry.py` explicitly sets
future geometry publications to `position_semantics=observed_common_point` so
the contradictory inheritance cannot recur. Conflict v6, all metric rows, and
all prior immutable versions were not rewritten.

An authenticated FastAPI/TestClient request against the local PostgreSQL data
confirmed Conflict v6, 200 candidates, seven geometry-valid map points with
non-null aerial coordinates, and a valid single-event detail. The same API
check confirmed the physical-time metric registry and available-value counts:
TTC 200, PET 169, PPET 52, TGAP 70, SGAP 73, DRAC 178, MDRAC 92, and BR 200.
The existing React bird-eye component already filters on
`conflict_point.valid`, so its All mode now receives and draws exactly the
seven published markers; Selected mode draws the chosen valid marker. The
published geometry QA PNG was visually checked again: all seven markers are
at the common observed trajectory locations, maximum accepted path separation
is 0.992216 m, and there is no vehicle-length display shift.

Focused conflict/physical-safety tests pass 15/15. Full backend verification
passes 309 tests plus the integrated analysis runtime check. The restarted
local API is healthy. The in-app browser runtime exposed no browser instance,
so no signed-in mouse-driven screenshot was claimed; UI data flow was verified
through the authenticated endpoint payload and the existing component's exact
render filter. No frontend source or generated asset, PostgreSQL result,
report, remote source, remote database, or remote service was changed.

## 2026-09-12 physical-time conflict and eight-metric rebuild

At the user's explicit direction, the local Songshan Run's conflict points and
all eight surrogate-safety measures were recalculated from the current
physical-time lineage rather than the older 572-track media-time population.
The immutable inputs are time basis
`65b61c72-01be-443d-b5ca-7ad7ead6b6ac`, physical-track run
`f658b26e-9017-4a22-97fe-e7e41e088a8a`, and physical-kinematics run
`2c769b75-2c67-4626-936f-7d9678428c32`: 475 eligible vehicles, 63,218 physical
track samples, and 60,368 derivative-valid physical-kinematics samples.

The new TTC publication is v3
`f658b706-3e09-44c9-8074-d930467a1afe`: 632 samples and 200 candidate events
(151 critical, 23 high, 26 moderate). Its metric version is
`fhwa-trajectory-path-obb-ttc-v2-frame-aware-resolution-physical-time-v1`.
Each result records the time-basis, physical-track, and physical-kinematics IDs,
actual clock interval, per-frame physical resolution, uncertainty, and media
values used only for QA. Values below the physical frame interval are flagged;
frame number remains evidence/seek metadata rather than the time formula.

TTC candidate Conflict v5 was followed by the separate observed-trajectory
geometry publication Conflict v6
`1f6ae97a-df1b-4ba5-98eb-ccb68523344e`. At the retained 1.0 m tolerance, 7 of
200 candidates pass because both participant trajectories reach the same
observed location. The maximum accepted path separation is 0.992216 m. All 200
new events are `pending`; no old manual decision was copied onto the new
physical-time population. Geometry QA was performed from the exact published
physical-kinematics trajectories, with no display translation or vehicle-length
point shift. The QA PNG and JSON are stored beside the calculation results.

The remaining immutable metric publications are:

- PET v4 `14c5a8e5-c641-4d94-8770-f9288475c40a`: 200 results, 169 values.
- PPET v4 `f24e75b9-febb-463f-b1f2-0ed940bd43a7`: 200 results, 52 values,
  242 samples.
- SGAP v4 `502e63e2-f4dc-4c67-ad88-70266cb0b384`: 200 results, 73 values,
  632 samples.
- TGAP v3 `bfa7ad94-0731-4b33-879e-f90f20972964`: 200 results, 70 values,
  632 samples.
- DRAC v3 `5fce61db-85ea-4fb6-a094-5ce98e323e79`: 200 results, 178 values,
  632 samples.
- MDRAC v3 `f300076b-4ab6-4c34-b106-e66d24e244c2`: 200 results, 92 values,
  632 samples.
- BR v3 `7d9bede4-3c68-4195-9730-450c286a83c2`: 200 results, 200 values,
  632 samples.

All eight newest analysis runs resolve to the same three physical lineage IDs.
Metric registry names use the `-physical-time-v1` suffix so they cannot be
mistaken for the prior media-time definitions. Conflict versions 1–5 and every
older metric analysis remain unchanged for audit. Publication was first tested
inside a forced-rollback transaction, then committed atomically; partial new
versions were never exposed.

Canonical implementation is `aerialdata/rebuild_physical_safety.py`, with the
physical CSV adapter and lineage validation in `fhwa_ttc.py` and
`safety_lineage.py`. `conflict_geometry.py` now reads the versioned physical
kinematics when that lineage is present. All metric publishers select a distinct
physical-time metric version. The full verification passes 306 tests plus the
integrated analysis healthcheck.

Calculation artifacts are under
`/home/eric/data/trans/songshan13/projects/runs/09d5d9e4-a14c-4c9c-a748-b3ff396f0189/safety/physical-time-video-obb-v1/`.
The existing formal report was not regenerated because free-flow delay,
stop-and-go parameters, and candidate video QA remain open. No remote source,
database, media, or service was changed.

## 2026-09-11 physical-time traffic publication (local production)

At the user's explicit direction, migration `034_physical_time_tracks.sql` was
applied to the local `ssas` database and the reviewed 30-second burned-clock
anchor set was published without modifying the existing normalized tracks or
legacy traffic results. Confirmed time basis
`65b61c72-01be-443d-b5ca-7ad7ead6b6ac`, physical-track publication
`f658b26e-9017-4a22-97fe-e7e41e088a8a`, and physical-kinematics publication
`2c769b75-2c67-4626-936f-7d9678428c32` are the immutable lineage now used by
the newest traffic result.

The live PostgreSQL Run differs slightly from the later SQLite QA snapshot.
Applying the same ordered endpoint-median Y-progress threshold (18.9 m, one
quarter of the calibrated 75.6 m road axis) to the Run's persisted normalized
source retains 475 vehicles and 63,218 samples. This is the authoritative live
count; the earlier 479 was explicitly a read-only projection from a different
565-ID SQLite snapshot and was not forced into PostgreSQL.

`traffic_analysis.py` now prefers a successful physical-kinematics source,
records `time_basis=physical_clock_anchors`, preserves native aerial-map Y for
physical samples, and refuses to join the legacy media-time SUMO replay into a
physical-time publication. Migration 034 adds the mutually exclusive
`physical_kinematics_run_id` lineage column to `traffic_analysis_run`; legacy
rows remain linked to `kinematics_run_id`. The API role remains read-only for
traffic result tables; publication ran under the PostgreSQL publisher role.

Traffic analysis `77fb10dd-298f-49cb-a82a-08760470d241` is the single current
succeeded result (version 1) for Run
`09d5d9e4-a14c-4c9c-a748-b3ff396f0189`. It reports
475 valid tracks, 444 formal counting-line crossings, 286 eligible complete
trips, and primary running space-mean speed 5.5766007537 m/s (20.0758 km/h).
An earlier physical calculation exposed an inherited legacy SUMO Y-flip. The
current result corrects this by using native aerial Y and is selected by the
API. At the user's explicit direction, the five incorrect traffic publications,
including the old 572-track result and the invalid Y-flipped result, were
deleted with their dependent summaries/events. The current result is the only
traffic publication for this Run; rejected results are not retained as audit
data. Its residual version number 6 was normalized to 1.
`traffic_analysis.save_analysis()` now replaces the existing reproducible
traffic result inside one transaction instead of accumulating recalculation
versions; a failed replacement rolls back and keeps the previous working
result.

The API service was restarted and returned healthy. An authenticated
FastAPI/TestClient request to
`/api/runs/09d5d9e4-a14c-4c9c-a748-b3ff396f0189/traffic-analysis?bucket_seconds=300`
returned HTTP 200 and independently confirmed 475 tracks, 444 crossings,
physical clock anchors, and native aerial Y. The subsequently corrected
current result reports 20.0758 km/h. The old 572-track
traffic version is no longer present. Existing safety-analysis versions were
not changed by this traffic publication.

The local tracking overlay was regenerated from the accepted physical-track
publication, not from all legacy IDs. The new MP4 is
`/home/eric/data/trans/songshan13/videos/songshan13-carlist1-ids-physical-v1.mp4`
(H.264, 1920x1080, 13,443 frames, 3.75 FPS, 3,584.8 seconds, 2,341,213,766
bytes) and contains 475 tracks / 63,218 published samples. Its tracking HLS is
under
`/var/lib/nginx/hls/songshan13/09d5d9e4-a14c-4c9c-a748-b3ff396f0189/tracking/`
with 359 segments. The old tracking MP4/HLS registrations were marked
unavailable and the old normalized payloads were removed. Artifact v2 HLS
`044a795a-0456-4444-bc0c-ae3c7fc5f475` and MP4
`42abbb26-ccf1-4c6e-a46e-1d74653b18d4` are the only available tracking media
returned by the local Artifact API. The API and HLS endpoints both returned
HTTP 200; the HLS manifest has the expected MIME type and its first segment is
H.264 1920x1080. No compatible in-app browser runtime was available for a
mouse-driven page check, so verification used the authenticated endpoints the
page consumes plus direct media inspection.

The project-result and Vehicle ID views initially still displayed 572 because
their API queries counted every row in `tracking.normalized_track`, while the
new traffic result and overlay used the 475-vehicle physical-track
publication. A local-only correction now marks the 97 excluded normalized
tracks with `unusable_reason=insufficient_road_coverage` and the same value in
`quality_flags`. The 97 rows contain 6,319 normalized samples. They are not
treated as valid tracks by the project-summary, track-list, search, or
track-detail API queries, so all user-facing valid-track counts now resolve to
475. The rows themselves were not physically deleted because historical
TTC/conflict versions reference them (145 conflict-participant references and
11,457 road-safety relationships); retaining those foreign-key targets is
required to preserve immutable safety-analysis audit versions. This is an
eligibility correction, not a claim that all 572 stored source identities are
valid. The correction passed the complete 300-test suite, the API was
restarted, and `/api/health` returned HTTP 200.

A subsequent local UI/API audit found that the Vehicle ID list and detail API
still obtained speed and acceleration from legacy `analysis.kinematics_*`, even
though the physical kinematics publication already existed. Those endpoints
now select the newest succeeded `tracking.physical_track_run` and
`tracking.physical_kinematics_run`. The list aggregates physical speed and
signed longitudinal acceleration; the detail response carries both
`media_time_seconds` (as `time_seconds` for player seek) and
`physical_time_seconds`/`physical_timestamp`, with motion source
`physical_kinematics`. The trajectory page labels player and physical time
separately. Speed/acceleration charts use physical elapsed time on the X axis,
then map chart clicks back to the corresponding media time for playback.
Local PostgreSQL verification found 475 vehicles, 63,218 physical samples and
60,368 valid derivative samples. A vehicle spot check demonstrated distinct
media and physical ranges (54.67 versus 41.93 seconds) and populated physical
speed plus signed acceleration. The final local change passed 300 Python
tests, frontend lint, and the Vite production build. No remote action was
performed for this correction.

The original current result reported a 70.14 km/h maximum eligible running
trip for vehicle 112, while that vehicle's maximum physical instantaneous
speed was only 56.66 km/h. The cause was denominator loss: physical
derivatives are intentionally invalid at trajectory boundaries, and
`interval_exposure()` omitted 0.923 seconds between the interpolated reference
line crossings and the derivative-valid range. `running_time_seconds()` now
defines running exposure as complete physical line-to-line travel time minus
positively classified stopped exposure; derivative-invalid edge time is not
discarded. A regression test covers this boundary case. The local traffic
result was transactionally replaced. V0112 now has 3.746 seconds travel and
running time, 52.85 km/h running speed, and remains the maximum of the 286
eligible trips; its instantaneous maximum remains 56.66 km/h. The full suite
passes 301 tests. No remote data or program was changed.

The travel/delay UI was then reconciled with the same physical-time eligible
trip population. Previously `travel_time_seconds` displayed all 287 complete
traversals and therefore included vehicle 300's 1,733.24-second long
non-traffic dwell, while delay and both speed aggregates already used the 286
eligible trips. The current result defines the displayed travel-time
population as `eligible_complete_reference_traversals`: arithmetic mean 34.339
seconds and P85 96.471 seconds. The all-complete population remains only as
`complete_travel_time_seconds` diagnostic data. Mean delay is 30.379 seconds,
calculated per eligible trip as physical travel time minus the 3.96-second
free-flow time for the 55 m reference-line distance at the configured 50
km/h. Travel space-mean speed, including stopped exposure, is 5.766 km/h;
running space-mean speed, excluding classified stopped exposure, is 20.076
km/h. The frontend now displays both with explicit labels and no longer calls
the running value a generic full-period average. Stop-go 210 is explicitly
labelled as an event total across all 475 valid tracks, not an average over the
286 eligible trips. The current traffic result was transactionally replaced,
and frontend lint/build plus 301 Python tests passed. Remote was not touched.

## 2026-09-11 physical-time remote deployment paused after database stage

Before the user changed the deployment sequence to local-first, the reviewed
source/migration files and the database publication stage had already reached
remote host `118.163.207.42`. Remote publications are time basis
`c91ca47f-c3c0-440f-ada2-40e409875fc5`, physical tracks
`bf649678-d02e-40c7-9e74-017de6d95fdc`, physical kinematics
`c0af4ca7-9a76-4844-882c-15b482e45dba`, and traffic analysis
`8c269cf3-f20b-4067-b6d5-dc4249d922c1`. They contain 475 vehicles, 63,218
samples, 444 crossings, and the same 20.3253 km/h primary speed. Four incorrect
remote traffic versions were deleted, and the restarted remote API returned
healthy.

Remote media publication is deliberately incomplete. The MP4 transfer was
stopped immediately when the user directed work back to local; no remote HLS
or Artifact switch was performed. A partial rsync destination may exist and
must be resolved when remote deployment resumes. Do not continue remote work
until the verified local stage is explicitly taken up as the next deployment
stage.

## 2026-09-11 post-verify physical-time stage (implementation and QA record)

At the user's explicit direction, physical time is introduced only after
`track_oc.py` and `verify.py` have completed detection, OC-SORT, stable-ID
cleanup, road-segment eligibility, and road-coordinate positioning.
`track_oc.py` remains unchanged. `verify.py` now treats the current mode as a
Y-axis road segment. It measures ordered longitudinal progress from the median
Y of the first and last five non-synthetic detections and requires at least
25% of `aerial_grid_height * grid_meters`. X movement is retained for lane
changes and all two-dimensional calculations but cannot satisfy longitudinal
coverage. Rejected chains remain in identity audit with reason
`insufficient_road_coverage` and are not published as normalized tracks.
Intersection rules are intentionally deferred. Legacy FPS use remains a
tracking/ID heuristic; `time_seconds=frame/fps` is not accepted as a formal
physical measurement by the new stage.

New additive migration `migrations/034_physical_time_tracks.sql` defines
versioned `core.video_time_basis`, `core.video_time_anchor`,
`tracking.physical_track_run`, `tracking.physical_track_sample`, and immutable
physical-kinematics run/sample tables. It keeps media/player time separate from
physical elapsed time and timestamp, binds publications to checksummed sources,
uses restrictive foreign keys, and does not update or delete normalized tracks.
The migration and both publishers passed an isolated temporary-PostgreSQL
apply/constraint/publication test before the later local production publication
recorded above. The later limited remote database stage is recorded above;
remote media publication remains paused.

New `aerialdata/physical_time.py` can create/supersede a confirmed time basis,
publish immutable post-verify physical tracks from PostgreSQL, and write a
read-only comparison CSV directly from a verified `carlist1` SQLite database.
User-supplied start/end intervals use `linear_interval`; burned-in clocks use
versioned `piecewise_clock_anchors`. Unit tests are in
`tests/test_physical_time.py`.

New `aerialdata/burned_clock.py` learns position-specific cyan digit templates
from reviewed frames, requires leave-one-out recognition to pass, and applies
monotonic Viterbi decoding between reviewed endpoints. For `songshan13`, 31
visually reviewed labels all passed leave-one-out validation. The one-second QA
pass decoded 3,586 observations into 3,331 unique clock seconds and corrected
one isolated direct OCR error. It also exposed a method boundary: using those
integer-second observations directly for derivatives amplifies clock-display
quantization, so the current operational candidate uses 121 thirty-second
anchors while retaining the dense output as negative/diagnostic evidence.
Machine points store their uncalibrated margin and `confidence=NULL`; only the
31 manually reviewed labels claim confidence 1.0.

Read-only `songshan13` evidence found 13,443 decoded frames at 3.75 FPS and a
59:44.8 container duration. The visible clock runs from
2022-07-29 12:58:08+08:00 to 13:58:07+08:00 and is strongly non-linear. With
the thirty-second candidate, verified-sample physical-minus-media deltas range
from -62.13 to +36.13 seconds. The visually confirmed 13:40:06 to 13:40:50
advance during media seconds 2520–2550 demonstrates a genuine local 1.47 time
scale. QA evidence and checksums are under
`/home/eric/data/trans/songshan13/checks/physical-time/`. It covers all 81,906
verified rows and 565 stable IDs with source checksum `814f3c50...12e5186`;
it did not write PostgreSQL and is not yet a confirmed formal time basis.

New `aerialdata/physical_kinematics.py` uses each sample's physical time in a
weighted local quadratic fit, supports non-uniform intervals, writes QA CSVs,
compares legacy SQLite results, and can publish a new immutable PostgreSQL
kinematics version. It leaves legacy `aerialdata/kinematics.py` unchanged. The
thirty-second candidate calculated 78,524 valid derivatives. For 30,697
matched samples with legacy speed above 0.1 m/s, mean speed changed from
3.22198 to 3.17451 m/s; physical/legacy speed-ratio P5/median/P95 is
0.80721/0.99556/1.13414. The wider range is supported by reviewed clock frames,
not OCR error. These remain QA comparisons and were not written to PostgreSQL.

A follow-up aggregation check confirmed that the all-sample arithmetic mean
is not a valid road-speed KPI: it was 4.54 km/h because 74.84% of samples were
at or below 1 km/h and long near-static IDs were weighted once per frame. The
new user-defined road-segment rule uses the complete 75.6 m Y axis for
`songshan13`, hence an 18.9 m minimum longitudinal progress. A read-only
projection over the existing SQLite result retains 479 of 565 IDs and rejects
86, removing 19,204 of 78,524 valid derivative samples (24.46%). The old
SQLite/PostgreSQL outputs were not overwritten. Stops within a qualifying trip
remain available for queue/rear-end safety; traffic summaries must aggregate
eligible vehicles/trips rather than average every frame. The projected
equal-vehicle mean is 21.62 km/h; this is QA, not a republished result.
The projected filtered files and per-ID eligibility audit are preserved beside
the other `songshan13` physical-time evidence. They contain 62,194 physical
samples and 59,320 valid derivatives. For 25,061 samples matched to legacy run
2 with legacy speed above 0.1 m/s, the physical mean is 3.71734 m/s
(13.38 km/h). No existing analysis version was mutated.

Verification passed with 298 Python tests and the integrated analysis
healthcheck. The focused suites include 19 verify-policy tests and 18
physical-time/clock/kinematics tests; isolated PostgreSQL checks cover
linear-v1 to piecewise-anchor-v2 supersession, physical-track publication, and
physical-kinematics publication. The physical-time design keeps time enrichment
after verify and now records the Y-quarter road-segment eligibility rule.
This paragraph records the pre-publication QA state. The later publication
record above supersedes its counts and deployment status. After the tracking
media integration, the full local suite passes 300 tests and the integrated
analysis healthcheck passes. Frontend source and safety metrics remain
unchanged; the limited remote database stage and paused media stage are
recorded separately above.

## 2026-09-11 remote Calibration reference-video restoration

Remote `ai-system1` (`carboom.tw`) Calibration job
`4b7d2687-bdd7-4681-9b2f-9c985ae10db1` failed because its registered
`songshan13.mp4` reference-video payload was truncated. The remote file at
`/home/eric/data/trans/site-4eaa3e31/calibration/reference-video/`
`d77f513d-0f74-4f4a-bf9f-d5f2947b65b8-songshan13.mp4` was only
335,800,320 bytes; the canonical local payload is 2,059,390,181 bytes with
SHA-256 `16a3afc0...4d22c`. The complete payload was resumably transferred,
verified by full SHA-256 and `ffprobe` (MPEG-4, 1920x1080, 3584.8 seconds),
then atomically installed. The truncated remote payload remains recoverable as
the adjacent `.truncated-20260911-1544.bak` file.

The first recovery attempt exposed a separate remote directory-permission
gap: `/home/eric/data/trans/site-4eaa3e31/calibration` was `2755`, so the API's
`www-data` Calibration worker could not create the version output directory.
Only that directory was changed to `eric:eric 2775`; the one-shot worker was
then run as `www-data:www-data` with supplementary group `eric`, matching the
installed API service permission model. No application source, schema,
service configuration, or unrelated Artifact was changed.

The recovered job completed for Calibration
`03398449-d7f9-40a3-95d6-986e1e302e33` and registered output Artifact
`9f582243-fd34-428f-ad8b-ced7aa939b3d`. Its physical `aerialmap.jpg` exists,
is a readable 912x2520 JPEG (709,673 bytes, mode 0644), and the final job row
was `completed` with no error summary. `https://carboom.tw/api/health` also
returned HTTP 200 with database `ssas` healthy after recovery.

## 2026-09-11 remote formal report Artifact publication

The reusable report-only remote deployment procedure is now recorded in
`docs/remote-deployment-runbook.md` section 10.1. It identifies the two runtime
Python files, excludes the test file from production requirements, requires a
new formal stage attempt plus Artifact registration, documents the remote
LibreOffice 7.3 headless fallback and render checks, and states when frontend
sync/build or service restarts are unnecessary. The SSH account may be named in
operations documentation; SSH and sudo passwords remain excluded.

The report-only deployment target was remote `ai-system1` (`carboom.tw`), not
the local runtime. Before deployment, the remote
`aerialdata/report_artifacts.py` and
`aerialdata/report_template_20260908.py` already matched the canonical local
files exactly (SHA-256 `2dd3588a...fc6b2e` and
`cacb0813...7ad3f1` respectively), so no source file was unnecessarily copied.
The remote `AnalysisReport.jsx` also matched local source and already supports
the formal `analysis_report_html` Artifact preview. The test file and frontend
were not synchronized, and npm was not rebuilt.

The remote queue had no queued or running Job. For Run
`09d5d9e4-a14c-4c9c-a748-b3ff396f0189`, the first formal
`report_artifacts` attempt failed before DOCX conversion because remote
LibreOffice 7.3 tried to use the configured `gen` VCL plugin without an X
display. The failed attempt remains recorded for audit and registered no
Artifact. A task-scoped `/tmp` wrapper selected LibreOffice's built-in `svp`
headless plugin without changing report source, installing a package, or
altering a service/runtime configuration. Attempt 2 then succeeded and
registered 16 files.

Remote current report Artifact IDs are HTML
`dd777f61-99ed-46c6-aacd-084b9eedd669`, Word
`2fdf587b-5201-48f5-b836-f6d149dc0e94`, and PDF
`732f82ea-d32c-4a0c-8a0e-fd490fae0503`. Database size/checksum values match all
16 physical payloads. The set contains report data, HTML, DOCX, PDF, the cover
image, and eleven report figures; the output directory contains twelve images
in total. Report version is
`technical-analysis-final-draft-2026-09-08-v2`, and the obsolete
`ttc-distribution.png` is absent.

Remote LibreOffice 7.3 paginates this DOCX/PDF as 21 Letter pages rather than
the 20 pages produced by the newer local LibreOffice runtime. The additional
page is the complete references page, not a blank page. All 21 rendered pages
were visually inspected and have no clipping, overlap, broken tables, missing
glyphs, or blank pages. DOCX ZIP integrity, PDF header/page size, and all 21 QA
PNGs passed. API, Worker, and Nginx remained active; direct and public health
checks passed. No API/Worker/Nginx restart, PostgreSQL analysis-value change,
frontend deployment, npm build, or service configuration change was made.

## 2026-09-11 reusable remote deployment runbook

`docs/remote-deployment-runbook.md` is now the operational checklist for
deploying the canonical local SSAS tree to a remote production host. It
separates source/frontend deployment, PostgreSQL changes, local Artifact/case
payloads, and HLS projections so a database or program sync is never mistaken
for a complete data/media deployment. It records the API `/opt` venv versus
Worker `earth` split, SUMO and shared-icon requirements, safe no-delete source
sync exclusions, queue-aware service activation, production TLS/HLS Nginx
preservation, Artifact checksum reconciliation, validation by change type,
and rollback/closeout requirements. No credentials or `.env` contents are
included.

`docs/README.md` links the new runbook as a current operations document. This
documentation change did not modify or deploy application source, runtime,
service configuration, PostgreSQL data, Artifact payloads, or HLS media.

## 2026-09-11 remote aerial-map payload restoration

The remote trajectory bird's-eye view and safety-conflict bird's-eye view
both appeared without a background. Both views ultimately use the Site's
latest `calibration_aerialmap` Artifact through `project.aerialmapUrl`. The
remote PostgreSQL row existed, but its registered immutable JPEG payload had
not accompanied the earlier database/environment synchronization.

The existing local payload was restored to its already-registered remote path
`/home/eric/data/trans/site-4eaa3e31/calibration/1fb99da0-675f-4a3b-89b9-645cd4011f04/aerialmap.jpg`.
It is a valid 912 x 2520 JPEG, 709673 bytes, with SHA-256
`b662d11a77cd66bb60bc54017f3e672b42ddc51d9217530120b980de4e2db441`,
matching Artifact `472ffe12-9ceb-446c-949e-8d5bdacd17ad`. The other missing
registered historical payload at calibration version
`7502a73a-3e77-4ccd-8fd2-3f834a489439` was restored as well; it is 601559
bytes with SHA-256
`c4090d79159a69dc34c32178c80719c1f3489c7d0bf31eaede3d856b0071f440`.
Both files are owned by `www-data:www-data`, mode 0644, and verified readable
by the remote API service account.

Conflict analysis v4 uses predicted collision-position semantics, so its API
intentionally marks the SUMO network background unavailable and the frontend
falls back to this same aerial map. The one missing latest payload therefore
affected both pages. No frontend/backend source, API behavior, Worker,
service, PostgreSQL row, analysis version, or safety calculation was changed.

## 2026-09-11 remote HTTPS HLS source correction

The remote analysis-result player showed no video even though the registered
Songshan tracking playlist and segments were directly playable. The deployed
frontend had been built without `VITE_STREAM_ORIGIN`; `runStreams.js` returned
`null` for every unconfigured HTTPS origin and also discarded valid
API-provided relative `stream_path` values. The player therefore received an
empty candidate list even though Nginx and the HLS files were healthy.

`frontend/src/lib/runStreams.js` now defaults HTTPS playback to
`window.location.origin`, matching the deployed same-origin Nginx `/hls/`
location. HTTP development retains its port-8088 default, and an explicit
`VITE_STREAM_ORIGIN` remains supported. Three Node regression cases cover the
HTTPS standard Run URL, the API-provided Artifact path, and the HTTP port-8088
fallback in `runStreams.test.js`.

The complete canonical frontend source and verified production build were
synchronized to remote `carboom.tw` without deleting remote files or HLS data.
Nginx now serves `assets/index-BkWyILaG.js`; local and remote source, test,
index, and bundle checksums match. Node tests, ESLint, and the Vite production
build passed. Public requests returned HTTP 200 for the new bundle, the
registered `songshan13-v4-track` playlist, and its first TS segment with the
correct HLS/MP2T MIME types. No API, Worker, PostgreSQL row, analysis result,
or HLS payload was changed. The backup is
`deploy/backups/20260911-0310-before-https-hls-origin/`.

No browser-control target was connected, so signed-in visual clicking of the
result player remains unverified. The deployed URL construction, exact served
bundle, playlist, segment, and MIME checks are complete.

## 2026-09-11 remote API returned to the dedicated `/opt` venv

This section supersedes the 2026-09-10 remote API `earth` runtime entry. At the
user's explicit direction, the local and remote API services now both start
`/opt/ssas-api/.venv/bin/uvicorn`; the analysis Worker remains on the separate
Conda `earth` runtime. The canonical `deploy/ssas-api.service` was changed to
match the installed service so a later activation does not switch the API back
to Conda.

The old remote Python 3.10 venv is preserved at
`/opt/ssas-api/.venv.rollback-before-python312-20260911`, and the prior remote
systemd unit is preserved at
`/etc/systemd/system/ssas-api.service.rollback-before-opt-20260911`. Remote
Ubuntu 22.04 now has a standalone Python 3.12 venv under `/opt/ssas-api/.venv`.
Its complete application dependency set is byte-for-byte version-locked to the
local API venv by `deploy/ssas-api-requirements.lock.txt`; sorted `pip freeze`
output on both hosts has SHA-256
`aa77063d52f7a0d1e38dbac76609e881f74395c30677e448a226b09b61e9d77f`,
and `pip check` reports no broken requirements. The local Ubuntu package is
Python 3.12.3 and the remote Ubuntu 22.04 security-maintained package is Python
3.12.13; their API package versions and Python 3.12 interface are identical.

`deploy/ssas-backend.sh --verify` now requires the API lock file, an executable
`/opt/ssas-api/.venv/bin/python`, Python 3.12, an exact dependency-lock match,
and a clean `pip check` before the existing source, test, and analysis-runtime
checks. It passed on both hosts; the remote run passed 273 tests and the full
analysis healthcheck. The remote API, Worker, and Nginx are active and enabled,
the installed API unit matches its versioned source, API restart count is zero,
and both direct and public health endpoints return HTTP 200. No API behavior,
PostgreSQL data/schema, analysis result, frontend, or HLS media was changed.
The remote source/config backup is
`deploy/backups/20260911-0300-before-remote-api-opt-venv/`.

## 2026-09-11 remote analysis Worker installation and runtime alignment

At the user's explicit direction, remote host `118.163.207.42` (`carboom.tw`)
now has the versioned `ssas-analysis-worker.service` installed, enabled, and
running. Its command uses
`/home/eric/anaconda3/envs/earth/bin/python`, the canonical
`/var/www/ssas/workers/full_analysis_worker.py`, analysis root
`/var/www/ssas/aerialdata`, data root `/home/eric/data/trans`, and HLS root
`/var/lib/nginx/hls`. The installed unit is byte-identical to
`deploy/ssas-analysis-worker.service`; it has zero restarts after activation.

The protected Worker runtime file was installed at
`/etc/ssas/ssas-worker.env` with mode 0640 and ownership `root:www-data`.
Its secret values were not printed, copied into the project, or documented.
Before activation, the remote queue contained no queued or running Job (one
older failed Job only), so enabling the Worker did not claim or rerun an
analysis.

Remote Ubuntu 22.04 initially had no SUMO installation. `sumo` and
`sumo-tools` were installed from the same SUMO Stable PPA used locally and
upgraded to SUMO 1.27.1, matching the local runtime. The shared vehicle icons
`/home/eric/data/trans/car.png` and `motorcycle.png` were also restored from
the local canonical data root with matching SHA-256 checksums, sizes, modes,
and ownership. A stale remote `tests/test_report_artifacts.py` was synchronized
to the current local test because the remote report generator was already the
new version while its test still asserted the previous three-figure output.
The prior remote test is recoverable under
`deploy/backups/20260911-0245-before-remote-worker-alignment/`.

The remote core Conda runtime versions match the local `earth` environment for
Python, FastAPI, Uvicorn, Psycopg, OpenCV, PyTorch, Ultralytics, and NumPy.
The full canonical `./deploy/ssas-backend.sh --verify` passed all 273 tests,
Python compilation, shell validation, Worker entry-point imports, SUMO/TraCI,
and the integrated analysis healthcheck. Direct and public API health remained
HTTP 200. Because the operating systems intentionally differ, their system
FFmpeg packages differ (local Ubuntu package 6.1.1; remote Ubuntu 22.04 package
4.4.2); no third-party FFmpeg replacement was introduced, and current runtime
verification passed with the supported remote package.

## 2026-09-11 physical-time analysis design (not implemented)

The user clarified that formal motion and safety calculations must first map
decoded video frames onto the actual elapsed camera time. Container FPS,
container playback duration, and `frame_number / fps` are not valid physical
time when a compressed or sampled video may represent a different amount of
real-world time. The selected source order is burned-in camera clock, then a
complete user-supplied actual start/end interval; if neither is available, the
system must require user input and must not begin formal analysis.

The complete proposed design is in
`docs/physical-time-analysis-design.md`. It specifies a versioned immutable
video time basis, OCR/user confirmation flow, proposed PostgreSQL fields,
source-video provenance, YOLO first/last actual detection times, removal of
`frame/fps` from normalized tracking and calculations, all eight safety-metric
impacts, legacy-data handling, phased implementation, and acceptance tests.

This turn changed documentation only. No analysis source, frontend, backend
API, migration, PostgreSQL row, Worker, service, or existing metric version was
changed. Before implementation, follow the backend change-control checklist in
section 13 of that design and obtain the user's explicit direction for the
specific backend scope.

## Mandatory local-only and backend change-control decision

Decision recorded 2026-09-08: Base44 is no longer used for this project in any
development, preview, data, or deployment workflow. Use only the local SSAS
stack under `/var/www/ssas` (React/Vite, FastAPI, PostgreSQL, Nginx, and the
local analysis runtime).

If frontend or analysis work exposes a missing backend capability, first give
the user a backend requirement describing what is missing, the proposed change,
affected data/services, and verification. Do not independently change backend
source or API behavior, authentication/authorization, database schema or
migrations, workers, services, or production backend configuration until the
user explicitly directs that specific backend change. Standing authorization
for routine work already in scope does not expand backend scope.

## Standing local-development authorization

The user has already authorized routine local PostgreSQL inspection, isolated fixture writes, tests, builds, documented SSAS integration/deployment, and local API service restarts for this project. Do not stop for a second conversational confirmation. Credentials remain only in `.env/development-credentials.env`; reference that file and never duplicate its secret values in documentation or output. Platform-enforced approval dialogs cannot be bypassed, so request the narrowest reusable command prefix directly when one is unavoidable.

For the 2026-09-07 safety-conflict work, validate conflict-point geometry first and TTC only afterward. A displayed conflict point must be reached by both participant trajectories within an explicit spatial tolerance; never shift it by a vehicle length solely for display.

## 2026-09-08 physical-gap TTC recalculation

The current TTC task is backend-only: calculation, verification, and versioned
PostgreSQL writes. Do not modify frontend source or generated frontend assets
unless the user explicitly requests that in a later message. This restriction
is also recorded in the workspace and deployment `AGENTS.md` files.

Migration `migrations/015_physical_gap_ttc.sql`, calculator `ttc.py`, unit tests
in `test_ttc.py`, and the reproducible transaction runner
`deploy/recalculate-physical-gap-ttc.sql` were added. TTC is now calculated as:

```text
physical_gap_m = leader_front_position_m
                 - leader_length_m
                 - ego_front_position_m
closing_speed_mps = ego_speed_mps - leader_speed_mps
TTC = physical_gap_m / closing_speed_mps
```

TTC is defined only when physical gap and closing speed are both positive.
SUMO `minGap` is not subtracted. The constant-velocity assumption, class-based
vehicle lengths, formula inputs, result, applicability, and quality flags are
stored with the versioned analysis.

Production processing run `09d5d9e4-a14c-4c9c-a748-b3ff396f0189` was
recalculated and committed successfully. TTC analysis v1 is
`10aa3351-9021-4e2b-855a-fe141dc6bc12`: 30,177 leader-pair samples, 5,023
computable TTC samples, and 499 samples at or below the 1.5-second threshold.
The applicability breakdown is 18,791 not closing, 6,363 nonpositive physical
gap, and zero missing input. Formula audit maximum error is zero; the physical
gap is exactly 2.5 m greater than the legacy SUMO residual gap for every
reconstructed row, confirming that the previous result had subtracted
`minGap`.

New conflict-analysis v2 is `f5539bda-a572-4765-9ba5-69ad667e099b`: 124
rear-end TTC events (82 critical, 15 high, 27 moderate). The prior v1 result
`296cf7c1-8523-46f9-944c-708d6bef3ac1` with 181 events remains unchanged for
audit. The new run intentionally publishes TTC only; SGAP/TGAP were not
recalculated in this task.

### Conflict-point tolerance changed to 1.0 m

The read-only sensitivity comparison of the same 124 v2 TTC candidate events
found 14 accepted points at 0.5 m (5 critical, 5 high, 4 moderate), 15 at
0.75 m (5/5/5), and 15 at 1.0 m (5/5/5). The only newly admitted event above
0.5 m was moderate event `eb3324d9-f834-4ee5-b486-0413aaa18a05`, whose path
separation at the 0.75 m evaluation was 0.732 m. No additional event was
admitted between 0.75 m and 1.0 m.

The user selected 1.0 m as the operational conflict-point tolerance. Backend
geometry defaults and API validation now use 1.0 m. Immutable conflict analysis
v3 is `a8400f3a-81ff-4623-83f1-917993d40ba5`; it contains the same 124 events,
248 participants, 124 TTC event values, and 499 TTC samples as v2. All 124 TTC
values match v2 exactly (maximum difference zero). V2
`f5539bda-a572-4765-9ba5-69ad667e099b` remains unchanged for audit. The
frontend was not modified.

Reproducible version runner:
`deploy/reversion-conflict-point-tolerance.sql`. Any future tolerance change
must create another immutable conflict-analysis version.

Detailed implementation, schema/column, geometry, calculation, result, and
deployment record: `docs/traffic-operation-analysis-deployment-2026-09-05.md`.

Complete 2026-09-08 TTC formula, schema fields, production IDs, database
counts, frontend verification, conflict-point tolerance finding, and
2026-09-09 checklist: `docs/worklog-2026-09-08.md`.

## 2026-09-08 safety-conflict manual QA actions

The user explicitly requested a frontend change because the Safety Conflict
page showed QA status but offered no action. This request is a narrow exception
to the backend-only TTC scope; TTC calculation, metric rows, conflict-point
geometry, and analysis versions were not changed.

Implemented manual actions are `approved`, `rejected`, and `needs_review`.
`PATCH /api/runs/{run_id}/conflicts/{event_id}/qa` accepts the selected state
and an optional note of at most 1,000 characters. Only owner/admin/analyst/
reviewer members may submit a decision, and the event must belong to the latest
succeeded conflict-analysis version for that run.

Every submission creates a completed `review.review_task`, an immutable
`review.review_decision`, updates only `analysis.conflict_event.qa_status`, and
writes `audit.audit_event` with the prior/new status. The event detail API
returns newest-first `qa_reviews`. The frontend inspector now opens a manual-QA
dialog with note entry, the three actions, saving/error feedback, and complete
review history. Re-review is allowed, so a mistaken decision is corrected by a
new traceable decision rather than deleting history.

Migration `016_conflict_manual_qa.sql` adds the conflict-review history index
and narrowly grants the API role the required review, QA-status, and audit
permissions. A production-DB transaction/rollback smoke test as role
`ssas_api` successfully inserted one task, one decision, updated one event to
its original status, and inserted one audit row; rollback left no test data.
Backend route tests, Python compilation, frontend ESLint/build, and the analysis
healthcheck passed before deployment.

Production deployment completed on 2026-09-08. The scoped backup is
`/var/www/ssas/deploy/backups/20260908-121201-before-conflict-manual-qa/`.
Only the QA-related backend files, `ConflictAnalysis.jsx`, the verified frontend
build, migration 016, and updated documentation were synchronized; newer
unrelated production modules were left untouched. After restart, direct API and
Nginx health checks returned HTTP 200, OpenAPI contained the PATCH route, the
served `index.html` checksum matched the tested build, and the unauthenticated
PATCH returned HTTP 401 as expected. The deployed JavaScript bundle contains
the manual-review UI, and there are zero test conflict-review rows in the
database.

An in-app browser check reached the production login page but had no authenticated
session, and the external Chrome bridge was unavailable. Therefore signed-in
visual clicking of the dialog remains unverified in this deployment record; do
not describe it as completed. No real event decision was submitted merely for
testing. The route/database transaction and production bundle checks above are
complete.

### 2026-09-08 conflict summary frontend update

The user explicitly requested a frontend-only follow-up after the backend began
returning conflict totals. `ConflictAnalysis.jsx` now presents four distinct
summary badges: TTC candidates, geometry passed, manually excluded geometry-
valid events, and final effective events. The event-table heading is now `TTC
候選事件`, so the immutable candidate count is no longer labelled as the final
conflict count. Values come directly from the existing API fields with
`analysis.summary` fallbacks; no backend or database code was changed.

The `PET／PPET：路段不適用` label was removed. Time-margin, braking-demand, and
space-gap tabs now have hover/accessibility descriptions. Current production
metric data still publishes only TTC (124 event values); TGAP, DRAC, MDRAC, BR,
and SGAP definitions remain draft registry entries and have no current event
values. Do not imply those metrics have been validated or calculated.

Frontend ESLint and production build passed. Only `ConflictAnalysis.jsx` and
the verified Vite build were synchronized to `/var/www/ssas/frontend`; Nginx
and API health returned HTTP 200, and deployed source/build checksums match the
workspace. Signed-in visual QA remains unavailable because the in-app browser
has no authenticated session; no account or backend state was changed to
bypass authentication.

### Rejected-event synchronization contract

The user subsequently authorized a backend-only correction to make a manual
`rejected` decision propagate to conflict counts, the default event list, and
the bird's-eye dataset. No frontend source or generated frontend asset was
changed.

`GET /api/runs/{run_id}/conflicts` now returns these global totals both at the
response top level and in `analysis.summary`:

- `candidate_total`: every immutable TTC candidate in the latest succeeded
  conflict-analysis version, regardless of geometry or QA state.
- `geometry_valid_total`: candidates whose two observed trajectories reach the
  same location within the versioned spatial tolerance.
- `rejected_valid_total`: geometry-valid candidates currently marked
  `rejected`.
- `effective_total`: `geometry_valid_total - rejected_valid_total`.

The response also includes `rejected_total` for QA visibility. When
`qa_status` is omitted, both `items` and `map_points` exclude rejected events.
Passing `qa_status=rejected` returns the rejected events for audit. Event detail
by ID remains available. Severity and encounter filters retain the same
behavior, while the four global totals intentionally remain invariant under
list filters.

The QA PATCH route still updates only `analysis.conflict_event.qa_status` and
writes the review/audit trail. It does not recalculate TTC, alter conflict
metrics, delete a candidate, or create a new analysis version. Re-approving or
marking an event `needs_review` makes it visible in the default query again.

Live v3 verification after two real manual exclusions returned:
`candidate_total=124`, `geometry_valid_total=15`,
`rejected_valid_total=2`, and `effective_total=13`. Both excluded events are
geometry-valid; the default query therefore returns 122 candidate rows and 13
valid bird's-eye points, while `qa_status=rejected` returns both excluded
events. A rejected geometry-invalid event would increase `rejected_total` but
would not change `rejected_valid_total` or `effective_total`.

Nine conflict-route tests and five conflict-point tests passed. A read-only
FastAPI TestClient call against the live PostgreSQL v3 data returned HTTP 200
for both the default and rejected-only queries with the counts above. The
backend was deployed and `ssas-api.service` restarted successfully; its direct
health check returned HTTP 200. Before and after deployment, the frontend
`ConflictAnalysis.jsx` SHA-256 remained
`f9423f6cd4960ab28f6d764b848517a32c8f05e6acd07c992439e6725f10cb75`
and frontend `dist/index.html` remained
`2b9c2e0cc7bc28d582d7f85dc3991bba630cc5c04c95e7ae9e9b1c9a39f09730`.

### ngrok HTTPS login 403 correction

On 2026-09-08, email/password login through the current ngrok HTTPS tunnel
failed with `API request failed (403)`. The failure was reproduced without a
login attempt by sending a same-host HTTPS `Origin` to the mutation middleware;
the response body was `Cross-origin request rejected`.

The external browser used HTTPS, but ngrok terminated TLS before forwarding to
the local port 80. The active Nginx configuration overwrote
`X-Forwarded-Proto` with its local `$scheme` (`http`), so FastAPI compared
`https://<ngrok-host>` with `http://<ngrok-host>` and rejected the request.

Backend module `ssas_api/origin.py` now treats HTTP/HTTPS TLS termination as
same-origin only when the complete request authority (Host, including any
port) exactly matches the Origin authority. The configured public origin is
still allowed, non-HTTP origins are rejected, different hosts remain rejected,
and hostname suffix tricks do not match. `ssas_api/main.py` uses this check for
all POST/PUT/PATCH/DELETE requests.

The deployment Nginx template also preserves a valid incoming
`X-Forwarded-Proto` with a `$scheme` fallback. Its map syntax passed an isolated
Nginx configuration test. The active site's root-owned Nginx file was not
needed for the immediate recovery; the deployed backend check handles the
current tunnel and the corrected template will be used on the next privileged
layout activation.

Six origin-policy tests plus the nine conflict-route regression tests passed,
and Python compilation succeeded. After backend deployment and API restart, a
same-host POST through the actual ngrok public URL returned HTTP 204 instead of
403. The same request with `Origin: https://attacker.example` still returned
HTTP 403. No frontend file was changed.

## 2026-09-08 observed conflict-point PET v1

PET is now calculated in a separate immutable analysis derived from conflict
analysis v3 `a8400f3a-81ff-4623-83f1-917993d40ba5`. It does not replace that
analysis, its 124 TTC candidate events, TTC metric values, or QA history. The
published PET analysis is version 1,
`a1b68927-8c40-4ce7-8b3e-cd168a7ec296`, with source signature
`ad1932441724cb100c37add65dd01844e9b14513252e6d8d817a55a47e6d5b54`.

The method uses the already validated 1.0 m observed conflict-point geometry.
PET is the subsequent vehicle front-reference arrival time minus the first
vehicle rear-clearance time. Rear clearance is interpolated when the first
vehicle's front reference has travelled one class-based vehicle length along
its observed smoothed path after the conflict point; there is no constant-speed
extrapolation. Arrival before rear clearance is stored as PET zero with an
`overlapping_occupancy` flag. The audit threshold is the FHWA SSAM default
maximum PET of 5.0 seconds.

The immutable result contains 124 rows: 15 are geometry-valid, 2 of those are
rejected, and 13 are effective. All 13 effective conflicts have PET and all are
at or below 5.0 seconds. Effective PET ranges from 0 to 2.106526 seconds, with
median 0.553838, mean 0.704230, and P85 1.221550 seconds. One effective event,
`2d85fdba-3661-43aa-8718-6a4f3d4928dc`, has PET zero because occupancy overlaps
at the conflict point. The only geometry-valid row with insufficient trajectory
coverage is rejected.

Implementation files are `pet.py`, `test_pet.py`, migration 017, and the PET
export/import SQL runners. The importer pins the source analysis, signature,
QA snapshot, and candidate count. A full 124-row transaction dry-run was rolled
back before commit. Database formula audit found zero discrepancies and zero
rejected rows marked effective. A fresh live export and recalculation produced
byte-identical input and result files. The frontend and conflict/TTC API were
not changed; PET currently remains a PostgreSQL analysis result rather than a
frontend field.

## 2026-09-08 predicted PET v1

PPET is now stored as a separate immutable analysis derived from conflict v3
`a8400f3a-81ff-4623-83f1-917993d40ba5` and observed PET v1
`a1b68927-8c40-4ce7-8b3e-cd168a7ec296`. The published PPET analysis v1 is
`ab49774f-939e-4421-b363-6f764d5a4d0d`, source signature
`bda6df9bf8305e31aa0106b621cc4410d97f405540a4d49e79c9603212db30dc`.

At each observation during the three seconds before the first observed
conflict-point arrival, the method predicts arrival from current speed and the
remaining distance along the realized observed path. Predicted rear clearance
adds one class-based vehicle length at the current speed. PPET is the later
front-reference arrival minus that clearance, clamped to zero for predicted
occupancy overlap. The constant-speed retrospective prediction model, ten-second
horizon, 0.5 m/s speed floor, five-second reporting ceiling, source IDs, and
formula are all versioned metadata. The metric remains `draft`.

The analysis retains 124 event results and 104 prediction samples. Fifteen
events are geometry-valid, two are rejected, and thirteen are effective. PPET
is available for nine effective events; four retain
`insufficient_prediction` rather than fabricated values. Of the nine, three
have predicted occupancy overlap. Effective event minima range from 0 to
1.249836 seconds, with median 0.219539, mean 0.325544, and P85 0.511251 seconds.

Migration 018 adds `analysis.ppet_analysis_run`,
`analysis.conflict_ppet_result`, and `analysis.conflict_ppet_sample`. The full
124-result/104-sample import passed a rollback dry run before commit. Database
formula audit found zero discrepancies, and a fresh export/recalculation was
byte-identical. Twenty-three PPET/PET/conflict-point tests pass. The source
conflict, TTC, PET, QA, frontend, and generic conflict metric rows were not
modified. Methodology, sensitivity, and the small-sample PET comparison are in
`docs/ppet.md`.

## 2026-09-08 physical-bumper SGAP v1

The user explicitly required one metric at a time, so this change calculates
SGAP only. TGAP, DRAC, MDRAC, and BR were not calculated or published. SGAP is
the same-frame physical front-to-rear bumper clearance:

```text
leader_front_position_m - leader_length_m - ego_front_position_m
```

It is independently reconstructed from the formula and compared with the
immutable TTC v1 `physical_gap_m`; the legacy SUMO `minGap` is not subtracted.
The source conflict analysis is v3
`a8400f3a-81ff-4623-83f1-917993d40ba5`, and the source TTC analysis is v1
`10aa3351-9021-4e2b-855a-fe141dc6bc12`.

Published SGAP analysis v1 is `74f75fc6-323a-486f-9154-6b6a000be8cb`, metric
version ID `4eefa490-19cb-4c83-a5cd-d583915c28fe`, with source signature
`62d8dfbedd0ff041c183c91877cce03bfb5ec869c4129ebd752d60d07fbfc44f`.
All 124 TTC candidate events and all 499 event samples have SGAP. Candidate
event minima range from 0.010 to 13.496 m, with median 0.854 m and mean 1.518 m.
Sixty-eight samples across 54 events below 0.5 m retain their exact values and
carry `near_zero_space_gap`; 0.5 m is a QA flag threshold, not a validated risk
threshold.

Using the current geometry and manual QA state, 13 conflicts are effective and
all 13 have SGAP. Their event minima range from 0.040 to 4.493 m, with median
1.299 m, mean 1.720 m, and P85 3.315 m; two are below 0.5 m.

Migration 019 adds immutable `analysis.sgap_analysis_run`. Event minima and
samples use the existing generic `analysis.conflict_metric_value` and
`analysis.conflict_metric_sample` tables. Ten SGAP tests and 45 combined
TTC/conflict/PET/PPET/SGAP tests passed. Independent source and post-write SQL
audits found zero missing or duplicate mappings, zero formula/source error,
and exact event minimum/time agreement with the sample series. No frontend or
API source was modified. Frontend retrieval paths, the current API limitation
for top-level SGAP summary/map coloring, database fields, and acceptance rules
are documented in `docs/sgap.md`.

## 2026-09-08 physical-bumper TGAP v1

TGAP was implemented and published independently after SGAP; DRAC, MDRAC, and
BR remain unpublished. TGAP is `physical_bumper_SGAP / ego_speed_mps` at the
same source event/frame and is null at or below the versioned speed epsilon.

Published TGAP analysis v1 is `4274c3cf-d02c-4496-9388-e0e04298e2c9`, metric
version ID `5a0fbee8-8c42-4573-aaa8-f291a727d3de`, source signature
`223cb8fad42ca74661bb5def5835514d6d105d27d67ddbd13da0b4e549b918c6`.
It is bound to conflict v3, SGAP v1, and TTC v1. All 124 candidate events and
499 samples have TGAP; zero samples were unavailable for low speed. Candidate
event minima have median 0.195157 s and range 0.004396–1.473476 s. The 13
currently effective events all have TGAP, with median 0.227114 s and range
0.016006–1.324627 s.

Nine TGAP unit tests passed. Independent source and result SQL audits found
zero missing/duplicate frame mappings, zero SGAP-source error, zero TGAP
formula error, and exact event minimum/time agreement with sample series.
Migration 020 adds immutable `analysis.tgap_analysis_run`; values and samples
use the generic conflict metric tables. No frontend/API source was changed.
The user requested the cross-metric joint validation be deferred until the end.
Frontend retrieval and database details are in `docs/tgap.md`.

## 2026-09-08 physical-bumper DRAC v1

DRAC was implemented and published independently after TGAP; MDRAC and BR
remain unpublished. At each source event/frame, DRAC is calculated as
`closing_speed_mps² / (2 * physical_bumper_SGAP)` when both gap and closing
speed are positive. The event result is the maximum sample value.

Published DRAC analysis v1 is `6a2335a4-91cd-4bbc-94ad-dfb18d657c5b`, metric
version ID `b8de6b54-6987-45b1-ac1b-ea339c002b19`, source signature
`8f315a475397075366be5ef7029c27d06f82f1f4876f4bb1699be12dd5ba3426`.
It is bound to conflict v3, SGAP v1, and TTC v1. All 124 candidate events and
499 samples have DRAC. Candidate event maxima have median 6.153138 m/s² and
range 0.264600–571.380500 m/s². The 13 currently effective events all have
DRAC, with median 1.120509 m/s² and range 0.505803–6.090050 m/s².

Thirty-two candidate samples across 32 events meet the 15 m/s² QA extreme
threshold. Values are not clipped. The maximum comes from 0.025 m SGAP and
5.345 m/s closing speed and carries both `extreme_drac` and
`near_zero_space_gap`. This threshold is a QA flag, not a validated risk
classification.

Ten DRAC unit tests passed. Independent source and result SQL audits found zero
missing/duplicate frame mappings, zero SGAP-source error, zero DRAC formula
error, exact event maximum/time agreement, and complete extreme-value flags.
Migration 021 adds immutable `analysis.drac_analysis_run`; values and samples
use the generic conflict metric tables. No frontend/API source was changed.
The user requested the cross-metric joint validation be deferred until the end.
Frontend retrieval and database details are in `docs/drac.md`.

## 2026-09-08 physical-bumper MDRAC v1

MDRAC was implemented and published independently after DRAC; BR remains
unpublished. The formula is
`closing_speed_mps / (2 * (TTC - perception_reaction_time_seconds))`, using the
project's established 1.0-second PRT. It is finite only when TTC is greater
than PRT. At or below PRT, the literature-defined unbounded state is stored as
NULL with `mdrac_undefined_at_or_below_prt`, never as zero, a negative value,
or JSON Infinity.

Published MDRAC analysis v1 is `58496228-9923-4c6c-94a6-9ef7984b3548`, metric
version ID `e8f61c6c-1b19-4252-813c-0187cea3fece`, source signature
`8fe469ec14ea02f9f2a83c44fa74ea3f70d72fac0e9712eda8a6b96300f603cd`.
It is immutably bound to conflict v3, SGAP v1, TTC v1, and DRAC v1.

All 124 candidate events have an MDRAC event row. Ninety-two have a finite
event maximum and 32 have no finite sample. Of 499 samples, 194 are finite and
305 have TTC at or below the 1.0-second PRT. Ninety-seven candidate events
enter the at/below-PRT state. Finite event maxima have median 14.572979 m/s²
and range 0.906195–765.084500 m/s².

The largest finite value occurs only 0.000808 seconds above PRT and is the
expected formula singularity, not a division error. Thirty-five finite samples
within 0.1 seconds above PRT carry `mdrac_near_prt_boundary`; this is a
numerical-sensitivity QA flag, not a risk threshold. Values are not clipped.

Of 13 currently effective conflicts, 11 have a finite MDRAC and two do not;
eight enter the at/below-PRT state. Their finite maxima have median 5.486435
m/s² and range 1.691760–765.084500 m/s². Twelve MDRAC unit tests passed.
Independent source/result SQL audits found zero missing or duplicate mappings,
zero SGAP/TTC/DRAC/MDRAC formula error, exact finite event maximum/time
agreement, and complete boundary/unbounded flags.

Migration 022 adds immutable `analysis.mdrac_analysis_run`; values and samples
use the generic conflict metric tables. No frontend/API source was changed.
The user requested the cross-metric joint validation be deferred until the end.
Frontend retrieval and database details are in `docs/mdrac.md`.

## 2026-09-08 clean central-speed BR v1

BR was implemented and published after MDRAC. It uses the ego vehicle's clean
on-network three-frame speed sequence and computes
`max(0, -(next_speed - previous_speed) / (next_time - previous_time))` at the
current frame. This replaces the legacy backward speed difference, whose value
was stored at the later timestamp and therefore had a half-sample alignment
problem. Invalid triplets and versioned unreliable ego identities are NULL,
whereas a valid non-braking sample is legitimately zero.

Published BR analysis v1 is `dc7b00a5-cda1-4e78-8fbf-9a79a06e16f7`, metric
version ID `6756d8bc-84bf-442d-9d17-24d3a856dbb8`, source signature
`4511418573456d28f533e5cf3a5a242753693c75dc916fab6ef9a95de2d41989`.
It is immutably bound to conflict v3, TTC v1, kinematics run
`a32f7721-1bc0-4841-8051-df1c82dc804b`, and SUMO replay run
`31cca8b0-e1a5-4615-95b4-e89bc9ca780c`.

All 124 candidate events have a BR event row. Of 499 samples, 440 are
computable: 333 are braking and 107 are valid non-braking zeroes. Fifty-nine
samples are NULL, including 56 from 16 known unreliable-ego events and three
without a complete triplet. There are 107 events with a value and 17 without.
Event maxima have median 1.183124 m/s² and range 0–6.592504 m/s².

Of 13 currently effective conflicts, all 13 have BR values. Their maxima have
median 1.126874 m/s² and range 0–3.288746 m/s². Two effective events have BR at
or above 3.0 m/s². The `br_at_or_above_3_mps2` marker is a QA search flag, not a
validated safety-risk threshold.

Eleven BR unit tests passed. Source and result SQL audits found zero current
speed mismatch against TTC, zero BR formula error, exact event maximum/time
agreement, and complete NULL, unreliable-identity, and QA-flag handling.
Migration 023 adds immutable `analysis.br_analysis_run`; values and samples use
the generic conflict metric tables. No frontend/API source was changed.
Frontend retrieval and database details are in `docs/br.md`.

## 2026-09-08 final eight-metric joint validation

After BR v1, the user-requested final joint validation was completed. The eleven
related calculation/event/API test modules passed 96 tests together. The joint
runner `deploy/audit-all-safety-metrics.sh` reran every SGAP, TGAP, DRAC, MDRAC,
and BR source/result SQL audit, then audited the complete TTC/PET/PPET lineage,
formulas, counts, and effective-event coverage in one rollback-only transaction.

All published analysis IDs match the reviewed immutable lineage. TTC, SGAP,
TGAP, DRAC, MDRAC, and BR each have 124 event values and 499 samples. PET has
124 results; PPET has 124 results and 104 samples. Dynamic conflict state is
124 candidates, 15 geometry-valid, two rejected-valid, and 13 effective.
Effective value coverage is 13 each for TTC, SGAP, TGAP, DRAC, BR, and PET; 11
for MDRAC; and nine for PPET. The two MDRAC NULLs are the defined TTC-at/below-
PRT state, and the four PPET NULLs are insufficient prediction data. No formal
analysis version was mutated by the joint audit.

A read-only TestClient call through the deployed FastAPI conflict routes and
live PostgreSQL confirmed that list `metrics.BR`, detail `event.metrics.BR`,
`metric_samples.BR`, and `metric_registry.BR` are all populated. The call made
no QA decision or database write.

## 2026-09-05 traffic-operation analysis implementation

The workspace now contains a PostgreSQL-only whole-video traffic-operation
analysis implementation. It is intentionally separate from conflict analysis:
the API and five-tab frontend do not expose TTC, PET, DRAC, or per-vehicle
selection. Formal traffic volume remains `NULL` until a versioned counting line
is configured; normalized-track count is displayed only as a QA/data-coverage
value.

Implemented source:

- `migrations/011_traffic_operation_analysis.sql`: versioned aerial geometry,
  traffic-analysis runs, per-vehicle summaries, 1/5/15-minute intervals,
  hard braking/acceleration events, spatial cells, and optional queue episodes.
- `traffic_analysis.py`: rebuilds summaries from existing PostgreSQL normalized
  tracks, kinematics, and SUMO lane/gap samples without rerunning YOLO or
  `verify.py` and without importing SQLite.
- `ssas_api/traffic_routes.py`: authorized geometry GET/PUT and traffic-result
  GET endpoints.
- `TrafficAnalysis.jsx` and `TrafficGeometryEditor.jsx`: five traffic tabs and
  a v4 aerial-map editor for lanes, counting/entry/exit lines, and analysis
  areas. The speed heatmap uses distance-weighted values.

Validation completed in the workspace: all 74 Python unit tests passed,
frontend ESLint passed, Vite production build passed, and Python/source shell
compilation passed. A temporary PostgreSQL 16 cluster also passed the complete
`001/002/003/004/005/010/011` migration chain. The analyzer was run end to end
against a two-vehicle fixture, and FastAPI TestClient verified geometry GET/PUT
and traffic-analysis GET with HTTP 200. This exercise fixed crossing-time linear
interpolation, nested-route dependency injection, nullable geometry SQL typing,
and made legacy migration 002 safely re-entrant after the current baseline 001.
`npm run typecheck` still reports the documented pre-existing JSX primitive
typing baseline. The in-app preview URL returned HTTP 200, but no in-app browser
instance was available for visual inspection.

Production deployment completed on 2026-09-05 at 16:23. Migration 011 is
applied, the verified backend/frontend/analysis source is installed, and
`ssas-api.service` restarted cleanly. The no-geometry v1 result is retained for
audit as `104bdef7-d84e-4d3a-938c-ae1df2d508b4`. SUMO-derived six-lane geometry
v1 is `484c4880-91d3-43d7-9f6c-0c7a14fbf755`; it contains two directional
counting lines, directional entry/exit lines, six lane polygons, and one
road-section area. Traffic-analysis v2 is
`7b3755af-66cd-4180-a69a-a2dd830e3561`: formal volume 431 (down 254, up 177),
265 travel-time samples, 429 Time Headway samples, 572 vehicle summaries, 1,064
interval rows, 83 spatial cells, 27 hard-braking events, and 37
hard-acceleration events. The production health endpoint returns HTTP 200 and
OpenAPI contains the new geometry and traffic-analysis routes. The
pre-deployment application backup is
`/var/www/ssas/deploy/backups/20260905-before-traffic-analysis/`.

## 2026-09-05 v4 analysis handoff

The current Songshan Road result is PostgreSQL-backed calibration v4 and has
completed `track_oc → verify → SUMO/TraCI`. Processing Run
`09d5d9e4-a14c-4c9c-a748-b3ff396f0189` is at `qa_required` with 572 accepted
tracks. Calibration v4 also has a registered `calibration_aerialmap` Artifact.

Exact IDs, row counts, media/SUMO paths, validation evidence, and the next work
items are recorded in [worklog-2026-09-05.md](worklog-2026-09-05.md). Treat that
worklog as the current source of truth for the analysis pipeline; the older
SQLite/SUMO notes below are retained only as historical context.

## Current production status

The `aerialdata` codebase has been integrated into `/var/www/ssas` and the
production services have been switched to the integrated layout.

```text
/var/www/ssas/
├── frontend/                 React/Vite source and dist
├── backend/ssas_api/         FastAPI source
├── aerialdata/               analysis programs, configs, and YOLO weights
├── workers/                  runtime health check; worker service not built yet
├── migrations/               PostgreSQL migrations 001-005
├── deploy/                   systemd/Nginx configs and rollback backups
└── .env/                     private configuration; never expose
```

Runtime data remains at `/home/eric/data/trans/<casename>/` and is not inside
the Nginx web root.

Production services as of this handoff:

- `ssas-api.service`: active and enabled.
- FastAPI working directory: `/var/www/ssas/backend`.
- FastAPI command still uses `/opt/ssas-api/.venv/bin/uvicorn`.
- FastAPI Python path includes `/var/www/ssas/backend` and
  `/var/www/ssas/aerialdata`.
- Nginx root: `/var/www/ssas/frontend/dist`.
- API health: HTTP 200 with `database=ssas`.
- Last known activation backup:
  `/var/www/ssas/deploy/backups/20260902-152403-before-activation`.

## Completed application work

### Membership and navigation

- Local email registration, OTP verification, password login, HttpOnly session,
  Google OAuth, and GitHub OAuth are handled by FastAPI.
- Login, registration, OAuth, and public calls to action default to
  `/dashboard`; the explicit account page remains `/account`.
- Dashboard statistics use live Site API data instead of demo values.

### Sites

- Site CRUD API is implemented. Delete means archive, not physical deletion.
- Workspace access control and owner/admin/analyst permissions are enforced.
- Creating a Site also creates its primary camera.
- Site responses include real projects, videos, trajectory state, calibration
  state, recent analysis, and calibration-reference artifact information.
- Important mutations write audit events.
- The frontend includes Site list/map/search/filter, creation, overview, and
  detail workspace views.

### Maps and calibration video

- Site and calibration maps use Google Maps rather than Leaflet/OpenStreetMap.
- The Google Maps key is read by FastAPI from private configuration and exposed
  only through the authenticated maps-config endpoint.
- Calibration map heading controls exist; real-browser satellite rotation in
  Taiwan still needs visual confirmation.
- Calibration reference videos upload in a Web Worker with progress reporting.
- If Chrome cannot decode MPEG-4 Part 2, FastAPI uses FFmpeg to generate the
  first-frame JPEG and registers a `video_thumbnail` Artifact.
- Existing calibration MPEG-4 videos were backfilled with thumbnail artifacts.

### Project video upload

- Project-source videos upload in the background and are stored under
  `<root_path>/trans/<casename>/projects/uploads/`.
- `project_source_video` and thumbnail Artifacts are created.
- The project-analysis card UI exists, but the real thumbnail card still needs
  end-to-end browser/API/database diagnosis. This is the main unfinished UI
  item from the previous session.

### aerialdata integration

- Production analysis code is in `/var/www/ssas/aerialdata` (no `8` suffix).
- Included capabilities: geocoding, road mapping, YOLO detection, ByteTrack,
  OC-SORT tracking, gap filling, track verification, aerial rendering,
  kinematics, SUMO trajectory generation/replay, and comparison utilities.
- YOLO model files and tracker YAML files are deployed with verified checksums.
- `jsonschema` was added to the `earth` Conda environment.
- SUMO TraCI loads from the OS SUMO tools directory; no PyPI TraCI installation
  is required.

## Verification completed

- 47 Python unit tests passed.
- FastAPI source compiles and imports from the integrated path.
- Frontend ESLint passed.
- Vite production build passed.
- YOLO CPU synthetic-frame inference passed.
- SUMO TraCI import passed.
- `/var/www/ssas/workers/analysis_healthcheck.py` passed.
- Nginx and `ssas-api.service` are active and enabled.
- The served index checksum matches `frontend/dist/index.html`.

Useful checks:

```bash
systemctl is-active ssas-api.service nginx.service
curl --fail http://127.0.0.1/api/health
MPLCONFIGDIR=/tmp/ssas-matplotlib-cache \
YOLO_CONFIG_DIR=/tmp/ssas-ultralytics-config \
/home/eric/anaconda3/envs/earth/bin/python \
  /var/www/ssas/workers/analysis_healthcheck.py
```

## Known issues and constraints

1. `nvidia-smi` cannot communicate with the NVIDIA driver. CPU inference works,
   but do not enable a GPU worker until the driver/runtime is repaired and a
   one-frame CUDA inference test passes.
2. `npm run typecheck` reports many pre-existing JSX `forwardRef`/props typing
   errors. ESLint and production build pass. Do not suppress type checking;
   repair the component typings separately.
3. Project video thumbnail cards are not yet verified end to end with a real
   user and Site.
4. `core.project` creation and complete Project/Calibration relationships are
   not finished.
5. There is no durable background job worker yet. Long analyses must not be
   added directly to FastAPI request handlers.
6. Legacy copies at `/opt/ssas-api` and the old root-level frontend files remain
   for rollback. Do not remove them until the integrated deployment has been
   stable and the Python environment consolidation is complete.
7. Whole-video traffic analysis and SUMO-derived geometry v1 are deployed.
   Formal volume is 431; track count 572 remains a separate coverage/QA value.
   Geometry placement, vehicle classification, and extreme travel-time/delay
   observations still need human sampling before formal publication.

## Next recommended work

0. Visually review geometry v1 in the deployed aerial-map editor. Sample the
   431 formal crossings, classification mix, and travel-time outliers (maximum
   about 1,657 seconds). If line placement or the 50 km/h free-flow baseline is
   adjusted, save geometry v2 and rerun the aggregator to create immutable
   traffic-analysis v3.

1. Consolidate FastAPI dependencies into the `earth` Conda environment:

   ```text
   fastapi>=0.115,<1
   uvicorn[standard]>=0.34,<1
   psycopg[binary,pool]>=3.2,<4
   argon2-cffi>=23.1,<26
   PyJWT>=2.10,<3
   httpx>=0.28,<1
   email-validator>=2.2,<3
   ```

   After imports and API startup are verified, change systemd to use
   `/home/eric/anaconda3/envs/earth/bin/python -m uvicorn`. Keep the old unit
   as a rollback until health checks pass.

2. Diagnose the project thumbnail card with a real upload, checking Network,
   PostgreSQL Artifact rows, filesystem output, the project-videos response,
   thumbnail content HTTP status, and React local-ID-to-Artifact-ID state.
3. Confirm Google Maps heading and MPEG-4 calibration fallback visually in a
   real Chrome session.
4. Design durable `core.project` creation plus a background worker/job queue
   before exposing the full aerialdata pipeline through the website.

## Security boundaries

- Never disclose `/var/www/ssas/.env/*` or `/etc/ssas/ssas-api.env` contents.
- Never write credentials into this handoff.
- Nginx must expose only `frontend/dist` and the `/api/` reverse proxy.
- Keep workspace authorization, safe path resolution, checksums, Artifact
  records, and audit events on every upload and generated output.

## 2026-09-08 project analysis tab order

The Project Workspace tab order now places `分析報告` immediately before
`AI 安全改善建議`. Only `ProjectWorkspace.jsx` and the production frontend
build were changed. ESLint, the production build, frontend/API health HTTP 200,
and workspace/production checksums passed. Backend, PostgreSQL, Nginx, and
service configuration were not changed.

## 2026-09-08 website AI customer-service connection

The existing website chat widget continues to send authenticated same-origin
requests to FastAPI `POST /api/chat`. FastAPI remains the security boundary and
adds the authenticated user ID to the browser session before proxying the
request to the local AI service. The default `SSAS_CHAT_BACKEND_URL` was changed
from the previous THI service on port 7503 to the SSAS service at
`http://127.0.0.1:7504/api/chat`.

No frontend source, generated frontend asset, Nginx route, database schema, or
analysis result was changed. The browser must not call `localhost:7504`
directly, because a remote browser would resolve localhost to the visitor's
own computer and would bypass the authenticated FastAPI proxy. The external
contract therefore remains `/api/chat` while only the server-side upstream
port changes.

The scoped production deployment backed up the previous files at
`/var/www/ssas/deploy/backups/20260908-210054-before-chat-7504/`, synchronized
only `backend/ssas_api/config.py` and this handoff, and restarted
`ssas-api.service`. Direct and Nginx API health checks returned HTTP 200. An
in-process call through the deployed, authenticated FastAPI chat route reached
the live port-7504 service and returned HTTP 200 with a non-empty model answer;
the loaded production upstream URL was confirmed as
`http://127.0.0.1:7504/api/chat`. Two configuration regression tests preserve
the 7504 default while confirming that an explicit environment override still
works.

The in-app browser reached the current public landing page, but that browser
had no authenticated SSAS session, so signed-in visual clicking of the chat
widget was not performed. No account or database state was changed to bypass
authentication. The port-7504 Flask process is currently launched from the
user's IDE/debug session rather than systemd; if that process stops, FastAPI
will correctly return the existing AI-starting/unavailable error. A separately
authorized service unit is still required for boot-time persistence.

## 2026-09-08 surrogate-safety page: all eight SSMs

The `替代安全指標` project page and its read-only FastAPI endpoint now expose the
complete, canonical eight-metric set in this order: TTC, PET, PPET, TGAP, SGAP,
DRAC, MDRAC, and BR. Chinese labels were aligned with `docs/ssms.md`, including
`時間車頭距`, `避免碰撞所需減速度`, and `煞車率`. The selector groups the
metrics as time margin, space gap, and braking demand; the definition panel also
shows the English name, unit, danger direction, formula, parameters, version,
coverage, and draft validation state. Draft metrics are explicitly described as
continuous measures and are not converted into invented risk classes.

`ssas_api/surrogate_routes.py` was restored to the workspace from the currently
deployed source before being changed. PET and PPET are intentionally read from
their versioned specialized tables, not fabricated in the generic metric-value
table. The endpoint selects the latest succeeded PET/PPET analysis whose source
conflict analysis matches the current conflict v3. All eight metrics use the
same current-effective scope by default: the PET geometry snapshot must be valid
and the current event QA status must not be `rejected`. Selecting a specific QA
status, including `rejected`, remains available for audit.

Default production coverage now returned by the endpoint is:

| Metric | Computable / effective | Explicit unavailable state |
|---|---:|---:|
| TTC | 13 / 13 | 0 |
| PET | 13 / 13 | 0 |
| PPET | 9 / 13 | 4 insufficient prediction |
| TGAP | 13 / 13 | 0 |
| SGAP | 13 / 13 | 0 |
| DRAC | 13 / 13 | 0 |
| MDRAC | 11 / 13 | 2 TTC at/below PRT |
| BR | 13 / 13 | 0 |

Rows with unavailable values remain in the default 13-event list and are sorted
after finite values. They are never converted to zero. PET and PPET rows expose
their applicability text; zero PET/PPET remains a real occupancy-overlap result.
Threshold filters include only finite matching values. The summary, histogram,
pagination total, and record list therefore keep separate, internally consistent
meanings.

Validation used the live PostgreSQL data through an isolated FastAPI TestClient.
All eight endpoints returned HTTP 200 and the medians/ranges matched the metric
documents. In particular, PET median is 0.553838 s, PPET median is 0.219539 s,
SGAP median is 1.299 m, TGAP median is 0.227114 s, DRAC median is 1.120509
m/s², finite MDRAC median is 5.486435 m/s², and BR median is 1.126874 m/s².
The rejected PPET audit filter returns the two rejected geometry-valid rows, and
PPET `<= 0` returns the three effective predicted-overlap events.

Frontend ESLint and the production Vite build passed. The complete 98-test
Python unittest suite passed with the analysis and production API dependencies;
this includes the 9 existing conflict-route tests and three new surrogate-route
tests. Both backend modules compile. The scoped deployment backup
is `/var/www/ssas/deploy/backups/20260908-before-surrogate-safety-eight-metrics/`.
`ssas-api.service` and Nginx are active, `/api/health` returns HTTP 200, and
workspace/deployed source plus build checksums match. The available in-app
browser had no authenticated SSAS session and no external Chrome connection was
available, so the protected project page was not visually opened. The served
bundle loaded without browser console errors and contains the new PET/PPET and
canonical Chinese labels. No metric was recalculated, no PostgreSQL row was
written, and the conflict page was not changed.

## 2026-09-08 TTC surrogate page bird-eye loop

At the user's request, only the TTC view of the `替代安全指標` page was changed.
Its right-hand `指標定義與驗證` panel is now a bird-eye conflict map. The other
seven metric views retain the definition/version panel.

The TTC panel reads the existing conflict API rather than recomputing geometry.
It displays only geometry-validated points returned for the current QA and
encounter-type filters, orders them by critical video time, and advances one
point every 1.8 seconds. After the final point it automatically returns to the
first. The active point is enlarged, outlined, and labelled with its position in
the loop; the header shows the event ID and video time. Users can pause/resume,
select a point manually, zoom/pan/fullscreen the map, and open the selected
event's video evidence. The SUMO network background is preferred when available,
with the aerial image as fallback.

Only `SurrogateSafety.jsx` and the generated frontend build were deployed. No
backend route, database row, metric result, conflict geometry, or AI customer-
service code was changed. ESLint and Vite production build passed. Nginx and
`ssas-api.service` are active, API health is HTTP 200, and workspace/deployed
source and build checksums match. The pre-change backup is
`/var/www/ssas/deploy/backups/20260908-before-ttc-birdeye-loop/`.

The TTC upper-row layout was subsequently adjusted from the prior chart-heavy
ratio to an approximately even split (`1.08fr / 1fr`) with a 430 px minimum for
the bird-eye panel. Non-TTC metric layouts remain unchanged. The follow-up
backup is `/var/www/ssas/deploy/backups/20260908-before-ttc-birdeye-width/`;
frontend lint/build, health, and deployed checksums passed again.

## 2026-09-08 correction: TTC candidate scope and selected-event playback

This section supersedes the earlier surrogate-page statement that the default
scope is 13 effective events. At the user's direction, the surrogate-safety
page now defaults to all 124 TTC candidate events. With no QA filter, rejected
and geometry-invalid candidates remain present for analysis and audit; the QA
selector can narrow the set explicitly. The deployed default coverage is TTC
124/124, PET 14/124, PPET 11/124, TGAP 124/124, SGAP 124/124, DRAC 124/124,
MDRAC 92/124, and BR 107/124. Missing values remain NULL with their defined
reason and are not changed to zero.

The TTC bird-eye panel no longer advances between conflict events. Clicking a
row selects that event, loads its conflict detail, and loops only the two
participant trajectories between that event's `begin_time_seconds` and
`end_time_seconds`. The validated conflict point is shown when available;
geometry-invalid candidates still play their observed participant tracks
without inventing a conflict-point marker. Changing pages or filters selects
the first event on the new page if the prior selection is no longer visible.

Live signed-in browser validation confirmed `候選事件 124`, `124 筆 · 1/21 頁`,
and that selecting `CF-79B57FB2` kept that same event selected across a complete
playback wrap while its playhead returned to the event start. Both participant
labels were rendered on the SUMO bird-eye background. Frontend lint/build,
surrogate-route unit tests, live PostgreSQL checks for all eight metrics,
service health, and deployed checksums passed. The backup is
`/var/www/ssas/deploy/backups/20260908-before-ttc-selected-event-loop/`.

### 2026-09-08 follow-up: synchronized two-participant playback

The TTC bird-eye player now matches the Safety Conflict bird-eye sampling
behavior. It retains the complete event-detail trajectory for each participant
and samples both participants from one shared playback clock. The loop uses the
overlapping observation range of the two detail tracks, so both vehicle markers
move together while the selected event remains fixed; it does not rotate to a
different candidate. This supersedes the narrower statement above that playback
is clipped exactly to `begin_time_seconds`–`end_time_seconds`.

Signed-in production validation selected `CF-79B57FB2`, found exactly two
vehicle markers (`V0325` and `V0327`), and confirmed that both coordinates
changed over the same 560 ms interval. The page still reports 124 TTC candidate
events. Frontend lint/build, deployment checksum, and API health passed. No
backend, database, safety calculation, or AI customer-service code changed. The
pre-change backup is
`/var/www/ssas/deploy/backups/20260908-before-ttc-two-track-sync/`.

### 2026-09-08 follow-up: bird-eye visual parity and visible layout

Browser comparison against the Safety Conflict bird-eye view exposed a layout
failure at the app's 982 px viewport: the TTC SVG had been compressed to only
0.375 px high because the upper grid did not enter its two-column layout below
the Tailwind `lg` breakpoint. The TTC upper row now always uses a desktop
two-column grid (`.78fr / 1.22fr`) within this desktop application, leaving the
distribution chart smaller and the bird-eye view larger. At the same viewport,
the deployed SVG is now approximately 554 × 243 px.

Trajectory styling also matches the Safety Conflict map: both complete event
tracks use cyan/yellow, a 3 px non-scaling stroke, and two simultaneously sampled
vehicle markers on the SUMO background. Signed-in production inspection of
`CF-BE20423F` confirmed two polylines (26 and 22 samples), two labels/markers
(`V0024`, `V0026`), and the 124-candidate count. Frontend lint/build and API
health passed. The backup is
`/var/www/ssas/deploy/backups/20260908-before-ttc-birdeye-visual-parity/`.

### 2026-09-08 surrogate table wording

The final column heading on the Surrogate Safety event table was changed from
`證據` to `查閱` at the user's direction. The icon action and its behavior are
unchanged. Frontend lint/build, deployment, signed-in UI inspection, and API
health passed; the page still reports 124 TTC candidates. Backup:
`/var/www/ssas/deploy/backups/20260908-before-surrogate-review-label/`.

## 2026-09-08 Word and online analysis report revision

The Songshan Road traffic and safety-conflict report now has matching Word and
online versions. The report is a project analysis document with 12 substantive
sections; it no longer includes a report-outline page, reading-order
instructions, AI safety-improvement recommendations, or implementation details
such as YOLO/model/tracker names and internal analysis identifiers.

Road and trajectory orientation was corrected with one clockwise transform from
bird-eye metres to the aerial image. The road schematic, full trajectories, and
effective-event participant trajectories now use the same orientation. The
speed spatial-distribution figure includes a small legend explaining the
purple-to-yellow-green scale and uncoloured cells.

The observation date is 2022-07-29. The visible video clock is approximately
12:58:08–13:58:03 and the actual analysis duration is 00:59:44.533. The report
records the required fallback order: project video metadata first, then OCR of
the upper/lower video corners, then actual video duration if the clock cannot be
read.

The final Word file is
`output/reports/songshan13-traffic-safety-analysis-2026-09-08.docx`. It renders
to 20 Letter pages without blank pages. Text scans found none of the removed
phrases or technical identifiers, and the document accessibility audit reports
zero findings. The online report is implemented in
`tmp/ssas-local/src/components/sites/project/AnalysisReport.jsx` and reads the
live traffic, conflict, and all eight surrogate-metric APIs. Signed-in browser
verification confirmed 431 counted vehicles, 572 valid tracks, 124 TTC
candidates, 13 current effective events, eight metric rows, thirteen event
rows, seven loaded figures, the speed-colour note, and the Word download. The
production source is synced under `/var/www/ssas/frontend/src`; the built app
and download are served from `/var/www/ssas/frontend/dist`. A second build copy
is also retained under `/var/www/ssas/dist`, but Nginx does not serve that copy.

## 2026-09-09 TTC event-description panel

The Surrogate Safety TTC upper-right bird-eye player was removed and replaced
with a compact, read-only multiline event-description panel. Selecting a table
row fetches `GET /api/runs/{run_id}/conflicts/{event_id}` and binds the textarea
directly to `event.calculation_description ?? ""`. The frontend does not
recalculate, classify, or compose any part of the description, and database
line breaks are preserved. Other metric tabs retain their existing metric
definition and validation panel.

After visual review, the TTC chart-to-description layout is `1.55fr / .85fr`
with a 330 px minimum description width. The database description is shown at
14 px / 24 px line height in a 12-row textarea. At the signed-in application
viewport the chart was 545 × 353 px, while the textarea was 330 px wide and
310 px high. The lower event table is 275 px high with five records per page,
so the 124-candidate total remains unchanged while neither the final row nor
pagination overlaps. Browser validation confirmed row selection changed the
text from `CF-BE20423F` to `CF-79B57FB2`, and no bird-eye panel remained. PET
was also checked to confirm its definition panel was unchanged. Frontend
lint/build and deployed-source checks passed. Nginx serves bundle
`index-C4q_6Tut.js`; the original pre-change backup is
`/var/www/ssas/deploy/backups/20260909-before-ttc-event-description/`.

### 2026-09-09 null-description and header cleanup

The read-only event-description textarea now has the placeholder
`尚無計算說明`. Its value remains exactly
`event.calculation_description ?? ""`, so NULL does not become report data and
no frontend fallback text is stored or composed. The Surrogate Safety page
header no longer displays the database icon, `Eclipse SUMO sumo 1.27.1`, or the
`待驗證` status shown in the user's reference image. Browser validation
confirmed the placeholder and absence of all three header strings. Frontend
lint/build passed and Nginx serves `index-idGjmNvG.js`. Backup:
`/var/www/ssas/deploy/backups/20260909-before-surrogate-header-cleanup/`.

### End-of-day note for 2026-09-09

Stop here and continue on 2026-09-10. Use the current production Surrogate
Safety page as the starting point:

- TTC shows the enlarged distribution chart on the left and a compact event
  description form on the right. The bird-eye player is no longer on this page.
- The description is a read-only 12-row textarea at 14 px / 24 px line height,
  bound directly to `event.calculation_description ?? ""`.
- NULL remains an empty value and is presented only through the
  `尚無計算說明` placeholder; the placeholder is not stored in PostgreSQL.
- The page header does not show the database icon, Eclipse SUMO version, or
  validation-status text.
- The lower table is 275 px high and shows five records per page. All 124
  candidates remain available over 25 pages, with no row/pagination overlap.
- The eight surrogate metric results are separate values, but the Chinese
  narrative is one combined `analysis.conflict_event.calculation_description`
  text, not eight separate description fields.
- Do not split or recombine the combined text in React. If the next requirement
  is a different description for each selected metric, request a structured
  per-metric backend field/API contract first.

The final served bundle is `index-idGjmNvG.js`. No backend, database, or safety
metric value was changed during this UI work.

## 2026-09-09 frontend-only per-metric description split

This section supersedes the end-of-day instruction not to split the combined
description in React. The user explicitly directed a frontend-only split and
accepted the existing deterministic text as the source.

All eight Surrogate Safety tabs now show the same event-description panel.
`selectedMetricDescription()` normalizes line endings, splits database lines
again at Chinese/ASCII semicolons, and keeps only segments beginning with the
selected exact metric code. TTC additionally keeps the candidate-classification
sentence. This prevents DRAC from matching MDRAC and PET from matching PPET.
Existing `不適用` and `沒有可用數值` clauses are shown unchanged. If no segment
exists, the form displays `目前沒有 {metricCode} 的計算說明。`. No value is
written back to PostgreSQL.

The form is read-only, eight rows high, and uses 15 px text. Row selection and
event-detail loading now apply to TTC, PET, PPET, TGAP, SGAP, DRAC, MDRAC, and
BR. Browser validation switched through all eight tabs and found no segment
starting with another metric code. PET page 4 also confirmed a NULL metric no
longer renders as `0.000 s`: the table and description both show the existing
geometry/not-applicable state. Genuine numeric zero remains valid. Frontend
lint/build passed; Nginx serves `index-CxdCtl-B.js`. No backend, schema,
generator, database value, or safety calculation was changed. Backups:
`/var/www/ssas/deploy/backups/20260909-before-surrogate-metric-description-split/`
and `/var/www/ssas/deploy/backups/20260909-before-surrogate-null-format-fix/`.

## 2026-09-09 post-upload full-analysis entry point

The user explicitly authorized the backend change that creates one automatic
analysis workflow after a project-video upload. The upload route now validates
the video with FFprobe and atomically creates `core.project`,
`core.video_asset`, `core.processing_run`, and `core.analysis_job`. Its HTTP 201
response includes all four identifiers and returns immediately with the Job in
`queued` state.

`workers/full_analysis_worker.py` is a durable lease/heartbeat worker managed by
`ssas-analysis-worker.service`. Its only analysis entry is
`run_full_analysis(run_id)` in `full_analysis.py`. Successful stages are
resumable; an expired running lease records the interrupted attempt and starts
a new attempt. The pipeline runs tracking, verification, SUMO/kinematics,
traffic analysis, TTC, observed conflict geometry, the seven remaining safety
metrics, candidate descriptions, derived media/HLS, generic HTML/Word/PDF
reports, a schema-validated immutable Run Manifest, and a final audit.

Conflict geometry remains separate from TTC and uses the recorded 1.0 m
tolerance. It publishes a new immutable conflict-analysis version and preserves
TTC values and all earlier versions. Automatic completion stops at
`qa_required`; only human QA may produce `approved`.

Migration `migrations/025_full_analysis_jobs.sql` defines the durable Job table
and the narrow API grants. Status is available through
`GET /api/analysis-jobs/{job_id}` and the existing project-result endpoint now
includes the Job and ordered stages. Run outputs are registered in
`storage.artifact`; `manifest.json` is validated against the 1.0.0 contract,
stored in `storage.run_manifest`, and linked through
`core.processing_run.manifest_id`.

The generic report generator is `report_artifacts.py`; it contains no
Songshan-specific report data. DOCX and PDF conversion and all rendered pages
were visually checked in an isolated smoke run. The complete unit/regression
suite passed 207 tests. See `docs/full-analysis-pipeline.md` for the stage and
deployment contract. No frontend source or generated frontend asset was
changed for this work.

The backend-only deployment completed successfully. The deployment checks the
analysis runtime, executes a rollback-only enqueue/grant smoke test, restarts
the API, enables the worker, waits for API readiness, and verifies both services.

Frontend integration is specified in
`docs/frontend-full-analysis-integration.md`. The current UI must not treat the
upload worker's `done` message as analysis completion. It should persist the
returned artifact/run/job IDs, poll project results, select the latest attempt
per stage, and unlock the full workspace only when the Job is `succeeded` and
the Run is `qa_required`.

## 2026-09-09 analysis overview one-page layout

The Analysis Overview frontend was condensed into one viewport. The synchronized
HLS video block and the yellow prototype/integration notice were removed. The
main layout is now a wide full-height flow/conflict trend chart on the left and a
narrower right column containing conflict severity plus a compact high-risk
event list.

High-risk event rows are now non-interactive display rows: they contain no
button, link, selection state, or video-seek handler. The separate “view all
conflict events” action remains and still opens the Safety Conflict tab.

At a 981 x 958 browser viewport, the page has `scrollHeight = 958`; the trend
panel is 623 px wide and the high-risk panel is 310 px wide. Browser checks also
confirmed that the removed headings/notices are absent, the page contains no
video element, and the high-risk section contains no button or link. Frontend
lint and production build passed. Nginx serves `index-BCxT1XAa.js`. Backup:
`/var/www/ssas/deploy/backups/20260909-before-analysis-overview-one-page/`.
No backend, database, or analysis result was changed.

### Correction: synchronized dual-video player retained

The user clarified that only the standalone text card shown above the player
was to be deleted. The synchronized dual-video player has therefore been
restored, including both HLS panes and the shared controls. The removed content
is limited to the “synchronized analysis video” heading, its explanatory text,
the complete-period badge, and the yellow prototype notice.

The one-page layout remains: the player occupies the upper portion and the
charts plus compact high-risk list occupy the lower portion. High-risk rows
remain non-interactive and do not seek either video. Final browser verification
found exactly two video elements, no removed header text, no buttons in the
high-risk section, and `scrollHeight` equal to the 926 px viewport height.
Frontend lint/build passed; the final served bundle is `index-BP7Io__3.js`.
Backup before restoring the player:
`/var/www/ssas/deploy/backups/20260909-before-analysis-overview-video-restore/`.

### Analysis overview proportion refinement

The dual-video player was enlarged from 42% to 60% of the available overview
height. The lower content is now one three-column row: flow/conflict trend,
severity, and the compact non-interactive high-risk list. At the verified
1501 x 926 viewport, the player is 490 px high and each lower panel is 314 px
high; the page remains exactly one viewport high with two video elements and no
high-risk event buttons. Frontend lint/build passed and Nginx serves
`index-CJbASaUe.js`. Backup:
`/var/www/ssas/deploy/backups/20260909-before-analysis-overview-larger-video/`.

## 2026-09-10 single-project SSAS backend consolidation

The user explicitly authorized consolidating the former aerialdata8 program
into SSAS as one backend project. `/var/www/ssas` is now the sole canonical
application and source root. `/home/eric/Projects/aerialdata8` is retained only
as a pre-consolidation rollback source snapshot; no API or Worker service reads
code or runtime configuration from it.

The canonical layout is `frontend/`, `backend/ssas_api/`, `aerialdata/`,
`workers/`, `tests/`, `migrations/`, `deploy/`, and `docs/`. `aerialdata/` is an
SSAS analysis-backend component, not a separate application. The integration
also copied previously omitted runtime modules, including
`sumo_road_section.py`, plus the complete regression tests, contracts, examples,
migrations, workers, and operational documentation.

The legacy root-level frontend copy (`src`, `public`, `dist`, Base44 metadata,
and root Node/Vite files) was moved into the recoverable backup
`/var/www/ssas/deploy/backups/20260910-113607-before-single-project-consolidation/legacy-root-frontend/`.
The unused `frontend/base44` directory is beside it under `legacy-frontend/`.
Nginx continues to serve only `/var/www/ssas/frontend/dist`; no frontend source
or built asset was changed by this consolidation.

`ssas-analysis-worker.service` now reads protected database runtime variables
from `/etc/ssas/ssas-worker.env` instead of the former development checkout.
The file is root-owned mode 0600 and its values are not stored in the project or
this handoff. The API and Worker systemd units refer only to `/var/www/ssas`,
`/etc/ssas`, the analysis Python environment, and runtime data paths. The
activation script now explicitly restarts an already-running Worker so an
updated unit/environment is actually loaded.

Canonical verification is
`/var/www/ssas/deploy/ssas-backend.sh --verify`. It passed 146 unit tests,
Python compilation, shell syntax checks, and the integrated analysis runtime
check. After final activation, `ssas-api.service`,
`ssas-analysis-worker.service`, and Nginx were active with zero restarts; the
Nginx health endpoint returned HTTP 200 with `database=ssas`. Final service
configuration backup:
`/var/www/ssas/deploy/backups/20260910-114042-before-activation/`.

No PostgreSQL analysis result, conflict geometry, TTC/PET/PPET value, runtime
case data, frontend asset, or remote `carboom.tw` deployment was changed.

## 2026-09-10 calibration worker import repair

The one-shot calibration worker is importable again. During consolidation,
`workers/calibration_job.py` had acquired an import of
`config_from_control_points`, but that helper does not exist in either the
canonical `aerialdata/geocord.py` or the read-only pre-consolidation source at
`/home/eric/Projects/aerialdata8/geocord.py`; the two `geocord.py` files have
the same SHA-256 hash. The worker created the missing config object only to
read its control-point tuples and case name, so that redundant intermediate
object and the invalid import were removed.

The worker now builds `RoadTransformation` directly from the canonical
calibration columns, explicitly preserving LT, RT, RB, LB clockwise ordering
for both image and geographic points. A focused unittest verifies that mapping
and also makes worker importability part of the normal unittest discovery.
Missing OpenCV metadata now produces an explicit calibration error instead of
a later `NoneType` failure.

Verification passed: the focused calibration test, the worker CLI import/help
smoke test, Python compilation, and
`./deploy/ssas-backend.sh --verify`. The canonical verification count is now
147 unittest tests, and the analysis runtime healthcheck passed. No service was
restarted, no queued job was manually retried, and no PostgreSQL row, runtime
case data, frontend source, or generated asset was changed.

## 2026-09-10 canonical pytest and entry-point coverage

The canonical backend verification now uses pytest instead of unittest
discovery. This is intentional: unittest discovery executed the 147
`unittest.TestCase` methods but silently omitted 98 module-level pytest tests
covering safety metrics and analysis behavior. `pytest>=8,<9` is recorded in
the consolidated root `requirements.txt`, and pytest 8.4.2 is installed in the
`earth` analysis environment.

Calibration and full-analysis process boundaries now have explicit coverage.
The calibration test imports `workers/calibration_job.py` and verifies its
callable `run_one` entry point. Full-analysis tests verify that
`run_full_analysis()` constructs and runs exactly one `Pipeline`, that
`workers/full_analysis_worker.py` resolves that canonical function, and that a
successful claimed Job passes the expected run/runtime paths and heartbeat
callback before publishing completion.

`workers/analysis_healthcheck.py` now requires pytest and imports both worker
entry-point files, so missing helpers or import-time regressions fail the
normal healthcheck rather than leaving Jobs queued silently. The focused entry
tests passed 9 tests. Final `./deploy/ssas-backend.sh --verify` passed all 250
pytest-collected tests, Python compilation, shell syntax validation, worker
entry-point imports, and the integrated analysis runtime check. `pip check`
reported no broken requirements. No API/Worker service restart, database write,
runtime-case change, or frontend change was required here.

## 2026-09-10 FHWA/video-OBB automatic pipeline v2

The user explicitly selected the latest trajectory/OBB safety methods for the
automatic post-upload workflow. New Jobs are authored as
`full-analysis-v2-fhwa-video-obb` with metric registry
`2026-09-10-fhwa-video-obb-v1`. The selected methods are FHWA trajectory-path
OBB TTC, FHWA observed-OBB PET, video-path OBB PPET, video longitudinal OBB
SGAP/TGAP, video-path OBB DRAC/MDRAC, and observed-video BR. These methods use
the calibrated normalized video tracks and do not use SUMO lane, leader,
`minGap`, or SSM values. SUMO remains a separate replay/kinematics/media stage.

`full_analysis.py` now exports one atomic normalized-track CSV, computes the
new result JSON under
`{run_root}/safety/fhwa-video-obb-v1/`, and publishes each metric through the
environment-credential wrapper `publish_safety_result.py`. The actual latest
conflict version is passed through the calculator chain; the former Songshan
v4 literals are gone, so a new Run may correctly publish TTC/conflict v1 and
observed-geometry v2. The geometry stage retains the 1.0 m policy and links its
new row through `supersedes_id`.

Every publication inserts the next per-Run analysis version and leaves prior
runs/events/samples/values intact. Geometry copies TTC metric descriptions and
calculation inputs into its new events. PET no longer updates an already
published TTC metric value, and the former candidate-description mutation is
not used by v2. Instead, metric publishers write explanations with their new
versions. The normalized CSV and raw result JSON are registered as checksumed
Artifacts before manifest/audit. The final audit verifies the exact eight
method identifiers, the latest 1.0 m observed geometry policy, stage state,
descriptions, and required safety input/result Artifacts.

Resume behavior is version-aware. A v2 retry skips successful stages. If an
older v1 Job is resumed, the worker creates a complete new set of v2 safety
versions and updates the Run's actual pipeline/registry metadata; it does not
overwrite the v1 results.

Verification passed 260 pytest tests, compilation, shell validation, all
publisher/calculator imports, and the integrated runtime healthcheck. Tests
cover calculator method selection/order, dynamic conflict-version forwarding,
processing-state publication, publisher dispatch, immutable description/input
copying, supersession linkage, and v2 enqueue metadata. No PostgreSQL analysis
result or case data was recalculated during implementation.

The analysis Worker was deliberately restarted and is active on PID 232551
since 2026-09-10 13:17:48 CST; its journal shows a clean systemd start. The API
restart could not be authorized non-interactively and remains on its 11:40:43
process. Until an administrator runs
`sudo systemctl restart ssas-api.service`, newly enqueued rows may initially
carry the old v1 label, but the restarted worker upgrades their execution and
stored Run metadata to v2 before analysis. Nginx and frontend assets were not
changed.

## 2026-09-10 authorized Run Artifact API

The backend source now registers `GET /api/runs/{run_id}/artifacts`. It uses
the existing processing-run/workspace authorization and returns only available
Artifacts with type, stage, MIME, size, SHA-256 checksum, immutable version,
safe filename, creation time, and an authenticated content URL when the local
artifact type is explicitly downloadable. Cross-workspace Runs remain hidden
behind 404 responses.

The existing Artifact content endpoint was moved out of the oversized
`main.py` into `backend/ssas_api/run_artifacts.py`. Its former calibration and
upload types remain supported, and its explicit whitelist now also supports
the v2 output videos, report Word/PDF/JSON/HTML/PNG files, Run Manifest, and
safety input/result audit files. It rechecks membership and availability,
rejects non-local storage and paths escaping `_systeminfo.root_path`, and
returns the stored MIME/filename plus `ETag` and `X-Checksum-SHA256`. HLS stays
on the separate streaming endpoint.

`project-results.stages[]` now includes `attempt`, preserving the existing
`sequence, name, attempt` history order. No schema, database row, analysis
calculation, Worker, frontend source, or case data was changed. A new root
`pytest.ini` limits discovery to canonical `tests/`, preventing archived deploy
backup copies from being collected by an ordinary root-level pytest run.

Focused Run Artifact coverage passed 7 tests, and the full root pytest plus
`./deploy/ssas-backend.sh --verify` passed 267 tests and the analysis runtime
healthcheck. A source-only OpenAPI check confirmed both Artifact routes were
registered. During the later result-view regression repair, verification was
repeated successfully and `ssas-api.service` was restarted; production
OpenAPI now exposes both Artifact routes and `/api/health` reports the `ssas`
database healthy.

## 2026-09-10 Run HLS paths and fixed frontend data removal

The project result UI now builds HLS playlists from the immutable Run layout:
`/hls/{casename}/{run_id}/tracking/index.m3u8` and the corresponding `aerial`
or `network` path. `frontend/src/lib/runStreams.js` is the single URL builder.
It uses the current host on port 8088 only for HTTP; HTTPS builds must provide
`VITE_STREAM_ORIGIN` and no longer guess an unusable HTTPS port. The player now
uses the Project's actual FPS instead of a fixed 3.75 FPS value.

The Analysis Overview's fixed 37-event summary, three sample events, flow
series, and severity series were replaced with current Run traffic/conflict
API data. The report no longer contains fixed Songshan location, date, time,
video properties, geometry, Word URL, or figures. It loads the authorized Run
Artifact list and shows the current generic Word/figure outputs when present;
missing Artifacts stay absent rather than falling back to sample content. The
fixed AI recommendations tab was removed because there is no authoritative AI
recommendation API.

Dead prototype files `frontend/src/pages/Projects.jsx` and
`frontend/src/components/sites/SitesDemoFramework.jsx` were deleted, together
with `frontend/public/report-assets/songshan13/`. The explicitly labeled public
homepage Demo remains. No backend, database, Worker, or case data changed.

`npm run lint` and `npm run build` passed. The production `frontend/dist/` was
rebuilt with bundle `assets/index-BmeF9jdJ.js`; Vite reported only its existing
large-chunk and stale Browserslist-data warnings. `npm run typecheck` still has
the documented baseline JSX inference failures; `jsconfig.json` now includes
Vite client types so the streaming configuration's `import.meta.env` is typed.
Nginx is active, and the served index and JavaScript bundle SHA-256 values match
the rebuilt `frontend/dist/` files exactly.

## 2026-09-10 songshan13 result-view regression fix

The authenticated songshan13 Analysis Overview was blank because the frontend
requested `GET /conflicts?limit=200` while that route enforces a maximum of
100. Since the overview used `Promise.all`, the resulting 422 discarded the
otherwise valid traffic response too. The request now uses the API limit,
traffic and conflict loads settle independently, and a partial failure keeps
the available panels visible. Overview volume buckets use formal
`crossing_count` when present and otherwise show the API's
`observed_vehicle_count`; they no longer render every bucket as zero when a
Run has no formal counting line.

The result video regression came from assuming that every imported Run already
had the new immutable HLS directory. `ProjectResult` now loads the authorized
Run Artifact list and `runStreams.js` builds ordered media candidates from the
standard immutable HLS URL plus the latest downloadable Artifact for each
semantic stream type. `SynchronizedHlsPlayer` supports both HLS and ordinary
video responses and advances to the Artifact only when the HLS candidate
cannot load. There are no case names, old video filenames, or legacy HLS
suffixes in frontend source; missing media remains an honest error.

No backend source or behavior, database row, worker configuration, or case
file changed. The API service was restarted only to load the already
implemented and previously authorized Run Artifact routes. `npm run lint`,
`npm run build`, `./deploy/ssas-backend.sh --verify` (267 tests), and the
analysis runtime healthcheck passed. Production `frontend/dist/` was rebuilt
with `assets/index-z_pVOTUu.js`; Nginx returned HTTP 200 and served that exact
bundle reference. The restarted API is active, both Artifact routes appear in
live OpenAPI, and `/api/health` reports `status=ok` with database `ssas`.

## 2026-09-10 Artifact-backed HLS correction

The first media fallback was insufficient. Production access logs proved that
the selected Run and Artifact resolved correctly (`artifacts` HTTP 200 and
video content HTTP 206), but Chrome cancelled the 2.09 GB tracking MP4 because
that legacy output uses MPEG-4 Part 2. The same Run already has a playable HLS
Artifact whose metadata records its actual published `path_url`. The brief
attempt to use that MP4 as a playback fallback was removed: analysis players
accept m3u8 only, while MP4 content URLs remain downloads.

`GET /api/runs/{run_id}/artifacts` now exposes a nullable `stream_path` only
for recognized HLS Artifact types. The value comes from registered Artifact
metadata/storage, is normalized beneath `/hls`, rejects traversal, and must end
in `index.m3u8`. The frontend now prefers this authoritative stream path before
the standard new-Run HLS layout. It does not infer any
case name, video filename, or legacy filename suffix. Physical case files
remain governed by `_systeminfo.root_path + trans_directory + casename` and
Artifact relative paths.

Two stream-path regression tests were added. Focused coverage passed 9 tests;
the full backend verification passed 269 tests plus the analysis healthcheck.
Frontend lint/build passed; the final HLS-only build served by Nginx is
`assets/index-QhRCBQc2.js`.
`ssas-api.service` was restarted successfully at 14:47:49 CST with PID 261084;
the post-restart health response reports `status=ok` and database `ssas`.

## 2026-09-10 Analysis Overview aerial-stream restoration

The Overview's second pane had been incorrectly wired to the `network` media
role and `SynchronizedHlsPlayer` hard-coded its label as 道路網路重播. The
page now requests the `aerial` role and explicitly supplies the original 鳥瞰圖
title; the reusable player accepts its right-pane title and role from the
caller and no longer renames that content.

Production access logs confirmed the tracking HLS was already healthy and
actively serving its playlist/segments, while only the inferred new-Run
network URL returned 404. The existing songshan13 aerial playlist was checked
and returned HTTP 200. Because this imported Run did not have that playlist in
its Artifact catalog, the existing playlist was registered as a new immutable
`aerial_replay_hls` Artifact (`a9547bdd-cdc6-4536-b812-c1169571190c`, version
1) with its real stream path. No existing file, Artifact, or analysis result
was overwritten. The one-time registration helper in `/tmp` was removed.

Frontend lint/build and the 9 focused Run Artifact tests passed. Nginx now
serves `assets/index-Bj8deFrQ.js`.

Important distinction for future changes: application code must never contain
a songshan13-specific stream path or filename. It reads `site.casename`, the
selected Run ID, and the Run Artifact API's validated `stream_path`. The
songshan13 operation above was a one-time immutable data registration that
associates an already existing playlist with its Run; it is not a frontend or
backend path-building rule. Other cases must obtain their own stream paths from
their own Artifact rows, with the standard casename/Run layout used only when
no registered HLS Artifact exists.

## 2026-09-10 Documentation and nested instruction refresh

Current operational documentation was reconciled with the consolidated local
SSAS source. `frontend/AGENTS.md` no longer identifies the frontend as a Base44
application; it now enforces the local React/Vite/FastAPI/PostgreSQL/Nginx
architecture, HttpOnly cookie auth, real API data, immutable Run HLS paths,
Run Artifact downloads, source-only frontend edits, and the root backend
change-control rule. The root and deploy copies of the agent instructions now
also state explicitly that exact agent-created `/tmp` paths may be deleted
without pausing or requesting confirmation.

The root, deployment, frontend, and API READMEs were updated for the durable
`core.analysis_job` worker, full-analysis entry point, current HLS layout,
source-versus-live restart boundary, and Run Artifact API. The deploy-time
README copies `deploy/SSAS_ROOT_README.md` and
`deploy/SSAS_LAYOUT.md` were synchronized so a later integration command cannot
restore obsolete documentation. A new
`docs/README.md` separates current operational documents and methodology from
dated worklogs and case-specific historical evidence. Historical files retain
their original facts and now carry a visible historical-snapshot banner.
`docs/demo-video-script.md` v2 no longer fixes Songshan13, MinshengSouthRoad,
one filename, event count, or video specification; recording must select and
verify a real completed Run first.

The four generated manuals were advanced to version 2.0 dated 2026-09-10 and
rebuilt as both DOCX and PDF. `docs/manuals/build_manuals.py` now derives its
database catalog from migrations 001–033, including CREATE TABLE IF NOT EXISTS
and ALTER TABLE ADD COLUMN changes. The resulting database manual documents 75
tables and 1,039 columns. The architecture, design, and website manuals now
describe the durable analysis Worker, `full-analysis-v2-fhwa-video-obb`,
immutable safety versions, Run HLS, real frontend data, and the Artifact API
source/live distinction. The unused legacy database-manual generator was
removed.

All four DOCX files were rendered with the canonical document renderer; the
four final PDFs were independently rasterized. Visual inspection covered all
164 pages in each format (8 + 8 + 8 + 140). Automated checks found no blank
pages and no content touching page edges; the visual pass found no clipping,
overlap, broken tables, or malformed page sequence. Temporary render and Python
dependency directories were created only under `/tmp` and removed after QA.

## 2026-09-10 surrogate event-description display restoration

The eight Surrogate Safety tabs had stopped displaying their current
metric-specific event narratives even though the descriptions remained in
PostgreSQL and were still returned on each surrogate API record. The frontend
was fetching `analysis.conflict_event.calculation_description` through the
conflict-detail endpoint and applying the superseded combined-text splitter;
it ignored the authoritative `record.calculation_description` returned for the
selected TTC, PET, PPET, TGAP, SGAP, DRAC, MDRAC, or BR record.

`frontend/src/components/sites/project/SurrogateSafety.jsx` now binds the
read-only event-description panel directly to the selected surrogate record's
`calculation_description`. The conflict-detail metric description is retained
only as a fallback. No narrative is split, recomposed, written to PostgreSQL,
or substituted for a metric value. PET and PPET use the same record contract as
the other six metrics.

Frontend lint and production build passed. Nginx's source directory now
contains bundle `assets/index-CEvi-f0o.js`. An interactive signed-in browser
pass was not available in this session because no browser target was connected;
the source logic, generated bundle, and build were verified. No backend, schema,
metric value, or stored event description was changed.

## 2026-09-10 frame-aware TTC temporal-resolution policy

The fixed `TTC < 0.1 s` quality rule in the FHWA TTC publisher was replaced in
source with a per-video temporal-resolution rule. For normalized PostgreSQL
tracks, `fhwa_ttc.py` derives `frame_interval_seconds` as the median positive
timestamp delta divided by its frame-number delta; `1 / fps` is used only when
those timestamp deltas are unavailable. The interval, source, and FPS are
saved in version parameters.

The next immutable TTC metric version is
`fhwa-trajectory-path-obb-ttc-v2-frame-aware-resolution`. A TTC below that
video's frame interval retains its raw numeric result but receives
`ttc_below_video_frame_interval`. Its human-readable narrative says that OBB
contact is predicted within one frame, reports both the calculated TTC and the
video's frame interval, and requires video review before calling it an actual
collision. TTC equal to or above one frame is not given this flag. Numerical
bisection tolerance (`0.001 s`) remains distinct from observable video time
resolution.

Boundary tests cover the same `0.1 s` TTC under 3.75 FPS and 30 FPS, and the
Songshan boundary at 0.266/0.267 seconds. Focused tests passed 15 cases; full
backend verification passed 272 tests plus the analysis runtime healthcheck.

The frame-aware policy was published as immutable metric version
`ef0a45ac-86c9-455e-b3b5-ce1b734dca71`, sourced from prior version
`adf34dfa-d27f-46a7-8fcf-ff608d098ad6`. The publisher derived a
`0.2666666666666515 s` frame interval from the median normalized-track
timestamp delta per frame. It copied 129 event values and 488 frame samples;
database comparison found zero numeric differences from the source version.
All 129 event descriptions are present, and 76 events now carry
`ttc_below_video_frame_interval`. The V407/V420 event at 00:42:17.333 retains
its raw `0.000625 s` TTC (displayed as `0.001 s`) while its narrative now says
contact is predicted within the video's `0.267 s` frame interval, means
near-immediate contact, and requires video review before declaring collision.

`ssas-analysis-worker.service` was restarted after the full verification and
is active/running with the new source. No API source, frontend source, schema,
old metric version, old event value, or old frame sample was overwritten.

## 2026-09-10 TTC default list filter

The Surrogate Safety page now opens the TTC metric with comparison operator
`gt` and threshold `0.5`, so its initial API request and event table show only
records with `TTC > 0.5 s`. Returning to TTC after selecting another metric,
or using Reset while TTC is selected, restores the same `> 0.5 s` default.
Other metrics retain their existing operators and continue to start without a
numeric threshold.

The briefly proposed change to suppress sub-frame numeric values inside the
stored TTC narrative was cancelled before publication and its source edits
were reverted. No new metric version or PostgreSQL write resulted from that
cancelled work. Frontend lint, production build, and the focused 9 TTC tests
passed. Nginx now serves `assets/index-BbCLL0us.js`.

## 2026-09-10 remote source sync and API earth runtime

The current `/var/www/ssas` program tree was synchronized to remote host
`118.163.207.42` (`carboom.tw`) without deletion. The sync excluded `.env`,
Git/Codex metadata, caches, `frontend/node_modules`, deployment backups, and
temporary files; PostgreSQL, `/home/eric/data`, HLS media, and remote secrets
were not copied or modified. It transferred 203 changed regular files and
created no remote deletions. The current frontend dist, including
`assets/index-BbCLL0us.js`, was included.

Remote `/home/eric/anaconda3/envs/earth/bin/python` is Python 3.12.3 and has
the FastAPI/Uvicorn/Psycopg/auth/HTTP dependencies required by the API. The
three versioned API unit sources now start Uvicorn through
`/home/eric/anaconda3/envs/earth/bin/python -m uvicorn`. The remote installed
`ssas-api.service` was backed up as
`/etc/systemd/system/ssas-api.service.rollback-before-earth-20260910-233151`,
replaced from the versioned unit, daemon-reloaded, and restarted. It is
active/running with the earth Python executable. Direct and public
`https://carboom.tw/api/health` checks returned HTTP 200, and `nginx -t`
passed with only the pre-existing duplicate `pureairy.com` warnings.

Remote source compilation passed. Its test suite reported 271 passed and one
environment/data failure because `/home/eric/data/trans/car.png` (and the
paired motorcycle icon) is absent; those data assets were intentionally not
copied under the program-only scope. The analysis worker remains uninstalled
and inactive on the remote host; this operation did not enable it.

## 2026-09-10 remote PostgreSQL replacement from local SSAS

At the user's direction, remote `carboom.tw` PostgreSQL database `ssas` was
fully replaced from a fresh custom-format dump of the local canonical `ssas`
database. The dump omitted local ownership but retained ACL grants, so the
remote `ssas_api` role kept its required privileges. Before replacement the
remote database was saved as protected custom-format dump
`/home/eric/ssas-db-backups/ssas-before-local-replace-20260910-234313.dump`.
The API was stopped during drop/create/restore;
the restore script was configured to restore that remote backup automatically
if restore, schema/privilege validation, or API health failed. No rollback was
needed.

Post-restore counts are 4 sites, 4 processing runs, 558 conflict events, and
3,115 generic conflict metric values. The three
`calculation_description` columns in `conflict_metric_value`,
`conflict_pet_result`, and `conflict_ppet_result` are all PostgreSQL `text`.
The migration 028–033 result tables for PPET, DRAC, MDRAC, SGAP, TGAP, and BR
all exist. `ssas_api` has SELECT permission on the TTC and PET result tables.
The restarted earth-based API is active/running; direct and public
`https://carboom.tw/api/health` checks returned HTTP 200 and the public root
returned HTTP 200 with valid TLS.

This database replacement does not copy the local `/home/eric/data/trans`
files, Artifact payloads, HLS playlists, or videos. Database rows that refer to
those local assets are now present remotely, but the corresponding files can
remain unavailable until a separate data/media transfer is explicitly
requested.

## 2026-09-11 report generator restored to the 2026-09-08 technical draft

The canonical report generator now uses the presentation module
`aerialdata/report_template_20260908.py`. It recreates the structure selected
from `songshan13-traffic-safety-analysis-2026-09-08.docx`: a cover, executive
summary, contents and reading order, twelve technical sections, eleven charts,
the effective-event and QA tables, conclusions, and a compact processing-stage
audit. The template is data-driven and contains no hard-coded Songshan run or
case values. Its version is
`technical-analysis-draft-2026-09-08-v1`.

`aerialdata/report_artifacts.py` now collects the project/site/video and
calibration context, traffic summaries, geometry, tracks, conflict events,
metric availability, and observed participant trajectories required by this
template. Conflict selection deliberately chooses the latest succeeded version
that contains the observed-polyline conflict-point geometry; the linked TTC
analysis is then obtained from that conflict version. This avoids presenting a
later candidate-only layer as if it contained validated conflict-point
geometry. Report data values and PostgreSQL rows were not changed.

DOCX normalization now caps drawing dimensions, adds deterministic chapter page
breaks, and compacts tables because LibreOffice's HTML importer ignores local
image width constraints. The live Songshan preview renders as 21 pages in both
the generator and canonical document renderer with no blank pages or clipped
figures. The preview is available at
`/home/eric/Downloads/SSM/songshan13-traffic-safety-analysis-preview-2026-09-11.docx`
and the matching PDF beside it. The frontend report page remains unchanged by
design; it can be synchronized only after the user accepts this generated
version.

The pre-change backup is
`deploy/backups/20260911-before-technical-analysis-report-template/`. Focused
tests passed (8 total), and `./deploy/ssas-backend.sh --verify` passed all 272
tests. Both `ssas-api.service` and `ssas-analysis-worker.service` remained
active. No service restart or database write was required.

## 2026-09-11 final 20-page report format and Conflict v4 point correction

This section supersedes the earlier 21-page report-generator entry above. The
user identified the exact reference as
`/home/eric/Projects/aerialdata8/tmp/ssas-local/public/report-assets/songshan13/songshan13-traffic-safety-analysis-2026-09-08.docx`
(SHA-256
`9191eac974aead8bb1738fe1e5a9b0d43c2ce889b9e18744c8db5959701a2c6a`).
The generic report now follows that document's 20-page Letter layout, header,
page numbering, section order, table presentation, figure sizing, and separate
references page. The extra report-outline/reading-order and processing-stage
audit pages are absent.

The previous report selected Conflict v3 and recomputed an observed-polyline
closest point. That point can lie behind a participant at the critical frame,
which caused the user's reported reversed-point presentation. The report now
selects the latest succeeded conflict analysis. For current Songshan data this
is Conflict v4 `13fc7878-647e-4187-8243-5e856753620c`, whose versioned
`position_semantics` is `predicted_collision_position`. The report reads the
published event `aerial_position` directly and does not flip, translate, or
recalculate it. A full 129-event audit found zero difference between those
coordinates and the latest TTC metric's
`calculation_inputs.predicted_collision_position_m`.

Because current Conflict v4 is based on normalized video tracks and has no
`kinematics_run_id`, report event trajectories fall back to the same Run's
`tracking.normalized_track_sample`. The bird-eye conflict figure and section 11
show the 13 lowest-TTC main candidates, while totals and distribution charts
retain all 129 candidates. Text distinguishes predicted OBB contact locations
from an observed common point and states that human QA is still required.

DOCX normalization also fixes Letter page dimensions, forces captions beneath
inline figures, embeds all 12 figures, and writes the required image content
types plus header/footer relationships. The file has no external image links.
Canonical rendering and PDF conversion both produced 20 pages; the
accessibility audit reported zero findings. `tests/test_report_artifacts.py`
now includes predicted-point wording/coordinate coverage. The complete backend
verification passed 273 tests and the runtime healthcheck.

Preview outputs are:

- `/home/eric/Downloads/SSM/songshan13-traffic-safety-analysis-final-format-v4-2026-09-11.docx`
- `/home/eric/Downloads/SSM/songshan13-traffic-safety-analysis-final-format-v4-2026-09-11.pdf`

The report is now also published as the real Artifact set for Run
`09d5d9e4-a14c-4c9c-a748-b3ff396f0189`, rather than existing only as a
Downloads preview. The canonical output directory is
`/home/eric/data/trans/site-4eaa3e31/projects/runs/09d5d9e4-a14c-4c9c-a748-b3ff396f0189/report/`.
The `report_artifacts` stage succeeded and registered 16 files. The Word
Artifact is `e5b77c35-dc86-4ed1-9811-eb533cf1c428`; the PDF Artifact is
`7de8efc2-6d41-49eb-80f6-fd3a0cfa123b`. Both render as 20 Letter pages. A
129-event audit again found 0 m maximum difference between report conflict
points and Conflict v4 `aerial_position`; the report applies no coordinate
flip, translation, or point recomputation. The Word accessibility audit found
no issues.

The source backup is
`deploy/backups/20260911-before-final-report-reference-format/`. PostgreSQL,
analysis values, the frontend, the API service, the Worker, and the reference
DOCX were not modified.

## 2026-09-11 web report preview now uses the formal HTML Artifact

The project report tab previously rebuilt an older report independently in
React/Recharts, so publishing a new DOCX/PDF/HTML Artifact did not update the
browser preview. `frontend/src/components/sites/project/AnalysisReport.jsx`
now fetches the current Run's registered artifacts, selects the latest
`analysis_report_html`, and displays that exact generated report in a sandboxed
same-origin iframe. Relative `figures/...` image references are rewritten to
the matching authenticated Artifact content URLs. The toolbar links to the
same generation's PDF and Word artifacts and retains printing.

The signed-in browser check on the Songshan project confirmed the full report,
including Traffic Analysis v4, Conflict v4, 572 valid trajectories, 431 formal
counts, 129 TTC candidates, all report sections, tables, and figures. Frontend
visual verification then exposed a report-image sizing defect: the generated
HTML rule `figure img { width:auto }` overrode each image's HTML width
attribute, so the 912 px cover image overflowed the paper and created a
horizontal scrollbar. Preview preparation now promotes each positive image
width attribute to an inline, max-width-constrained CSS width. The cover and
the 420/220 px report figures now remain inside the Letter page. Frontend lint
and production build passed; Nginx is serving
`assets/index-DUEzYDBx.css` and `assets/index-DLUnfPYg.js`. No API, Worker,
PostgreSQL, analysis result, or generated report content was changed. The
pre-change component backup is
`deploy/backups/20260911-before-report-html-preview/frontend/src/components/sites/project/AnalysisReport.jsx`.

## 2026-09-11 report v2 exposes all eight surrogate safety metrics

The 20-page report previously contained a TTC-only distribution and used
cross-version metric counts, so the web preview appeared to expose only TTC.
`aerialdata/report_artifacts.py` now loads event values from the exact
successful metric runs bound to the selected Conflict v4 analysis.
`aerialdata/report_template_20260908.py` publishes report version
`technical-analysis-final-draft-2026-09-08-v2` and presents TTC, PET, PPET,
TGAP, SGAP, DRAC, MDRAC, and BR on three dedicated pages: a summary table, a
unit-grouped distribution figure, and an applicability/missing-reason table.
The report summary and conclusion also state the eight-metric coverage.

Current Songshan counts are TTC 129, PET 101, PPET 93, TGAP 67, SGAP 71,
DRAC 122, MDRAC 79, and BR 129. Missing values remain missing and are explained
from each metric run's versioned applicability counters; they are never filled
with zero. The obsolete derived `figures/ttc-distribution.png` is removed during
in-place v2 regeneration so it cannot be registered beside the new
`safety-metric-distributions.png` figure.

The report remains 20 Letter pages. All pages were visually inspected after
canonical DOCX rendering; the production PDF was rendered with Poppler and its
changed pages were checked. The Word accessibility audit reports high=0,
medium=0, low=0. `tests/test_report_artifacts.py` has coverage for all eight
metrics and stale TTC-figure removal. The focused tests pass 2/2 and full
`./deploy/ssas-backend.sh --verify` passes 273 tests plus the runtime check.

The forced formal `report_artifacts` stage registered 16 current files for Run
`09d5d9e4-a14c-4c9c-a748-b3ff396f0189`. Current Artifact IDs are HTML
`14190543-3d9a-41b2-a21c-6e6cfd897e72`, Word
`3ab2db2e-1df5-43b2-bcdd-774993a95c3f`, and PDF
`77986bfb-f79b-485e-8e12-00f316b26fd5`. The signed-in browser verification
confirmed the web preview, summary, sections 9-10, conclusion, and Word/PDF
links all use this generation; the browser console had no errors.

## 2026-09-12 calibration, fixed road geometry, and observation window correction

Calibration save is now single-record application behavior. The UI has one
`儲存並轉換` action and the API updates the camera's active Calibration in
place; it only inserts version 1 when a camera has no Calibration yet. Legacy
Calibration rows remain solely because existing processing runs and derived
coordinates refer to them; the application no longer offers or creates a new
version when saving.

Migration `035_calibration_road_geometry_observation_window.sql` separates
fixed lanes into `core.road_geometry` and `core.road_lane_geometry`, records
the direction definition `lb_rb_to_lt_rt_is_up`, and migrates the six existing
Songshan lanes as fixed project data (three up and three down). The mutable
traffic geometry row is now the single current observation window: the
database has one row, PUT updates that row, and window saves replace only
detection lines and analysis areas. The previous hard-coded area label was
replaced by the Site name. Detection-line snapshots are retained on traffic
crossing results before mutable lines are removed, so past result facts are
not cascade-deleted.

Direction keys are now `up` and `down`: aerial y decreasing (lb-rb toward
lt-rt) is up; aerial y increasing is down. This is a Calibration-axis
definition, not geographic north/south. Existing traffic result direction
keys were migrated accordingly.

The five stop-and-go parameters are `stop_speed_mps`,
`minimum_stop_seconds`, `stop_maximum_gap_seconds`, `resume_speed_mps`, and
`minimum_resume_seconds`. Their old unsupported defaults were removed from
the current observation window. Until all five are supplied, traffic analysis
fails explicitly instead of silently using invented values. A trajectory that
ends while stopped produces a stop episode and stopped time but no stop-go;
stop-go requires a later sustained resume episode.

Frontend production build passed. The complete Python suite passes 304 tests
with the corrected project import path; `deploy/ssas-backend.sh` was updated
to carry that path itself. Pre-migration PostgreSQL backup:
`/tmp/ssas-observation-backup-20260912/ssas-before-observation-refactor.dump`.

## 2026-09-12 observation-window editor cleanup and PUT permission correction

The geometry card list below the aerial map was removed. The editor retains
the map overlay and compact lane/line/area counts only. The
`free_flow_travel_time_seconds` input and analysis option were removed; delay
now derives free-flow travel time exclusively from entry/exit reference-line
distance and `free_flow_speed_kmh`. The current window no longer contains the
removed key. The secondary button is now `取消`.

On successful PUT, the editor now hydrates lanes, lines, areas, and every
visible parameter from the API response, so the displayed values exactly
match persisted values immediately and on the next open. The remaining PUT
500 was caused by the legacy geometry grants lacking DELETE on
`analysis.traffic_detection_line` and `analysis.traffic_analysis_area`; the
precise grants were applied and added to migration 035. A real six-line and
one-area delete was exercised as `ssas_api` inside a rollback transaction;
both deletes succeeded and all formal rows remained afterward. Frontend build
and all 304 tests pass; API health is OK.

## 2026-09-12 observation-window save queues dependent recalculation

The editor secondary action is `關閉` again. When all five stop-and-go
parameters are present, saving the observation window now queues every
non-approved Processing Run on the same Site/Calibration that already has a
successful traffic result. The durable analysis job is inserted or requeued,
the Run is marked for `force_observation_window_recalculation`, and PostgreSQL
notifies the existing analysis Worker.

The pipeline force-runs `traffic_analysis`, `report_artifacts`, and
`pipeline_audit` for this mode while reusing completed tracking, physical
kinematics, SUMO, conflict geometry, and immutable surrogate-safety metric
versions. This recalculates window-dependent traffic volume, classes, travel
time/delay, acceleration candidates, stop/wait, and stop-go values without
pretending the historical trajectories or safety values changed. The force
flag is removed only after successful finalization. If the five stop-and-go
parameters are incomplete, the window is saved but no invalid analysis is
queued; the API and UI explicitly report that recalculation is waiting for
those parameters.

The API role received the narrow analysis-job and Processing Run update
grants needed to enqueue this work. An actual enqueue/update was tested as
`ssas_api` inside a rollback transaction. Full verification passes 304 tests;
the API and analysis Worker were restarted and are healthy.

## 2026-09-12 paused: observation-window follow-up

Work paused at the user's request. Do not invent stop-and-go thresholds. The
user still needs to provide these five values: `stop_speed_mps`,
`minimum_stop_seconds`, `stop_maximum_gap_seconds`, `resume_speed_mps`, and
`minimum_resume_seconds`.

Current behavior: the observation window can be saved with blank stop values;
no stop-dependent analysis is queued in that state. Once all five values are
present, Save persists the single current window and queues recalculation for
eligible Runs on the same Site/Calibration. On resume, verify one real UI Save
end-to-end: persisted values reopen unchanged, an analysis job is queued, the
Worker completes forced traffic/report/audit stages, stop metrics become
current only after parameter equality, and no API 500 occurs. The button text
must remain `關閉`.

## 2026-09-12 acceleration candidate detail API correction

The traffic result already contained 20 `hard_braking_event` rows and 24
`hard_acceleration_event` rows, matching the summary counts; no recalculation
was needed. The traffic-analysis GET route previously returned only the event
counts and omitted both detail tables, leaving the two frontend dialogs empty.
It now returns `event_details.hard_braking` and
`event_details.hard_acceleration`, including event frames/times, threshold and
peak acceleration, critical-frame speed/validity from physical or legacy
kinematics, direction, lane, coordinates, and quality flags. Full verification
passes 304 tests and the restarted local API is healthy.

## 2026-09-12 stop-result validity and road-geometry API permission correction

The current traffic result still contains historical stop values calculated
with the withdrawn provisional thresholds. Those values remain in the result
record only as audit evidence and are no longer returned as valid UI metrics.
The traffic API now exposes stop/wait/stop-go values only when all five current
observation-window parameters exist and exactly match the parameters stored on
that analysis result. Otherwise it returns null stop values with
`availability.stop_and_go=false`; the frontend displays `尚未設定` and asks for
the five parameters plus a rerun. This also prevents an old result from
becoming visible merely because new parameters have subsequently been saved.

The v4 traffic-geometry 500 was a missing `ssas_api` SELECT grant on the new
`core.road_geometry` / `core.road_lane_geometry` tables. Migration 035 now
contains the grant and it was applied locally. Calibration v4 still has its
valid aerial map, 912×2520 grid, 0.03 m/grid scale, and six fixed lanes. Full
verification passes 304 tests; Nginx and the restarted API are healthy.

## 2026-09-12 calibration, fixed road geometry, and observation window correction

Calibration save is now single-record application behavior. The UI has one
`儲存並轉換` action and the API updates the camera's active Calibration in
place; it only inserts version 1 when a camera has no Calibration yet. Legacy
Calibration rows remain solely because existing processing runs and derived
coordinates refer to them; the application no longer offers or creates a new
version when saving.

Migration `035_calibration_road_geometry_observation_window.sql` separates
fixed lanes into `core.road_geometry` and `core.road_lane_geometry`, records
the direction definition `lb_rb_to_lt_rt_is_up`, and migrates the six existing
Songshan lanes as fixed project data (three up and three down). The mutable
traffic geometry row is now the single current observation window: the
database has one row, PUT updates that row, and window saves replace only
detection lines and analysis areas. The previous hard-coded area label was
replaced by the Site name. Detection-line snapshots are retained on traffic
crossing results before mutable lines are removed, so past result facts are
not cascade-deleted.

Direction keys are now `up` and `down`: aerial y decreasing (lb-rb toward
lt-rt) is up; aerial y increasing is down. This is a Calibration-axis
definition, not geographic north/south. Existing traffic result direction
keys were migrated accordingly.

The five stop-and-go parameters are `stop_speed_mps`,
`minimum_stop_seconds`, `stop_maximum_gap_seconds`, `resume_speed_mps`, and
`minimum_resume_seconds`. Their old unsupported defaults were removed from
the current observation window. Until all five are supplied, traffic analysis
fails explicitly instead of silently using invented values. A trajectory that
ends while stopped produces a stop episode and stopped time but no stop-go;
stop-go requires a later sustained resume episode.

Frontend production build passed. The complete Python suite passes 304 tests
with the corrected project import path; `deploy/ssas-backend.sh` was updated
to carry that path itself. Pre-migration PostgreSQL backup:
`/tmp/ssas-observation-backup-20260912/ssas-before-observation-refactor.dump`.
