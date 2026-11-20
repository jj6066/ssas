# SSAS 專案程式清冊

盤點日期：2026-10-05。這份清冊涵蓋 `/var/www/ssas` 的現行自有程式來源，不限 10/04 新增內容，也不含 ai-system1 遠端部署。

現行分析程式依本機 API/Worker 服務入口及 `aerialdata/full_analysis.py` 實際啟動的分析子程式判定；被手動重算工具引用的運行空間平均速度模組也列為使用中。未進入這些目前執行路徑的 `aerialdata/` 程式集中列於「目前未使用」表。測試、建置、部署及 migration 另按其用途列出。

## 數量與計算範圍

依檔案逐一盤點，共 **412 個程式碼來源檔**：

| 類別 | 數量 | 範圍 |
|---|---:|---|
| Python | 185 | 分析、API、worker、工具及 Python 測試 |
| 前端 JavaScript/TypeScript | 140 | `frontend/src` 的應用、頁面、元件、hook、library 與前端測試 |
| 前端建置程式 | 4 | Vite、Tailwind、PostCSS、ESLint 設定程式 |
| Shell | 12 | 部署、發布、稽核操作腳本 |
| SQL | 71 | 51 個 migration、18 個部署 SQL、1 個測試 SQL、1 個重設 SQL |

統計包含測試程式與可執行 SQL；不計 JSON/YAML/CSS/HTML 等設定或資料檔、systemd/Nginx 設定、相依套件、`frontend/dist` 建置產物、`deploy/backups` 歷史備份，以及已封存的 Base44 runtime。UI 通用元件依元件名稱說明其用途。

## `aerialdata/`：目前有使用程式碼的 42 個 Python 檔案

| 程式 | 用途 |
|---|---|
| `aerial_replay.py` | 將校正後的車輛軌跡繪製到空照圖並輸出影片。 |
| `track_oc.py` | YOLO + OC-SORT 道路追蹤主程式。 |
| `verify.py` | 驗證車輛軌跡 ID 並寫入軌跡摘要及稽核資料。 |
| `verified_tracking_video.py` | 把驗證後穩定車輛 ID 疊加到原始影片。 |
| `geocord.py` | 產生固定攝影機座標映射及俯視空照道路圖。 |
| `vehicle_pose.py` | 從偵測底部中心推導供安全分析使用的車身姿態。 |
| `physical_time.py` | 依物理時間發布已驗證軌跡。 |
| `physical_kinematics.py` | 計算物理時間軌跡的速度與加速度。 |
| `traffic_analysis.py` | 彙總全片交通運行、速度、旅行時間、延誤及分時分向資料。 |
| `running_space_mean_speed.py` | 供 tests 下手動重算工具呼叫，以物理時間 XY 軌跡計算 RUN/STOP/UNKNOWN 與運行空間平均速度。 |
| `safety_track_qualification.py` | 判斷哪些軌跡符合替代性安全指標分析資格。 |
| `safety_lineage.py` | 驗證安全指標發布所需的物理軌跡來源鏈。 |
| `conflict_geometry.py` | 寫入目前結果中的車身中心觀測衝突點。 |
| `conflict_point.py` | 從觀測軌跡計算衝突點幾何；不計算 TTC。 |
| `conflict_zones.py` | 從合格軌跡辨識重複出現的道路衝突區。 |
| `fhwa_ttc.py` | 以路徑限制車身 OBB 計算 FHWA 風格 TTC。 |
| `fhwa_pet.py` | 在 TTC 預測參考位置計算物理時間 OBB PET。 |
| `fhwa_ppet.py` | 計算穩定車身姿態 OBB 的預測佔用時間差。 |
| `fhwa_drac.py` | 以影片路徑 OBB 計算 DRAC。 |
| `fhwa_mdrac.py` | 以固定感知/反應延遲計算影片路徑 OBB MDRAC。 |
| `video_sgap.py` | 計算同步影片 OBB 邊界間距 SGAP。 |
| `video_tgap.py` | 從影片軌跡 SGAP 計算縱向 TGAP。 |
| `video_br.py` | 從保存的物理速度軌跡計算觀測 BR。 |
| `rebuild_physical_safety.py` | 重建衝突幾何及八項安全指標。 |
| `rebuild_br.py` | 重算目前 BR。 |
| `publish_safety_result.py` | 以執行環境憑證發布一項安全分析結果。 |
| `publish_fhwa_ttc.py` | 取代 PostgreSQL 中目前 FHWA TTC 結果。 |
| `publish_fhwa_pet.py` | 取代目前 FHWA 觀測 OBB PET 結果。 |
| `publish_fhwa_ppet.py` | 取代 PostgreSQL 中目前 FHWA PPET 結果。 |
| `publish_fhwa_drac.py` | 取代目前影片 OBB DRAC 結果。 |
| `publish_fhwa_mdrac.py` | 取代目前影片 OBB MDRAC 結果。 |
| `publish_video_sgap.py` | 取代目前影片 OBB SGAP 結果。 |
| `publish_video_tgap.py` | 取代目前影片縱向 TGAP 結果。 |
| `publish_video_br.py` | 取代目前影片觀測 BR 結果。 |
| `metric_descriptions.py` | 定義各衝突指標的計算說明文字。 |
| `sumotrajectory.py` | 將空照車輛軌跡匯出為 SUMO FCD 與路徑骨架。 |
| `report_artifacts.py` | 產生單次 Run 報告圖表、HTML、Word 與 PDF。 |
| `report_template_20260908.py` | 技術分析草稿報告的版面呈現。 |
| `video_hls.py` | 將 MP4 原子發布為 Nginx HLS VOD。 |
| `video_overlay.py` | 提供影片標籤及軌跡繪圖覆蓋層。 |
| `full_analysis.py` | 上傳後完整分析的單一可續跑入口。 |
| `validate_run_manifest.py` | 驗證 Processing Run manifest。 |

