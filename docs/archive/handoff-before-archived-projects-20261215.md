# AI-SSAS current handoff

Read [AGENTS.md](../AGENTS.md). Updated 2026-12-15.
完整前版：[12/10交接](archive/handoff-before-road-engine-20261213.md)。
本次細節：[三階段引擎](universal-tracking-engine.md)。

## Status

12/15 前臺「系統設定 → 封存資料管理」已發布 wenzao1。使用者只授權頁面與 API 呼叫程式，明確禁止執行；ARCHIVED_PROJECTS_API_ENABLED=false，等使用者通知後臺完成才啟用。沒有讀取封存 API 或刪除資料。

12/14 車輛軌跡翻頁優化已上線。使用者只授權第 1 項，未改專案刪除行為，未清理封存資料。

12/14 嘉義市民生南路描邊時鐘 OCR 修正已在 wenzao1 啟用。使用者明確指定自行重新上傳，勿重送先前影片、改時間或啟動分析。

12/14 使用者明確授權前臺跟蹤模式欄位。地點屬性對話框已接 GET，null 依使用者最新指示預選低位（ID 1），無尚未設定選項，選項由 modes 取得。前臺 GET/PUT 已接入並發布 wenzao1：改選後按儲存修改才保存，失敗保留輸入；模式與其他地點欄位分別處理成功／失敗。

高位相機從專案根目錄執行 `./test/high_camera.py test/diting.json`。只需[一份案例 JSON](../test/diting.json)，[操作說明](../test/HIGH_CAMERA.md)。
12/14 堤頂交流道-20260608070000.mp4 依使用者最新指示限前3分鐘，已交付[追蹤影片](../test/results/high-camera/diting-20260608070000/first-180s/triple_weak.mp4)，全片任務已停止。
12/14 高位相機另做 [songshan13 多尺度實驗](../test/HIGH_CAMERA.md)，短片已驗證，未全片驗收。
12/14 民生南路前180秒低位重放保留[低位預覽 MP4V](../test/road_tracking_results/current/video/preview-mp4v.mp4)及[抽查圖](../test/road_tracking_results/current/low-review.jpg)。後續核對時原 H.264 preview.mp4 已不在目錄。
低位程式已自動複查、拆解及重配，保留102個ID，34個鎖定，68個待查。27組開發抽查通過，尚未獨立驗收。實驗見 [road_tracking/README.md](../test/road_tracking/README.md)。
12/14 [地點跟蹤模式 GET 和 PUT](site-tracking-mode-api.md) 已於正式 API 啟用，沿用本機 ssas 遷移 056。新分析已依地點分流，未設定及 1 用新版低位迭代算法，2 用高位多尺度算法。舊結果未重算。

## Previous-day carry-over

- 12/14 完成地點跟蹤模式前後臺與分析分流、描邊 OCR、軌跡分頁優化並本機啟用；新片完整分析及算法獨立驗收仍待完成。封存仍保留資料，永久清理沒有執行。

- 12/13使用者授權在 test/ 自主調整算法和參數，小修改直接覆蓋，固定 road_tracking_results/current/。
- 使用者自行完成民生南路原始3分鐘推論，原快取在 test/results/minsheng-road-engine-180s-20261213/。
- v6有153 ID、841筆未配對，使用者指出仍有錯誤。當時兩組定點回歸通過，v2/v3失敗不能視為修復證據。
- 12/13重進後 GPU 腳本通過 tensor、NMS、YOLO、OSNet，見 test/results/gpu-recheck-after-reentry-20261213/gpu-check.json。
- 同日完成逐輪實驗與短軌刪除，26項程式測試通過，12/14零時完成影片幀數核對。
- 12/10新三階段引擎五組611幀測試完成；完整版1430片段僅接24、留下1406個ID，仍破碎。
- kao1缺匹配SSAS校正與獨立GT；18合成／4 TrackEval案例通過不代表實片精度驗收。
- 使用者認為P38／V25／MAX-3796新方法較好；屬定性觀察，既有錯接證據保留。
- 三支清理字幕H.264影片test/p38.mp4、v25.mp4、max2796.mp4均611幀／61.1秒，舊JSON未改。
- 12/07帳號管理與NMS環境隔離已部署；正式登入後UI驗收未完成，未改正式帳號角色。
- 12/10登入失效連線池修復已部署，服務當時active；本次未重新部署／重啟。
- 11/24台88偵測框失真、跨車關聯問題已重現，正式修正尚未授權。
- 11/23 Tesseract OCR已部署；23片46/46首尾辨識，但新上傳全分析端到端未驗收。
- migration053/054/055已部署；共用上限3、自動辨識預設true，既有影片不補改。
- SUMO／VISSIM下載可用；舊Run不補產、原生VISSIM未驗收；舊聊天代理已移除。

