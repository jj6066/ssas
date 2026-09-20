# DRAC v3 計算與資料規格

## 結論

DRAC v3 已依 current persisted physical vehicle pose 重新計算並寫入 PostgreSQL。
它使用 `center_x_m/center_y_m`、`safety_heading_rad`、物理時間與物理速度，車身
為 vehicle-center OBB；不讀取 SUMO device、lane、leader、`minGap` 或 legacy
kinematics。

DRAC（Deceleration Rate to Avoid a Crash）在本專案表示：對每個 current TTC
collision-course observation，讓其中一車立即採固定減速度、另一車維持當時速度，
以數值搜尋可消除未來 OBB 重疊的最小減速度。這是採用 FHWA-style TTC 幾何的專案
surrogate，不宣稱是 FHWA SSAM 原生輸出欄位。

## 正式 current result

- processing run：`09d5d9e4-a14c-4c9c-a748-b3ff396f0189`
- Conflict：`75708802-444e-4808-aca1-75c96f72ac19`
- TTC：`a72a751f-ec32-40ea-b8c3-36eb41764e9b`
- SGAP：`6cc73235-ef01-4338-b041-0c59cd10f105`
- DRAC compatibility version 1：`1a893b37-bce5-4e48-bb55-6ffe0a9122c2`
- method：`physical-stable-vehicle-pose-path-obb-immediate-deceleration-drac-v3`
- source signature：`bd35166e496ff0795a5117037d2c32a0145e62a4f2561374fa201b03ff6529f7`

Calculation publications follow the current-state policy. Each Run has at most one DRAC
analysis row; a recalculation inserts compatibility version 1 and the database trigger
transactionally removes the prior DRAC result. A failed publication rolls the transaction
back and leaves the prior working result intact.

## 母體與 lineage

母體是 current Conflict/TTC 的 40 個連續 vehicle-pair interactions，共 259 個 TTC
collision-course samples：29 個 `following_or_lane_change`、10 個
`crossing_or_merging`、1 個 `oncoming`。DRAC calculator、publisher 與 standalone
rebuild 都要求下列來源具有相同 lineage：

- `time_basis_id = 65b61c72-01be-443d-b5ca-7ad7ead6b6ac`
- `physical_track_run_id = f658b26e-9017-4a22-97fe-e7e41e088a8a`
- `physical_kinematics_run_id = 2c769b75-2c67-4626-936f-7d9678428c32`
- position：`tracking.physical_kinematics_sample.center_x_m/center_y_m`
- heading：`tracking.physical_kinematics_sample.safety_heading_rad`
- speed：`tracking.physical_kinematics_sample.speed_mps`
- time：physical time

SGAP v5 的 current ID 與 source signature 只用來確認共同 physical lineage；DRAC
不讀取 SGAP 數值，也不使用 `closing_speed²/(2×SGAP)` shortcut。TTC 提供 interaction
與 candidate sample provenance；DRAC 的減速度值由 OBB 反事實模擬自行求得。

## 單一樣本計算

每個 TTC candidate time 分別測試：

1. 車輛 A 立即採固定減速度，車輛 B 維持觀測速度。
2. 車輛 B 立即採固定減速度，車輛 A 維持觀測速度。
3. 兩車沿 persisted physical path 前進，未來 heading 受車種 yaw-rate 與行駛距離
   turn-radius 上限約束，不能因下一個 path point 瞬間旋轉 OBB。
4. 在 5 秒 horizon 內每 0.01 秒檢查 OBB overlap，以二分搜尋找出各車能消除重疊
   的最小固定減速度，容差 0.001 m/s²。
5. 取兩個可行 participant values 中較小者為 sample DRAC；事件值取全部 finite
   sample DRAC 的最大值。

減速車沿路徑的行駛距離為：

```text
s(τ) = vτ - 0.5aτ²                 τ < v/a
s(τ) = v²/(2a)                     τ ≥ v/a

DRAC(t) = min(車輛A可行減速度, 車輛B可行減速度)
event DRAC = max(DRAC(t))
```

`DRAC = 0` 是合法值，代表以 DRAC scan resolution 重播時不需減速即可避免重疊。
`DRAC = NULL` 表示任一車單獨立即減速仍無法消除預測重疊，或缺少同步幾何；NULL
不會轉填為 0。本批 26 個 sample 為 `no_feasible_single_vehicle_deceleration`，但
每個 interaction 都至少有一個 finite sample，因此 40 個 event values 全部 finite。

## TTC 次影格區間

