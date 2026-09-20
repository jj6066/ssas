# Surrogate Safety Measures（SSMs）資料庫設計

## 英文通稱

TTC、PET、PPET、TGAP、SGAP、DRAC、MDRAC、BR 的英文通稱為：

**Surrogate Safety Measures（SSMs）**

中文通常譯為「替代性安全指標」或「交通安全替代指標」。其他常見英文名稱：

- **Traffic Conflict Indicators**：交通衝突指標。
- **Surrogate Measures of Safety**：安全替代衡量指標。

本專案的系統、API、資料庫及文件統一使用 **Surrogate Safety Measures
(SSMs)**。

## 指標清單

| Code | 英文名稱 | 中文名稱 | 單位 | 危險方向 |
|---|---|---|---|---|
| TTC | Time to Collision | 碰撞時間 | s | 越低越危險 |
| PET | Post-Encroachment Time | 後侵入時間 | s | 越低越危險 |
| PPET | Predictive Post-Encroachment Time | 預測後侵入時間 | s | 越低越危險 |
| TGAP | Time Gap | 時間車頭距 | s | 越低越危險 |
| SGAP | Space Gap | 空間間距 | m | 越低越危險 |
| DRAC | Deceleration Rate to Avoid a Crash | 避免碰撞所需減速度 | m/s² | 越高越危險 |
| MDRAC | Modified Deceleration Rate to Avoid a Crash | 修正避撞所需減速度 | m/s² | 越高越危險 |
| BR | Brake Rate | 煞車率 | m/s² | 越高越危險 |

## 資料庫架構

本專案不為 8 個指標各建立一套重複的事件表，而是使用「共用指標 registry、
共用事件結果，以及需要完整來源版本的分析稽核表」：

```text
analysis.metric_definition
  └─ analysis.metric_version
       ├─ analysis.conflict_metric_value
       └─ analysis.conflict_metric_sample

analysis.conflict_analysis_run
  └─ analysis.conflict_event
       ├─ analysis.conflict_participant
       ├─ analysis.conflict_metric_value
       └─ analysis.conflict_metric_sample

analysis.ttc_analysis_run
  └─ analysis.road_section_ttc_sample
       └─ 聚合成 conflict_event + TTC metric value

analysis.pet_analysis_run
  └─ analysis.conflict_pet_result
       └─ 連接既有 conflict_event

analysis.ppet_analysis_run
  ├─ analysis.conflict_ppet_result
  └─ analysis.conflict_ppet_sample
       └─ 連接既有 PET conflict point 與 conflict_event

analysis.sgap_analysis_run
  └─ 指向 source TTC/conflict versions 與 SGAP metric version
       ├─ analysis.conflict_metric_value
       └─ analysis.conflict_metric_sample

analysis.tgap_analysis_run
  └─ 指向 source SGAP/TTC/conflict versions 與 TGAP metric version
       ├─ analysis.conflict_metric_value
       └─ analysis.conflict_metric_sample
```

## 共用指標定義

### `analysis.metric_definition`

記錄「這是什麼指標」。

| 欄位 | 用途 |
|---|---|
| `id` | 指標 UUID |
| `code` | TTC、PET、PPET、TGAP、SGAP、DRAC、MDRAC、BR |
| `name` | 英文全名 |
| `unit` | s、m、m/s² |
| `danger_direction` | lower、higher、two_sided、contextual |
| `applicable_encounters` | 適用事件類型 |
| `source_system` | observed、sumo、custom、multiple |
| `validation_status` | draft、validated、deprecated |
| `description` | 中文或補充說明 |

目前 8 個 SSM 都已註冊，但 `validation_status` 仍為 `draft`。

### `analysis.metric_version`

記錄「使用哪一版公式與參數」。新公式建立新版本，不覆寫舊版本。