### 使用中檔案內殘留的未使用程式碼

以下檔案有現行程式碼在使用，但同一檔案仍殘留未呼叫或不可達的舊程式碼；列入上表不代表這些區塊也在執行。

| 檔案 | 未使用區塊 | 判定依據 |
|---|---|---|
| `traffic_analysis.py` | `_build_analysis_legacy()` | 專案內只找到定義，沒有呼叫點。 |
| `report_artifacts.py` | `generate_figures()`、`build_html()` 中 `return` 後的 generic-v1 實作 | 現行流程在呼叫新版模板後立即返回，後續區塊不可達。 |

## `aerialdata/`：目前未使用的 48 個 Python 程式

以下程式未被目前 API、Worker 或 `full_analysis.py` 分析執行路徑載入或啟動。

| 程式 | 用途 |
|---|---|
| `app.py` | SQLite 案例分析入口，讀取案例設定並產生道路幾何與空照圖相關資料。 |
| `main.py` | SQLite 案例分析流程入口，依案例設定處理道路幾何與空照圖資料。 |
| `detect.py` | 使用 YOLO 在影片偵測物件。 |
| `track.py` | 使用 YOLO/ByteTrack 追蹤影片中的車輛與行人。 |
| `track_oc1.py` | OC-SORT 追蹤的實驗/相容版本。 |
| `fill_carlist_gaps.py` | 填補已完成軌跡中的短暫內部缺口。 |
| `roads.py` | `geocord` 的相容入口。 |
| `drawroad.py` | `geocord` 的相容空照圖繪製入口。 |
| `drawaerial.py` | 將 carlist 軌跡同步繪製到空照圖影片。 |
| `drawid.py` | 在原始影片標示單一穩定 ID 與軌跡。 |
| `drawids.py` | 在影片標示多個穩定 ID 軌跡。 |
| `kinematics.py` | 計算並稽核 carlist 車輛運動學。 |
| `plot_kinematics.py` | 繪製單一車輛的速度與縱向加速度曲線。 |
| `validate_longitudinal_acceleration.py` | 分層檢查 PostgreSQL 縱向加速度樣本。 |
| `compare_id_kinematics.py` | 比較一個 ID 的運動學與 SUMO 速度/加速度。 |
| `compare_speed_estimators.py` | 比較 Ultralytics SpeedEstimator 與校正道路速度。 |
| `conflicts.py` | 根據安全樣本建立道路區段衝突事件。 |
| `ttc.py` | 以實體保險桿間距計算道路區段 TTC。 |
| `pet.py` | 從 PostgreSQL 軌跡樣本計算觀測 PET。 |
| `ppet.py` | 計算以 PET 參考點為基礎的預測通過時間序列。 |
| `drac.py` | 以實體 bumper SGAP 計算道路區段 DRAC。 |
| `mdrac.py` | 以反應時間計算道路區段 MDRAC。 |
| `sgap.py` | 依實體保險桿間距計算事件 SGAP。 |
| `tgap.py` | 從實體 bumper SGAP 計算道路區段 TGAP。 |
| `br.py` | 從有效速度三元組計算道路區段煞車率 BR。 |
| `rebuild_ttc_conflict.py` | 原位重算目前 TTC 與衝突點結果。 |
| `rebuild_vehicle_pose.py` | 原位重建目前物理運動學安全姿態。 |
| `rebuild_sgap.py` | 重算目前 SGAP。 |
| `rebuild_tgap.py` | 重算目前 TGAP。 |
| `rebuild_drac.py` | 重算目前 DRAC。 |
| `rebuild_mdrac.py` | 重算目前 MDRAC。 |
| `rebuild_pet.py` | 重算目前 PET。 |
| `rebuild_ppet.py` | 重算目前 PPET。 |
| `publish_frame_aware_ttc.py` | 發布依影片實際影格間隔計算的 TTC 描述/QA 資料。 |
| `publish_humanized_metric_descriptions.py` | 發布 TTC、PET、PPET 的可讀計算說明。 |
| `candidate_descriptions.py` | 產生確定性繁體中文衝突候選描述。 |
| `burned_clock.py` | 從影片燒錄時鐘擷取單調遞增時間錨點。 |
| `replaytrajectory.py` | 透過 TraCI moveToXY 重播 SUMO FCD 觀測。 |
| `rendersumovideo.py` | 將 SUMO FCD 軌跡繪製到空照圖影片。 |
| `rendersumonetvideo.py` | 將 SUMO 軌跡繪製到示意路網影片。 |
| `sumo_road_section.py` | 建立 PostgreSQL 道路區段 SUMO 模擬並保存 TraCI 指標。 |
| `postgres_aerialmap.py` | 從 PostgreSQL 校正資料輸出並登記空照底圖。 |
| `postgres_calibration.py` | 將校正與 aerial lookup 資料直接寫入 PostgreSQL。 |
| `render_fhwa_ttc_qa.py` | 產生 FHWA TTC 幾何 QA 圖，不改應用介面。 |
| `myclass.py` | 隨機色彩表及多邊形判斷工具。 |
| `mydb.py` | SQLite 資料表建立及來源資料寫入工具。 |
| `mydraw.py` | 線段、矩形及影格繪圖工具。 |
| `myearth.py` | 方位角、平行線距離與地理中心工具。 |
## `backend/ssas_api/`：16 個 Python 程式