current TTC 保留 raw continuous solver value，但小於 0.265487 秒 observation interval
的結果只以 interval-censored 值發布。DRAC 每個 sample 同時保存：

- `source_ttc_seconds`：正式 interval-censored TTC；
- `source_solver_ttc_seconds`：raw continuous solver value；
- `source_ttc_resolution_seconds`：該影片的 observation interval；
- `source_ttc_interval_censored` 與同名 QA flag。

36 個 sample 帶此旗標；其中 18 個成為 event maximum 的 selected sample。DRAC
說明不顯示 raw 毫秒精度，而寫成「原 TTC 落在小於 0.265 秒的觀測區間」。數值
DRAC 保留反事實 OBB solver 的原結果並標記 QA，沒有截斷。5 個 ≥15 m/s² 的極端
事件全都屬於此 interval-censored source-TTC 類型。

## 參數與正式結果

| 參數 | v3 值 |
|---|---:|
| prediction horizon | 5.0 s |
| OBB collision scan step | 0.01 s |
| deceleration search tolerance | 0.001 m/s² |
| maximum searched deceleration | 1000 m/s² |
| reaction time | 0 s |
| extreme DRAC QA flag | ≥15 m/s² |
| event aggregation | maximum |

`15 m/s²` 僅為 QA flag，不是風險通過／不通過門檻。

| 項目 | 數量／數值 |
|---|---:|
| encounter 總數／finite event values | 40／40 |
| event DRAC = 0／NULL | 0／0 |
| samples／finite／NULL | 259／233／26 |
| interval-censored source TTC samples／selected events | 36／18 |
| DRAC ≥15 m/s² events／samples | 5／6 |
| event min／median／mean／max | 0.166016／4.513672／8.473975／72.155273 m/s² |

分 encounter type：

| 類型 | finite events | median | max |
|---|---:|---:|---:|
| following／lane-change | 29 | 4.543945 | 72.155273 |
| crossing／merging | 10 | 4.735840 | 46.532227 |
| oncoming | 1 | 0.664063 | 0.664063 |

最大值發生在 physical time `00:33:23.875`：V339 速度 3.095 m/s，source raw
solver TTC 為 0.03875 秒，因此正式 TTC 只表示 `<0.265487 s`；立即固定減速度
72.155273 m/s² 才能在本模型中消除預測 OBB overlap。此值保留並同時帶
`extreme_drac` 與 `source_ttc_interval_censored`，供 pose、path 與模型 QA。

## PostgreSQL、API 與 artifacts

- `analysis.drac_analysis_run`：唯一 current DRAC result、來源與摘要。
- `analysis.conflict_metric_value`：40 個 event maxima、說明與 machine-readable
  `calculation_inputs`。
- `analysis.conflict_metric_sample`：259 個逐時 sample values／NULL 與 QA flags。
- `source_sgap_analysis_run_id`：current SGAP lineage；`sgap_values_used=false`。
- `source_ttc_analysis_run_id`：current TTC/interaction provenance。
- 40 個說明長度 90–94 字，全部低於程式的 150 字限制。

既有 authenticated generic surrogate-safety／conflict APIs 直接讀取 current metric
tables，不需 frontend 變更。完整可重現 artifacts 位於：

`/home/eric/data/trans/songshan13/projects/runs/09d5d9e4-a14c-4c9c-a748-b3ff396f0189/safety/current-physical-stable-pose-drac/`

## 實作與驗證

- 計算：`aerialdata/fhwa_drac.py`
- standalone rebuild：`aerialdata/rebuild_drac.py`
- 發布：`aerialdata/publish_fhwa_drac.py`
- 說明模板：`aerialdata/metric_descriptions.py`
- pipeline：`aerialdata/full_analysis.py`、`aerialdata/rebuild_physical_safety.py`
- 測試：`tests/test_fhwa_drac.py`、`tests/test_full_analysis.py`

驗證證據：focused tests 32 passed；完整 Python suite 327 passed；analysis
healthcheck passed。Forced-rollback publication 後 DRAC row count 仍為 0，之後才
正式 commit；commit 後再執行一次 replacement dry-run，rollback 後仍保留原 current
ID 與唯一 row。獨立 audit 將 259 個 DRAC samples 全部連回 TTC 與 persisted physical
speed，最大 speed error 為 0；240 個可行 participant deceleration boundaries 都在
結果值無 overlap、低 0.001 m/s² 仍 overlap，candidate selection、event maximum、
interval counts 與 descriptions mismatch 全為 0。Worker restart 後 service active，
`/api/health` 回傳 HTTP 200。
