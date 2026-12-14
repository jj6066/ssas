# AI-SSAS current handoff

Read this file and [AGENTS.md](../AGENTS.md); read specialized references only as required there.
Pre-reorganization originals: [AGENTS](archive/controlled-autonomy-before-20261124-141315/AGENTS.md),
[handoff](archive/controlled-autonomy-before-20261124-141315/CODEX_HANDOFF.md). History is not required startup reading.

## Daily record — 2026-12-07（帳號管理後端）

### Status

本日完成帳號清單／停用後端與停用驗證封鎖；未部署，未修改前臺、既有帳號或資料。
11/24完成文件整理、台88診斷與test/隔離重播；以下既有紀錄以原日期為準。
最近部署紀錄為11/23本機Tesseract OCR修正；本日未重新查驗服務狀態。
已部署不等於全流程驗收；舊Run時間與分析結果仍未修正。

### Previous-day carry-over

- 11/24完成受控自主文件整理與隔離重播；OCR端到端、台88錯誤時間及正式追蹤修正仍未結案。

- 11/23 OCR已改入worker並本機部署：Tesseract 5.3.4系統英文模型，
  自動暗底時間列定位、灰階反相放大2倍、PSM6/7；再以日期文字行及原PSM11/12補救。
  使用者排除中國公司OCR，不用PaddlePaddle/PaddleOCR或其包裝模型，取代先前v5選擇。
- 首尾各一媒體秒搜尋，每端任一完整且無矛盾候選即成功；矛盾拒選、缺字不猜補，
  不做中段等速檢查；ROI由影像計算。人工偏好、fallback、時區與來源影格檢查維持。
- 23支影片正式完整影格OCR為46/46正確；20項worker測試及healthcheck通過。
  舊fixture仍有4/5無完整候選，真實新上傳至全分析端到端尚未驗收。
- migration055個人＋地點自動辨識已部署，預設true；新intake保存當時設定，
  false直接人工、true失敗才人工，舊影片不改。migration053物理時間／影片驗證已部署。
- migration054共用排程已部署；分析、intake、校正共用使用者設定上限3，
  recommended_concurrency仍null，缺多影片／GPU尖峰證據。
- SUMO重播／VISSIM輸入包已有下載；舊Run不補產，原生VISSIM未驗收。
  舊聊天代理已移除；聊天／語音走獨立 `/ssasai-line/ssasai/api/*`。

### Today's objective

實作管理員查詢／停用帳號 API；停用撤銷 session、保留 workspace 與資料。
使用者已授權此後端範圍；不含前臺、部署、現有角色調整或同步 ai-system1。

### Completed work

- 12/07新增 GET /api/admin/users、POST /api/admin/users/{user_id}/disable。
- 登入、註冊、OTP、OAuth與有效舊session統一辨識停用；禁止自行恢復。
- 其餘本節為11/24完成事項。

- test/獨立OC-SORT重播已跑完整18,000幀及227,082個detection；詳[test/README](../test/README.md)。

- 兩份原文件已逐位元備份；根規則明確區分範圍內自主完成與範圍外待決策。
- API測試、安全計算完整規則抽至專題文件；runtime／部署要求集中於operations。
- 前端建置指令改為僅在該次前端變更明確獲准後適用，消除與backend-only的衝突。
- 交接保留九標題、未解問題及驗證限制；詳細OCR歷程保存在上述原始交接備份。

### Code/data/service changes

- 12/07修改 backend/ssas_api/main.py；新增 account_admin.py、HTTP CLI及回歸測試。
- 介面與限制見[帳號管理API](account-admin-api.md)；未改schema／服務／前臺或既有資料。
- 以下本日描述為11/24紀錄。

- 本日修改 `AGENTS.md`、本檔；新增 `docs/API_TESTING.md`、
  `docs/SAFETY_CALCULATION_RULES.md`、`docs/OPERATIONS.md` 與原始文件備份。
- 工作樹既有OCR修改與未追蹤試驗檔保持原樣；本日未提交或部署。
- 11/23修改為 `workers/video_intake_worker.py`、`tests/test_video_intake.py`，
  新增實驗CLI及check_production_ocr；原worker備份在
  `deploy/backups/before-ocr-flow-20261123/video_intake_worker.py`。
  當時僅重啟閒置analysis worker；未改API、DB、前臺、Nginx、環境或模型套件。