| 欄位 | 用途 |
|---|---|
| `id` | 指標版本 UUID |
| `metric_definition_id` | 連接指標定義 |
| `version` | 公式版本名稱 |
| `formula` | 完整公式 |
| `threshold` | 門檻 JSON |
| `parameters` | 車長、反應時間等參數 JSON |
| `sumo_version` | 使用的 SUMO 版本 |
| `effective_from` | 生效時間 |
| `approved_by`、`approved_at` | 核准紀錄 |

## 共用衝突事件

### `analysis.conflict_analysis_run`

每次事件聚合都是不可覆寫的分析版本。

| 欄位 | 用途 |
|---|---|
| `id` | conflict analysis ID |
| `run_id` | processing run |
| `sumo_run_id` | SUMO 結果版本 |
| `kinematics_run_id` | 運動學版本 |
| `version` | conflict analysis 版本 |
| `status` | running、succeeded、failed |
| `source_signature` | 輸入資料指紋 |
| `parameters` | 計算參數 |
| `summary` | 事件數、指標分布、幾何統計 |
| `error` | 失敗原因 |
| `started_at`、`finished_at` | 執行時間 |

### `analysis.conflict_event`

| 欄位 | 用途 |
|---|---|
| `id` | 事件 ID |
| `conflict_analysis_run_id` | 所屬 conflict analysis version |
| `run_id` | processing run |
| `event_type` | 事件類型 |
| `encounter_type` | rear_end、lane_change 等 |
| `begin_time_seconds` | 事件開始時間 |
| `critical_time_seconds` | 臨界時間 |
| `end_time_seconds` | 事件結束時間 |
| `geographic_position` | WGS84 位置 |
| `aerial_position` | 航空座標位置 |
| `severity` | critical、high、moderate |
| `evidence_artifact_id` | 證據 artifact |
| `qa_status` | pending、needs_review、approved、rejected |
| `source_system` | observed、sumo、custom |
| `metadata` | frame、lane、品質旗標等 JSON |
| `created_at` | 建立時間 |

### `analysis.conflict_participant`

| 欄位 | 用途 |
|---|---|
| `event_id` | 事件 ID |
| `run_id` | processing run |
| `vehicle_id` | 車輛 ID |
| `role` | ego、foe、other |
| `participant_order` | 參與者順序 |

## 共用指標結果

### `analysis.conflict_metric_value`

儲存事件級指標值。不建立 `ttc_value`、`drac_value` 等固定欄位，而是透過
`metric_version_id` 判斷指標。

| 欄位 | 用途 |
|---|---|
| `event_id` | 所屬事件 |
| `metric_version_id` | 指標及公式版本 |
| `aggregation` | min、max、mean、event_value |
| `value` | 指標數值 |
| `value_time_seconds` | 數值發生時間 |
| `quality_flags` | 品質警告 JSON |

### `analysis.conflict_metric_sample`

儲存可以形成時間曲線的逐幀指標值。

| 欄位 | 用途 |
|---|---|
| `event_id` | 所屬事件 |
| `metric_version_id` | 指標及公式版本 |
| `frame_number` | frame |
| `time_seconds` | 影片時間 |
| `value` | 該 frame 指標值 |
| `quality_flags` | 品質警告 JSON |

TTC、DRAC、MDRAC、BR、SGAP、TGAP 可以使用這兩張共用結果表。PET 是事件級
時間區間，不應製造假的逐幀序列。

## TTC 專屬資料

### `analysis.ttc_analysis_run`

| 欄位 | 用途 |
|---|---|
| `id` | TTC analysis ID |
| `run_id` | processing run |
| `sumo_run_id` | SUMO 版本 |
| `kinematics_run_id` | 運動學版本 |
| `version` | TTC 分析版本 |
| `status` | running、succeeded、failed |
| `method` | TTC 計算方法 |
| `formula` | TTC 公式 |
| `source_signature` | 輸入指紋 |
| `parameters` | 車長、TTC 門檻等 JSON |
| `summary` | TTC 統計 JSON |
| `error` | 錯誤內容 |
| `started_at`、`finished_at` | 執行時間 |

