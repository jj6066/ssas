# 整段影片交通運行分析：實作、資料表與正式部署紀錄

> 歷史部署紀錄：本文保留 2026-09-05 當時狀態；目前部署請見 `CODEX_HANDOFF.md`。

日期：2026-09-05（Asia/Taipei）  
系統：AI-SSAS／PostgreSQL 16／PostGIS／FastAPI／React  
地點：臺北市松山路 `songshan13`  
Processing Run：`09d5d9e4-a14c-4c9c-a748-b3ff396f0189`

## 1. 本次完成事項

本次將原本的示範頁改為 PostgreSQL-only 的「整段影片交通運行分析」，並完成
正式資料庫、分析程序、API、五分頁前端、鳥瞰幾何與正式部署。沒有重跑 YOLO、
`track_oc.py` 或 `verify.py`，分析直接使用既有 v4 normalized tracks、kinematics
與 SUMO/TraCI 結果。

完成項目如下：

1. 新增 migration `011_traffic_operation_analysis.sql`，建立 12 張交通運行分析表。
2. 新增 `traffic_analysis.py`，從 PostgreSQL 重建影片整體交通統計。
3. 新增版本化車道、偵測線、入口／出口線及分析區域。
4. 新增 FastAPI 幾何 GET/PUT 與交通分析結果 GET API。
5. 將前端改為五個分頁：
   - 交通總覽
   - 流量與車種
   - 速度與加速度
   - 旅行時間與延誤
   - 車道、跟車與排隊
6. 正式交通量只採偵測線穿越事件；572 條軌跡不直接當作交通量。
7. 急加／減速採事件合併，車道變換採持續時間過濾。
8. Time Headway 由同一偵測線相鄰穿越時間計算，不以 TGAP 代替。
9. 空間速度熱圖採距離加權，避免慢車或停車以大量樣本支配結果。
10. 完成正式 migration、程式部署、API restart、資料彙總與健康檢查。

本頁刻意不提供單車軌跡選擇，也不呈現 TTC、PET、DRAC、MDRAC 等安全衝突
指標。原始 SUMO safety table 中即使存在這些欄位，本分析也不讀取或回傳它們。

## 2. 正式資料與版本識別

| 項目 | 值 |
|---|---|
| Site ID | `aafc8de6-e9cd-45ec-8a49-cb4b50acd782` |
| Calibration ID | `1fb99da0-675f-4a3b-89b9-645cd4011f04` |
| Processing Run ID | `09d5d9e4-a14c-4c9c-a748-b3ff396f0189` |
| Kinematics Run ID | `a32f7721-1bc0-4841-8051-df1c82dc804b` |
| SUMO Run ID | `31cca8b0-e1a5-4615-95b4-e89bc9ca780c` |
| 無幾何 Traffic Analysis v1 | `104bdef7-d84e-4d3a-938c-ae1df2d508b4` |
| Traffic Geometry v1 | `484c4880-91d3-43d7-9f6c-0c7a14fbf755` |
| 正式 Traffic Analysis v2 | `7b3755af-66cd-4180-a69a-a2dd830e3561` |
| 鳥瞰圖尺寸 | 912 × 2520 px |
| 鳥瞰比例 | 0.03 m/px |
| 鳥瞰實際範圍 | 27.36 × 75.60 m |
| 自由流基準 | 50 km/h（SUMO lane speed 13.89 m/s） |

Traffic Analysis v1 是未設定幾何時產生的版本化稽核紀錄，正確保存
`track_count=572`、`crossing_count=NULL`。幾何建立後另產生 v2，沒有覆寫 v1。

## 3. 資料流

```text
core.processing_run / project / site / calibration / video_asset
                              │
tracking.normalized_track ────┼── analysis.kinematics_run/sample
                              │
analysis.sumo_run / road_section_safety_sample
                              │
analysis.traffic_geometry_version
  ├── traffic_lane_geometry
  ├── traffic_detection_line
  └── traffic_analysis_area
                              │
                      traffic_analysis.py
                              │
  ┌───────────────────────────┼───────────────────────────────┐
  │                           │                               │
traffic_analysis_run   vehicle_operation_summary   traffic_interval_summary
  │                           │                               │
  ├── traffic_line_crossing   ├── hard_braking_event          │
  ├── traffic_spatial_cell    └── hard_acceleration_event     │
  └── video_traffic_summary
                              │
                   FastAPI → React 五分頁
```

## 4. 既有來源表與實際讀取欄位

### 4.1 Run、地點與校正

