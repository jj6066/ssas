# TTC／Conflict Point 後臺架構、流程與函數索引

日期：2026-09-13  
範圍：只涵蓋 canonical vehicle pose、TTC、vehicle-pair interaction、Conflict Point、PostgreSQL 發布與 Conflict API。  
前端不在本文的修改範圍。

## 1. 正式定義

目前的座標契約是：

\[
\boxed{bottom\_center\ 是原始定位 anchor；vehicle\ center\ 是安全分析座標}
\]

正式方法名稱：

- Canonical pose：`canonical_vehicle_pose_v3`
- Safety-track qualification：`automatic-safety-track-qualification-v2`
- Conflict Zones：`qualified-trajectory-geometry-first-conflict-zones-v1`
- TTC：`fhwa-ssam-qualified-conflict-zone-path-obb-ttc-v5`
- TTC prediction：`current-speed-along-path-bounded-yaw-v2`
- Vehicle body：`oriented-bounding-rectangle-v1`
- Conflict Point publication：`qualified_pre_ttc_conflict_zone_link_v5`
- Conflict Point geometry kernel：`observed_vehicle_center_shared_location_v2`

`v2` geometry kernel 保留為共享位置的純數學函數。正式發布由 `v5` 先驗證
Conflict Zone lineage；TTC seed 只可在已成立的 shared corridor 內選擇事件代表點。

目前 Songshan Run（geometry-first 重算後）：

- Run ID：`09d5d9e4-a14c-4c9c-a748-b3ff396f0189`
- Physical kinematics ID：`1bda6b24-def5-4725-9394-0e51cdc0218c`
- Conflict Zone result ID：`b3d47eb5-c143-4067-9631-bd1aede4b375`
- TTC result ID：`f7cc96f8-c15e-4f50-bd71-dde06e365ba0`
- Conflict result ID：`1d79de2f-b7c8-475f-b3a0-60838b03ac55`
- Effective safety trajectories：415
- 1 m Conflict Zones／pair observations：108／185
- Raw TTC interactions：3
- Sub-0.3-second rejected audit interactions：2
- Published TTC interactions：1

## 2. 主要程式

| 程式 | 層級 | 主要責任 |
|---|---|---|
| `aerialdata/physical_kinematics.py` | 物理運動學 | 使用 physical time 計算平滑位置、速度、加速度，並在新 publication 產生 canonical pose。 |
| `aerialdata/vehicle_pose.py` | 共用 pose 核心 | 從 `bottom_center`、速度、車種和車長建立穩定的 vehicle center 與 body heading。 |
| `aerialdata/safety_track_qualification.py` | 有效軌跡 gate | 自動檢查 class dimensions、observation continuity、motion、pose 與 bottom-center ground role；不依賴人工覆核。 |
| `aerialdata/conflict_zones.py` | TTC 前空間候選 | 由合格 observed paths 與 1.0 m 規則建立 Conflict Zones、車對證據及 precision status。 |
| `aerialdata/rebuild_vehicle_pose.py` | 現有資料重建 | 對目前 physical-kinematics result 重建 `center_x_m`、`center_y_m`、`safety_heading_rad`。 |
| `aerialdata/rebuild_physical_safety.py` | Physical input adapter | 從 PostgreSQL 匯出 TTC 所需的 physical-kinematics CSV；也保留完整八指標重建入口。 |
| `aerialdata/fhwa_ttc.py` | TTC 計算核心 | 載入 vehicle-center tracks、預測 OBB、求首次接觸時間、處理解析度並聚合 interaction。 |
| `aerialdata/publish_fhwa_ttc.py` | TTC 發布 | 交易式替換目前 TTC result，寫入 samples、events、participants 和 TTC metric rows。 |
| `aerialdata/conflict_point.py` | Conflict Point 數學核心 | 比較兩條有限 observed vehicle-center polylines，計算共享位置、幾何種類與 arrival gap。 |
| `aerialdata/conflict_geometry.py` | Conflict Point 發布 | 將 TTC event 連結到先行 Conflict Zone 證據並更新目前 Conflict result。 |
| `aerialdata/metric_descriptions.py` | 說明文字 | 產生 TTC 公式輸入與 interval-censored 說明。 |
| `aerialdata/full_analysis.py` | 自動分析 orchestration | 管理完整新 Run 的 stages；`ttc_and_geometry()` 強制匯出 persisted physical kinematics，並檢查目前候選是否屬於相同 lineage。 |
| `workers/full_analysis_worker.py` | Durable worker | 從 `core.analysis_job` 取工作並執行 `full_analysis.py`。 |
| `backend/ssas_api/conflict_routes.py` | API | 回傳目前 Conflict result、TTC 值、Conflict Point、participants 與 QA 狀態。 |
| `migrations/039_stable_vehicle_pose_and_ttc_resolution.sql` | Schema | 新增 stable heading、pose flags、solver TTC、observation resolution 與 censor 狀態。 |
| `migrations/040_safety_track_qualification.sql` | Schema | 新增逐軌跡 safety qualification、完整理由、class distribution 與 precision evidence。 |
| `migrations/041_conflict_zones_before_ttc.sql` | Schema | 新增 current Conflict Zone run、zones 與 pre-TTC vehicle-pair observations。 |

