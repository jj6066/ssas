# AI-SSAS current handoff

只需完整閱讀本檔及根目錄 AGENTS.md；歷史封存不必每次讀取。
本檔保留目前狀態與待辦，後續更新取代過時內容，不再無限累積每日全文。
歷史全文：[2026-11-16 換檔前筆記](archive/CODEX_HANDOFF.before-2026-11-16.md)（13,495 行，原樣保存）。
需要追溯時先用 `rg -n '^## |關鍵字' docs/archive/CODEX_HANDOFF.before-2026-11-16.md`，再讀相關段落。
歷史記錄含已被後續取代的設計、部署狀態及一次性授權，不可直接視為現行規則。

## Daily record — 2026-11-16（首尾 OCR 修正；保留人工輸入 fallback）

### Status

帳號管理尚待具體後臺變更授權：現有登入接受 EmailStr，public_user 固定 role=user，
沒有系統管理員標記或帳號管理 API。使用者改用 Email 並要求不改程式；已建立 admin@carboom.tw（active、role=user），
僅是現有登入帳號，未賦予尚未實作的系統管理權限；不記錄密碼。

11/16 使用者明確授權「先做頁面」：系統設定 UI 已完成並建置至本機，僅前臺預覽。
工作數與 OCR 策略可試填但不可儲存；監測、帳號管理與操作紀錄未接後臺，不使用假資料。

本機 wenzao1 已載入 11/13 影片驗證／OCR 物理時間後臺，11/16 上傳白屏修復與前臺整合已建置。
Nginx 資產一致性曾驗證通過；尚未完成登入後真實影片的端到端驗收。
ai-system1 未同步此次物理時間後臺／前臺，也未同步 11/12 本機匯出入口修正。
11/16 使用者明確授權只辨識首尾、不辨識中間、不檢查等速；OCR 修正已實測並由本機 worker 載入。

### Previous-day carry-over

- 11/04 兩端已有 SUMO 附加路網／重播及 VISSIM 輸入包下載；舊 Run 不自動補產。
  VISSIM 狀態為 prepared_not_native_validated，未完成原生模型、精確重播及版本相容性驗收。