| 資料表 | 實際使用欄位 | 用途 |
|---|---|---|
| `core.processing_run` | `id`, `project_id`, `calibration_id`, `status` | 指定分析 Run、連結 Project 與 Calibration |
| `core.project` | `id`, `site_id`, `name` | 找出 Site、顯示專案名稱 |
| `core.site` | `id`, `workspace_id`, `name`, `road_type` | 權限、地點名稱、判定 `road_section` 排隊不適用 |
| `iam.workspace` | `id`, `owner_user_id` | 建立正式幾何時記錄建立者與 audit actor |
| `iam.workspace_member` | `workspace_id`, `user_id`, `role` | API workspace 授權及 owner/admin/analyst 寫入限制 |
| `core.camera` | `id`, `site_id` | 幾何 API 驗證 Calibration 屬於正確 Site |
| `core.calibration_version` | `id`, `camera_id`, `aerial_grid_width`, `aerial_grid_height`, `grid_meters` | 鳥瞰尺寸、座標範圍及 SUMO Y 軸轉換 |
| `core.video_asset` | `project_id`, `duration_seconds`, `fps` | 影片觀測時間與基本媒體資訊 |

### 4.2 軌跡、運動學與 SUMO

| 資料表 | 實際使用欄位 | 用途 |
|---|---|---|
| `tracking.normalized_track` | `run_id`, `vehicle_id`, `class_id` | 穩定車輛 ID 與車種；也是輸出表 FK |
| `tracking.normalized_track_sample` | `run_id`, `vehicle_id`, `frame_number`, `time_seconds` | Kinematics/SUMO sample 的來源 FK 與稽核基礎 |
| `analysis.kinematics_run` | `id`, `run_id`, `version`, `source_signature` | 選取最新運動學版本並納入來源簽章 |
| `analysis.kinematics_sample` | `kinematics_run_id`, `run_id`, `vehicle_id`, `frame_number`, `time_seconds`, `x_smooth_m`, `y_smooth_m`, `speed_mps`, `longitudinal_acceleration_mps2`, `speed_valid`, `acceleration_valid` | 方向、穿線、速度、加速度、停止、路徑長度與空間格網 |
| `analysis.sumo_run` | `id`, `run_id`, `version`, `status`, `source_signature` | 選取最新 `succeeded` SUMO Run 並納入來源簽章 |
| `analysis.road_section_safety_sample` | `sumo_run_id`, `run_id`, `vehicle_id`, `frame_number`, `time_seconds`, `lane_id`, `space_gap_m`, `time_gap_seconds` | 六車道、穩定變道、SGAP 與 TGAP |

`analysis.road_section_safety_sample` 的 `ttc_seconds`、`drac_mps2`、
`mdrac_mps2` 等欄位沒有被本分析 SELECT，也沒有進入 API response。

### 4.3 既有摘要與稽核表

| 資料表 | 寫入欄位 | 用途 |
|---|---|---|
| `analysis.video_traffic_summary` | `run_id`, `observation_seconds`, `vehicle_count`, `crossing_count`, `class_composition`, `speed_distribution`, `exposure`, `counting_method`, `created_at` | 保留每個 Processing Run 的最新總覽摘要；以 UPSERT 更新 |
| `audit.audit_event` | `workspace_id`, `actor_user_id`, `action`, `object_type`, `object_id`, `after_summary`, `ip_address` | 記錄幾何版本建立；直接建立正式 v1 時也寫入 audit event |

## 5. 新增資料表與全部欄位

以下 12 張表由 `migrations/011_traffic_operation_analysis.sql` 建立。

### 5.1 `analysis.traffic_geometry_version`

一個 Site＋Calibration 的版本化交通幾何設定，同時只允許一個 active 版本。

| 欄位 | 型別 | 說明 |
|---|---|---|
| `id` | `uuid` | 幾何版本主鍵 |
| `site_id` | `uuid` | FK → `core.site.id` |
| `calibration_id` | `uuid` | FK → `core.calibration_version.id` |
| `version` | `integer` | Site＋Calibration 內遞增版本 |
| `name` | `text` | 幾何版本名稱 |
| `status` | `text` | `draft`、`active` 或 `superseded` |
| `coordinate_system` | `text` | 固定為 `aerial_meters` |
| `direction_labels` | `jsonb` | `aerial_y_increasing/decreasing` 的顯示名稱 |
| `parameters` | `jsonb` | 門檻、自由流基準、網格尺寸與幾何數量 |
| `created_by` | `uuid` | FK → `iam.app_user.id` |
| `created_at` | `timestamptz` | 建立時間 |
| `activated_at` | `timestamptz` | 啟用時間 |

