# 上傳後完整分析 Pipeline

版本：`full-analysis-v3-qualified-conflict-zones`  
日期：2026-09-14

前臺串接方式、狀態機與輪詢範例另見 `docs/frontend-full-analysis-integration.md`。

## 單一入口

前臺完成 `PUT /api/sites/{site_id}/project-video` 後，FastAPI 在同一個資料庫交易內：

1. 驗證場站有 active Camera。
2. 用 FFprobe 驗證影片並取得寬、高、FPS、影格數與片長。
3. 建立 `core.project`、`core.video_asset` 與 Project 專屬 draft
   `core.calibration_version`；Calibration 永遠為 `version=1`。
4. 回傳 `project_id`、`video_asset_id`、`calibration_id` 與
   `calibration_etag`，分析狀態為 `calibration_required`。

客戶端以 `GET /api/projects/{project_id}/calibration` 取得目前 v1 與 ETag，再以
`PUT /api/projects/{project_id}/calibration` 配合 `If-Match` 提交四組控制點。
常駐 `ssas-calibration-worker.service` 先用 Job 的不可變快照產生 mapping 與鳥瞰圖；
全部成功後才在單一交易覆蓋同一筆 v1／Dataset／Artifact，並建立 pending
Processing Run 與 Analysis Job。失敗不更動原本可用狀態。

HTTP 請求不等待分析完成。常駐 `ssas-analysis-worker.service` 取得 Job 後，只呼叫：

```python
run_full_analysis(run_id)
```

Job 使用資料庫 lease 與 heartbeat。主機或程序中斷後，lease 到期的 Job 可被重新取得；已成功的 stage 不重算，當時仍為 `running` 的 stage 會留下失敗紀錄並以新 attempt 接續。Job 最多嘗試三次。

## 執行順序

| 順序 | Stage | 內容 |
|---:|---|---|
| 0 | `pipeline_preflight` | 驗證影片、Calibration、aerialdata、SUMO 路網、模型與外部命令 |
| 0 | `track_oc` | YOLO 偵測、OC-SORT、raw tracks、tracking MP4/HLS |
| 1 | `verify` | 斷軌合併、ID 驗證與 normalized tracks；交通計數覆蓋規則不再充當安全軌跡資格 |
| 2 | `sumo_road_section` | SUMO 回放、運動學、leader/follower、軌跡資料 |
| 3 | `traffic_analysis` | 流量、車種、速度、旅行時間與延誤 |
| 3.5 | safety qualification／Conflict Zones | 先以類別尺寸、觀測連續性、有效運動與 vehicle-pose ground-role 證據自動判定有效安全軌跡，再依 1.0 m observed-path 規則建立 TTC 之前的共享道路區域；不依賴人工覆核 |
| 4–5 | `ttc`、`conflicts` | 只對已有 Conflict Zone 車對證據的 persisted physical vehicle pose 計算 TTC；低於 0.3 秒者只存 rejected audit，交易式替換目前 TTC 與候選事件結果 |
| 6 | `conflict_geometry` | 將目前事件連結到先行 Conflict Zone 證據，不覆寫或清除 TTC predicted position |
| 7–13 | `pet` 至 `br` | FHWA/video-OBB PET、PPET、SGAP、TGAP、DRAC、MDRAC、BR；各自在單一交易內替換該 Run 的 current result |
| 14 | `candidate_descriptions` | 登錄 normalized CSV、TTC physical-kinematics CSV 與原始 JSON 計算結果及 checksum，計算說明由各 metric publisher 寫入目前結果 |
| 15 | `derived_media` | 鳥瞰／SUMO MP4、背景 PNG、HLS |
| 16 | `report_artifacts` | 通用 report-data、圖表、HTML、Word、PDF，並執行文件 render QA |
| 17 | `run_manifest` | 產生、驗證及登錄不可變 `manifest.json` 與 checksum |
| 18 | `pipeline_audit` | 核對 stage、事件說明及必要 Artifact |

只有全部稽核通過才把 `core.processing_run` 設為 `qa_required`，並與 Analysis Job
成功狀態在同一交易切換 `project.current_run_id`。舊 current run 同時標為
`superseded`；若新分析失敗，只清除 pending，原 current result 保持可用。
系統不會自動核准；`approved` 仍需人工 QA。

## 安全指標方法與版本規則