| 程式 | 用途 |
|---|---|
| `__init__.py` | API 套件入口與套件說明。 |
| `main.py` | FastAPI 應用程式、登入、站點/專案及 API 路由註冊。 |
| `config.py` | 從執行環境及受保護設定載入 API 設定。 |
| `security.py` | 密碼雜湊、驗證及一次性密碼工具。 |
| `origin.py` | 在本機 TLS proxy 後執行同源來源檢查。 |
| `emailer.py` | 寄送驗證信及 SMTP 錯誤處理。 |
| `analysis_jobs.py` | 建立專案、校正關聯及耐久分析工作。 |
| `project_calibrations.py` | 依 Project 存取單一相機校正資料。 |
| `run_artifacts.py` | 授權後唯讀存取 Processing Run artifacts。 |
| `traffic_routes.py` | 交通運行幾何設定及交通結果 API。 |
| `surrogate_routes.py` | 替代性安全指標工作區唯讀查詢 API。 |
| `conflict_routes.py` | 道路衝突結果查詢及人工 QA API。 |
| `conflict_point.py` | 衝突點觀測幾何服務，不計算 TTC。 |
| `conflict_description.py` | 產生可重現的衝突描述 QA 行。 |
| `deploy/seed-development-users.py` | 建立本機開發測試帳號。 |
| `deploy/set-local-test-password.py` | 設定本機測試帳號密碼。 |

## `workers/`、工具及服務配套：10 個 Python 程式

| 程式 | 用途 |
|---|---|
| `workers/full_analysis_worker.py` | 從耐久工作佇列領取工作並呼叫完整分析入口。 |
| `workers/calibration_job.py` | 執行 Project 校正轉換工作。 |
| `workers/analysis_healthcheck.py` | 檢查整合後的分析執行環境，不修改資料。 |
| `workers/full_analysis_smoke.py` | 檢查專案建立與權限的回滾式整合流程。 |
| `workers/backfill_project_thumbnails.py` | 補建影片首影格 Artifact，預設 dry-run。 |
| `workers/import_legacy_calibration.py` | 匯入舊 JSON/SQLite/空照圖校正資料。 |
| `scripts/build_demo_video.py` | 將 AI-SSAS 瀏覽器錄影組成附字幕展示影片。 |
| `scripts/build_demo_video_fast.py` | 產生加速版 AI-SSAS 展示影片。 |
| `docs/manuals/build_manuals.py` | 建置專案操作手冊文件。 |
| `ssas_line.py` | 網站與 LINE 共用的客服 API，使用本機 Ollama/RAG 回答。 |

