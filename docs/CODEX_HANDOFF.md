# AI-SSAS current handoff

Read [AGENTS.md](../AGENTS.md). Updated 2026-12-15.
完整前版見 [12/15 前臺及歷史驗證](archive/handoff-before-archived-projects-20261215.md)。

## Status

12/15 01:27 依新指示，前臺「系統設定 → 資料庫重整」已在 wenzao1 發布，名稱不加「手動」。僅管理員可進入，接 GET/POST、確認、輪詢及失敗明細。線上 OpenAPI 當次仍無此路由，未部署後臺或執行任何重整。

12/15 [手動資料庫重整 API](database-maintenance-api.md) 及永久刪除檔案統計已完成隔離驗證。01:28 已依使用者指示套用 059，校正與分析 worker 已重啟，API 已滾動重載。使用者指定只做後臺，未動前臺，未對正式庫執行重整或刪除。
12/15 00:28 wenzao1 已上線永久刪除後的[背景維護](archived-projects-api.md)。遷移 058、API 與常駐 worker 均已啟用，前臺契約不變。部署驗證時尚無正式永久刪除。
12/15 00:20 依使用者明確授權，[封存專案管理 API](archived-projects-api.md) 已在 wenzao1 上線。正式庫已套用 057，API 滾動重載完成。未刪除正式專案。
12/15 使用者通知後臺完成並明確授權啟用；前臺「系統設定 → 封存資料管理」已發布啟用版，ARCHIVED_PROJECTS_API_ENABLED=true。只驗證讀取，未刪除正式專案。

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

- 12/14 新分析及排隊快照用地點模式，未設定或 1 用新版低位，2 用多尺度高位。舊任務無快照保留 OC-SORT。見[模式契約](site-tracking-mode-api.md)。前臺已發布，NULL 預選低位，按儲存才寫入。
- 12/14 [高位實驗](../test/HIGH_CAMERA.md)用 ./test/high_camera.py test/diting.json。堤頂限前 180 秒，已交付 first-180s/triple_weak.mp4，ID13 定點修正後 206 個 ID。勿續跑全片。松山僅短片。
- 低位自動迭代後 102 個 ID，34 鎖定、68 待查，27 組抽查通過。test/road_tracking_results/current/ 有 preview-mp4v.mp4 與 low-review.jpg，舊 H.264 preview.mp4 已不在目錄。見[低位說明](../test/road_tracking/README.md)和[三階段引擎](universal-tracking-engine.md)。

## Today's objective

完成已上線的封存清單、永久刪除及一般批次維護。新增只限管理員的手動重整 API 和背景任務，媒體僅在指定封存專案永久刪除時清理。

## Completed work

- 手動重整遇忙 POST 回 409 不建立任務。受理後才發生衝突，進度 GET 回 failed、current_table、current_index、error_code 和中文 error。以非阻塞鎖及 NOWAIT 預檢，後續競態沿用 lock_timeout。解鎖不自動重送，由管理員決定下次時機。與一般清理的失敗補做機制分開。
- POST /api/admin/database-maintenance 接受 check、reindex 或 vacuum_full，GET 同路徑以 job_id 或最新任務查詢。範圍限永久刪除曾影響的表。重建只處理有空頁或已刪頁的有效 B-tree。FULL 直接重建表及索引，不再重複 REINDEX。原一般清理不變。
- 成功刪除後靜置一個 autovacuum_naptime，按表合併清理和檢查索引。現場約 1 至 2 分鐘後開始。維護結果與最近錯誤保留在 core.archive_maintenance，僅補做未完成表。
- 沿用系統管理員驗證。已封存且無排隊或執行工作才能刪除。資料庫清除與 files_pending 同交易，之後清理獨有檔案。失敗仍列在清單，重送同 UUID 可續刪。保留獨立稽核，原封存 API 不變。
- 12/14 軌跡查詢先以 Run 和車輛 ID 取首筆，再彙總當頁。民生南路描邊時鐘補救沿用原有時間驗證，使用者自行重新上傳，勿代跑。

## Code/data/service changes