### `analysis.road_section_ttc_sample`

保留 TTC 逐幀公式的輸入與結果，供重算及稽核。

| 欄位 | 用途 |
|---|---|
| `ttc_analysis_run_id` | TTC analysis version |
| `run_id` | processing run |
| `vehicle_id` | 後車 |
| `leader_vehicle_id` | 前車 |
| `frame_number`、`time_seconds` | frame 及影片時間 |
| `lane_id` | 車道 |
| `ego_front_position_m` | 後車前方位置 |
| `leader_front_position_m` | 前車前方位置 |
| `leader_length_m` | 前車長度 |
| `source_residual_gap_m` | 舊 SUMO residual gap，只供稽核 |
| `physical_gap_m` | 實際保險桿間距 |
| `ego_speed_mps` | 後車速度 |
| `leader_speed_mps` | 前車速度 |
| `closing_speed_mps` | 接近速度 |
| `ttc_seconds` | TTC |
| `applicability` | computed、not_closing、nonpositive_gap、missing_input |
| `quality_flags` | 品質旗標 |

逐幀 TTC 經門檻與連續 frame 聚合後，建立 `analysis.conflict_event`，事件最小
TTC 寫入 `analysis.conflict_metric_value`。

## PET 專屬資料

### `analysis.pet_analysis_run`

| 欄位 | 用途 |
|---|---|
| `id` | PET analysis ID |
| `run_id` | processing run |
| `source_conflict_analysis_run_id` | 來源 conflict analysis version |
| `kinematics_run_id` | 軌跡版本 |
| `metric_version_id` | PET 公式版本 |
| `version` | PET analysis 版本 |
| `status` | running、succeeded、failed |
| `method`、`formula` | 計算方法與公式 |
| `source_signature` | 輸入指紋 |
| `parameters` | 1 m、軌跡窗口、5 s 門檻、車長等 JSON |
| `summary` | 計算當時統計快照 |
| `error` | 錯誤內容 |
| `started_at`、`finished_at` | 執行時間 |

### `analysis.conflict_pet_result`

| 欄位群組 | 欄位 |
|---|---|
| 版本／事件 | `pet_analysis_run_id`、`source_conflict_analysis_run_id`、`source_event_id`、`run_id` |
| 事件快照 | `encounter_type`、`qa_status_snapshot` |
| 參與者 | `participant_1_vehicle_id`、`participant_2_vehicle_id` |
| 幾何 | `geometry_valid`、`effective_conflict`、`conflict_x_m`、`conflict_y_m`、`path_separation_m` |
| 通過順序 | `encroaching_vehicle_id`、`subsequent_vehicle_id` |
| 車長 | `encroaching_vehicle_length_m` |
| 時間 | `encroaching_arrival_time_seconds`、`encroaching_departure_time_seconds`、`subsequent_arrival_time_seconds` |
| 指標 | `reference_arrival_gap_seconds`、`pet_seconds`、`within_threshold` |
| 品質 | `applicability`、`quality_flags` |

PET 目前不重複寫入 `analysis.conflict_metric_value`。API 應連接
`analysis.conflict_pet_result`，再投影成 `event.pet` 或供前端使用的
`event.metrics.PET`。

## PPET 專屬資料

### `analysis.ppet_analysis_run`

不可覆寫的 PPET analysis version。主要欄位為 `run_id`、
`source_conflict_analysis_run_id`、`source_pet_analysis_run_id`、
`kinematics_run_id`、`metric_version_id`、`version`、`status`、`method`、
`formula`、`prediction_model`、`source_signature`、`parameters`、`summary`、
`error`、`started_at`、`finished_at`。

### `analysis.conflict_ppet_result`