主要限制／索引：`UNIQUE(site_id, calibration_id, version)`，以及同一 Site＋
Calibration 只允許一個 `status='active'` 的 partial unique index。

### 5.2 `analysis.traffic_lane_geometry`

| 欄位 | 型別 | 說明 |
|---|---|---|
| `geometry_version_id` | `uuid` | FK → `traffic_geometry_version.id` |
| `lane_key` | `text` | 幾何版本內的車道鍵 |
| `name` | `text` | 顯示名稱 |
| `direction_key` | `text` | 車道方向 |
| `sumo_lane_id` | `text` | 對應 SUMO lane ID |
| `polygon` | `geometry(Polygon)` | 車道範圍，SRID 0 |
| `centerline` | `geometry(LineString)` | 車道中心線，SRID 0 |
| `sort_order` | `integer` | 前端排序 |
| `metadata` | `jsonb` | SUMO 寬度等補充資料 |

主鍵：`(geometry_version_id, lane_key)`。

### 5.3 `analysis.traffic_detection_line`

| 欄位 | 型別 | 說明 |
|---|---|---|
| `id` | `uuid` | 偵測線主鍵 |
| `geometry_version_id` | `uuid` | FK → `traffic_geometry_version.id` |
| `line_key` | `text` | 幾何版本內的偵測線鍵 |
| `name` | `text` | 顯示名稱 |
| `line_type` | `text` | `counting`、`entry`、`exit` 或 `stop` |
| `direction_mode` | `text` | `both`、`aerial_y_increasing` 或 `aerial_y_decreasing` |
| `line` | `geometry(LineString)` | 鳥瞰公尺座標，SRID 0 |
| `metadata` | `jsonb` | 幾何來源等補充資料 |

唯一限制：`(geometry_version_id, line_key)`。

### 5.4 `analysis.traffic_analysis_area`

| 欄位 | 型別 | 說明 |
|---|---|---|
| `id` | `uuid` | 區域主鍵 |
| `geometry_version_id` | `uuid` | FK → `traffic_geometry_version.id` |
| `area_key` | `text` | 幾何版本內的區域鍵 |
| `name` | `text` | 顯示名稱 |
| `area_type` | `text` | `observation`、`spatial` 或 `queue` |
| `polygon` | `geometry(Polygon)` | 鳥瞰公尺座標，SRID 0 |
| `metadata` | `jsonb` | 適用性與來源資料 |

唯一限制：`(geometry_version_id, area_key)`。

### 5.5 `analysis.traffic_analysis_run`

每次重新彙總建立一筆 immutable 分析版本。

| 欄位 | 型別 | 說明 |
|---|---|---|
| `id` | `uuid` | Traffic Analysis Run 主鍵 |
| `run_id` | `uuid` | FK → `core.processing_run.id` |
| `kinematics_run_id` | `uuid` | FK → `analysis.kinematics_run.id` |
| `sumo_run_id` | `uuid` | FK → `analysis.sumo_run.id`，可空 |
| `geometry_version_id` | `uuid` | FK → `traffic_geometry_version.id`，未設定時可空 |
| `version` | `integer` | 同一 Processing Run 的遞增版本 |
| `status` | `text` | `running`、`succeeded` 或 `failed` |
| `source_signature` | `text` | Kinematics、SUMO、幾何與參數的 SHA-256 簽章 |
| `parameters` | `jsonb` | 本次真正使用的門檻與基準 |
| `availability` | `jsonb` | 各功能是否可用及不可用原因 |
| `summary` | `jsonb` | 前端所需整體統計 |
| `error` | `jsonb` | 失敗資訊 |
| `started_at` | `timestamptz` | 開始時間 |
| `finished_at` | `timestamptz` | 完成時間 |

唯一限制：`(run_id, version)`。

`summary` 主要節點：`scope`、`observation`、`volume`、`classes`、
`classification_quality`、`speed_mps`、`acceleration_mps2`、`events`、
`operation`、`directions`、`lanes`、`lane_change`、`travel_time_seconds`、
`delay_seconds`、`gaps`、`spatial`、`geometry`。

`availability` 主要鍵：`formal_volume`、`lane_geometry`、
`sumo_lane_statistics`、`travel_time`、`delay`、`spatial_heatmap`、`queue`、
`queue_reason`、`time_headway`、`sgap_tgap`。

### 5.6 `analysis.vehicle_operation_summary`

每輛 normalized vehicle 在一次 Traffic Analysis Run 中只有一筆。

