# AI-SSAS current handoff

Read [AGENTS.md](../AGENTS.md); read specialized references only as required there.
前一份後端交接完整保存在[12/07後端紀錄](archive/account-admin-backend-before-frontend-20261207/CODEX_HANDOFF.md)。

## Daily record — 2026-12-10（登入連線池修復已部署）

### Status

12/10依使用者要求改用既有YOLO26m，沿用OC12套件OSNet與關聯方法完成全片重跑。
輸出test/results/oc12-yolo26-reproduced-20261210；最後接受配對20.2秒，抽查未見明顯換人。
12/10另依使用者指示新增test/tarj.py：影片→YOLO→OC-SORT→像素verify，獨立本機輸出。
不做物理校正、不接正式DB；已補YOLO26明確NMS，8項檢查及kao1完整611幀重跑通過。
12/10使用者明確同意修復登入500與重啟API；11:09:53已重啟，服務active/running。
原因：06:06 PostgreSQL重啟後，API保留失效連線；08:35登入在交易開始前拋AdminShutdown。
已加取用前檢查，發現失效時同步清查其他閒置連線；不重送HTTP或應用交易。
以下12/07部署資訊為前次完成紀錄；正式使用者瀏覽器重新登入仍待驗收。
帳號管理前後端與NMS環境隔離已於2026-12-07 23:27（Asia/Taipei）部署至wenzao1。
正式OpenAPI已含兩支路由，Nginx首頁與新dist一致；API及worker重啟後均active，health 200。
只讀確認唯一系統管理員為admin@carboom.tw（active）；正式帳號、角色與資料均未修改。
已定位NMS失敗為使用者目錄Torch覆蓋Conda版本；環境隔離後健康檢查與CPU/GPU NMS通過。
使用者完成sudo部署；備份：deploy/backups/account-management-20261207-232725。

### Previous-day carry-over

- 12/07帳號管理與NMS隔離已部署，正式登入後UI驗收未完成；未改正式帳號與角色。
- 12/07前一輪完成帳號清單／停用API與登入、註冊、OTP、OAuth、舊session封鎖；未部署。
- 11/24完成受控自主文件整理、台88診斷與test/獨立OC-SORT重播；18,000幀、227,082 detections。 frame11706原始框失真，正式追蹤修正未授權；[追蹤診斷](tracking-diagnosis-2026-11-24.md)。
- 11/23已部署本機Tesseract 5.3.4英文OCR，排除Paddle系；首尾各一秒、完整無矛盾即成功。 23支影片46/46邊界辨識正確、20項worker測試通過；舊fixture仍4/5無完整候選。 正式新上傳到全分析尚未端到端驗收；OCR影格成功不等同流程驗收。
- migration053物理時間／影片驗證、054共用排程、055個人與地點自動辨識已部署。 自動辨識預設true，新intake保存設定，舊影片不改；共用上限3，推薦並行數仍null。
- SUMO重播／VISSIM輸入包可下載；舊Run不補產、原生VISSIM未驗收。
- 舊聊天代理已移除，聊天／語音走獨立 `/ssasai-line/ssasai/api/*`。

### Today's objective

最新指示：自行選一車追蹤，選灰色掀背車V25；新增track_selected_vehicle_osnet.py，舊程式保留。
輸出/home/eric/kao1-v25-single-20261210；611幀解碼通過，但最遲31.6秒錯接小貨車，身份驗收失敗。
[方法與證據](../test/KAO1_ALL_OSNET.md)；P38單目標197幀接受至20.2秒，結果/home/eric/kao1-p38-single-20261210保留。
舊基準：[全車檢查](../test/KAO1_ALL_VEHICLE_AUDIT.md)；[民生南路接續](../test/MINSHENG_COMPARISON_HANDOFF.md)。

### Completed work

