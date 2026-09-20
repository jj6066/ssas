# MDRAC v3 計算與資料規格

## 結論

MDRAC v3 已依 current persisted physical vehicle pose、current TTC 與 current DRAC
重新計算並寫入 PostgreSQL。它使用 vehicle-center position、stable safety heading、
physical time/speed 與 bounded future yaw；不使用 SUMO device、lane、leader、
`minGap`、legacy kinematics 或 Conflict Point 的 observed geometry。

MDRAC（Modified Deceleration Rate to Avoid a Crash）在本專案表示：先維持當時速度
經過固定 1.000 秒 perception–reaction time（PRT），再由其中一車採固定減速度，
求出可消除預測 OBB overlap 的最小值。1 秒是模型參數，不是從影片推定的個別
駕駛反應時間；數值是反事實避撞需求，不是觀測到的實際煞車能力。MDRAC 不是
FHWA SSAM 原生輸出。

## 正式 current result

- processing run：`09d5d9e4-a14c-4c9c-a748-b3ff396f0189`
- Conflict：`75708802-444e-4808-aca1-75c96f72ac19`
- TTC：`a72a751f-ec32-40ea-b8c3-36eb41764e9b`
- SGAP：`6cc73235-ef01-4338-b041-0c59cd10f105`
- DRAC：`1a893b37-bce5-4e48-bb55-6ffe0a9122c2`
- MDRAC compatibility version 1：`ae5d8d71-3572-4d4d-a192-166489780f89`
- method：`physical-stable-vehicle-pose-path-obb-delayed-deceleration-mdrac-v3`
- source signature：`071e76abe1aad940101a7eeb3e6ea4b1a44bf4c93042432409f71af61759a0ec`

MDRAC follows the current-state policy. Each Run has at most one row; a new
publication transactionally replaces the current MDRAC and keeps compatibility
`version=1`. Publication failure rolls back to the prior working result.

## 母體與 lineage

母體為 current TTC/Conflict 的 40 個 continuous vehicle-pair interactions、259 個
collision-course samples：29 個 `following_or_lane_change`、10 個
`crossing_or_merging`、1 個 `oncoming`。Calculator、standalone rebuild 與 publisher
都要求 TTC、SGAP、DRAC、Conflict 及輸入 CSV 具有相同 persisted physical lineage：

- `time_basis_id = 65b61c72-01be-443d-b5ca-7ad7ead6b6ac`
- `physical_track_run_id = f658b26e-9017-4a22-97fe-e7e41e088a8a`
- `physical_kinematics_run_id = 2c769b75-2c67-4626-936f-7d9678428c32`
- position：`tracking.physical_kinematics_sample.center_x_m/center_y_m`
- heading：`tracking.physical_kinematics_sample.safety_heading_rad`
- speed：`tracking.physical_kinematics_sample.speed_mps`
- time：physical time

Current DRAC 提供同 event/frame 的 immediate-reaction lower bound 及 lineage；current
SGAP 只作 physical-lineage consistency，`sgap_values_used=false`。MDRAC 不以 SGAP
或 `closing_speed/[2×(TTC−PRT)]` shortcut 取代二維 OBB numerical solver。

## 單一樣本計算

令反應後時間 `u=max(0,τ−PRT)`，減速車的 path travel distance 為：

```text
s(τ) = vτ                                      τ ≤ PRT
s(τ) = v·PRT + vu − 0.5au²                    0 < u < v/a
s(τ) = v·PRT + v²/(2a)                        u ≥ v/a
```

每個 TTC sample 分別模擬 A 延遲後減速與 B 延遲後減速。兩個 vehicle-center OBB
沿 persisted physical path 移動；heading change 受 vehicle-class yaw rate 及 travelled-
distance turn radius 限制，不能由下一個 path point 瞬間旋轉。未來 5 秒以 0.01 秒
掃描 OBB overlap，二分搜尋容差為 0.001 m/s²、上限 1000 m/s²。

```text
candidate(t) = min(A 的可行延遲減速度, B 的可行延遲減速度)
MDRAC(t) = max(current DRAC(t), candidate(t))
event MDRAC = max(所有 finite MDRAC(t))
```

`MDRAC≥DRAC` 是一致性保護。本批沒有 sample 實際需要套用 DRAC lower bound，但
程式仍保留此不變量。

## 適用性與 NULL

- `collision_before_reaction_complete`：formal TTC ≤1.000 秒，PRT 結束前已預測
  OBB overlap，沒有有限延遲反應解。
- `source_immediate_drac_unavailable`：TTC >1 秒，但同一 event/frame 的 current
  immediate DRAC 已無可行單車減速解；延遲模型不建立更有利的有限解。