每個 TTC 候選一筆事件級結果，保存 validated conflict point、QA snapshot、
observed arrival times、prediction sample count、事件最小 PPET，以及最小值
當時兩車的順序、距離、速度和預測到達／離開時間。無法計算者保留明確
`applicability`，不補假值。

### `analysis.conflict_ppet_sample`

保存 pre-encroachment PPET 時序，包括 frame/time、預測先後車、剩餘觀測
路徑距離、當下速度、預測到達時間、第一車預測離開時間、PPET、threshold、
overlap 與 quality flags。

## SGAP 分析版本與共用結果

### `analysis.sgap_analysis_run`

SGAP 使用每個 Run 唯一的 current analysis row 記錄來源；重新發布時在同一交易
替換舊 row，compatibility `version` 固定為 1。事件最小值與逐幀時序仍存入共用
metric tables。主要欄位是 `run_id`、
`source_conflict_analysis_run_id`、`source_ttc_analysis_run_id`、
`metric_version_id`、`version`、`status`、`method`、`formula`、
`source_signature`、`parameters`、`summary`、`error`、`started_at` 及
`finished_at`。

現行 SGAP v1 為 `6cc73235-ef01-4338-b041-0c59cd10f105`，使用 persisted physical
vehicle-center OBB longitudinal bumper clearance；保存 40 個事件值及 1,327 個
physical-time samples。Modeled OBB overlap 不寫成零，公式不扣除 SUMO `minGap`。
完整規格見 `docs/sgap.md`。

## TGAP 分析版本與共用結果

### `analysis.tgap_analysis_run`

TGAP 使用每個 Run 唯一的 current analysis row，綁定 source conflict、SGAP 與
TTC current results；重新發布時交易式替換且 compatibility version 固定為 1。
事件最小值與逐幀時序存入共用 metric tables。主要欄位為
`run_id`、三個 source analysis IDs、`metric_version_id`、`version`、`status`、
`method`、`formula`、`source_signature`、`parameters`、`summary`、`error` 及
時間欄位。

現行 TGAP v1 為 `1bf43e5f-1a47-4060-b286-f0e397ef9c48`，使用 current physical
SGAP 除以 same-frame persisted physical follower speed，保存 40 個事件值及
1,327 個 samples。完整規格見 `docs/tgap.md`。

## DRAC 分析版本與共用結果

### `analysis.drac_analysis_run`

DRAC 使用每個 Run 唯一的 current analysis row，綁定 source conflict、SGAP 與
TTC current results；重新發布時交易式替換且 compatibility version 固定為 1。
事件最大值與逐幀時序存入共用 metric tables。主要欄位為
`run_id`、三個 source analysis IDs、`metric_version_id`、`version`、`status`、
`method`、`formula`、`source_signature`、`parameters`、`summary`、`error` 及時間
欄位。

現行 DRAC v1 為 `1a893b37-bce5-4e48-bb55-6ffe0a9122c2`，使用 physical stable-pose
path OBB 的雙 participant immediate-deceleration numerical search；SGAP 僅作
lineage consistency，不使用其數值。保存 40 個 event maxima 與 259 個 TTC
candidate samples。完整規格見 `docs/drac.md`。

## MDRAC 分析版本與共用結果

### `analysis.mdrac_analysis_run`

MDRAC 使用每個 Run 唯一的 current analysis row，綁定 source conflict、SGAP、
TTC 與 DRAC current results；重新發布時交易式替換且 compatibility version 固定
為 1。事件最大有限值與逐幀序列存入共用 metric tables。
主要欄位除共同的 `run_id`、`version`、`status`、`metric_version_id`、公式、
參數、摘要與時間欄位外，也包含四個 `source_*_analysis_run_id`。

現行 MDRAC v1 為 `ae5d8d71-3572-4d4d-a192-166489780f89`，以 fixed 1.0 s PRT
及 physical stable-pose path OBB 執行雙 participant delayed-deceleration numerical
search，並以 same-sample current DRAC 作 lower bound。共保存 40 個 event rows 與
259 個 samples；35 個事件有 finite value、5 個事件為 NULL。完整規格見
`docs/mdrac.md`。