- kao1全車檢查：新增test/audit_vehicle_tracks.py；210條ID中114條缺測，共236段。 20,793筆逐幀車輛偵測有4,672筆無最終ID；V10/OC18在0→1.8秒已換接另一機車。
  產出611幀H.264全歷史觀測軌跡影片、27張對照表；全片解碼與統計交叉檢查通過。

- 依使用者回報修正顯示截線：test/render_target.py保留全部觀測軌跡，取消80點截尾及
  EXPIRED清線；另產OC12_tracking_full_trail.mp4，跨缺測連線註明僅示意，不改追蹤JSON。
  全片解碼通過，18.6秒接回及25.3秒停止後畫面確認歷史線保留。
- 新增test/yolo26_cache.py偵測轉接；其餘沿用原套件裁切、NMS、特徵與關聯。
  原始影片與套件SHA256相同；YOLOv10重跑依使用者指示停止，未產生追蹤結論。
  YOLO26輸出已更正影片標題、完整解碼611幀；README補充環境與使用限制。
- 12/10依使用者指示原樣複製OC12_reproducible/track_target.py至test/track_target.py。
  附帶多尺度快取重播611幀：5.9秒重新配對、最後配對19.4秒；未接正式追蹤。
- 使用者授權OC12首次出現作種子、特徵遮擋續追；新增test/target_reid.py與OSNet獨立實驗。
  只讀既有detections，固定seed、多幀確認、像素軌跡與LOST；未接正式系統。
- 新增tarj.py與check_tarj.py；原始／整理後ID、CSV、SQLite及標註MP4均保留。
- 修正tarj的YOLO26 end-to-end略過一般IoU NMS：OC-SORT前明確執行0.45去重，
  car/bus/truck同組，機車與其他類別分開；保留nms_audit；預設影片改為H.264。
- 12/10完成連線取用前健康檢查與整池失效恢復，API已重啟；以下為12/07完成工作。
- 既有GET /api/admin/users支援搜尋、狀態、分頁及workspace角色，不回傳密碼。
- 既有POST /api/admin/users/{user_id}/disable同交易撤銷session、停用並寫稽核。
  禁止停用自己／系統管理員；重複停用成功；登入、註冊、OTP、OAuth不能解禁。
- 新增AccountManagement：清單、搜尋、狀態篩選、分頁、確認框與已停用按鈕狀態。
- 共用API錯誤處理通知AuthProvider清除身份與query cache；受保護頁返回登入並提示。
  登入／註冊維持當頁顯示訊息；普通401／403不誤判；下載／影像匯出亦涵蓋。
- 正式DB只讀驗證只有指定管理員，未改角色或新增唯一管理員資料庫約束。
- NMS修復：worker使用PYTHONNOUSERSITE=1，載入Conda torch2.13.0+cu130／torchvision0.28.0+cu130。
  原本誤載~/.local的torch2.14.0+cu130；無須重裝套件，已用實際worker環境驗證。

### Code/data/service changes

- 新增track_selected_vehicle_osnet.py；V25全片解碼及P38對照611幀配對一致性通過，舊程式雜湊未變。
- 12/10：main.py新增check_database_connection與pool check callback；不改既有池大小／逾時。
- 新增tests/api_login_pool_recovery.py：獨立DB、實際終止測試池連線、真實登入HTTP。
- 僅重啟ssas-api.service；未改正式資料與schema。以下保留12/07變更清單。
- 原有未提交後端：main.py、account_admin.py、tests/api_account_admin.py、test_account_admin.py。
- 本輪前臺：Settings、AccountManagement、api/client、AuthContext、Login、accountDisabled；
  SUMO／VISSIM下載與pngExport只增加同一停用錯誤處理。
- 新增tests/account_disabled_client.mjs與check_account_admin_integration.py。
- 新增deploy/deploy-account-management.sh、systemd/30-ssas-python-isolation.conf、
  workers/check_service_python_isolation.py；更新worker服務範本與OPERATIONS。