## 3. 正式資料流

```text
tracking.physical_track_sample
    │
    │ physical timestamp + calibrated bottom-center
    ▼
physical_kinematics.calculate_physical_track()
    │
    ├── x_smooth_m / y_smooth_m
    ├── speed_mps / acceleration
    └── bottom_center_x_m / bottom_center_y_m
    │
    ▼
vehicle_pose.canonical_vehicle_pose()
    │
    ├── center_x_m / center_y_m
    ├── safety_heading_rad
    └── pose_quality_flags
    │
    ▼
tracking.physical_kinematics_sample
    │
    ▼
tracking.safety_track_qualification
    │ automatic effective-trajectory gate
    ▼
conflict_zones.py
    │ observed paths + unchanged 1.0 m rule
    ▼
analysis.conflict_zone_run / conflict_zone / observation
    │ qualified pair allowlist
    ▼
full_analysis._export_physical_kinematics()
    │
    └── rebuild_physical_safety.export_physical_csv()
    │
    ▼
fhwa_ttc.read_normalized_csv()
    │
    └── _read_physical_kinematics_csv()
            │
            ▼
        make_vehicle_track()
            │
            ▼
        compute_ttc_samples()
            │
            ├── pre-TTC Conflict Zone pair required
            ├── first_collision_time()
            ├── solver TTC
            └── interval-censored published TTC
            │
            ▼
        group_ttc_events()
            │
            ├── raw TTC < 0.3 s → rejected audit only
            ▼
summary.json + samples.json + events.json + rejected-events.json
    │
    ▼
publish_fhwa_ttc.publish()
    │
    ├── analysis.ttc_analysis_run
    ├── analysis.fhwa_ttc_sample
    ├── analysis.conflict_analysis_run
    ├── analysis.conflict_event
    ├── analysis.conflict_participant
    └── analysis.conflict_metric_value/sample
    │
    ▼
conflict_geometry.publish_geometry()
    │
    ├── load_pre_ttc_zone_candidates()
    ├── evaluate_pre_ttc_zone_candidates()
    ├── geometry_summary()
    └── update observed_conflict_position + metadata
    │
    ▼
backend conflict API
```

## 4. Canonical vehicle pose

### 4.1 資料類別

`vehicle_pose.py`：

- `PoseSourcePoint`
  - `time_seconds`
  - `bottom_center_x_m`
  - `bottom_center_y_m`
  - `speed_mps`
- `CanonicalPosePoint`
  - `center_x_m`
  - `center_y_m`
  - `heading_rad`
  - `quality_flags`

### 4.2 核心函數