## `tests/`：69 個 Python 測試/測試工具

| 程式 | 用途 |
|---|---|
| `api_client.py` | 手動前端風格 API 測試共用 HTTP client。 |
| `api_test_runtime.py` | 僅在本機 API 測試程序注入測試使用者身份。 |
| `api_delete_site.py` | 手動測試 Site DELETE HTTP 契約與刪除後狀態。 |
| `api_site_calibration_fixture.py` | Site 校正與來源 Artifact 測試 fixtures。 |
| `recalculate_running_space_mean_speed.py` | 手動預覽/套用一個 current Run 的有效交通與速度指標。 |
| `test_aerial_replay.py` | 空照座標轉換及軌跡影片繪製。 |
| `test_analysis_jobs.py` | 耐久分析工作建立與處理。 |
| `test_analysis_route_schema.py` | 專案分析 API 查詢欄位契約。 |
| `test_api_delete_site_program.py` | DELETE API cookie、origin 與 HTTP 後置條件。 |
| `test_api_test_runtime.py` | 本機測試身份及帳號池。 |
| `test_br.py` | 道路 BR 公式與樣本處理。 |
| `test_burned_clock.py` | 燒錄時鐘特徵與時間定位。 |
| `test_calibration_job.py` | 校正工作匯入與轉換。 |
| `test_candidate_descriptions.py` | 衝突候選中文說明。 |
| `test_carlist_api_reads.py` | carlist API 讀取及回應形狀。 |
| `test_backend_boundaries.py` | SSAS 設定不載入已移除的 AI 助理代理；保留共用設定。 |
| `test_compare_speed_estimators.py` | 車速估計器比較。 |
| `test_conflict_geometry_publish.py` | 觀測衝突點幾何發布條件及摘要。 |
| `test_conflict_point.py` | 軌跡交點及衝突點容差。 |
| `test_conflict_routes.py` | 衝突結果及人工 QA API schema。 |
| `test_conflict_zones.py` | TTC 之前的衝突區幾何辨識。 |
| `test_conflicts.py` | 衝突事件連續區間與事件合併。 |
| `test_drac.py` | 實體 SGAP 與 closing speed 的 DRAC。 |
| `test_drawaerial.py` | 空照軌跡繪圖資料表處理。 |
| `test_drawroad.py` | 道路繪圖的明確資料路徑及缺資料處理。 |
| `test_fhwa_drac.py` | 影片 OBB DRAC 算法及發布來源驗證。 |
| `test_fhwa_mdrac.py` | 影片 OBB MDRAC 與反應時間。 |
| `test_fhwa_pet.py` | FHWA PET 參考位置與樣本。 |
| `test_fhwa_ppet.py` | FHWA 風格 PPET 佔用間距。 |
| `test_fhwa_ttc.py` | 車身 OBB 路徑限制 TTC。 |
| `test_full_analysis.py` | 完整分析入口、時間基準及 manifest。 |
| `test_full_analysis_worker.py` | 完整分析 worker 入口。 |
| `test_geocord.py` | 空照尺寸、資料庫刷新及案例準備。 |
| `test_kinematics.py` | 車輛運動學計算。 |
| `test_mdrac.py` | 道路 MDRAC 與反應時間公式。 |
| `test_origin.py` | 變更請求的同源限制。 |
| `test_pet.py` | PET 與觀測路徑距離。 |
| `test_physical_kinematics.py` | 不等物理取樣時間下速度/加速度。 |
| `test_physical_safety.py` | 實體安全輸入及來源鏈。 |
| `test_physical_time.py` | 影格到物理時間映射與端點。 |
| `test_ppet.py` | PPET 曲線路徑剩餘距離。 |
| `test_project_calibrations.py` | 專案校正 API ETag 契約。 |
| `test_publish_safety_result.py` | 安全結果發布器派送。 |
| `test_rendersumonetvideo.py` | SUMO 路網影片渲染。 |
| `test_rendersumovideo.py` | 空照圖 SUMO 影片渲染。 |
| `test_replaytrajectory.py` | TraCI 軌跡重播。 |
| `test_report_artifacts.py` | Run 範圍報告、圖表及文字。 |
| `test_run_artifact_routes.py` | Run Artifact API 路由。 |
| `test_run_manifest.py` | Processing Run manifest schema。 |
| `test_running_space_mean_speed.py` | 運行空間平均速度參數、距離、資格及缺口。 |
| `test_runtime_user_service_templates.py` | systemd runtime user 範本與啟用檢查。 |
| `test_safety_track_qualification.py` | 安全軌跡資格條件。 |
| `test_sgap.py` | bumper clearance SGAP 與 minGap 排除。 |
| `test_site_deletion.py` | Site 檔案移置、路徑安全及永久刪除 migration。 |
| `test_sumo_road_section.py` | SUMO 道路案例選取及 SSM 公式。 |
| `test_sumotrajectory.py` | SUMO FCD 軌跡穩定化。 |
| `test_surrogate_routes.py` | 替代性安全指標查詢 API。 |
| `test_tgap.py` | SGAP 與自車速度的 TGAP。 |
| `test_track_oc_postprocessor.py` | OC-SORT 穩定 ID 後處理。 |
| `test_traffic_analysis.py` | 全片交通分析彙總及統計。 |
| `test_traffic_routes.py` | 交通設定與結果 API schema。 |
| `test_ttc.py` | bumper TTC、非閉合車速與物理間距。 |
| `test_vehicle_pose.py` | 車身姿態、停止抖動及轉向延續。 |
| `test_verified_tracking_video.py` | 合併 ID 軌跡影片資料讀取。 |
| `test_verify.py` | 軌跡驗證摘要與外觀資料。 |
| `test_video_br.py` | 影片 BR 軌跡速度。 |
| `test_video_hls.py` | MP4 HLS 原子發布。 |
| `test_video_sgap.py` | OBB 邊界 SGAP。 |
| `test_video_tgap.py` | 影片 TGAP 與非實體來源拒絕。 |