- 更新[帳號管理API與驗證](account-admin-api.md)及本交接；既有後端工作保留。
- 正式dist已發布、API／worker已重啟並套用隔離；DB schema、帳號、角色與ai-system1未改。

### Verification evidence

- 新OSNet：6項關聯檢查及全片611幀解碼通過；978個人／車片段ID，492條不足6筆、382條有缺測。
  P15在1.8秒未換車但3.7秒後失追；有效驗證為結果目錄validation-person，首版validation零重疊映射無效。
- 使用者後續指定MAX-3796（與OC191不同），3.8秒車牌及白帽深綠衣騎士目視確認。
  用該幀原OC115騎士偵測框初始化，同一run與YOLO26/OSNet快取，未改門檻。
  169幀接受含初始化／重接；最後20.9秒配對，21秒後失追、26秒停止關聯。
  影片/home/eric/kao1-max3796-tracking.mp4，611幀H.264完整解碼通過。
  證據test/results/kao1-max3796-20261210（summary、CSV、JSON、review.jpg）；
  抽查3.8/6/10/14/18/20/20.5/20.9秒未見明顯換車，遠景車牌不可讀，非逐幀真值。
- OC191：指定kao1-verified-iou.mp4與原IoU輸出SHA256一致；原ID首次出現第38幀。
  沿用test/track_target.py的run與既有YOLO26/OSNet多尺度快取，僅傳入來源seed。
  appearance只初始化38幀，39起未再接受配對、89起EXPIRED；不是成功追蹤。
  證據test/results/kao1-oc191-yolo26-20261210；影片/home/eric/kao1-oc191-tracking.mp4。
  H.264/yuv420p、611幀完整解碼通過；render_target僅參數化標籤／初始化說明。
  未改關聯演算法或門檻；motion對照有輸出JSON，但未驗收實體身份。
- YOLO26全片重新推論：21,709筆多尺度候選，193幀接受配對；18.5秒預測、
  18.6秒接回，最後接受20.2秒，25.3秒停止；原版185幀／19.4秒／24.5秒。
  證據：test/results/oc12-yolo26-reproduced-20261210的comparison.json、environment.json、
  tracks/appearance.json、OC12_tracking_result.mp4與far-review.jpg。
  抽查0.9、5.4、5.8、5.9、6.6、17、18、18.5、18.6、19、19.4、19.8、20、20.2、25.3秒；
  未見明顯身分跳換，但未建立逐幀真值，20.2秒是程式配對終點，不代表正式正確率。
  遠景腳本stdout繼承YOLOv10名稱；轉接器已修正最終NPZ旁JSON與影片為YOLO26。
  未改正式模型、API、worker、DB或前臺；實驗仍保留案例專用seed／10FPS，不是通用引擎。
- track_target.py來源與副本cmp一致；重播保存於/tmp/ssas-oc12-copy-replay-20261210。
  motion.json完全一致；appearance.json僅一筆candidate_margin差0.00001，
  全部框、配對索引與狀態一致；本輪未重新推論或逐幀人工驗收。
- 最新固定種子＋HSV分區顏色／框比例＋有限鄰近搜尋：test/target_reid_fixed.json。
  test/results/kao1-oc12-fixed-20261210全片611幀；0–39觀測、40–610失追，未重接。
  不再更新特徵、不隨失追擴大搜尋；未成功找回目標。10項關聯與8項tarj檢查通過。
  檢視片/home/eric/kao1-oc12-fixed.mp4；只改test與文件，未動正式系統。
- OC12特徵續追：5項關聯回歸與8項tarj測試通過；611幀輸出於
  test/results/kao1-oc12-reid-trail-20261210；123觀測／488失追，最後16.3秒。
  使用者後續指出約5秒後接錯；上述16.3秒只是程式配對終點，非正確追蹤證據。
- tarj：5項像素verify測試通過；YOLO26m/CUDA實片80幀，51片段、2續接、45保留ID。
  證據：test/results/tarj-smoke-20261210；未執行整支影片，沒有物理速度驗收。