- Canonical pose：`canonical_vehicle_pose_v3`；沒有可靠運動弦長的低速樣本不得繼續旋轉 OBB，bottom-center ground role 在同一軌跡內不一致者不進入 surrogate-safety 計算。
- Conflict Zones：`qualified-trajectory-geometry-first-conflict-zones-v1`，使用未放大的 1.0 m observed-path 規則；5 秒只作 candidate recall window。
- TTC：`fhwa-ssam-qualified-conflict-zone-path-obb-ttc-v5`，1.5 秒預測範圍；raw solver 小於 0.3 秒的事件只保留在 rejected audit，不發布、不統計，也不進入下游。
- PET：`fhwa-ssam-observed-obb-occupancy-pet-v2`。
- PPET：`video-path-obb-contact-point-ppet-v2`。
- SGAP：`physical-vehicle-center-obb-longitudinal-bumper-gap-sgap-v5`；只接受與 current Conflict/TTC 一致的 physical lineage，modeled OBB overlap 不發布為 0，低於 0.03 m 空間解析度的正值採 interval-censored，不扣除 SUMO `minGap`。
- TGAP：`physical-vehicle-center-space-gap-over-follower-speed-tgap-v3`；只用 current SGAP 與同 frame persisted physical follower speed，保留 SGAP 空間 interval-censoring lineage。
- DRAC：`physical-stable-vehicle-pose-path-obb-immediate-deceleration-drac-v3`；沿 physical vehicle-center path 執行雙 participant 反事實固定減速搜尋，future heading 採 class-bounded yaw，保留 source TTC observation-interval censoring，SGAP 只用於 lineage consistency。
- MDRAC：`physical-stable-vehicle-pose-path-obb-delayed-deceleration-mdrac-v3`；以 1.000 秒 fixed PRT、physical vehicle-center path 與 bounded future yaw 搜尋延遲減速解，並以 same-sample current DRAC 作 immediate-reaction lower bound；SGAP 只用於 lineage consistency。
- BR：`physical-two-participant-central-speed-br-v3`，使用 PostgreSQL physical
  kinematics 的速度與物理時間做雙車中央差分。

計算結果採 current-state policy：每個 Run 每種安全指標最多一份目前結果，compatibility
`version` 固定為 1。TTC publisher 在同一交易中替換 TTC、candidate events、samples 與
metric values；失敗時整筆 rollback，保留先前可用結果。Conflict geometry 更新目前
candidate events 的 observed geometry，但不覆寫或清除 TTC predicted position。後續 PET
不回頭修改 TTC metric value。

新建 Job 直接記錄 `full-analysis-v3-qualified-conflict-zones`。舊 Job 若被恢復，worker
會依 current-state policy 交易式替換各項目前結果；成功 stage 在後續 retry 中不會
重複發布。

## 輸入條件

- 上傳者須為 workspace 的 owner、admin 或 analyst。
- Project 上傳時場站須有 active Camera；完整分析只會在該 Project 的 Calibration
  v1 已 active、aerialdata ready 且非空後排入。
- 場站資料目錄須有 `sumo/{casename}.net.xml` 與 `sumo/{casename}.gui.xml`。
- 本機分析環境須有 YOLO 模型、OC-SORT 設定、FFmpeg、SUMO、LibreOffice、Poppler。
- PostgreSQL 必須已套用 migrations 026–042。
- 正式 TTC 前必須已有屬於同一 Run 的 succeeded `physical_track_run`、
  `physical_kinematics_run` 與 confirmed `time_basis`。缺少時流程明確失敗，不回退到
  normalized `frame/fps` 或 legacy `analysis.kinematics_sample`。

缺少條件時不建立分析 Job；Calibration 或分析執行期問題會使對應 Job／Run 明確
標成 `failed`，不會產生偽完成結果。ETag 過期回 412；同 Project 已有
Calibration 或 Analysis 工作時回 409，不影響其他 Project 平行處理。

## 輸出與查詢

- `GET /api/analysis-jobs/{job_id}`：Job 狀態、attempt、heartbeat、錯誤與結果摘要。
- `GET /api/sites/{site_id}/project-results/{video_artifact_id}`：Project 的 current
  Run／Job、pending Run／Job、Calibration Job、stale 狀態、各 stage 與軌跡筆數。
- `GET /api/runs/{run_id}/artifacts`：經 Workspace 授權的 Run 產物清單；可下載項目由每筆 `content_url` 取得。
- 每個輸出寫入 `storage.artifact`，包含 SHA-256、大小、MIME、stage 與版本；安全分析另保存 normalized CSV、TTC 使用的 physical-kinematics CSV 及每個計算器的原始 JSON。
- Run 最終 `manifest.json` 符合 `contracts/run-manifest.schema.json`，並寫入 `storage.run_manifest` 與 `core.processing_run.manifest_id`。
- Run 專屬檔案位於 `{case}/projects/runs/{run_id}/`；HLS 位於 `/var/lib/nginx/hls/{case}/{run_id}/`。
- HLS 對外路徑為 `/hls/{case}/{run_id}/{tracking|aerial|network}/index.m3u8`，不經 Artifact 下載 API。

Run Artifact routes 已在 canonical source 註冊；若 live OpenAPI 尚未出現，代表
`ssas-api.service` 仍在執行修改前程序，須由管理者重啟後再驗證，不可把 source
存在誤寫成已部署生效。

## 部署與驗證

只驗證及重啟本機後端／Worker，不修改前臺：

```bash
./deploy/ssas-backend.sh --verify
sudo systemctl restart ssas-api.service ssas-analysis-worker.service ssas-calibration-worker.service
```