## `frontend/src/`：140 個 JavaScript/TypeScript 程式

### 啟動、共用框架與一般元件

| 程式 | 用途 |
|---|---|
| `App.jsx` | 前端路由與應用入口。 |
| `main.jsx` | React 啟動、掛載與全域 provider。 |
| `api/client.js` | 前端呼叫本機 FastAPI 的共用 client。 |
| `components/AppLayout.jsx` | 登入後頁面外框。 |
| `components/AppSidebar.jsx` | 側邊導覽列。 |
| `components/AppTopbar.jsx` | 頁面頂部工具列。 |
| `components/AuthLayout.jsx` | 登入/註冊頁面框架。 |
| `components/ProtectedRoute.jsx` | 登入保護路由。 |
| `components/ChatWidget.jsx` | 客服聊天介面。 |
| `components/GithubIcon.jsx`、`GoogleIcon.jsx` | 登入及頁面使用的品牌圖示。 |
| `components/PagePlaceholder.jsx` | 尚未完成頁面的占位元件。 |
| `components/ScrollToTop.jsx` | 路由變更後回到頁面頂端。 |
| `components/UserNotRegisteredError.jsx` | 顯示帳號未註冊錯誤。 |
| `components/ui/ImageOverlayViewer.jsx` | 圖片/底圖與標記的疊合檢視。 |
| `components/ui/PngExportButton.jsx` | 匯出 PNG 圖片。 |

### 首頁區塊（各檔負責首頁對應內容區）

`components/home/` 下的 12 個程式：`BeforeAfterSection.jsx`（前後比較）、`CtaSection.jsx`（行動呼籲）、`DemoSection.jsx`（產品展示）、`HeroSection.jsx`（首頁主視覺）、`LongTermSection.jsx`（長期分析）、`ProactiveSafetySection.jsx`（主動安全）、`PublicFooter.jsx`（公開頁尾）、`PublicHeader.jsx`（公開導覽列）、`SiteCoreSection.jsx`（站點核心功能）、`UseCasesSection.jsx`（使用情境）、`ValueSection.jsx`（產品價值）、`VideoGisSection.jsx`（影片 GIS）。

### Site、校正與 Project 分析元件