- 059 新增 core.database_maintenance_job。database_maintenance.py、main.py、job_scheduler.py、archive_maintenance.py 實作請求、派發互斥和進度。archive_files.py、archived_projects.py 在原刪檔流程加入 file_cleanup 稽核，不變更 DELETE 回應。已有 49 筆歷史刪除沒有逐檔大小，未回填。
- 12/15 [058](../migrations/058_archive_maintenance.sql) 新增 pgstattuple 和維護紀錄。archived_projects.py 以交易內刪除計數差額排程。常駐 full_analysis_worker.py 獨立執行緒載入 [archive_maintenance.py](../workers/archive_maintenance.py)，加入 analysis_healthcheck。API 滾動重載，分析 worker 在無工作及可恢復任務時重啟。無前臺修改。
- 前臺開關已啟用；備份 deploy/backups/archive-ui-enabled-20261215-002240，assets 先發布、index 最後替換，舊資產保留；本輪未改後臺或重啟服務。

- 新增 backend/ssas_api/archived_projects.py、archive_files.py、migrations/057_archived_project_deletion.sql。main.py 註冊兩路由並沿用 HLS 根目錄。未修改前臺、正式專案、分析 worker 或服務設定。
- 前臺另案新增 ArchivedProjectManagement、api/archivedProjects.js 和 Settings 分類，停用版備份 deploy/backups/archive-ui-disabled-20261215-000621。

## Verification evidence

- 12/15 01:28 部署驗證完成。隔離 HTTP 100,002 筆測試、21 項回歸及 analysis_healthcheck 通過。上線前無工作、候選及可恢復任務。Nginx 健康 200、OpenAPI 有 GET/POST、匿名 GET 401、程序內管理員 GET idle。四服務 active，維護執行緒 ready。project、processing_run、analysis_job 筆數及全列雜湊未變，手動任務 0 筆，未執行正式重整或刪除。
- 部署過程查核腳本誤用 core.artifact 表名，首次遷移未執行；worker 提早重啟短暫記錄 UndefinedTable。修正查核、套用 059 並重啟後 ready。API venv 缺 pytest，改用既有 earth 環境通過；管理員查核修正測試客戶端呼叫後通過。隔離證據 /tmp/ssas-059-deploy-test.log。

- 資料庫重整前臺 lint/build、tests/frontend_database_maintenance.mjs 模擬 HTTP 契約檢查通過；typecheck 仍 236 項既有錯誤，新檔無錯誤。Nginx index/JS/CSS 位元組核對通過（index-BzPs2H47.js）。備份 deploy/backups/database-ui-20261215-012743。尚未完成正式登入端到端驗收，沒有送出真實 POST。

- 059 隔離測試覆蓋送出前後的排程與維護衝突、重複 worker、資料表 NOWAIT 鎖衝突。GET 確認 55P03、失敗索引及結束時間。解鎖後再次輪詢未重建，另建任務成功重建 3 個索引，舊失敗紀錄仍一致。
- 手動重整隔離 HTTP 測試含 100,002 筆軌跡、3 個真實索引重建、FULL、鎖逾時、重啟不重跑、進度、權限、刪檔統計及共用檔案保護。另 78 項回歸及健康檢查通過。首次併發實驗發現等待排程鎖的快照與並行索引重建死鎖。改為派發先嘗試共享維護鎖，互斥時延後，併發測試通過。
- 01:00 唯讀查核正式庫 49 個專案、44 張表共 6,287,559 筆刪除，含 5,915,938 筆 carlist，兩批維護已完成。這些是既有操作紀錄。其他仍存在的專案即使分析失敗或被取代也不可擅自清除媒體。
- 12/15 058 隔離 HTTP 測 100,002、1,000,002、5,000,000 筆合成觀測，兩專案合併 13 張表。刻意鎖定 carlist 後其餘表完成，解鎖僅補做 carlist，保留另一專案觀測。模擬靜置時間，實際 VACUUM ANALYZE 和 pgstatindex。上線後依新結構再測 2 筆通過。41 項回歸及分析健康檢查通過。
- 首次隔離測試發現回滾後同連線 pg_stat_xact_user_tables 尚留 2 筆，觸發器將實際 2 筆計為 4。已改為清除前後差額，測試保留此斷言。失敗測試庫核對後已清除。
- 00:28 worker 日誌 archive maintenance ready, interval 60s。Nginx 健康 200、匿名 GET/DELETE 401、程序內管理員 GET 46 筆。正式專案、Run、工作、檔案表雜湊未變，刪除及維護各 0 筆。刪前 carlist 主鍵、Run+車輛、Run+幀三索引葉頁密度分別為 30.78%、43.21%、44.48%。
- 前臺啟用 lint/build 通過；沿用 tests/api_archived_projects.py 程序內管理員唯讀 GET 通過，共46個封存專案。未帶 --exercise-delete 或 --deployment-url，沒有送出 DELETE。Nginx index/JS/CSS 位元組核對通過（index-C6cp3EeI.js）。正式瀏覽器登入刪除尚未驗證。