- 使用者指定/home/eric/Downloads/SSM/kao1.mp4已全片執行：61.1秒、10FPS、611幀，
  42,108 detections、609片段、24續接、253保留ID；輸出test/results/kao1-tarj-20261210。
  標註MP4完整解碼611幀、逐幀最終ID無重複，中間影格已目視；未做逐車身份正確率驗收。
- 使用者回報kao1標註片無法播放：原verified.mp4為OpenCV mp4v/MPEG-4 Part 2。
  已保留原檔並轉出同目錄verified-h264.mp4（H.264/yuv420p/faststart），611幀、61.1秒，
  FFmpeg完整解碼通過；後續IoU修正已將tarj.py預設改為H.264，保留mp4v中間檔。
- IoU修正證據test/results/kao1-tarj-iou-20261210：611幀、42,108原始框，
  抑制8,372、保留33,736，474片段、19續接、210最終ID；8項回歸及全幀NMS條件、
  稽核筆數、ID唯一性、H.264完整解碼通過；未宣稱重疊框必然是同一實體。
- 12/10：正式API Python執行隔離HTTP測試通過；整池10條失效後單次登入200，
  login_attempt/session各一筆，me/logout、錯誤密碼401、停用403皆通過。
- 執行：`/opt/ssas-api/.venv/bin/python tests/api_login_pool_recovery.py --run --user <fixture-email>`。
- 帳號回歸14 passed；實際worker環境analysis_healthcheck及CPU/CUDA NMS通過。
- 重啟後health=200、OpenAPI與匿名權限檢查通過，本機管理員唯讀HTTP清單通過；
  兩個API子程序啟動完成，部署後檢查紀錄無新例外；git diff --check通過。
- 修正前500、僅逐條檢查時PoolTimeout的失敗DB保留：
  `ssas_login_test_01a7b7a39e9d47f09e178b0298938c74`、
  `ssas_login_test_77ec40c84b334596a3e65997fd06eade`、
  `ssas_login_test_01734b4dbf7542ca9589a82e2ba22240`；最終通過的測試DB已清除。
- 以下為12/07驗證紀錄，不代表12/10重新執行。
- 本機部署：26項回歸及analysis_healthcheck通過；沙箱測試停滯中止後沙箱外通過。
- sudo非互動重啟需密碼而失敗；改用既有systemd使用者授權成功重啟，PID 135457。
- 部署HTTP health=200、OpenAPI含兩支新路由、未登入兩路由=401；本機管理員清單通過。
- 驗證CLI初次以ApiClient讀/openapi.json受路徑限制，修正讀取方式後通過。
- 帳號、system_resources、video_intake回歸46 passed；Node停用處理2 passed。
- 獨立PostgreSQL＋HTTP驗證權限、搜尋／分頁、稽核失敗回滾、並行重複停用、session失效、
  登入／註冊／OTP封鎖、過期401，以及非空workspace／影片／專案／Run／artifact保持不變。
- fixture擴充曾因camera.name缺值失敗；修正後通過。失敗測試DB名稱及保留原因見API文件。
- 正式DB只讀HTTP管理員清單200、一般使用者403；沒有正式停用測試。
- 獨立UI模擬23筆帳號：分頁、Email搜尋、停用確認與成功狀態、篩選／空結果皆已操作。
  [畫面證據](evidence/account-admin-20261207/ui-fixture.png)是模擬帳號，非正式登入驗收。
- lint與staging build通過；typecheck修改前後236項，除行號外一致，無新增診斷。
- 原始環境healthcheck失敗；隔離後實際worker環境完整healthcheck與CPU/CUDA NMS通過。
- 部署腳本bash語法及已安裝systemd單元驗證通過；部署前查無running／queued工作。

### Known issues and risks

- OC12舊版約5秒後接錯（使用者指出）；首版22.2秒誤接保留於kao1-oc12-reid-20261210。
  已修長遮擋後預測退回舊位置，但全程身份仍未驗收；模型為通用行人ReID。