| 欄位 | 型別 | 說明 |
|---|---|---|
| `traffic_analysis_run_id` | `uuid` | FK → `traffic_analysis_run.id` |
| `run_id` | `uuid` | Processing Run ID |
| `vehicle_id` | `bigint` | normalized vehicle ID |
| `class_id` | `integer` | COCO class：2 car、3 motorcycle、5 bus、7 truck |
| `direction_key` | `text` | 鳥瞰 Y 增加、減少或 unknown |
| `first_time_seconds` | `double precision` | 首個 sample 時間 |
| `last_time_seconds` | `double precision` | 最後 sample 時間 |
| `observation_seconds` | `double precision` | 車輛觀測長度 |
| `path_length_m` | `double precision` | 平滑軌跡累計距離 |
| `mean_speed_mps` | `double precision` | 平均速度 |
| `median_speed_mps` | `double precision` | 速度中位數 |
| `p85_speed_mps` | `double precision` | P85 速度 |
| `min_speed_mps` | `double precision` | 最低速度 |
| `max_speed_mps` | `double precision` | 最高速度 |
| `mean_acceleration_mps2` | `double precision` | 平均縱向加速度 |
| `min_acceleration_mps2` | `double precision` | 最小縱向加速度 |
| `max_acceleration_mps2` | `double precision` | 最大縱向加速度 |
| `moving_time_seconds` | `double precision` | 行駛時間 |
| `stopped_time_seconds` | `double precision` | 停止時間 |
| `stop_episode_count` | `integer` | 持續停止 episode 數 |
| `stop_go_count` | `integer` | 停後再起步次數 |
| `hard_braking_count` | `integer` | 急減速事件數，不是超門檻幀數 |
| `hard_acceleration_count` | `integer` | 急加速事件數 |
| `counted` | `boolean` | 是否穿越正式 counting line |
| `counting_line_id` | `uuid` | 穿越的正式計數線 |
| `entry_line_id` | `uuid` | 旅行時間入口線 |
| `exit_line_id` | `uuid` | 旅行時間出口線 |
| `travel_time_seconds` | `double precision` | 出口穿越時間－入口穿越時間 |
| `delay_seconds` | `double precision` | `max(0, travel_time-free_flow_time)` |
| `dominant_lane_id` | `text` | SUMO 主要車道 |
| `lane_change_count` | `integer` | 通過持續時間判定的車道變換數 |
| `quality_flags` | `jsonb` | 品質旗標 |

主鍵：`(traffic_analysis_run_id, vehicle_id)`；另以 `(run_id, vehicle_id)` FK
連回 `tracking.normalized_track`。

### 5.7 `analysis.traffic_interval_summary`

產生 1、5、15 分鐘彙總，並分別建立全體、車種、方向及車道維度。

| 欄位 | 型別 | 說明 |
|---|---|---|
| `id` | `bigint identity` | 主鍵 |
| `traffic_analysis_run_id` | `uuid` | FK → `traffic_analysis_run.id` |
| `bucket_seconds` | `integer` | 60、300 或 900 |
| `interval_start_seconds` | `double precision` | 區間起點 |
| `interval_end_seconds` | `double precision` | 區間終點 |
| `direction_key` | `text` | 方向維度；全體時為 NULL |
| `class_id` | `integer` | 車種維度；全體時為 NULL |
| `lane_id` | `text` | 車道維度；全體時為 NULL |
| `observed_vehicle_count` | `bigint` | 區間內出現的有效車輛數 |
| `crossing_count` | `bigint` | 正式穿越數；無 counting line 時為 NULL |
| `cumulative_crossing_count` | `bigint` | 累積正式穿越數 |
| `mean_speed_mps` | `double precision` | 區間平均速度 |
| `median_speed_mps` | `double precision` | 區間速度中位數 |
| `p85_speed_mps` | `double precision` | 區間 P85 速度 |
| `min_speed_mps` | `double precision` | 區間最低速度 |
| `max_speed_mps` | `double precision` | 區間最高速度 |
| `mean_acceleration_mps2` | `double precision` | 區間平均加速度 |
| `hard_braking_event_count` | `bigint` | 區間急減速事件數 |
| `hard_acceleration_event_count` | `bigint` | 區間急加速事件數 |
| `metadata` | `jsonb` | 補充資料 |

### 5.8 `analysis.traffic_line_crossing`

保留個別車輛的偵測線穿越 audit trail。