## Today's objective

依使用者授權完成管理員封存清單、永久刪除確認及 GET/DELETE 呼叫程式；只發布停用頁面，不連接封存 API。後臺完成後由使用者通知再聯調。

## Completed work

- GET /api/runs/{run_id}/tracks 先用 Run 和車輛 ID 查首筆有物理時間的觀測，總數和分頁共用符合條件的 ID。只彙總當頁的速度、加速度。空頁仍回傳總數。保留原權限、數字搜尋、無物理時間時的篩選及 API 格式。

- 15:32 上傳的民生南路共10801幀，原程式擷取36張，因描邊年份與時間誤讀而停在 input_required，未建立分析。新補救流程由輪廓推算基線與字距，驗證分隔符號、14位數、兩個 Tesseract 模式一致及有效時間。

- 新影片自動分析和手動重新分析建立時記錄 tracking_mode_id 和 tracking_mode_defaulted，排隊／重試沿用原選擇。無模式紀錄的舊任務保留 OC-SORT。

- GET /api/sites/{site_id}/tracking-mode 依現有 session 與工作區成員權限取得 tracking_mode_id 及 modes。未設定回傳 null。
- 同路徑 PUT 僅接受模式表中的整數 tracking_mode_id，沿用 owner、admin、analyst 編輯權限。回傳實際保存值，改選和稽核同一交易，相同值不重複更新。
- 低位原有配對穩定後，檢查片段兩側的投影運動與雙向外觀，連續近乎相同框才能跨指定類別。未鎖定的機車接回14處，7個同幀重框解除指派。未改原始類別。
- 連續移動且有多幀可信偵測的未指派機車新增159、160，保留待查。低位預覽避開重複框和ID標籤相互遮蓋。
- 初始配對後自動重查未鎖定軌跡。運動和外觀持續衝突才拆段，唯一可靠候選才能重接。錯框釋出後供下一輪使用，停止時再驗證，無需指定問題ID。
- 堤頂 ID13 為護欄旁固定標記。重放後取消同一位置66個ID共959筆指派，其餘206個ID的36831筆逐欄一致。未重編其他ID。
- 12/14 高位原尺寸、640、放大道路三視圖推論，離線一對一運動配對，測試弱框續追及跨類重框移除。
- 初始連續配對沿用穩健運動、獨立外觀庫、遮擋與競爭檢查。逐輪只重配未鎖定片段及未指派框。
- 以區外偵測核對兩端，鎖定後仍保留遮擋資訊。未插補虛構觀測。影片綠框代表鎖定，橘框待查。
- 依使用者指示刪除過短 ID，沿用設定 minimum_tracklet_observations=6，接回後按實際觀測幀合計。
- 少於6幀的軌跡不進兩份 CSV 和影片，原始 SQLite 偵測、特徵保留。ID 固定紅底白字白外框。

## Code/data/service changes

- 12/15 新增 ArchivedProjectManagement、api/archivedProjects.js，Settings 新分類沿用系統管理權限。清單分頁、空值大小、禁止刪除原因、確認與失敗保留已接線但停用；GET/DELETE 雙層阻擋。前臺備份 deploy/backups/archive-ui-disabled-20261215-000621；後臺、DB、服務未改。