- 堤顶17k+790唯讀診斷：2228連續164筆、RUN 42.156m/7.850s=19.33km/h，無STOP。
  原片首末時鐘約8秒，縱向實際距離仍未獨立量測；不得直接按車道寬度倍乘速度。
- tarj為影像verify改編，非正式公尺verify；像素距離受透視影響，不能解讀為km/h。
- kao1 OC12／OC16專查：主要為person框，verify因not_motor_vehicle排除；第0幀在不同機車。
  OC12 frame53→76中斷，抽查重現接到另一騎士，166/167還變成motorcycle類別；未修ID。
  保存指派檢視片：test/results/kao1-tarj-iou-20261210/oc12-oc16-review；
  家目錄kao1-oc12-oc16-review.mp4，211幀H.264，未補造缺測／未重跑模型。
- 12/10修正涵蓋取用前已失效連線；交易中斷線或DB持續不可用仍可能失敗，不自動重播交易。
- 帳號管理已部署；瀏覽器仍在登入頁，正式登入後UI端到端待驗收。OAuth callback停用仍直接回JSON。
  尚無恢復帳號API；無閒置頁面主動推播，下一次API請求才得知停用。
- 帳號停用不取消已排程／執行中分析，也不強制終止已通過認證的進行中HTTP請求。
- 正式worker已套用隔離，--require-active健康檢查及CPU/CUDA NMS均通過；未改套件或演算法。
- 台88最新Run f6db5465：8,747輸入ID、15,160跳躍切分；單幀去重造成ID互換已重現。
  正式模型26m，測試26x；原始OC-SORT框失真及跨車配對仍待定位／授權正式修正。
- 台88 0K+900 Run fd3e0535-58e4-45a8-9d57-50a9db58a6de人工時間尺度約放大60.68倍；
  250條有效軌跡RUN時間零、速度NULL，前臺Number(null)顯示0，未修正或重算。
- OCR其他樣式／遮擋未全面驗收；舊input_required不自動辨識、既有分析不自動重算。
- 多影片／GPU尖峰、八安全指標人工QA、新影片完整生命周期尚未全面驗收。
- 3GP白名單不保證所有codec可播；舊Run缺模擬包、原生VISSIM未驗收。
- 操作紀錄查詢API仍未完成；本機與ai-system1功能不同，遠端未同步。

### Next ordered tasks

- V25最遲31.6秒錯接、後續換車，首次錯接待定位；P38已完成，多目標重複建軌問題仍未修正。
- kao1本輪產出已移至/home/eric/kao1-all-vehicle-audit-20261210；禁止再輸出於/var/www。
  新OSNet產出/home/eric/kao1-all-osnet-20261210；僅授權獨立新版本，不改正式系統。
- 已授權test/OC12實驗：繼續診斷遠處小框與遮擋後失追；正式人工選取UI尚未實作。

1. 12/10登入連線池修正已部署；請使用者驗收瀏覽器登入，未代用其密碼登入正式帳號。
2. 管理員登入後驗收正式清單與確認框；真實停用僅對另行指定的測試帳號執行。
3. 若要永久強制唯一管理員，另行決定DB約束／管理政策；目前已驗證唯一旗標符合指定。
4. 追蹤框失真、舊台88時間修正與重算、OCR全流程／多影片驗收仍需各自指定範圍。
5. 操作紀錄、遠端同步、原生VISSIM驗收等不屬本次帳號管理範圍。

### Restrictions for the next session

共通限制見AGENTS；最新為kao1另建OSNet多目標程式，保留舊程式，輸出/home/eric；未授權部署。
另已授權test/獨立YOLO、OC-SORT、像素verify程式；不授權正式校正／速度改寫或重算。
正式資料與workspace共用結構保留；不新增管理員升級／帳號新增／共用編輯介面。
不恢復Paddle或舊聊天代理；舊Run修正、重新辨識及重算另行指示。