| 程式 | 用途 |
|---|---|
| `components/sites/GoogleMapPicker.jsx` | Google Maps 地點/校正位置選取。 |
| `components/sites/ProjectWorkspace.jsx` | Project 分析工作區容器。 |
| `components/sites/SiteCalibrationEntry.jsx` | Site 校正入口。 |
| `components/sites/SiteCalibrationTab.jsx` | Site 校正分頁。 |
| `components/sites/SiteCard.jsx` | Site 清單卡片。 |
| `components/sites/SiteLongtermTab.jsx` | Site 長期統計分頁。 |
| `components/sites/SiteMap.jsx` | Site 地圖顯示。 |
| `components/sites/SiteOverviewTab.jsx` | Site 概況分頁。 |
| `components/sites/SiteProjectsTab.jsx` | Site Project 清單分頁。 |
| `components/sites/SitePropertiesFields.jsx` | Site 屬性表單欄位。 |
| `components/sites/overview/ConflictTrendChart.jsx` | 衝突趨勢圖。 |
| `components/sites/overview/RecentJobsTable.jsx` | 最近分析工作表格。 |
| `components/sites/overview/SurrogateStats.jsx` | 替代性安全指標摘要。 |
| `components/sites/project/AnalysisOverview.jsx` | Project 分析總覽。 |
| `components/sites/project/AnalysisReport.jsx` | 分析報告檢視。 |
| `components/sites/project/ConflictAnalysis.jsx` | 衝突分析結果。 |
| `components/sites/project/ConflictZones.jsx` | 衝突區與候選事件。 |
| `components/sites/project/SurrogateSafety.jsx` | 替代性安全指標結果。 |
| `components/sites/project/SynchronizedHlsPlayer.jsx` | 與分析時間同步的 HLS 播放器。 |
| `components/sites/project/TrafficAnalysis.jsx` | 交通量、速度、旅行時間與延誤結果。 |
| `components/sites/project/TrafficGeometryEditor.jsx` | 交通分析線段/區域幾何設定。 |
| `components/sites/project/VideoTrajectory.jsx` | 影片軌跡檢視。 |

### 一般 UI 元件

`components/ui/` 的 52 個程式是可重用介面元件；每個檔案提供同名控制項：`accordion.jsx`（折疊面板）、`alert-dialog.jsx`（確認對話框）、`alert.jsx`（提示）、`aspect-ratio.jsx`（比例容器）、`avatar.jsx`（頭像）、`badge.jsx`（標籤）、`breadcrumb.jsx`（路徑導覽）、`button.jsx`（按鈕）、`calendar.jsx`（日曆）、`card.jsx`（卡片）、`carousel.jsx`（輪播）、`chart.jsx`（圖表基礎）、`checkbox.jsx`（核取方塊）、`collapsible.jsx`（可收合區塊）、`command.jsx`（命令選單）、`context-menu.jsx`（右鍵選單）、`dialog.jsx`（對話框）、`drawer.jsx`（抽屜）、`dropdown-menu.jsx`（下拉選單）、`form.jsx`（表單整合）、`hover-card.jsx`（滑入卡片）、`image.jsx`（圖片）、`input-otp.jsx`（一次性密碼輸入）、`input.jsx`（文字輸入）、`label.jsx`（欄位標籤）、`menubar.jsx`（選單列）、`navigation-menu.jsx`（導覽選單）、`pagination.jsx`（分頁）、`popover.jsx`（浮層）、`progress.jsx`（進度條）、`radio-group.jsx`（單選群組）、`resizable.jsx`（可調整面板）、`scroll-area.jsx`（捲動區）、`select.jsx`（選擇器）、`separator.jsx`（分隔線）、`sheet.jsx`（側邊面板）、`sidebar.jsx`（側欄基礎）、`skeleton.jsx`（載入骨架）、`slider.jsx`（滑桿）、`sonner.jsx`（通知整合）、`switch.jsx`（開關）、`table.jsx`（表格）、`tabs.jsx`（分頁控制）、`textarea.jsx`（多行輸入）、`toast.jsx`（提示訊息）、`toaster.jsx`（提示容器）、`toggle-group.jsx`（切換群組）、`toggle.jsx`（切換按鈕）、`tooltip.jsx`（提示泡泡）、`use-toast.jsx`（提示狀態 hook）。

### Hooks、library、頁面、測試與瀏覽器 worker