| 欄位 | 型別 | 說明 |
|---|---|---|
| `id` | `bigint identity` | 主鍵 |
| `traffic_analysis_run_id` | `uuid` | FK → `traffic_analysis_run.id` |
| `run_id` | `uuid` | Processing Run ID |
| `vehicle_id` | `bigint` | normalized vehicle ID |
| `detection_line_id` | `uuid` | FK → `traffic_detection_line.id` |
| `line_type` | `text` | counting、entry、exit 或 stop |
| `frame_number` | `bigint` | 穿越所在的後一個 sample frame |
| `crossing_time_seconds` | `double precision` | 線性內插的穿越時間 |
| `direction_key` | `text` | 穿越方向 |
| `metadata` | `jsonb` | 補充資料 |

唯一限制：每次分析中，同一車輛對同一偵測線只保留一次：
`(traffic_analysis_run_id, vehicle_id, detection_line_id)`。

### 5.9 `analysis.hard_braking_event`

| 欄位 | 型別 | 說明 |
|---|---|---|
| `id` | `bigint identity` | 主鍵 |
| `traffic_analysis_run_id` | `uuid` | FK → `traffic_analysis_run.id` |
| `run_id` | `uuid` | Processing Run ID |
| `vehicle_id` | `bigint` | 車輛 ID |
| `class_id` | `integer` | 車種 |
| `begin_frame` | `bigint` | 事件起始 frame |
| `critical_frame` | `bigint` | 最低加速度 frame |
| `end_frame` | `bigint` | 事件結束 frame |
| `begin_time_seconds` | `double precision` | 起始時間 |
| `critical_time_seconds` | `double precision` | 最嚴重時間 |
| `end_time_seconds` | `double precision` | 結束時間 |
| `threshold_mps2` | `double precision` | 使用的負門檻 |
| `minimum_acceleration_mps2` | `double precision` | 事件最低加速度 |
| `mean_acceleration_mps2` | `double precision` | 事件平均加速度 |
| `duration_seconds` | `double precision` | 事件持續時間 |
| `aerial_x_m` | `double precision` | critical frame 鳥瞰 X |
| `aerial_y_m` | `double precision` | critical frame 鳥瞰 Y |
| `direction_key` | `text` | 方向 |
| `lane_id` | `text` | 主要 SUMO 車道 |
| `quality_flags` | `jsonb` | 品質旗標 |

### 5.10 `analysis.hard_acceleration_event`

| 欄位 | 型別 | 說明 |
|---|---|---|
| `id` | `bigint identity` | 主鍵 |
| `traffic_analysis_run_id` | `uuid` | FK → `traffic_analysis_run.id` |
| `run_id` | `uuid` | Processing Run ID |
| `vehicle_id` | `bigint` | 車輛 ID |
| `class_id` | `integer` | 車種 |
| `begin_frame` | `bigint` | 事件起始 frame |
| `critical_frame` | `bigint` | 最大加速度 frame |
| `end_frame` | `bigint` | 事件結束 frame |
| `begin_time_seconds` | `double precision` | 起始時間 |
| `critical_time_seconds` | `double precision` | 最大加速度時間 |
| `end_time_seconds` | `double precision` | 結束時間 |
| `threshold_mps2` | `double precision` | 使用的正門檻 |
| `maximum_acceleration_mps2` | `double precision` | 事件最大加速度 |
| `mean_acceleration_mps2` | `double precision` | 事件平均加速度 |
| `duration_seconds` | `double precision` | 事件持續時間 |
| `aerial_x_m` | `double precision` | critical frame 鳥瞰 X |
| `aerial_y_m` | `double precision` | critical frame 鳥瞰 Y |
| `direction_key` | `text` | 方向 |
| `lane_id` | `text` | 主要 SUMO 車道 |
| `quality_flags` | `jsonb` | 品質旗標 |

### 5.11 `analysis.traffic_spatial_cell`

| 欄位 | 型別 | 說明 |
|---|---|---|
| `traffic_analysis_run_id` | `uuid` | FK → `traffic_analysis_run.id` |
| `cell_size_m` | `double precision` | 網格尺寸，本次為 5 m |
| `cell_x` | `integer` | X 網格索引 |
| `cell_y` | `integer` | Y 網格索引 |
| `class_id` | `integer` | 車種維度；-1 表示全體 |
| `direction_key` | `text` | 方向維度；空字串表示全體 |
| `sample_count` | `bigint` | 累積區段樣本數 |
| `exposure_seconds` | `double precision` | 暴露時間 |
| `distance_traveled_m` | `double precision` | 累積行駛距離 |
| `mean_speed_time_weighted_mps` | `double precision` | 時間加權平均速度 |
| `mean_speed_distance_weighted_mps` | `double precision` | 距離加權平均速度；前端熱圖採此值 |
| `mean_acceleration_time_weighted_mps2` | `double precision` | 時間加權平均加速度 |
| `stopped_exposure_seconds` | `double precision` | 停止暴露時間 |
| `metadata` | `jsonb` | 補充資料 |