- 12/14 分頁只改 backend/ssas_api/main.py 的 list_run_tracks，新增測試並滾動重載 ssas-api。未改資料、索引、統計設定、分析 worker 或前臺。

- [video_intake_worker.py](../workers/video_intake_worker.py) 僅在原流程無完整時鐘時新增描邊辨識。原首尾視窗、時區與拒絕衝突規則不變。worker 閒置且無可自動恢復任務時重載，未修改 API 或歷史資料。

- 使用者授權預設低位：前臺 null 預選 GET 選項中的 ID 1，按儲存才 PUT 1；既有非空選擇不改。GET 錯誤不冒充低位。已發布 wenzao1，備份 deploy/backups/tracking-mode-default-ui-20261214-152520。未批次改 DB 或改 worker 預設。

- 前臺模式可依 owner/admin/analyst 編輯，保存期間鎖定、防重複提交；只有模式改動不發 PATCH，只有其他欄位改動不發 PUT。部分成功只更新成功部分基準，失敗保留輸入。發布備份 deploy/backups/tracking-mode-put-ui-20261214-152325；本輪未改後臺或重啟服務。

- 前臺新增 SiteTrackingModeField，接入 SiteOverviewTab 地點屬性。每次開啟重新取得，no-store、取消舊請求、錯誤重試；模式不混入既有地點更新 payload。本輪未修改 backend／DB／services；前臺建置後 assets 先發布、index.html 最後替換，舊資產保留。備份 deploy/backups/tracking-mode-ui-20261214-151039。

- test/high_camera.py 讀 video、四角、max_seconds、可選 start_seconds，按媒體 FPS 換算。自動使用共用實驗設定、建立快取、追蹤、輸出 MP4 和 CSV，舊分步指令仍可用。
- test/high_camera_stationary.py、run_high_camera.py、high_camera_trial.json、check_high_camera.py 新增定點去重和停車保留。見[說明](../test/HIGH_CAMERA.md)。
- 12/14 test/high_camera_detect.py 支援批次與續跑，run_high_camera.py 可用 --only triple_weak。test/high_camera_diting_roi.json 取自同雜湊影片4筆一致校正。未改偵測模型。
- test/high_camera_detect.py、run_high_camera.py、high_camera_trial.json、high_camera_songshan13_points.json、check_high_camera.py 為獨立實驗。
- test/road_tracking/passes.py 實作逐輪鎖定、片段接續、空缺回查與短軌移除，接入 engine、replay、render。
- [retrack.py](../test/road_tracking/retrack.py) 由新影片與快取重放共用。初配和自動重配各自有輪次上限，結果寫入 passes.json、[quality.json](../test/road_tracking_results/current/quality.json) 和 manifest.json。
- test/road_tracking_trial.json 明列實驗設定，test/replay_road_tracking.py --replace-replay 可更新同來源快取重放。
- test/road_tracking/ 的 configuration、measurements、passes、render，實驗 JSON、README、check_road_passes.py、test_road_tracking_engine.py 及 [minsheng_low_review.json](../test/minsheng_low_review.json) 已更新。
- backend/ssas_api/main.py 新增讀取及保存路由。[056](../migrations/056_site_tracking_mode.sql) 新增 core.tracking_mode 及 core.site.tracking_mode_id 可空外鍵，1 低位架設相機，2 高位架設相機。初次開放 GET/PUT 時只重載 API。
- 12/14 後續依指示整合 analysis_jobs、track_oc、full_analysis、[camera_tracking](../aerialdata/camera_tracking/README.md) 及 worker 健康檢查。佇列空且無啟動恢復對象時重載分析 worker 和 API。無額外遷移，未改地點、舊結果、verify、Nginx 或安全規則。

## Verification evidence