| 函數 | 輸入 | 輸出／責任 |
|---|---|---|
| `angular_difference(target, source)` | 兩個角度 | 回傳限制在 \([-\pi,\pi)\) 的最短角差。 |
| `_overall_heading(points)` | 完整 bottom-center track | 用軌跡首尾的 robust median 取得整體方向。 |
| `_moving_heading_candidate(points, index)` | 一個時間點及鄰近軌跡 | 只有速度 ≥ 0.5 m/s 且 chord ≥ 0.75 m 才產生可靠 heading。 |
| `_smoothed_candidates(points, overall_heading)` | 全部局部候選 | 對解包角度作局部 median，避免 \(\pm\pi\) 跳變。 |
| `canonical_vehicle_pose(points, class_id, length_m)` | bottom-center 時序、車種、車長 | 產生每筆 stable heading、vehicle center 和 pose flags。 |
| `bounded_predicted_heading(...)` | 起始 heading、path heading、預測時間、距離、車種 | 限制 TTC 未來 OBB 在 \(\tau\) 內能旋轉的最大角度。 |

### 4.3 Heading 限制

目前車種最大 yaw rate：

| class_id | 車種 | 最大 yaw rate |
|---:|---|---:|
| 2 | Passenger car | 45 deg/s |
| 3 | Motorcycle | 90 deg/s |
| 5 | Bus | 25 deg/s |
| 7 | Truck | 30 deg/s |

每一步允許的 heading change 是下列兩者的較小值：

\[
\Delta\theta_{max}
=\min\left(
\omega_{class}\Delta t,
\frac{v\Delta t}{\max(1,L/2)}
\right)
\]

因此速度接近零時，位置抖動不能讓 OBB 旋轉。TTC 未來 pose 還會在
`bounded_predicted_heading()` 再執行一次相同物理限制。

### 4.4 Vehicle center

在軌跡層級先固定 bottom-center 是車頭側或車尾側，再沿 stable heading 平移半車長：

\[
C_x=B_x+s\cos(\theta)\frac{L}{2}
\]

\[
C_y=B_y+s\sin(\theta)\frac{L}{2}
\]

其中 \(s\in\{-1,+1\}\) 對整條 vehicle track 固定，不會逐影格翻轉。

## 5. TTC 計算流程

### 5.1 資料類別

`fhwa_ttc.py`：

- `VehicleDimensions`：車長、車寬。
- `TrackPoint`：frame、physical time、vehicle-center x/y、speed、stable heading。
- `Pose`：一個時間點的 vehicle-center x/y 與 body heading。
- `VehicleTrack`：一台車的 points、累積路徑距離及 heading 序列。
- `TTCSample`：一個 frame 的雙車 collision-course 預測。
- `TTCEvent`：同一次 vehicle-pair interaction 的聚合結果。

### 5.2 Track 與 path 函數

| 函數 | 責任 |
|---|---|
| `_read_physical_kinematics_csv(path)` | 讀取 persisted `center_x_m/center_y_m/safety_heading_rad` 與 physical lineage。 |
| `read_normalized_csv(path, ...)` | 統一 CSV adapter；有 `physical_time_seconds` 時一定轉交 physical reader。 |
| `make_vehicle_track(vehicle_id, class_id, points)` | 排序、驗證 frame 唯一性、建立 cumulative distance 與 heading。 |
| `pose_along_future_path(track, start_index, distance_ahead_m)` | 沿有限 observed future path 作位置與 path-heading 內插。 |
| `_pose_at_tau(track, index, speed_mps, tau)` | 用當下速度換算前進距離，並用 `bounded_predicted_heading()` 產生安全 future pose。 |

### 5.3 OBB 函數