- SSAS 舊 /api/chat、/api/transcribe 代理已移除；聊天／語音直連獨立
  /ssasai-line/ssasai/api/*，不恢復後臺代理。
- 11/05 遠端 API 改為 eric:eric，解決 SUMO 目錄 700 無法讀取；analysis/calibration
  workers 及現用專案資料同樣使用 eric:eric。秘密和系統配置保留原保護。
- 11/12 兩端部署 .3gp/.3GP 白名單，未新增轉碼；實際使用者影片仍待全流程驗收。
- 11/13 本機 migration 053、影片驗證及 OCR／人工時間流程完成，542 項 pytest 通過。
  合成影片驗證成功，但真實影片全分析、torchvision runtime 與前臺型別問題尚未解決。
- 工作樹有大量歷史未提交修改及新檔，全部保留；不可清理或覆蓋其他工作。

### Today's objective

只修改上傳後起訖物理時間取得：首尾 OCR 成功即確認，任一端不可靠才人工輸入。
使用者接受起訖近似；中間沿用既有內插，不更動追蹤、速度、安全計算或既有成果。

### Completed work

- 工作與資源後臺需求已整理於 docs/system-resources-api.md，補上時間取得方式 enum、
  receipt 策略快照、僅 OCR 的失敗狀態與人工 PUT 拒絕、JSON 範例、權限及聯調清單。
  本輪僅更新文件，4 個 JSON 範例解析通過，未實作／部署 API 或改寫資料。

- 最新要求：刪除系統健康／分析流程分類。帳號管理介面預留僅 is_system_admin=true 顯示，
  現有 API 尚未提供該欄位，因此目前所有真實帳號均隱藏此分類，不把 Site admin 當系統管理員。
  操作紀錄介面區分「我的操作紀錄／全部使用者」；仍未接 API，未宣稱完成後臺資料隔離。
  lint、瀏覽器一般／管理者 fixture 權限顯示、build 與 Nginx 資產一致性驗證通過。

- 設定頁壓縮留白，刪除頂端長提示與工作資源子說明；時間取得方式直接放在並行上限輸入下方。
  lint、瀏覽器操作、build 與 Nginx 資產一致性檢查通過，桌面截圖內容約 630px 高。

- 依最新要求移除獨立「時間辨識」分類；「時間取得方式」兩個選項移到工作與資源。
  刪除適用範圍、選項附註及辨識行為說明，只保留選擇本身；未改後臺。

- 工作與資源依使用者調整為單一「並行執行上限」，刪除 OCR／完整分析個別上限。
  API 提案見 docs/system-resources-api.md：GET/PUT job-settings、GET resources，尚未實作後臺。

- 系統設定由 placeholder 改為五區：工作與資源、系統健康、分析流程、帳號管理、操作紀錄。
  含單一並行執行上限驗證、建議工作數空態、工作與資源內的兩種時間取得方式；不再提供系統／批次範圍預覽。
  SUMO/VISSIM 僅顯示流程欄位，不提供開關。所有未接入資料明確標示；不呼叫或修改後臺。

- 上傳回 202 + upload_id，必填 X-Upload-Size；背景全片 FFmpeg 解碼驗證後才建立 Project。
  無效影片不建圖卡；核對大小及可選 SHA-256。
- OCR 改為首尾各一媒體秒（FPS 換算、短片不重疊），開頭正向／結尾反向找可靠時間即停止。
  移除中間 OCR 與等速檢查；日期文字框定位、對稱色彩處理，不硬編案例座標。
  優先保留連續筆畫、無完整讀值才二值化；雙模式一致且起訖遞增才 confirmed。
  無可靠時間為 input_required，系統錯誤為 failed，損壞影片為 invalid。
- 人工提交 reference_id、actual_start_at、actual_end_at；重送不重複建基準／分析。
  時間確認且其他條件齊備才由後臺排程；禁止容器／上傳時間替代真實物理時間。
- 11/16 修正 worker 缺大小標頭及結構化 422 當 React child 的白屏。
  前臺輪詢／恢復 receipt、有效才刷新圖卡、展示後臺指定首尾影格；422 保留輸入、
  409 更新 reference 要求重核、提交停用防重複，前臺不另行 POST analysis。
- 舊筆記完整封存，本檔改為目前狀態摘要；AGENTS.md 改為只讀目前交接、歷史按需查閱。

### Code/data/service changes

- 本輪僅修改 frontend/src/pages/Settings.jsx，新增前臺測試入口與 tests/frontend_settings.mjs。
  本機前臺已建置，備份 deploy/backups/before-settings-ui-20261116-150435；沒有後臺／DB／服務修改。

- 本次修改 workers/video_intake_worker.py 及 publish_basis 的 OCR evidence method 標記，
  增補 tests/test_video_intake.py、tests/check_video_clock.py、測試說明與 API 契約。
  兩個 boundary anchors 沿用既有內插；evidence 留真實來源影格與近似標記。
  未改前臺、schema、認證、服務設定或既有 DB 成果；舊 input_required 不自動重試。
  原程式備份 deploy/backups/before-endpoint-ocr-20261116-134840。
- 11/13：migrations/053_video_intake.sql 已套用，新增 core.video_intake、
  backend/ssas_api/video_intake.py、workers/video_intake_worker.py；修改 API、排程及 pipeline。
  原 analysis worker 消費新工作，以 session advisory lock 去重並支援中斷接續。
  本機安裝 tesseract-ocr 及 4 個依賴，只重載 API／analysis worker。
- 11/16：SiteProjectsTab、ProjectResult、SiteCalibrationTab、calibrationUpload.worker，
  新增 useVideoUploads、PhysicalTimePanel、physicalTime 與測試；未改後臺／DB／服務。
- 本機資產：index-DsP24RtE.js、index-DdA0blml.css、calibrationUpload.worker-JL3rb2lw.js。
- 保留備份：deploy/backups/20261113-before-video-intake、
  deploy/backups/frontend-physical-time-20261113-180429；其餘備份位置見封存。
- 合成 Site「API intake verification 20261113」保留 4 receipts（1 invalid、3 confirmed）；
  無正式校正、未跑完整分析，不是正式交通成果。目標識別須查權威資料，不作程式預設值。

### Verification evidence

- 11/16 透過既有本機 HTTP 註冊建立 admin@carboom.tw，註冊 201、登入與 auth/me 200、
  登出 204；帳號 active、role=user，既有流程建立個人工作區。未修改應用程式／schema／服務。
  手動測試 tests/api_account_registration.py，密碼僅 getpass 隱藏輸入，不儲存、不輸出。

- 時間選項整併：lint、瀏覽器測試與 build 通過；確認沒有時間辨識導覽、僅兩個 radio，
  選擇／清除與手機寬度正常；Nginx /settings 和建置資產一致。

- 單一並行上限調整：lint、瀏覽器測試與 build 通過；驗證只有一個數字欄位、
  零與小數被拒、正整數有效、舊分類欄位消失；Nginx /settings 與資產等於新 dist。

- 系統設定：lint/build 通過；Playwright 驗證分類、上限驗證、OCR 選擇、清除、禁用儲存、
  健康空態與手機寬度，零 pageerror／修改請求；已檢視桌面與手機截圖。
  typecheck 仍為 236 診斷，Settings.jsx 無診斷。HTTP /settings 與入口資產逐位元等於新 dist。

- 11/13 全套 pytest 542 passed，PYTHONPATH 須包含專案根、backend、aerialdata、workers。
  合成 HTTP 測試涵蓋 invalid、不可靠時間、首尾 JPEG、409／422、人工冪等、真實 OCR。
  正式新路由未登入皆 401；health/providers 200，退休 AI 路由 404。
- 11/16 lint/build 通過；時區／狀態／校正 17 項及 worker／時區 5 項通過（有重疊）。
  tests/frontend_video_intake.mjs 用實際 React 元件與模擬 API 驗證流程，pageerror=0、
  額外 analysis POST=0；Nginx 入口與新資產逐位元等於 dist。
- 本輪全套 545 passed；analysis_healthcheck 通過（先前 torchvision::nms 錯誤此次未重現）。
- 實際 songshan13、songshan14 全片解碼各 13,443 幀，只擷取首尾 8／16 幀供 OCR；
  兩片均確認 2022-07-29 12:58:08 至 13:58:07 +08:00，與視覺核對值一致。
  結尾讀到 frame 13441／13440，保留近似標記；沒有用中間時間或容器日期補值。
- 無時鐘合成片 input_required；測試包含缺端點、倒序、引擎錯誤、略過不可讀影格及不讀中間。
- 初版二值化曾把 songshan14 的 58 分誤成 56，已改連續筆畫優先並以人工核對起訖重測兩片。
  check_video_clock.py 的 confirmed 必須提供 --expected-start-at/--expected-end-at，避免僅狀態通過。
- api_video_physical_time.py 正式未登入邊界通過，但松山唯讀清單後的 physical-time GET 404：
  DB 證實該 songshan14 Project 已 archived；不隱藏失敗、不改封存／權限或既有測試。
- sudo -n restart 因需要密碼未執行；改以同帳號 eric 對舊 worker PID 3642 發 SIGTERM，
  由既有 Restart=always 自動重啟；新 PID 46340，active/running、eric、ExecMainStatus=0，無啟動錯誤。
  啟動前無執行中／待執行 job，舊失敗可自動恢復數為零。

### Known issues and risks

- 本次修正的新上傳可用首尾 OCR；既有 input_required 不會因部署自動重新辨識。
- 舊 runtime 問題本輪健康檢查未重現，但仍不代表完整影片分析已驗收。
- typecheck 最新記錄為 236 診斷；Button/Dialog JSX props 推導也影響新增呼叫，
  不能全部宣稱是未變動的舊問題，不可停用或弱化檢查。
- 瀏覽器上傳驗證使用模擬 API；真實影片 OCR／人工／校正就緒後排程仍待端到端驗收。
- 完整解碼與 OCR 佔用現有 worker，未做長片負載測試；失敗 receipt 沒有自動重試／重辨識 API。
- 3GP 容器接受不保證內部 codec 可由瀏覽器播放；遇問題先檢查實際檔案。
- SUMO/VISSIM 完整新影片驗收、舊 Run 缺包、VISSIM 原生相容性仍待處理；不擅自補產。

### Next ordered tasks

- 帳號管理具體後臺提案待確認：iam.app_user 增加唯一 username 與系統管理員旗標、
  登入同時支援 username/email、auth/me 回 is_system_admin；新增帳號清單／建立／更新 API，
  全部強制系統管理員權限；audit 列表普通帳號強制 actor_user_id=本人，管理員可查全部。
  預設管理員只建立一次、不覆寫既有帳號，密碼沿用現有 Argon2 雜湊且不放程式／日誌。
  需 migration、API 部署與帳號初始化；驗證登入相容、401/403、越權查閱、停用與紀錄範圍。

- 工作與資源後臺格式已提出（docs/system-resources-api.md）；需確認系統級權限、
  各背景工作共用額度、持久設定與採樣實作範圍後，再依使用者指示接入。

- 系統設定下一階段先確認 UI；監測／建議工作數、帳號管理、操作紀錄、設定持久化與
  每工作 OCR 策略需要具體後臺契約與授權，本輪沒有實作。

1. 新上傳驗收首尾 OCR／人工時間、重新開頁恢復及校正後排程；既有封存 Project 不改寫。
2. 若有問題，保留實際 HTTP／Run／Artifact 證據先診斷；具體後臺變更遵循授權規則。
3. 在相應授權範圍處理 torchvision runtime 與共有 UI 型別，然後驗收完整分析及匯出。
4. 遠端同步另依使用者指示，不自動部署；不要把本機完成寫成兩端同步。

### Restrictions for the next session

- 使用者最新 UI 偏好：所有頁面除必要情況外盡量一個畫面呈現，避免冗長說明與過多留白；
  桌面優先單頁，手機保留必要捲動，不裁切內容。回覆簡短。

- 完整規則見根目錄 AGENTS.md：僅本機 SSAS stack，禁止 Base44；預設 backend-only。
  先前前臺授權限指定任務，不代表永久解除限制；後臺範圍不得自行擴張。
- 只使用 /var/www/ssas；資料根目錄由 DB _systeminfo 決定，不新增案例硬編碼。
  保留 .env、資料、備份及未提交修改，不記錄秘密。
- API 測試沿用 tests/api_client.py、tests/api_test_runtime.py，以 --user、--sitename
  和明確參數指定目標；一般開發帳號執行，只在 in-process app override 身份，保留 membership。
- 長任務走 durable queue；不在 HTTP 執行長分析。安全／交通成果維持單一 current result，
  相容 version=1；canonical pose、物理 bumper TTC、1.0 m observed-path 規則依 AGENTS.md。
- 正式鳥瞰圖是照片投影，SUMO 是附加成果，不以語義圖替換正式校正底圖。
- runtime：分析 Python /home/eric/anaconda3/envs/earth/bin/python；API 127.0.0.1:8000，
  Nginx /api/ 代理，PostgreSQL ssas，SUMO /usr/share/sumo。API Python 路徑有歷史差異，
  部署前唯讀檢查有效 unit，不照抄舊配置；現用服務／資料 owner 須為 eric:eric。
- API 契約見 [video-physical-time-api.md](video-physical-time-api.md)；
  可執行測試用法見 [tests/README.md](../tests/README.md)，細部歷史僅按任務查封存。