- 12/15 前臺 lint/build 通過，typecheck 維持236項既有錯誤，新檔無診斷。靜態檢查確認停用建置不含封存 API 路徑，Nginx index/JS/CSS 位元組一致。未呼叫封存 API；未驗證真實刪除，待明確啟用。

- [軌跡測試](../tests/test_carlist_api_reads.py) 14 項通過。[HTTP 測試](../tests/api_run_tracks.py) 用 --user、--sitename、--limit 20，可指定 --run-id。每個專案單獨啟動測試程序，同程序重開 TestClient 會 PoolClosed。民生南路、松山、堤頂首／次／返回／末／超頁、搜尋和拒絕匿名均通過。第二頁共60車各20欄與舊計算一致。
- EXPLAIN ANALYZE 確認三案命中 carlist_run_flag_frame_idx。民生南路第二頁兩條 SQL 合計約1.7ms，songshan14 約2.9ms，堤頂約8.5ms。程序內 HTTP 上下頁約4–25ms，未量瀏覽器時間。分析健康檢查通過，API 重載後部署健康 200、未登入 GET 401。

- [上傳測試](../tests/test_video_intake.py) 和 full_analysis_worker 共27項通過。11/16 離線民生南路[樣本標註](../tests/ocr_experiment/minsheng_labels.json)為 2021-09-28 17:00:00 至 17:10:00，兩張均吻合。台88既有46張全數一致。另五張舊單幀僅松山開頭讀到，其他四張維持無讀值。健康檢查通過，worker active。未針對使用者當次上傳執行修正後的 OCR。

- 12/14 [模式測試](../tests/test_camera_tracking_modes.py) 及關聯回歸共74項通過。隔離 PostgreSQL 測 null、1、2 及排程後改選。測試建圖初次 generate_series 參數型別歧義，明列 integer 後通過。合成校正搭配實片 GPU 低位18幀84筆、高位20幀246筆，均寫入隔離 carlist。
- 兩段各180秒快取比對，低位 tracking.sqlite3 8098筆102 ID，高位 first-180s/assigned.csv 36831筆206 ID，配對差異皆0。只證實移植一致。
- 重載前後 55 processing_run、55 analysis_job、53 project 各表全列雜湊相同。地點6個 null、1個低位。API 和 worker active，健康 200，匿名 GET/PUT 401，程序內 GET 通過，worker Python 隔離與 CPU/CUDA NMS 通過。

- 預設低位前臺 lint/build 通過，typecheck 仍236項既有錯誤；Nginx index 與 JS/CSS 逐位元組核對通過（index-CJ_Lde8i.js）。未操作正式地點保存。

- 前臺 PUT 接入 lint/build 通過；typecheck 修正本輪新增狀態欄位型別後回到既有236項，新元件無診斷。Nginx 首頁與資產逐位元組核對通過。未對正式地點改值，真實登入儲存尚待驗收。

- PUT 隔離 PostgreSQL 實測儲存、改選、重複保存、擴充選項、共用讀取、越權、無效輸入與稽核。分析健康檢查通過，重載後 OpenAPI 有 GET/PUT，Nginx 健康 200、匿名兩路由 401。未對正式地點送出有效儲存請求。
- 前臺 lint 通過；12/14 發布建置通過，Nginx localhost 首頁與 JS/CSS 逐位元組相符（index-DJaXmbKE.js、index-C3xCewyC.css）。typecheck 仍有既有共用 UI JSX 型別錯誤，新 SiteTrackingModeField 無診斷。正式登入瀏覽器畫面尚待確認；後臺 GET 已由另一輪啟用，見下列證據。