| 函數 | 責任 |
|---|---|
| `obb_corners(pose, dimensions)` | 以 vehicle center、heading、length、width 建立四角點。 |
| `_projection_interval(points, axis)` | 將 polygon 投影到 SAT axis。 |
| `obb_overlap(first_pose, ..., second_pose, ...)` | 用 Separating Axis Theorem 判定兩個 OBB 是否重疊。 |
| `convex_intersection(subject, clip)` | 用 Sutherland–Hodgman 求兩個 convex OBB 的交集 polygon。 |
| `collision_position(...)` | 有交集時取交集 centroid；浮點接觸邊界則取兩 pose 中點。 |

### 5.4 首次接觸

`first_collision_time()` 的順序：

1. 讀取兩車當下速度。
2. 根據車寬和最大相對速度決定 coarse search step。
3. 取得 \(\tau=0\) 的 OBB。
4. 如果當下已重疊，回傳 `None`，另由 caller 記為 geometry/tracking QA，不偽造 TTC=0。
5. 從 \(\tau>0\) 到 1.5 秒搜尋第一個 OBB overlap bracket。
6. 在 bracket 內二分搜尋到 `time_tolerance_seconds`。
7. 回傳 solver TTC、兩車 collision poses 與 predicted collision point。

公式：

\[
TTC_{solver}=\min\{\tau>0:OBB_A(t+\tau)\cap OBB_B(t+\tau)\ne\varnothing\}
\]

### 5.5 Sample 計算

`compute_ttc_samples()`：

1. 將所有 vehicles 依 frame 建立 simultaneous states。
2. 對每個 unordered pair 執行 broad-phase distance screening。
3. 當下 OBB 已重疊者只增加 `initial_body_overlap_qa_samples/pairs`。
4. 其餘呼叫 `first_collision_time()`。
5. Encounter type 使用 observed stable headings，不使用 collision boundary 的瞬間方向。
6. 保存 solver TTC 與 predicted contact geometry。
7. 套用 observation-resolution censor policy。

### 5.6 TTC 解析度

若：

\[
TTC_{solver}<\Delta t_{observation}
\]

則：

- `solver_ttc_seconds`：保留連續搜尋值。
- `ttc_resolution_seconds`：保存該影片的 physical frame interval。
- `ttc_interval_censored=true`。
- 正式 `ttc_seconds=ttc_resolution_seconds`。

這表示「接觸落在下一個可觀測間隔內」，不是聲稱影片能分辨 0.001 秒。

## 6. 同一次 vehicle-pair interaction

聚合函數：`group_ttc_events()`。

同一次 interaction 必須先滿足：

- 相同 unordered pair：`(min(vehicle_id), max(vehicle_id))`。
- observation time 嚴格向前。

直接連續條件：

- frame gap ≤ 3；
- physical time gap ≤ 0.8 秒；
- predicted collision point jump ≤ 5 m。

如果中間暫時沒有 TTC-positive sample，內部函數
`continuously_engaged(previous, current)` 會檢查：

- 兩車在中間仍同時且連續被觀測；
- 相鄰 physical observations 沒有超過 0.8 秒；
- 每個中間點的雙車中心距離仍在 TTC broad-phase engagement envelope 內。

Broad-phase engagement distance：

\[
D_{engage}=(v_A+v_B)T_{max}
+\frac{diag_A+diag_B}{2}+0.5
\]

因此短暫煞車、速度變化或量測波動不會把同一次互動切成多個事件。下列狀況才拆開：

- 兩車實際分離超出 engagement envelope；
- 中間失去連續雙車觀測；
- crossing interaction 的 predicted collision region 跳到另一個位置；
- 同一 pair 離開後再次接近。

每個 interaction 由內部 `finish(rows)` 選擇最小
`solver_ttc_seconds` 的 critical sample，再產生一筆 `TTCEvent`。

## 7. TTC PostgreSQL 發布

入口：`publish_fhwa_ttc.publish(connection, run_id, result_dir, dry_run)`。

主要步驟：