### Verification evidence

- 12/07帳號管理與system_resources回歸共26 passed（模擬DB）；Starlette棄用警告1項。
- 真實本機DB管理員清單HTTP測試通過；沙箱初次無法讀取服務環境，核准沙箱外後通過。
- 停用未對真實帳號執行，交易／並行行為尚未以真實DB完整驗收；未部署。
- 以下本日描述為11/24證據。

- 隔離重播5項檢查通過；12個缺label影格明示作空幀。frame11706 detection寬228px，
  原始OC-SORT框寬841px，未經主流程後處理已失真；對照片及CSV保存在test/results/。

- 本日：備份內容比對、專題規則完整性、Markdown相對連結、九標題與diff空白檢查。
  文件整理未重跑業務測試，也未重新驗證部署。
- 11/23：`tests/test_video_intake.py` 20 passed、`workers/analysis_healthcheck.py`通過。
  當時沙箱內HTTP測試卡住；沙箱外通過，卡住程序已結束。
- `tests/ocr_experiment/thb168_production_trial_v3/results.json`：23/23影片、46/46首尾
  與目視核對初始試驗相同；同目錄review.html與legacy_comparison.json保留證據。
  前兩版trial／_v2有漏讀，不列為通過；舊fixture僅Songshan首幀讀對。
- 試驗尾幀使用OpenCV metadata；正式validate_video仍完整解碼及原首尾取樣。
  OCR影格驗證不能替代正式上傳、排程與全分析生命周期驗收。

### Known issues and risks

- 台88最新Run f6db5465有8,747輸入ID、15,160跳躍切分；後處理單幀去重可造成ID互換，
  已以固定raw ID的合成案例重現。正式模型為26m而非使用者測試的26x。
  詳[追蹤診斷](tracking-diagnosis-2026-11-24.md)；已追加隔離重播，正式修正仍未授權。

- 台88線0K+900 Run `fd3e0535-58e4-45a8-9d57-50a9db58a6de`：
  人工保存2026-11-23 00:17:40.025至11/24 00:41:46.007 +08，
  影片實測11/23 12:17:39至12:41:47，時間尺度約放大60.68倍；
  250條有效軌跡RUN時間為零、速度NULL、前臺Number(null)顯示0。未修正或重算。
- 暗底清楚時間列成功不代表其他字型、模糊或遮擋皆成功；影像時鐘為秒級，邊界近似。
  舊input_required不自動重辨識；已保存／分析影片不自動重算。
- 多影片排程／GPU尖峰、完整新影片生命周期、八安全指標人工QA仍未全面驗收。
- 3GP白名單不保證所有codec可瀏覽器播放；SUMO／VISSIM舊Run缺包與原生驗證未完成。
- 帳號管理API已實作未部署／前臺未接入；操作紀錄查詢API仍未完成。
  本機與ai-system1功能不完全一致，遠端未部署；未查驗／調整唯一管理員資料。
  前端typecheck曾有236項既有問題，本日未建置或測試前端。

### Next ordered tasks

- 帳號管理待指定：部署及前臺接入；真實DB停用驗收需指定可停用測試帳號。

1. 隔離baseline已完成：優先定位原始OC-SORT框失真及跨車配對；正式修正另行指示。
2. 新上傳驗收需確認自動辨識至全分析；舊台88資料修正須另行指示，若獲准須重算
   所有依賴物理時間的速度／安全／報表，不能只改顯示值。
3. OCR其他樣式失敗先收集證據與獨立實驗；流程變更依AGENTS取得指定授權。
4. 待指定：人工模式／並行3真實多影片驗收、尖峰用量與推薦並行數、
   帳號管理／操作紀錄、遠端同步及SUMO／VISSIM未驗收項目。

### Restrictions for the next session

共通限制與按需必讀索引見AGENTS；本次文件整理未放寬任何計算或資料保護規則。
先前OCR流程授權不延伸至既有Run修正、重辨識或重算；禁止恢復Paddle方案。
部署與runtime位置見 [OPERATIONS.md](OPERATIONS.md)，動作前查驗現況。