- 12/14 啟用前分析健康檢查及程式內 HTTP 測試通過。啟用後 OpenAPI 有 GET /api/sites/{site_id}/tracking-mode，Nginx /api/health 200、匿名讀取模式 401。登入成功 200 在程式內以既有帳號和地點驗證，未使用正式登入 Cookie。
- 隔離 PostgreSQL 與實際 FastAPI 驗證空值、兩個模式、擴充選項、非法外鍵、遷移重跑、viewer、跨工作區及401/404/422。遷移當下本機 ssas 7筆地點舊欄位雜湊完全相同，模式當時均為 NULL。[HTTP 測試](../tests/api_site_tracking_mode.py) 以既有使用者和地點在程序內通過。
- 單一指令實跑堤頂前180秒，偵測、assigned.csv、summary.json、MP4 與原分步輸出逐位元組一致。再次執行命中快取，12項測試通過。新輸出在 test/results/high-camera/堤頂交流道-20260608070000-73aee1ab4c46/。
- 堤頂 first-180s/ 取0–3599幀連續追蹤，H.264解碼3600幀、1280×720、20 FPS、180秒。原272個ID、37790筆。更新後無同幀重號，10項測試通過。static-review.jpg、stationary-verification.json 含前後核對。
- 原偵測在2896幀後終止，核對後續跑，2895/2896幀12個ID一致。使用者縮短範圍時已快取23512幀，父目錄保留中斷快取，勿續跑全片。
- 12/14 songshan13 第160–279幀，11車50點含3區外點。區內47點原尺寸命中25，另加局部放大29，原尺寸低分43，三尺度低分45且43有ID。
- test/results/high-camera/candidates/ 下 summary.json、tracks.csv、triple-review.jpg。兩支低分預覽各解碼120幀，5項合成測試通過。
- 12/13重放原有3240幀，未重跑推論。各輪新增鎖定31、3、0，接回共16次（初始5次、後續11次）。
- 12/14 重放同一8790觀測。114→102 ID，8039→8064→8098已指派，另692未指派含25條短軌44筆。原34鎖定成員逐筆相同，未放寬鎖定條件。
- 初配5輪後自動重配2輪有變更，第3輪無變更停止。第1516幀[紅車60與黑白車159](../test/road_tracking_results/current/retracking-review.jpg)分開。實片1次換框、9筆補缺、25筆延伸。持續錯接拆段及交換後段以合成例驗證。
- test/road_tracking_results/current/ 的 verification-summary.json 核對27車158點、7對重框及CSV。[前後比較](../test/road_tracking_results/current/low-comparison.json)核對所有指派、118段缺口，未插補。程式測試39項通過。
- 兩組 regression-*.json 均通過，原6/9/10共27筆同ID2，v4的34/36共66筆同ID33，鄰車獨立。
- recovery-review.jpg 核對32銀車、70白車、113機車。原片第1571–1578幀黑64和第298–303幀計程車33為遮擋縮框，抽查未見換車。
- crossing-review.jpg 和 association-review.jpg 為抽查。link-review/ 屬先前 v6。兩份CSV、鎖定成員、原始快取雜湊核對通過。
- 12/14 低位 ffprobe 解碼計數 H.264、1920×1080、18 FPS、3240幀、180秒。

## Known issues and risks

- 當次唯讀盤點 7,330,376 筆 carlist，45 個封存專案占 4,770,508 筆。封存保留結果及檔案，永久刪除或清理未獲授權。

- 兩模式仍待獨立精度驗收和新片完整分析至報表驗證。未測長片並行 GPU／記憶體峰值。低位 OSNet 權重為本機部署檔，未納入 Git。兩模式沿用實驗類別，未含行人類別。