1. 讀取 `summary.json`、`samples.json`、`events.json`。
2. 驗證 method、physical lineage、frame interval 與禁止 SUMO lane/network input。
3. 對同一 pair 與 event frame range 建立 sample-to-event mapping。
4. 鎖定 `core.processing_run`。
5. 建立 compatibility `version=1` 的目前 TTC result。
6. COPY 所有 `analysis.fhwa_ttc_sample`。
7. 建立目前 Conflict candidate result、events、participants、TTC metric value/sample。
8. 稽核資料筆數與 SUMO/lane independence。
9. 任一步失敗，整個 transaction rollback。

輔助函數：

- `quality_flags_for_sample()`：標記低於影片 frame interval 的 sample。
- `quality_flags_for_event()`：加入 interval、single-sample、short-duration、oncoming QA flags。
- `_next_attempt()`：取得 `core.run_stage` 下一個 attempt number。

`dry_run=True` 使用 `transaction(force_rollback=True)`；它會完整測試 INSERT/COPY/
constraints/triggers，離開 transaction 後不保留任何新 result。

## 8. Conflict Point 流程

### 8.1 數學核心

入口：`conflict_point.observed_conflict_point()`。

| 函數 | 責任 |
|---|---|
| `_trajectory(samples)` | 移除非有限值、依 physical time 排序、合併重複時間。 |
| `_projection(point, start, end)` | 將點投影到有限線段，比例限制在 \([0,1]\)。 |
| `_segment_intersection(...)` | 求兩個非平行有限線段的交點與雙方 interpolation fraction。 |
| `_closest_segment_points(...)` | 求兩有限線段上距離最小的兩點。 |
| `_interpolate_time(start, end, fraction)` | 計算車輛到達 segment 內位置的 physical time。 |
| `_segment_angle_degrees(...)` | 計算兩段路徑夾角，區分 transverse 與 parallel/shared corridor。 |
| `observed_conflict_point(...)` | 遍歷所有 segment pairs、套用 1 m 規則、選擇 seed 最近代表點並輸出 timing。 |

對每組線段：

\[
d=\|A(u^*)-B(v^*)\|
\]

只有 \(d\le1.0\) m 才是 `spatial_valid=true`。發布位置為兩個最近位置的中點。

輸出幾何種類：

- `transverse_path_intersection`：橫向且有限線段真正相交，`unique_point=true`。
- `transverse_closest_approach`：橫向但只在 1 m tolerance 內接近。
- `shared_or_parallel_corridor_representative`：同向、反向、平行或共享路徑中的代表點，不宣稱唯一交點。

同時輸出：

- `first_arrival_time_seconds`
- `second_arrival_time_seconds`
- `arrival_time_gap_seconds`
- `temporally_close`
- `temporal_reference_seconds`

`temporally_close` 目前使用 1.5 秒參考值，但不會改變 `spatial_valid`。TTC 是風險預測，
observed arrival gap 是事後行為結果；成功煞車可能讓 arrival gap 變大。

### 8.2 載入與發布

`conflict_geometry.py`：

| 函數 | 責任 |
|---|---|
| `load_candidates(connection, run_id, window_seconds)` | 載入目前 Conflict candidates、participants、TTC seed，以及事件前後 3 秒 vehicle-center trajectories。 |
| `evaluate_candidates(events, tolerance_m, temporal_reference_seconds)` | 對每個事件呼叫 `observed_conflict_point()`，並加入 vehicle-to-arrival-time mapping。 |
| `geometry_summary(...)` | 統計 spatial valid、temporally close、geometry kinds、arrival gaps、encounters 與完整 distance distribution。 |
| `published_coordinates(result)` | 只有 `spatial_valid=true` 才回傳可發布座標。 |
| `publish_geometry(...)` | 鎖定 Run、驗證目前 result 未變、更新 event positions/metadata 和 analysis summary。 |

Conflict geometry 不重算 TTC，並且：

- 不覆寫 `ttc_predicted_position`；
- 只寫 `observed_conflict_position`；
- `aerial_position` 是 observed marker 的 compatibility projection；
- 空間失敗時 observed marker 是 NULL，TTC seed 仍保留。