- `no_feasible_delayed_deceleration`：source DRAC finite，但等待 PRT 後任一車單獨
  減速仍無法消除 overlap。
- `insufficient_geometry`：缺少必要的 synchronized physical pose。

`MDRAC=0` 是合法值，表示不需減速；本批沒有零值。若一個 interaction 同時有
finite samples 與 reaction-before-overlap samples，event 仍保存最大 finite value，
但必帶 `contains_collision_before_reaction_complete`。因此這類數值不得脫離 QA
flag 單獨解讀。若沒有任何 finite sample，event value 為 NULL。

## TTC observation interval

每個 MDRAC sample 保存 formal TTC、raw continuous solver TTC、0.265487 秒 physical
observation interval 與 interval-censoring 狀態。36 個 samples 的 raw TTC 低於單一
observation interval；26 個 events 含至少一個此類 sample。若 NULL event 的 selected
sample 為 interval-censored，description 寫成「TTC 落在小於 0.265 秒的觀測區間」，
不呈現毫秒級假精度；本批有 2 個這類 selected events。

## 正式結果

| 項目 | 數量／數值 |
|---|---:|
| encounters／finite／NULL | 40／35／5 |
| MDRAC event = 0 | 0 |
| samples／finite／NULL | 259／81／178 |
| reaction-before-complete samples | 163 |
| source immediate DRAC unavailable samples | 4 |
| no feasible delayed-deceleration samples | 11 |
| events containing reaction-before-complete samples | 37 |
| near-PRT-boundary samples／selected events | 10／9 |
| event min／median／mean／max | 0.613281／9.993164／23.574107／167.158203 m/s² |

| encounter type | finite／total | median | max |
|---|---:|---:|---:|
| following／lane-change | 25／29 | 9.993164 | 167.158203 |
| crossing／merging | 9／10 | 11.931641 | 68.940430 |
| oncoming | 1／1 | 2.231445 | 2.231445 |

最大值在 physical time `00:07:52.795`：source TTC 1.00875 秒，只比 1 秒 PRT
多 0.00875 秒；V87 速度 2.799 m/s，numerical solver 的需求減速度為
167.158203 m/s²。此值保留並標記 `mdrac_near_reaction_boundary`；它表示固定 PRT
假設下幾乎沒有剩餘煞車時間，不代表車輛實際可產生此減速度。該 interaction 另有
5 個 samples 在反應完成前已預測 overlap。

## PostgreSQL、API 與 artifacts

- `analysis.mdrac_analysis_run`：唯一 current MDRAC result、公式、來源與摘要。
- `analysis.conflict_metric_value`：40 個 event rows，其中 35 finite、5 NULL。
- `analysis.conflict_metric_sample`：259 個 sample rows，其中 81 finite、178 NULL。
- `source_ttc_analysis_run_id`、`source_sgap_analysis_run_id` 與
  `source_drac_analysis_run_id` 都指向 current physical results。
- 40 個專屬 descriptions 長度為 84–114 字，低於 150 字限制。

既有 authenticated generic surrogate-safety／conflict APIs 直接讀取 current metric
tables，不需 frontend 變更。可重現 artifacts 位於：

`/home/eric/data/trans/songshan13/projects/runs/09d5d9e4-a14c-4c9c-a748-b3ff396f0189/safety/current-physical-stable-pose-mdrac/`

## 實作與驗證

- 計算：`aerialdata/fhwa_mdrac.py`
- standalone rebuild：`aerialdata/rebuild_mdrac.py`
- 發布：`aerialdata/publish_fhwa_mdrac.py`
- 說明模板：`aerialdata/metric_descriptions.py`
- pipeline：`aerialdata/full_analysis.py`、`aerialdata/rebuild_physical_safety.py`
- 測試：`tests/test_fhwa_mdrac.py`、`tests/test_full_analysis.py`

驗證結果：focused MDRAC/DRAC/pipeline tests 25 passed；完整 Python suite 330
passed；analysis healthcheck passed。第一次 forced-rollback publication 後資料庫仍為
0 MDRAC rows，commit 後再做 replacement dry-run，rollback 保留原 current ID 與
唯一 version-1 row。獨立 audit 將 259 samples 全部連回 source TTC、DRAC 與
persisted physical speed，最大 speed error 為 0；82 個 feasible participant
boundaries 都在結果值不 overlap、低 0.001 m/s² 仍 overlap。Applicability、candidate
selection、DRAC lower bound、event aggregation、interval description 與 summary
mismatch 全為 0。Worker restart 後 service active，Nginx `/api/health` 回傳 HTTP 200。