- 堤頂 ID311 與13同組已排除。弱分停車、替換車與光照變動可能影響定點判斷，遠端標籤仍會重疊。無機車類保留軌跡，未逐幀核身，ID數非流量。
- 高位三尺度第196、214幀各漏一個抽查點，另兩點未接軌。第216–221幀 ID35 誤追地面標線。抽查非全片真值。
- 68個未鎖定 ID 中38個局部、12個過線證據不足、7個位置跳變、3個外觀變化、2個覆蓋不足、6個遮擋缺口。7個碰到片頭或片尾。
- 原軌跡起訖內合計缺幀418→409。計入延伸後合計缺429幀，缺口102→118段。ID22最長缺口40→14幀，後段類別誤判仍保留。
- ID126和128抽查分開，但第2247幀126缺框、2248–2250框含鄰車。ID118與121遮擋後仍有混框風險，1517幀60框也包含鄰車。
- 缺逐幀獨立真值，ID 數不代表車流量或精度。640輸入可能漏小機車。舊 GPU 診斷只代表重進前情況。
- 新引擎無車牌OCR、獨立顏色特徵或車輛專用ReID；OSNet x1.0仍是行人模型。
- 獨立三階段引擎尚無人工種子單車入口或正式整合。高位實驗未接入該引擎。
- 幾何重疊仍是疑似遮擋；穩定錨點與段內速度也可能受定位／視角影響，未接回事件保留。
- 五組實片已跑完但未證明降低IDSwitch或誤合併；無GT不能計算實際IDF1/HOTA。
- OC-SORT已於快取建立時計算，0.003秒僅回放；各組計時不可當完整追蹤速度比較。
- Stage2是局部片段接續假設，不是逐幀完整MHT；實體尺寸目前只用類別先驗。
- 像素模式不能聲稱公尺速度／可達性；校正成功路徑尚未以真實校正影片驗證。
- 原OSNet為通用行人ReID，汽機車區分能力未驗收；未加入車牌OCR特徵。
- 既有V25最遲31.6秒接錯貨車；P38配對到20.2秒非逐幀身份真值。
- 舊多車OSNet978片段，重複建軌／競爭；OC12舊版約5秒後錯接，失敗證據保留。
- OC191首幀後失追、MAX-3796遠景無車牌真值；單目標成功不代表多目標成功。
- 台88 f6db5465框失真／去重ID互換，fd3e0535人工時間約放大60.68倍未修／未重算。
- 台88速度NULL前臺顯示0未修；堤顶17k+790縱向距離未獨立量測，不按車道寬倍乘。
- 帳號正式登入UI、OAuth停用回JSON、無恢復API／主動推播仍待處理。
- 停用不取消已排程分析或已認證進行中請求；登入池修復不重播中斷交易。
- OCR其他樣式／遮擋、全生命周期、多影片GPU尖峰、八指標人工QA仍未全面驗收。
- 3GP codec、舊Run模擬包、原生VISSIM、操作紀錄API、遠端同步均仍有未完成項。

## Next ordered tasks

- 等使用者通知封存後臺完成，核對最終契約後才開啟 archivedProjects.js 的功能開關；不可自行啟用或刪除正式專案。

高位後續在其他片段逐幀檢驗原尺寸低分與多尺度低分的誤報和斷軌，保留等紅燈車。低位待辦如下。

1. 以未參與調參且有獨立標註的低位片段驗證漏追、誤合併、斷軌與換車，保留兩組舊回歸與27組抽查。
2. 檢查混框、位置跳變和38條局部軌跡、12條過線證據不足的軌跡，區分漏偵測、斷軌與影片截斷。
3. 前臺已接入 PUT，待正式登入操作驗收。分流已上線。待有授權的新影片確認全流程，勿用舊結果重算驗收。
4. 舊kao1恢復不足、帳號UI、台88修正、OCR全流程、VISSIM與遠端同步仍待各自正式方向。

## Restrictions for the next session

遵守AGENTS：後端範圍、禁Base44，保留.env／DB／備份及所有不相關修改。
本輪後續實驗與結果固定在./test，小修改覆蓋，不新增版本目錄；允許自主改算法與參數；case輸入與參數仍明列，不硬編碼案例。
保持sandbox，勿使用被取消的外部GPU授權；沿用固定入口，ID標籤紅底白字白外框。
本次已授權按地點切換兩算法、描邊時鐘 OCR 修正及車輛軌跡分頁優化，後續正式變更另需指示。不得重算舊分析或改安全計算規則。
current version=1、canonical pose、物理時間與1.0m規則保持不變；正式整合需使用者明確授權。
