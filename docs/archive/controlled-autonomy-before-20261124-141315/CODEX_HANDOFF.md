# AI-SSAS current handoff

完整讀本檔與根目錄 AGENTS.md；歷史只按需查找。
前次交接：[OCR部署前](archive/CODEX_HANDOFF.before-ocr-deployment-2026-11-23.md)。
舊長篇：[2026-11-16前](archive/CODEX_HANDOFF.before-2026-11-16.md)。

## Daily record — 2026-11-23（Tesseract OCR 流程修正已本機部署）

### Status

使用者已指示將通過影片試驗的 OCR 流程改入正式服務；已完成本機部署。
保留 Tesseract 5.3.4 系統英文模型，不用 PaddlePaddle/PaddleOCR 或其包裝模型。
流程：影像自動找暗底橫向時間列 → 裁切、灰階反相、放大2倍、PSM6/7 →
無結果則 PSM6 日期文字行定位 → 原有 PSM11/12＋文字框前處理補救。
裁切位置／範圍由影像計算，不硬編台88 ROI、日期、影片路徑或 Run。
每端任一幀完整且無矛盾即可成功；維持首尾各一媒體秒搜尋、無中段等速檢查。

### Previous-day carry-over

- 11/17 完成三影片 OCR 實驗，使用者確認候選及任一幀成功規則；當時 v5 尚未整合。
  今日使用者排除中國公司 OCR，此決定取代先前採 v5 的選擇。
- 11/16 本機已部署個人＋地點自動辨識設定（migration055），預設true；
  新 intake 保存當時值，false直接人工，true辨識失敗才人工；舊影片不改。
- 系統資源 API／共用排程（migration054）已部署；並行上限依使用者設定3，
  分析、intake、校正共用額度；recommended_concurrency仍null，缺尖峰用量證據。
- 本機前臺上述設定已依先前個別授權完成；目前仍遵守backend-only。
- 11/13 migration053物理時間／影片驗證已部署。真實新影片完整端到端驗收仍待補。
- 11/04 SUMO重播及VISSIM輸入包已有下載，舊Run不自動補產；原生VISSIM未驗收。
- 舊聊天代理已移除，聊天／語音走獨立 /ssasai-line/ssasai/api/*，不可恢復舊代理。

### Today's objective

修正正式 OCR 文字定位與前處理，驗證23支台88影片並載入worker。
既有台88錯誤物理時間與分析結果的修正／重算不包含在本次流程部署。

### Completed work

- 新增 tests/ocr_experiment/video_timestamp_trial.py，輸入路徑、ROI、取樣、
  模式、縮放、時區皆由CLI提供；--production直接呼叫正式read_clock讀完整影格。
- 指定目錄23支影片：試驗固定ROI版46/46正確，助手逐圖核對；
  正式自動定位版重新跑46/46時間及影格號全部相同、均第一候選成功，約15.28秒。
- 新增通用暗底面板偵測：最暗像素及Otsu暗群分割、取寬形區域；
  再由文字行框定位作補救，無辨識結果時保留原流程。
- 模式產生不同完整時間時拒選；缺字不猜補，人工偏好與fallback策略維持。
- 新OCR evidence增加ocr_pipeline描述，來源影格與原有時間解析／時區檢查維持。

### Code/data/service changes

- 修改 workers/video_intake_worker.py、tests/test_video_intake.py。
- 新增實驗CLI與 check_production_ocr.py；更新實驗README、本交接。
- 備份：deploy/backups/before-ocr-flow-20261123/video_intake_worker.py。
- 部署前active_job_execution=0，無排隊／執行中analysis job與intake。
  向閒置worker PID4359發SIGTERM，正常退出後由systemd重啟。
- 新worker PID92131，2026-11-23 18:51:35 CST啟動，active/running。
- 未改API、DB schema／資料、前臺、Nginx、服務環境、模型套件或遠端。

### Verification evidence

- 20項 tests/test_video_intake.py 通過；包含實際Tesseract無時間、缺秒數拒絕，
  非左上角完整時間成功；候選矛盾拒選、原fallback與人工略過OCR仍通過。
- 沙箱內HTTP測試卡住；沙箱外相同測試20 passed，已結束兩個卡住的測試程序。
- workers/analysis_healthcheck.py 通過；git diff --check通過。
- tests/ocr_experiment/thb168_production_trial_v3/results.json：正式read_clock
  完整影格輸入23/23通過，46/46與目視核對過的初始試驗一致；review.html保留對照。
- 前兩版試驗 thb168_production_trial、_v2 有漏讀，保留失敗證據，不計為最終通過。
- 原五張fixture新舊結果相同：Songshan首幀讀對，其餘四張均無完整候選；
  詳_v3/legacy_comparison.json。這不代表舊三影片已全部解決，仍需不同字型／低品質改進。
- 本輪是實際影片首尾影格OCR與worker單元驗證，未新建正式上傳／全分析工作。
  試驗尾幀來自OpenCV metadata；正式validate_video完整解碼與首尾取樣維持原邏輯。
- systemd確認新PID及啟動時間；API／校正worker未重啟。

### Known issues and risks

- 台88線0K+900 current Run fd3e0535-58e4-45a8-9d57-50a9db58a6de：
  人工保存2026-11-23 00:17:40.025至11/24 00:41:46.007 +08，與影片不符。
  影片實測首尾為11/23 12:17:39至12:41:47；保存時間尺度放大約60.68倍，
  250條有效軌跡RUN時間為零，速度NULL，前臺Number(null)顯示0；本輪未修正或重算。
- 新流程對這批清楚暗底時間列有效，不保證模糊、遮擋或所有其他樣式成功。
- 不做多影格全數通過、不強迫中段等速；影像時鐘精度為秒，邊界可能近似。
- 舊input_required不會自動重辨識；已保存／已分析的影片也不自動重算。
- 前端typecheck此前236項既有問題，本輪未執行前端建置／測試。
- 排程多影片／GPU尖峰實測、完整新影片生命周期、八安全指標人工QA仍未全面驗收。
- 3GP白名單不保證每種codec可瀏覽器播放；SUMO／VISSIM舊Run缺包與原生驗證仍待處理。
- 帳號管理／操作紀錄API尚未完成；本機與ai-system1功能不完全一致。

### Next ordered tasks

1. 使用者新上傳時確認自動辨識到完整流程；若指定修正舊台88時間，再依正確影像時間
   修正與重算所有依賴物理時間的速度／安全／報表，不能只改顯示值。
2. 其他影片OCR失敗按證據續做獨立實驗，不恢復Paddle方案；不要宣稱本批通過等於通用成功。
3. 個人地點人工模式與並行上限3的真實多影片驗收；不擅自補產／重算舊Run。
4. 系統推薦並行數需先取得實際用量；帳號管理／操作紀錄與遠端同步依使用者另行指示。

### Restrictions for the next session

- backend-only，前臺需個別新授權；禁止Base44。唯一source /var/www/ssas。
- 使用者本次授權OCR流程修正，不自動延伸到已完成Run資料修正。
- 案例路徑由_systeminfo或明示CLI取得；不引入案例常數、不覆蓋歷史工作或秘密。
- API測試沿用api_client/api_test_runtime、--user／--sitename，不改部署身份驗證。
- current-result、canonical pose、物理bumper TTC、1.0m observed-path規則不變。
- runtime分析earth；API /opt/ssas-api/.venv、127.0.0.1:8000；Nginx /api/、PostgreSQL ssas。
- 服務／現用資料owner eric:eric；秘密和/etc設定保持原保護，遠端未部署。