複合主鍵：`(traffic_analysis_run_id, cell_size_m, cell_x, cell_y, class_id,
direction_key)`。

### 5.12 `analysis.queue_episode`

這張表為將來包含停止線／路口的影片保留；本次 `road_section` 不產生資料。

| 欄位 | 型別 | 說明 |
|---|---|---|
| `id` | `bigint identity` | 主鍵 |
| `traffic_analysis_run_id` | `uuid` | FK → `traffic_analysis_run.id` |
| `stop_line_id` | `uuid` | FK → stop 類型 detection line |
| `queue_area_id` | `uuid` | FK → queue analysis area，可空 |
| `begin_time_seconds` | `double precision` | 排隊 episode 起始時間 |
| `end_time_seconds` | `double precision` | 排隊 episode 結束時間 |
| `maximum_vehicle_count` | `integer` | 最大排隊車數 |
| `maximum_queue_length_m` | `double precision` | 最大排隊長度 |
| `mean_wait_seconds` | `double precision` | 平均等待時間 |
| `metadata` | `jsonb` | 補充資料 |

## 6. 正式鳥瞰幾何 v1

### 6.1 座標轉換

Kinematics/SUMO 的 Y 軸向上，鳥瞰圖 Y 軸向下。本次使用：

```text
aerial_y_m = aerial_grid_height × grid_meters - y_smooth_m
           = 2520 × 0.03 - y_smooth_m
           = 75.60 - y_smooth_m
```

### 6.2 六條車道

所有 polygon 的 Y 範圍為 5–70 m。

| Lane | 方向 | X 範圍（m） | Centerline X（m） | SUMO width（m） |
|---|---|---:|---:|---:|
| `down_0` | `aerial_y_increasing` | 1.585–6.295 | 3.94 | 4.71 |
| `down_1` | `aerial_y_increasing` | 6.295–9.385 | 7.84 | 3.09 |
| `down_2` | `aerial_y_increasing` | 9.390–13.050 | 11.22 | 3.66 |
| `up_2` | `aerial_y_decreasing` | 14.520–17.940 | 16.23 | 3.42 |
| `up_1` | `aerial_y_decreasing` | 17.935–21.145 | 19.54 | 3.21 |
| `up_0` | `aerial_y_decreasing` | 21.145–25.735 | 23.44 | 4.59 |

### 6.3 偵測線

| line_key | line_type | direction_mode | 座標（m） |
|---|---|---|---|
| `count_down` | counting | `aerial_y_increasing` | `(1.585,37.8) → (13.05,37.8)` |
| `count_up` | counting | `aerial_y_decreasing` | `(14.52,37.8) → (25.735,37.8)` |
| `entry_down` | entry | `aerial_y_increasing` | `(1.585,10) → (13.05,10)` |
| `exit_down` | exit | `aerial_y_increasing` | `(1.585,65) → (13.05,65)` |
| `entry_up` | entry | `aerial_y_decreasing` | `(14.52,65) → (25.735,65)` |
| `exit_up` | exit | `aerial_y_decreasing` | `(14.52,10) → (25.735,10)` |

### 6.4 分析區域

`road_section` observation polygon：

```text
(1.585,5) → (25.735,5) → (25.735,70) → (1.585,70) → close
```

沒有建立 stop line 或 queue area。`availability.queue=false`，原因固定顯示
`road_section 不適用`。

## 7. 計算規則與參數

| 項目 | 規則／本次參數 |
|---|---|
| 正式交通量 | 每輛車第一次穿越 counting line 才計數；track count 不代替交通量 |
| 穿越時間 | 相鄰兩個 sample 與 detection line 的幾何交點做線性時間內插 |
| 方向 | 首尾鳥瞰 Y 位移至少 3 m；增加／減少分方向，否則 unknown |
| 急減速 | `longitudinal_acceleration_mps2 <= -3.0` |
| 急加速 | `longitudinal_acceleration_mps2 >= 3.0` |
| 事件合併 | 最大 sample gap 0.75 秒；最短持續 0.5 秒 |
| 停止 | speed ≤ 0.5 m/s，至少持續 2 秒 |
| 恢復行駛 | speed ≥ 1.0 m/s |
| 車道變換 | 新 lane 狀態至少持續 1.0 秒，避免 lane_id 邊界抖動 |
| 旅行時間 | 同方向 exit crossing time－entry crossing time |
| 自由流時間 | 入口／出口相距 55 m ÷ 50 km/h = 3.96 秒 |
| 延誤 | `max(0, travel_time_seconds - 3.96)` |
| Time Headway | 同一 counting line＋direction 的相鄰 crossing time 差 |
| SGAP/TGAP | 直接彙總 SUMO `space_gap_m/time_gap_seconds`；兩者不冒充 Time Headway |
| 時段 | 60、300、900 秒；產生 global、class、direction、lane 維度 |
| 空間格網 | 5 m；同時保存時間加權與距離加權，前端速度熱圖採距離加權 |

