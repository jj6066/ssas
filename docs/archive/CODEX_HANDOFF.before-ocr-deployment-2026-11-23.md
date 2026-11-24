# AI-SSAS current handoff

只需完整閱讀本檔與根目錄 AGENTS.md；歷史按需搜尋，不必每次讀取。
歷史：[原 13,495 行筆記](archive/CODEX_HANDOFF.before-2026-11-16.md)、
[本次工作與資源實作前摘要](archive/CODEX_HANDOFF.before-system-resources-2026-11-16.md)。
本檔保持 200 行內，替換過時狀態，不無限累積每日全文；不記錄秘密。

## Daily record — 2026-11-23（OCR 改選方案與台88唯讀診斷）

### Status

OCR 最新決定：繼續獨立實驗，排除 PaddlePaddle/PaddleOCR 等中國公司方案，
取代 11/17 採 v5 的決定；候選 docTR、EasyOCR、Tesseract best、NAVER。
正式仍 Tesseract。台88首幀 psm11/12 正確、尾幀 psm6 正確，定位模式需驗證。
台88保存的人工時間跨日，使物理時間放大約60.68倍，RUN為零、速度NULL，
前臺 Number(null) 顯示0；尚未改時間、重算、改正式程式或前臺。
實驗細節見 tests/ocr_experiment/README.md；舊 /tmp 實驗環境已不存在。
首尾各自任一幀完整且無歧義即可成功，不採五幀全通過門檻。

最新：GET/PUT /api/sites/{site_id}/video-time-settings 已本機部署，範圍為登入使用者＋地點。
預設 auto_recognize_time=true；新影片保存當時值，false 略過 OCR 等人工，true OCR 失敗才人工。
舊影片不變，系統層級 time_acquisition_mode 保留相容但不再控制新上傳。前臺 checkbox 已接入並建置本機。
契約 docs/site-video-time-settings-api.md；checkbox 位於專案分析的地點名稱後方，不需系統管理員權限。

本機 GET/PUT /api/system/resources 已實作、部署並經真實登入 HTTP 驗證。
目前保存 concurrency_limit=3（使用者明確指定）、time_acquisition_mode=ocr_with_manual_fallback；
並行上限已由 1 調為 3；排程每次取工作重讀設定，不需重啟服務。
admin@carboom.tw 現為 active 系統管理員；帳號密碼未改，登入與 auth/me 可見 is_system_admin=true。
分析／intake 與校正 worker 共用同一系統額度，每個獲額度的工作使用獨立 thread。
前臺工作與資源已接 GET/PUT 並建置本機；帳號管理與操作紀錄仍未接 API。遠端未部署。

### Previous-day carry-over

- 11/17 使用者確認三片候選與任一幀成功規則，v5＋OpenCV 尚未正式整合；
  今日依新指示改選引擎，無時間／遮擋與完整新影片驗收仍未完成。

- 11/16 完成個人＋地點時間設定 API 與部署，並行上限依指示改為 3。
  OCR 四模型與 OpenCV 試驗只在 tests：模板未成功，前處理有改善但仍有誤讀，正式引擎未換。

- 11/04 兩端已有 SUMO 附加路網／重播與 VISSIM 輸入包下載；舊 Run 不自動補產。
  VISSIM 為 prepared_not_native_validated，原生相容性／精確重播尚未驗收。