- 12/15 上線前重驗 21 項回歸、隔離 HTTP 刪除及分析環境健康檢查通過。上線後 OpenAPI 有兩條路由，Nginx 健康 200，匿名 GET 和隨機 UUID DELETE 均 401，程序內管理員 GET 共 46 個封存專案。正式 project、processing_run、analysis_job、artifact 筆數及全列雜湊均未變，進度表 0 筆。API、分析 worker 和 Nginx 均 active。
- 12/15 [HTTP 測試](../tests/api_archived_projects.py) --exercise-delete 在隔離 PostgreSQL 與臨時目錄驗證權限、分頁、工作及鎖、兩次 Run、時間基準、外鍵失敗回滾、共用影片與校正、部分失敗、替換保護、續刪、稽核與空頁。首次測試工具未指定 PGDATABASE，空庫缺 core；修正後驗證通過，空測試庫已清理。55P03 與 23503 是刻意製造的失敗。
- 12/15 [檔案測試](../tests/test_archive_files.py)、帳號管理及地點刪除共 21 項通過。analysis_healthcheck 通過。唯讀盤點 46 個封存專案，6 支校正來源影片均排除在清理清單外。指定帳號為 active 系統管理員。
- 12/15 前臺另案 lint/build 通過，typecheck 仍 236 項既有錯誤。Nginx 資產核對通過，停用建置無封存 API 路徑。
- 12/14 軌跡 14 項測試及三案分頁 HTTP 通過，次頁命中 carlist_run_flag_frame_idx。OCR 回歸 27 項，民生南路離線首尾及台88舊46張通過。跟蹤分流回歸 74 項，低高位 180 秒快取與移植結果一致。完整證據見前版。

## Known issues and risks

- 當次唯讀盤點 7,330,376 筆 carlist，45 個封存專案占 4,770,508 筆。封存保留結果及檔案，本輪已授權實作永久刪除 API，未授權實際清理正式資料。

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
- 堤頂 17k+790 時間辨識問題仍待處理，先前抽查畫面標示 19K+790，本輪未改 OCR 或重送影片。

## Next ordered tasks

- 前後臺已啟用。待使用者在頁面選擇實際要刪除的專案並確認，不代刪正式資料。
- 待明確授權上線 059。先確認無工作與可恢復任務，再套用遷移、載入校正與分析 worker，最後重載 API。勿代送正式重整或刪除。前臺已接入並發布，待後臺部署後聯調。

高位後續在其他片段逐幀檢驗原尺寸低分與多尺度低分的誤報和斷軌，保留等紅燈車。低位待辦如下。

1. 以未參與調參且有獨立標註的低位片段驗證漏追、誤合併、斷軌與換車，保留兩組舊回歸與27組抽查。
2. 檢查混框、位置跳變和38條局部軌跡、12條過線證據不足的軌跡，區分漏偵測、斷軌與影片截斷。
3. 前臺已接入 PUT，待正式登入操作驗收。分流已上線。待有授權的新影片確認全流程，勿用舊結果重算驗收。
4. 舊kao1恢復不足、帳號UI、台88修正、OCR全流程、VISSIM與遠端同步仍待各自正式方向。

## Restrictions for the next session

12/15 起，後續已授權的正式變更通過相關測試與上線前檢查後，直接部署並驗證，無需再次詢問。範圍依 [AGENTS.md](../AGENTS.md)。
遵守AGENTS：後端範圍、禁Base44，保留.env／DB／備份及所有不相關修改。
本輪後續實驗與結果固定在./test，小修改覆蓋，不新增版本目錄；允許自主改算法與參數；case輸入與參數仍明列，不硬編碼案例。
保持sandbox，勿使用被取消的外部GPU授權；沿用固定入口，ID標籤紅底白字白外框。
本次已授權按地點切換兩算法、描邊時鐘 OCR 修正及車輛軌跡分頁優化，後續正式變更另需指示。不得重算舊分析或改安全計算規則。
current version=1、canonical pose、物理時間與1.0m規則保持不變；正式整合需使用者明確授權。