## 8. 正式 v2 結果

### 8.1 交通量與車種

| 項目 | 結果 |
|---|---:|
| 全部有效軌跡（非交通量） | 572 |
| 正式偵測線交通量 | 431 |
| 畫面向下（down） | 254 |
| 畫面向上（up） | 177 |
| 正式計數 car | 330 |
| 正式計數 truck | 91 |
| 正式計數 bus | 10 |
| 正式計數 motorcycle | 0 |

全部 572 條軌跡的車種為 car 409、truck 150、bus 12、motorcycle 1。大型車
比例偏高，正式發布車種比例前必須抽樣 QA。

### 8.2 速度、事件與停走

| 項目 | 結果 |
|---|---:|
| 有效速度 samples | 69,537 |
| 平均速度 | 1.725 m/s（6.21 km/h） |
| 中位速度 | 0 m/s |
| P85 速度 | 5.669 m/s（20.41 km/h） |
| 最高速度 | 20.36 m/s（73.30 km/h） |
| 急減速事件 | 27 |
| 急加速事件 | 37 |
| moving time 合計 | 5,477.60 秒 |
| stopped time 合計 | 12,913.07 秒 |
| stop episodes | 257 |
| stop-go 次數 | 244 |

中位速度為 0 是所有有效 sample 的全片分布結果，會受到大量停止暴露時間影響；
空間熱圖因此使用距離加權速度。

### 8.3 旅行時間、延誤與跟車

| 項目 | Count | Mean | Median | P85 | Min | Max |
|---|---:|---:|---:|---:|---:|---:|
| Travel Time（秒） | 265 | 35.027 | 8.024 | 81.939 | 3.860 | 1,657.219 |
| Delay（秒） | 265 | 31.068 | 4.064 | 77.979 | 0 | 1,653.259 |
| Time Headway（秒） | 429 | 16.206 | 3.471 | 38.485 | 0.037 | 150.776 |
| SGAP（m） | 17,085 | 7.977 | 3.970 | 16.146 | 0.001 | 59.870 |
| TGAP（秒） | 7,181 | 3.006 | 1.688 | 4.387 | 0.00045 | 1,396.000 |

旅行時間最大值約 1,657 秒，表示有長時間停留或軌跡品質異常，正式發布平均延誤
前需人工抽樣。Time Headway 是每個方向的整個三車道 counting line 合併序列；
平行車道車輛可能在非常接近的時間穿越，因此最小值可能很小。若需要「分車道
Time Headway」，應另擴充每車道偵測線／lane-conditioned crossing 規則。

### 8.4 車道與空間資料

| SUMO lane | dominant track count | 平均速度（m/s） |
|---|---:|---:|
| `down_0` | 26 | 1.754 |
| `down_1` | 169 | 7.235 |
| `down_2` | 97 | 7.768 |
| `up_0` | 110 | 2.931 |
| `up_1` | 107 | 5.072 |
| `up_2` | 59 | 5.990 |

通過持續時間過濾的初步車道變換共 244 次；仍需人工抽樣確認。空間格網共 83 格。

## 9. API 與前端

### 9.1 API

| Method | Path | 主要資料表 |
|---|---|---|
| GET | `/api/sites/{site_id}/traffic-geometry` | geometry version、lanes、detection lines、areas、calibration |
| PUT | `/api/sites/{site_id}/traffic-geometry` | 新增 geometry version 與子幾何、更新舊 active 為 superseded、寫 audit |
| GET | `/api/runs/{run_id}/traffic-analysis?bucket_seconds=60|300|900` | 最新 succeeded analysis、interval、class interval、spatial cells |

所有路由沿用既有登入與 workspace membership。幾何寫入只允許 owner、admin、
analyst，並驗證座標不可超出 Calibration 鳥瞰範圍。

### 9.2 前端

- `TrafficAnalysis.jsx`：讀取最新 Traffic Analysis Run 並呈現五分頁。
- `TrafficGeometryEditor.jsx`：在 v4 aerial map 上編輯車道、線與區域。
- 未設定 counting line 時顯示「正式交通量尚未設定」。
- 旅行時間、延誤、Time Headway、queue 依 `availability` 顯示，不以 0 假裝有值。
- 頁面不提供 vehicle selector，也不呈現衝突指標。