- SSAS 舊聊天代理已移除，聊天／語音使用獨立 /ssasai-line/ssasai/api/*，不可恢復舊代理。
- 11/05 API、analysis/calibration workers 與現用資料統一 eric:eric；秘密及系統配置保持原保護。
- 11/12 兩端部署 3GP 白名單，未加轉碼；本機匯出入口修正尚未同步遠端。
- 11/13 本機影片驗證／OCR／人工物理時間已部署，migration 053，原有回歸 542 passed。
- 11/16 本機上傳白屏及物理時間前臺整合完成；真實影片端到端全分析仍未完成專項驗收。
- 同日首尾 OCR 修正：只搜尋首尾各一媒體秒，讀到可靠時間即停止；不讀中間、不檢查等速。
  songshan13/14 實測均讀出 2022-07-29 12:58:08 至 13:58:07 +08:00，保留來源影格與近似標記。
  中間沿用既有時間內插，不改追蹤、速度、安全計算。無時鐘片轉人工輸入已驗證。
- 系統設定前臺已另經明確授權完成預覽；最新分類為工作與資源、帳號管理、操作紀錄。
  單一並行上限、兩種時間策略；帳號分類依 is_system_admin 顯示，操作紀錄尚未接 API。
- 工作樹含大量歷史修改與未追蹤檔，均保留，不得清理／覆蓋其他工作。

### Today's objective

繼續非中國公司 OCR 獨立實驗與候選盤點，釐清台88辨識失敗；不改正式服務。

### Completed work

- 11/23 新增 video_timestamp_trial.py，實跑使用者指定目錄23支影片；現有 Tesseract
  配左上角ROI／反相放大／PSM6與7，46/46首尾圖與助手目視核對一致；均首候選成功。
  證據 tests/ocr_experiment/thb168_tesseract_trial；未測 best、未部署或修正正式資料。

- 前臺 SiteDetail 新增「自動辨識日期時間」checkbox，GET 初始化、PUT 成功才更新勾選；
  儲存／讀取中及錯誤時暫停新上傳；上傳進行中停用 checkbox，既有圖卡不改寫。
  系統設定移除時間選項；並行上限 PUT 保留後臺相容欄位的目前值，不暴露全域時間控制。

- 新時間選項 GET 無資料時回 true；PUT 嚴格 boolean，拒絕前臺 user_id／額外欄位。
  沿用登入與地點 membership；無地點權限回 404，未登入 401，格式錯誤 422，系統錯誤 500，detail 為字串。
- create_intake 在 receipt 建立交易內保存個人地點設定，固定新影片使用人工 fallback 契約；
  auto_recognize_time=false 時完成影片驗證與首尾參考圖後直接 input_required，OCR 呼叫為零。
  舊 receipt 新欄位為 null，原本 ocr_only／fallback 均保留，不重算／重跑。

- 最新 UI 權限要求：系統設定入口及全部現有子項對非系統管理員顯示但 disabled，
  直接進 /settings 只顯示停用分類與權限提示，不抓取資源或顯示設定內容。
  管理員正常操作；PUT 遇 401/403 後分類與編輯均停用。未改後臺 GET 的既有登入可讀政策。
  本輪修改 AppSidebar、Settings 與瀏覽器測試；lint/build、非管理員零資源請求、
  管理員儲存／403停用測試與 Nginx 資產比對通過。

- 前臺 Settings/useSystemResources 已接正式兩端點：五秒更新、編輯不被輪詢覆蓋、管理員
  可保存兩項設定、普通帳號整頁停用、null 建議不填值、失敗保留輸入、提交禁止重複。
  新 time_recognition_failed 有明確標籤／原因，不出現人工輸入按鈕；不改後臺。

- GET /api/system/resources：已登入可讀設定、running_jobs、queued_jobs 與四個使用率。
  不曝光其他帳號的檔名／工作資料；回 Cache-Control: no-store。
- PUT 同一路徑：只收 concurrency_limit、time_acquisition_mode，成功回實際保存的兩欄。
  資料庫重新驗證 active + is_system_admin，不信任前臺或工作區角色。交易保存並寫 audit。
- 並行上限為 PostgreSQL 正整數範圍，拒絕字串／小數／布林／多餘欄位。
  時間模式只接受 ocr_only、ocr_with_manual_fallback。系統資源錯誤為 {detail: 字串}。
- 共用 PostgreSQL admission lock 原子取得系統額度；job advisory lock 防重複；
  session PID + backend_start 排除死亡連線額度。校正、intake、分析共用總上限。
  每個工作獨立 thread 與 DB 連線；降低上限不終止既有工作，未騰出額度不啟動新工作。
- 上傳 receipt 在同一交易讀取當時策略；既有 receipt 遷移保留人工 fallback。
  ocr_only 辨識不到為 time_recognition_failed、reason.code=ocr_time_not_recognized；
  不啟動分析，人工時間 PUT 回 403。引擎故障仍 failed，無效影片仍 invalid。
- physical_time 新增 acquisition_mode；無 intake 的舊影片為 null。不改既有結果或自動重試。
- CPU／RAM 優先 psutil、無套件時直接讀 Linux /proc；GPU 用 nvidia-smi。
  多 GPU 各欄取最高使用率；無法量測回 null。無代表性工作尖峰資料，recommended_concurrency=null。

### Code/data/service changes

- 前臺新增 useSiteVideoTimeSettings，修改 SiteDetail／SiteProjectsTab／Settings／useSystemResources，
  新增 tests/frontend_site_time_settings.mjs 與測試入口，更新原資源頁測試；後臺、DB、服務未改。
  備份 deploy/backups/before-site-time-frontend-20261116-215553；本機建置與 Nginx 資產一致。

- 本輪新增 migration 055、backend/ssas_api/site_video_time_settings.py；修改 main.py、
  video_intake.py、video_intake_worker.py，新增 API／隔離測試並增補 manual worker 測試。
  備份 deploy/backups/before-site-time-20261116-213355；055 已套用，analysis worker 新 PID 220029，
  API supervisor 3641 SIGHUP 載入。校正 worker、服務設定、前臺與遠端未改。

- 前臺本輪修改 Settings、PhysicalTimePanel、physicalTime，新增 useSystemResources；
  更新瀏覽器測試與狀態測試。備份 deploy/backups/before-resources-frontend-20261116-210643。
  已 build 並逐位元核對 Nginx /settings 與入口資產；未改正式設定或服務。

- 新增 migrations/054_system_resources.sql：iam.app_user.is_system_admin、
  core.system_resource_settings、core.job_execution／active_job_execution、receipt 策略欄位與終止狀態。
  已套用本機；指定管理帳號旗標以 runtime 參數設定並留審計，未硬編 email 在 migration。
- 新增 backend/ssas_api/system_resources.py、job_scheduler.py；更新 main.py、video_intake.py，
  workers/full_analysis_worker.py、calibration_job.py、video_intake_worker.py。
- 新增 tests/test_system_resources.py、api_system_resources.py、check_system_resources_integration.py；
  增補 test_video_intake.py、tests/README.md、docs/system-resources-api.md。
- 備份 deploy/backups/before-system-resources-20261116-195541；原始變更前 source 保留。
- API supervisor SIGHUP 載入，兩個閒置 eric worker SIGTERM 正常退出後由 Restart=always 重啟。
  API 主 PID 3641；analysis PID 146920、calibration PID 146921，均 active/running。
  未改服務設定、前臺、Nginx、認證密碼或遠端；新設定 PUT 不需重啟。
- 舊 OCR 備份 deploy/backups/before-endpoint-ocr-20261116-134840；其他備份見封存，勿清除。

### Verification evidence

- five_frame_trial.py 的「五幀全通過」是助手誤解，已被使用者否決；程式仍保留原樣作歷史證據。
  不得將其失敗結果或 validate_block 規則用於正式整合；正確要求是每端任一幀可讀即成功。

- OpenCV 獨立試驗完成：template_trial_v4/review.html（tests/ocr_experiment 下）。
  3 支影片首尾約 2 秒多幀；排除 2 張模板訓練原圖，28 張中模板完整讀取 0。
  前處理＋v5 得 22 張完整候選、2 張矛盾；使用者已確認三支首尾候選，非普遍成功率。
  6 個人工遮擋均無完整時間；缺 3/4/6 字形且切框待改善，未改正式程式／服務／DB。

- 獨立 OCR 試驗僅新增 tests/ocr_experiment：5 張完整圖片比較現有 Tesseract、RapidOCR
  PP-OCRv6 small、EasyOCR；原五張答案已由使用者確認，新增 v5 English Mobile 與 Minsheng 首尾。
  v5 原五張數字全對 2/5（僅缺分界空格）；單模型仍誤讀，後續前處理的 Minsheng 首尾已確認。
  原始輸出及跨模型空格正規化評分分開保存，見 tests/ocr_experiment/review.html。
  未改正式辨識／服務／DB；新套件與模型在 /tmp 隔離環境，詳見該目錄 README。

- 使用者指定並行上限 3：api_system_resources.py --user 指定既有管理員，以 --save
  --concurrency-limit 3 保留原時間策略；PUT 200 與後續 GET 一致性檢查通過。
  本次保存時 running_jobs=0、queued_jobs=0，未宣稱已觀察到三個正式工作同時執行。

- checkbox／資源頁瀏覽器模擬 API 測試通過：一般成員可保存、重新開頁恢復、精確 boolean PUT、
  儲存鎖／上傳閘門、讀寫失敗與恢復、無全域時間選項；桌面／手機截圖已產生，桌面已檢視。
  首次測試 uncheck 預期立即變更，但 UI 要等 PUT 成功；改用 click 並等待回應後斷言，測試通過。
  api_video_time_settings.py 既有普通帳號／地點唯讀與權限格式測試通過，未保存正式設定。
  lint/build 通過；typecheck 仍 236 診斷，未弱化檢查；未宣稱正式登入瀏覽器完整上傳驗收。

- 本輪全套 561 passed、analysis_healthcheck 通過；隔離 DB／HTTP 驗證兩使用者與兩地點隔離、
  預設 true、保存、實際 create_intake 快照不被後續設定改寫、舊 OCR-only 紀錄保留。
- 正式 7 筆舊 receipt 在 migration 前後狀態／策略／metadata 逐筆相同，snapshot 新欄均 null。
  一般帳號使用既有地點的 in-process HTTP GET/PUT true 成功，保留保存值；無權限地點 404、
  錯誤 boolean／user_id 注入 422，正式 localhost 未登入 GET/PUT 401。未新增正式影片驗收。

- 完整 pytest 560 passed；analysis_healthcheck 通過。未停用測試或變更型別設定。
- 隔離 PostgreSQL + HTTP + 實際 threads：8 連線競爭只獲 2 額度；跨三工作類型共用總數；
  2 降為 1 不撤銷現有工作且停止新領取；死亡連線回收；兩 thread 同時工作且正常停止等待完成。
  驗證設定重連持久性、策略快照、401/403/422、審計；成功後刪除本次測試 DB，未改正式資料。
- 正式 http://localhost 真實管理員登入／auth/me、GET、PUT 同值保存及登出通過。
  未登入 GET/PUT 401；既有普通帳號 in-process GET 200、PUT 403，設定未改。
- 正式最後取樣 CPU 約 3.35%、RAM 22.93%、GPU 0%、VRAM 2.86%，running/queued 均 0；
  這是當時取樣，非預設值。初次 API venv 無 psutil 回 null，補 /proc 後重新載入及驗證。
- OCR-only 不辨識／人工 fallback 分支、禁止人工 PUT、引擎錯誤與未知量測有回歸測試。
  未新增正式影片作為本輪測試，也未宣稱多支真實影片全分析已驗收。
- 本次後臺／文件 diff 檢查通過；全樹 diff --check 另發現既有 Settings.jsx 第 50 行尾空白，未修改前臺。

### Known issues and risks

- template_trial_v4 已確認候選：Songshan13 2022-07-29 12:58:09～13:58:06；
  Shixian 2021-09-28 10:00:01～10:10:00；Minsheng 2021-09-28 17:00:00～17:10:00。
  可差約 1～2 秒，不辨識中段／不檢查等速；實驗中矛盾候選仍不得強選答案。

- recommended_concurrency 目前 null：缺少工作類型／尖峰資源用量資料，不能以瞬間主機負載捏造建議。
- 前臺已串接；正式登入瀏覽器的人工儲存驗收仍待使用者操作。
- CPU/RAM/GPU 量測來源為當前 API 主機；並行額度是同一 PostgreSQL 的受管理工作總數。
  非排程器手動直接執行的獨立分析腳本不屬於受管理 job。
- 排程壓力及多支真實影片／GPU 記憶體負載尚待驗收；使用者提高上限不代表硬體必然足夠。
- 先前 typecheck 為 236 診斷；本輪未執行或改前臺。既有 torchvision 問題近期健康檢查未重現。
- 影片驗證仍有完整解碼與擷取首尾的第二次順序解碼；本輪解決排程阻塞，未改這項驗證策略。
- 舊 input_required 不會自動重辨識；已封存 songshan14 的 physical-time GET 404 是既有狀態，未修改。
- 3GP 可上傳不保證任意 codec 可瀏覽器播放；SUMO/VISSIM 原生／完整新影片驗收與舊 Run 缺包仍待處理。

### Next ordered tasks

1. 重建隔離 OCR 實驗環境，比較非中國公司引擎與自動定位／前處理；
   台88首尾加入原三片、無時間及遮擋測試，不硬編日期或 ROI，不使用 PP-OCR。
   首尾任一幀成功；台88物理時間修正及相依結果重算另待明確指示。
2. 依使用者選定上限與新影片驗證實際排程並行及兩種時間策略；不擅自補產／重算舊結果。
3. 要提供非 null 建議值時，先補實際工作用量採樣／估算依據，不以任意值填充。
4. 帳號管理清單／新增／停用與操作紀錄 API 仍未實作；本輪只新增系統管理標記與資源權限。
5. 遠端同步另依指示；目前本機與 ai-system1 功能並不完全一致。

### Restrictions for the next session

- 根目錄 AGENTS.md 規則有效；backend-only，禁止 Base44，不自行擴張前臺／後臺範圍。
- 唯一 source /var/www/ssas；資料路徑由 _systeminfo 取得，不新增案例硬編碼。
  保留秘密、資料、備份及歷史未提交修改；不記錄密碼、不重新建立或覆寫既有帳號。
- API 測試沿用 api_client/api_test_runtime、--user 與 runtime 參數；不對正式 API 加身份 bypass。
  live mutation 程式不進 pytest、不自動重試或回復以隱藏失敗。
- current-result、canonical pose、物理 bumper TTC、1.0 m observed-path 規則不變。
- runtime：分析 earth；API 目前 /opt/ssas-api/.venv，127.0.0.1:8000；Nginx /api/、PostgreSQL ssas。
  服務與資料 owner eric:eric，系統配置與秘密保持原保護。
- UI 偏好：精簡、桌面盡量一畫面、手機必要捲動；前臺預覽不是後臺已接入的證據。