| 程式 | 用途 |
|---|---|
| `hooks/use-mobile.jsx` | 判斷行動裝置版面。 |
| `hooks/use-size.jsx` | 讀取元素尺寸。 |
| `lib/AuthContext.jsx` | 登入狀態與使用者 context。 |
| `lib/PageNotFound.jsx` | 404 頁面。 |
| `lib/analysisStatus.js`、`lib/analysisStatus.test.js` | 分析狀態文字/顯示邏輯及其測試。 |
| `lib/authReturnTo.js` | 登入後安全返回網址處理。 |
| `lib/googleMaps.js` | 從 API 載入 Google Maps JS API。 |
| `lib/i18n.js` | 前端翻譯/語系字串。 |
| `lib/pngExport.js` | 圖表/畫面轉 PNG 工具。 |
| `lib/projectAnalysis.js` | Project 分析資料整理與顯示狀態。 |
| `lib/query-client.js` | 共用非同步資料查詢 client。 |
| `lib/runStreams.js`、`lib/runStreams.test.js` | Run event stream 連線/訊息處理及其測試。 |
| `lib/siteCalibrationEntry.js`、`lib/siteCalibrationEntry.test.js` | Site 校正入口與排序邏輯及其測試。 |
| `lib/utils.js` | 前端共用小工具。 |
| `utils/index.ts` | 共用 TypeScript 工具匯出。 |
| `workers/calibrationUpload.worker.js` | 背景處理校正參考影像上傳。 |
| `pages/Account.jsx` | 帳號資料頁。 |
| `pages/Comparison.jsx` | Project/分析比較頁。 |
| `pages/Conflicts.jsx` | 衝突檢視頁。 |
| `pages/Dashboard.jsx` | 儀表板。 |
| `pages/ForgotPassword.jsx` | 忘記密碼流程。 |
| `pages/Home.jsx` | 公開首頁。 |
| `pages/Login.jsx` | 登入頁。 |
| `pages/ProcessingJobs.jsx` | 分析工作佇列頁。 |
| `pages/ProjectCalibration.jsx` | Project 校正頁。 |
| `pages/ProjectResult.jsx` | Project 結果頁。 |
| `pages/Register.jsx` | 註冊頁。 |
| `pages/Reports.jsx` | 報告頁。 |
| `pages/ResetPassword.jsx` | 重設密碼頁。 |
| `pages/SafetyAssessment.jsx` | 安全評估頁。 |
| `pages/Settings.jsx` | 使用者/系統設定頁。 |
| `pages/SiteDetail.jsx` | Site 詳細頁。 |
| `pages/Sites.jsx` | Site 列表頁。 |
| `pages/Team.jsx` | 團隊管理頁。 |
| `pages/TrackQA.jsx` | 軌跡 QA 頁。 |
| `pages/Trajectories.jsx` | 軌跡頁。 |
| `pages/Videos.jsx` | 影片清單頁。 |

## 建置設定程式：4 個 JavaScript 檔

`frontend/vite.config.js`（Vite 開發伺服器與建置設定）、`frontend/tailwind.config.js`（Tailwind 樣式設定）、`frontend/postcss.config.js`（PostCSS 外掛管線）、`frontend/eslint.config.js`（前端 lint 規則）。

## 部署 Shell：12 個

`backend/ssas_api/deploy/configure-env.sh`（建立/設定 API 執行環境）；`deploy/activate-integrated-layout.sh`（啟用整合式目錄）；`deploy/audit-all-safety-metrics.sh`（批次稽核八項安全指標）；`deploy/integrate-consolidated-wrapper.sh`、`deploy/integrate-into-ssas.sh`（整合分析程式進 SSAS）；`deploy/publish-br.sh`、`publish-candidate-descriptions.sh`、`publish-drac.sh`、`publish-mdrac.sh`、`publish-sgap.sh`、`publish-tgap.sh`（各自發布對應結果/描述）；`deploy/ssas-backend.sh`（後端部署/啟用/驗證入口）。

## SQL：71 個

### Schema migrations（51 個）

每個檔案是可由 PostgreSQL 執行的 schema/權限/資料契約更新：