## 10. Migration、索引與權限

新增主要索引：

- `traffic_geometry_site_idx(site_id, calibration_id, version DESC)`
- `traffic_analysis_run_processing_idx(run_id, status, version DESC)`
- `vehicle_operation_class_direction_idx(traffic_analysis_run_id, class_id, direction_key)`
- `traffic_interval_run_bucket_idx(traffic_analysis_run_id, bucket_seconds, interval_start_seconds)`
- `traffic_line_crossing_run_time_idx(traffic_analysis_run_id, detection_line_id, crossing_time_seconds)`
- `hard_braking_run_time_idx(traffic_analysis_run_id, critical_time_seconds)`
- `hard_acceleration_run_time_idx(traffic_analysis_run_id, critical_time_seconds)`

`ssas_api` 權限：

- geometry 四表：`SELECT, INSERT, UPDATE`
- analysis run、vehicle/interval/crossing/event/spatial/queue 表：`SELECT`
- `analysis` schema sequences：`USAGE, SELECT`

分析程式使用 PostgreSQL 管理連線執行離線彙總；FastAPI application role 只負責
幾何設定與唯讀結果 API，不在 HTTP request 中執行長時間分析。

## 11. 驗證與部署

### 11.1 開發驗證

- 74/74 Python unit tests 通過。
- Python compile 通過。
- Frontend ESLint 通過。
- Vite production build 通過。
- Deploy shell syntax 通過。
- 暫存 PostgreSQL 16 完整套用 `001/002/003/004/005/010/011`。
- 2 車、26 samples 的合成資料端到端分析通過。
- FastAPI TestClient：geometry GET/PUT、traffic-analysis GET 均為 HTTP 200。
- 修正內容：穿越時間線性插值、FastAPI nested dependency、nullable geometry
  SQL type inference、legacy migration 002 重入。

### 11.2 正式部署

1. 備份正式 frontend、backend 與 migrations。
2. 以 PostgreSQL `postgres` 角色互動式認證套用 migration 011。
3. 同步 backend、frontend build、analysis source 與 migration。
4. 產生無幾何 Traffic Analysis v1，驗證 572 不會被當作交通量。
5. 重啟 `ssas-api.service`。
6. 由 SUMO network 與 v4 aerial map 建立幾何 v1，並寫入 audit event。
7. 重新彙總產生 Traffic Analysis v2。
8. 以 PostGIS `ST_IsValid/ST_IsSimple` 驗證 polygon/centerline。
9. 驗證正式 API health HTTP 200、OpenAPI 路由、前端 build checksum 與 DB row count。

正式結果 row count：

| 表 | v2 筆數 |
|---|---:|
| `analysis.vehicle_operation_summary` | 572 |
| `analysis.traffic_interval_summary` | 1,064 |
| `analysis.hard_braking_event` | 27 |
| `analysis.hard_acceleration_event` | 37 |
| `analysis.traffic_spatial_cell` | 83 |
| `analysis.traffic_line_crossing` | 1,203（431 counting＋其他 entry/exit） |

註：line crossing 合計依各線事件相加：count 431、entry 296、exit 476，共 1,203。

部署前備份：

```text
/var/www/ssas/deploy/backups/20260905-before-traffic-analysis/
```

正式程式位置：

```text
/var/www/ssas/backend/ssas_api/traffic_routes.py
/var/www/ssas/aerialdata/traffic_analysis.py
/var/www/ssas/frontend/
/var/www/ssas/migrations/011_traffic_operation_analysis.sql
```

資料庫密碼只以互動式 prompt 輸入，沒有寫入 command line、程式、文件或 shell
環境變數。

## 12. 已知限制與下一步

1. 車種中 truck/bus 比例偏高，車種比例正式發布前需抽樣 QA。
2. 旅行時間／延誤有長尾與約 1,657 秒極端值，需檢查長時間停留軌跡。
3. 六車道與 244 次變道目前屬初步 SUMO 統計，需抽樣驗證。
4. Time Headway 目前以每方向整個 carriageway counting line 計算，不是 per-lane headway。
5. 自由流速度目前採 SUMO 50 km/h；若調整基準，應建立 geometry v2 並產生
   immutable Traffic Analysis v3，不直接改寫 v2。
6. `road_section` 不產生 queue episode；未來路口影片須另外設定 stop line、
   queue area 與停止門檻才啟用。
7. `npm run typecheck` 仍有既有 JSX primitive typings baseline；ESLint 與正式
   build 已通過，未新增 suppress。