## 9. PostgreSQL 結構

### 9.1 Pose source

`tracking.physical_kinematics_sample` 重要欄位：

| 欄位 | 語意 |
|---|---|
| `bottom_center_x_m/y_m` | 保留的 calibrated detection anchor。 |
| `center_x_m/y_m` | Canonical vehicle center。 |
| `heading_rad` | 原始 derivative heading；可供 QA，不直接作為安全 OBB heading。 |
| `safety_heading_rad` | Stable、physically bounded body heading。 |
| `pose_quality_flags` | inherited/limited/ambiguous 等 pose 品質狀態。 |
| `physical_time_seconds` | 正式時間基準。 |
| `speed_mps` | TTC current-speed prediction 使用的速度。 |

### 9.2 TTC

`analysis.ttc_analysis_run`：目前 TTC calculation header。  
`analysis.fhwa_ttc_sample`：每個 TTC-positive pair/frame 的完整計算證據。

主要欄位：

- `ttc_seconds`
- `solver_ttc_seconds`
- `ttc_resolution_seconds`
- `ttc_interval_censored`
- `predicted_collision_time_seconds`
- `predicted_collision_x_m/y_m`
- 兩車 observed center、heading、class、dimensions、speed
- 兩車 collision pose
- `encounter_type`
- `quality_flags`

### 9.3 Conflict

- `analysis.conflict_analysis_run`：目前 Conflict candidate/geometry header。
- `analysis.conflict_event`：一次 vehicle-pair interaction。
- `analysis.conflict_participant`：對稱排序後的兩名參與者。
- `analysis.conflict_metric_value`：事件 minimum TTC。
- `analysis.conflict_metric_sample`：事件內所有 TTC samples。

`analysis.conflict_event` 的位置欄位必須分開：

| 欄位 | 語意 |
|---|---|
| `ttc_predicted_position` | TTC 模型的未來首次接觸位置；update trigger 禁止原地改寫。 |
| `observed_conflict_position` | observed vehicle-center paths 通過 1 m 規則後的位置。 |
| `aerial_position` | 目前 API/顯示相容用的 observed marker。 |

## 10. Current-result transaction 規則

Migration `036_current_analysis_results.sql` 保證每個 Processing Run 最多只有一筆目前
TTC result 和一筆目前 Conflict result。

- Compatibility `version` 固定為 1。
- 不使用 `max(version)+1`。
- 新 result INSERT 時，database trigger 在同一 transaction 移除舊 result graph。
- 新 samples/events/metrics 任一步失敗，transaction rollback，舊 result 恢復。
- `core.run_stage.attempt` 是執行稽核，不是 calculation-result 版本。
- `analysis.metric_version` 是公式定義 registry，不是同一 Run 的結果歷史。

## 11. API 函數

`backend/ssas_api/conflict_routes.py` 的主要函數：

| 函數 | 責任 |
|---|---|
| `register_conflict_routes(...)` | 將所有 Conflict endpoints 掛到 FastAPI app。 |
| `list_conflicts()` | 回傳目前 analysis、分頁 events、map points、totals 與 filters。 |
| `get_conflict()` | 回傳單一 interaction 的 participants、metrics、geometry 與 QA history。 |
| `review_conflict()` | 寫入人工 QA 決策；不重算 TTC/geometry。 |
| `_event_select()` | 組合事件、participants、metric values 的主查詢。 |
| `_normalise_event(row)` | 將 SQL row 轉成 API event contract。 |
| `_published_conflict_point(point)` | 優先讀取已發布 Conflict Point metadata/coordinates。 |
| `_predicted_collision_point(point)` | 只在 analysis 明確採 predicted-position semantics 時輸出 TTC seed。 |
| `_load_conflict_point_trajectories(...)` | 只為缺少已發布 geometry 的 fallback event 載入軌跡。 |
| `_validate_conflict_point(...)` | fallback 呼叫純數學 geometry；不能取代正式 publication。 |
| `_conflict_totals(points)` | 計算 candidate、spatial valid、rejected 與 effective totals。 |