`migrations/001_initial_schema.sql`（初始 schema）；`002_calibration_aerialdata.sql`（校正與空照資料）；`003_auth.sql`（身份驗證）；`004_sites_api.sql`（Sites API）；`005_calibration_reference_upload.sql`（校正參考影像上傳）；`006_calibration_jobs.sql`（校正工作）；`007_calibration_replace.sql`（校正取代流程）；`008_project_trajectory_api.sql`（Project 軌跡 API）；`009_track_video_highlight.sql`（軌跡影片標記）；`010_sumo_road_section_analysis.sql`（SUMO 道路分析）；`011_traffic_operation_analysis.sql`（交通運行分析）；`012_speed_methodology_v2.sql`（速度結果欄位調整）；`013_overview_running_speed.sql`（總覽運行速度）；`014_road_section_conflicts.sql`（道路衝突）；`015_physical_gap_ttc.sql`（物理間距 TTC）；`016_conflict_manual_qa.sql`（衝突人工 QA）；`017_observed_pet.sql`（觀測 PET）；`018_predicted_pet.sql`（預測 PET）；`019_physical_gap_sgap.sql`（物理間距 SGAP）；`020_physical_gap_tgap.sql`（物理間距 TGAP）；`021_physical_gap_drac.sql`（物理間距 DRAC）；`022_physical_gap_mdrac.sql`（物理間距 MDRAC）；`023_clean_central_speed_br.sql`（速度/BR 欄位整理）；`024_conflict_calculation_description.sql`（衝突計算說明）；`025_full_analysis_jobs.sql`（完整分析工作）；`026_fhwa_trajectory_ttc.sql`（FHWA 軌跡 TTC）；`027_metric_calculation_descriptions_and_fhwa_pet.sql`（指標說明及 FHWA PET）；`028_fhwa_ppet_without_kinematics.sql`（不依賴運動學的 FHWA PPET）；`029_metric_description_text_and_video_drac.sql`（指標文字及影片 DRAC）；`030_video_path_mdrac.sql`（影片路徑 MDRAC）；`031_video_obb_sgap.sql`（影片 OBB SGAP）；`032_video_longitudinal_tgap.sql`（影片縱向 TGAP）；`033_video_observed_br.sql`（影片觀測 BR）；`034_physical_time_tracks.sql`（物理時間軌跡）；`035_calibration_road_geometry_observation_window.sql`（校正道路幾何與觀測窗）；`036_current_analysis_results.sql`（current 結果模式）；`037_canonical_bottom_center_coordinates.sql`（標準底部中心座標）；`038_canonical_vehicle_center_coordinates.sql`（標準車身中心）；`039_stable_vehicle_pose_and_ttc_resolution.sql`（穩定姿態與 TTC 解析）；`040_safety_track_qualification.sql`（安全軌跡資格）；`041_conflict_zones_before_ttc.sql`（TTC 前衝突區）；`042_project_single_calibration.sql`（Project 單一校正）；`043_automatic_container_time_basis.sql`（自動容器時間基準）；`044_camera_single_calibration.sql`（相機單一校正）；`045_permanent_site_deletion.sql`（永久 Site 刪除）；`046_restore_metric_definitions.sql`（恢復指標定義）；`047_single_table_carlist.sql`（單表 carlist）；`048_simplify_carlist_columns.sql`（簡化 carlist 欄位）；`049_retire_legacy_sample_foreign_keys.sql`（淘汰舊樣本外鍵）；`050_fix_site_delete_review_uuid.sql`（修復刪除審查 UUID）；`051_fix_site_delete_calibration_artifact_order.sql`（修復刪除時校正 Artifact 順序）。

### 部署/稽核 SQL（18 個）

`deploy/audit-all-safety-metrics.sql`（八項指標總稽核）；`audit-br-result.sql`、`audit-br-source.sql`（BR 結果/來源）；`audit-candidate-descriptions.sql`（候選描述）；`audit-drac-result.sql`、`audit-drac-source.sql`（DRAC 結果/來源）；`audit-mdrac-result.sql`、`audit-mdrac-source.sql`（MDRAC 結果/來源）；`audit-sgap-result.sql`、`audit-sgap-source.sql`（SGAP 結果/來源）；`audit-tgap-result.sql`、`audit-tgap-source.sql`（TGAP 結果/來源）；`export-pet-input.sql`、`export-ppet-input.sql`（匯出 PET/PPET 輸入）；`import-pet-results.sql`、`import-ppet-results.sql`（匯入 PET/PPET 結果）；`recalculate-physical-gap-ttc.sql`（依物理間距重算 TTC）；`reversion-conflict-point-tolerance.sql`（調整衝突點容差）。

### 其他 SQL（2 個）

`tests/site_delete_review_uuid.sql`（Site 刪除 UUID 審查測試）；`sql/reset_ssas_table_data.sql`（SSAS 資料表清除/重設操作）。

## 不納入程式碼數量的執行設定

systemd unit 範本（API、分析 worker、校正 worker、thumbnail worker）、Nginx 設定、追蹤器 YAML、校正/案例 JSON、前端 CSS/HTML、套件 manifest、run manifest schema，以及 `.env` 秘密設定都不是上述程式碼檔計數。`frontend/dist`、`deploy/backups` 與封存的 Base44 runtime 也不屬於現行程式清冊。