## BR 分析版本與共用結果

### `analysis.br_analysis_run`

BR 使用獨立、不可覆寫的 analysis version，綁定 source conflict、TTC、
kinematics 與 observed-trajectory SUMO replay runs。主要欄位為 `id`、`run_id`、
四個 `source_*_run_id`、`metric_version_id`、`version`、`status`、`method`、
`formula`、`source_signature`、`parameters`、`summary`、`error`、`started_at` 與
`finished_at`。事件最大值與逐幀值存入共用 metric tables。

現行 BR v1 為 `dc7b00a5-cda1-4e78-8fbf-9a79a06e16f7`，使用前／後幀中央速度
差計算當前幀加速度，再取 `max(0, -central_acceleration)`。共保存 124 個事件
rows 及 499 個 samples；107 個事件有值、17 個事件為 NULL。合法的非煞車值
為 0，不可靠身分或不完整三幀序列才是 NULL。完整前端介接規格見
`docs/br.md`。

## 八個指標目前狀態

| 指標 | Registry | 現行新版結果 | 儲存位置 |
|---|---:|---:|---|
| TTC | 有 | 已完成 | TTC 專屬表＋共用事件表 |
| PET | 有 | 待 current physical lineage 重算 | PET 專屬表 |
| DRAC | 有 | 已完成 current v1 | DRAC analysis run＋共用事件／逐幀表 |
| MDRAC | 有 | 已完成 current v1 | MDRAC analysis run＋共用事件／逐幀表 |
| BR | 有 | 待 current physical lineage 重算 | BR analysis run＋共用事件／逐幀表 |
| SGAP | 有 | 已完成 current v1 | SGAP analysis run＋共用事件／逐幀表 |
| TGAP | 有 | 已完成 current v1 | TGAP analysis run＋共用事件／逐幀表 |
| PPET | 有 | 待 current physical lineage 重算 | PPET 專屬事件＋逐時預測表 |

## 八項指標聯合驗證

2026-09-12 的 physical vehicle-center／stable-heading 決策使舊的 124-event 聯合
稽核不再代表 current lineage。TTC、Conflict Point、SGAP、TGAP、DRAC、MDRAC
已依新 lineage 完成；PET、PPET、BR 必須依序各自重算、稽核與發布。全部完成前
不得把舊的聯合計數當成現況。

## QA 與 current-state results

`analysis.conflict_pet_result.qa_status_snapshot` 與 `effective_conflict` 是 PET
計算當時的稽核快照，人工審查後不應修改。介面目前有效狀態必須動態使用：

```sql
conflict_pet_result.geometry_valid
AND conflict_event.qa_status <> 'rejected'
```

因此人工排除不需要重算 TTC 或 PET，也不修改舊 analysis version。API 重新
聚合目前 `conflict_event.qa_status` 後，即可同步更新統計、清單與鳥瞰圖。

## 相關文件與 schema

- `migrations/001_initial_schema.sql`
- `migrations/014_road_section_conflicts.sql`
- `migrations/015_physical_gap_ttc.sql`
- `migrations/017_observed_pet.sql`
- `migrations/018_predicted_pet.sql`
- `migrations/019_physical_gap_sgap.sql`
- `migrations/020_physical_gap_tgap.sql`
- `migrations/021_physical_gap_drac.sql`
- `migrations/022_physical_gap_mdrac.sql`
- `migrations/023_clean_central_speed_br.sql`
- `deploy/audit-all-safety-metrics.sh`
- `deploy/audit-all-safety-metrics.sql`
- `docs/pet.md`
- `docs/ppet.md`
- `docs/sgap.md`
- `docs/tgap.md`
- `docs/drac.md`
- `docs/mdrac.md`
- `docs/br.md`