主要 endpoints：

- `GET /api/runs/{run_id}/conflicts`
- `GET /api/runs/{run_id}/conflicts/{event_id}`
- `PATCH /api/runs/{run_id}/conflicts/{event_id}/qa`

## 12. 自動 Pipeline 的 physical-lineage 強制契約

這次正式 Songshan 重算使用：

```text
persisted physical_kinematics_sample
→ export_physical_csv()
→ stable center + safety_heading + physical time
→ TTC
→ Conflict Point 使用同一 physical lineage
```

自動流程的 TTC／Conflict Point 現在同樣固定為：

```text
Pipeline._export_physical_kinematics()
→ persisted physical-kinematics.csv
→ fhwa_ttc._read_physical_kinematics_csv()
→ publish TTC with physical lineage
→ conflict_geometry reads the identical physical_kinematics_run_id
→ center_x_m / center_y_m only
```

強制條件：

1. `Pipeline.ttc_and_geometry()` 一開始選取該 Run 的 succeeded
   `physical_track_run`、`physical_kinematics_run` 與 `time_basis`，並原子匯出 CSV。
2. 若磁碟上的 TTC JSON 與目前 physical lineage 不一致，舊目錄會先改名保留為 interrupted
   診斷檔，再重新計算，不能因 stage 曾完成便沿用。
3. 若資料庫目前的 TTC candidate lineage 與 selected physical lineage 不一致，TTC 也會重算。
4. `publish_fhwa_ttc.publish()` 拒絕 normalized-track 或任何缺少完整 physical lineage 的輸入。
5. `conflict_geometry.load_candidates()` 先驗證 lineage 屬於相同 Run，再只讀
   `tracking.physical_kinematics_sample.center_x_m/center_y_m`。
6. `conflict_geometry.py` 已移除 `analysis.kinematics_sample` fallback；缺少 physical lineage
   會明確失敗，不會靜默切換座標系。

這代表未來 Run 若尚未建立正式 physical time／physical kinematics，流程會在 TTC 前明確
停止；系統不會用 `frame/fps` 或 legacy smoothed coordinates 假裝完成正式安全分析。

受影響範圍只包含後臺 TTC／Conflict Point source adapter、publisher gate 與稽核 Artifact。
其他 metric calculators 仍保留其各自輸入流程；前端與既有 PostgreSQL result 均未修改。

已完成驗證：

- 自動 pipeline regression test 驗證 TTC 使用 `physical-kinematics.csv`，不呼叫 normalized exporter。
- regression test 驗證已完成的 legacy candidate 仍會觸發 physical TTC 重算。
- publisher test 驗證 normalized-track TTC publication 被拒絕。
- Conflict Point test 驗證缺少 physical lineage 被拒絕，且正式 loader 不含 legacy query。
- 完整 Python suite：319 passed。
- `workers/analysis_healthcheck.py`：passed。

## 13. 測試位置

| 測試 | 覆蓋範圍 |
|---|---|
| `tests/test_vehicle_pose.py` | stopped jitter、半車長 offset、predicted heading bound。 |
| `tests/test_physical_kinematics.py` | physical-time smoothing 與 derivatives。 |
| `tests/test_physical_safety.py` | physical CSV lineage、stable heading adapter。 |
| `tests/test_fhwa_ttc.py` | OBB、首次接觸、observed overlap QA、censor、interaction grouping。 |
| `tests/test_conflict_point.py` | 1 m tolerance、intersection、closest approach、arrival gap、parallel representative。 |
| `tests/test_conflict_geometry_publish.py` | marker publication 與 summary。 |
| `tests/test_conflict_routes.py` | API query、event detail、map-point contract。 |
| `tests/test_full_analysis.py` | pipeline method registry 與 stage orchestration。 |

目前完整 suite：316 tests passed。Runtime healthcheck passed。
