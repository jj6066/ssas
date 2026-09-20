# TGAP physical vehicle-center 計算與資料規格

日期：2026-09-13  
目前方法：`physical-vehicle-center-space-gap-over-follower-speed-tgap-v3`

## 結論

TGAP 是同一物理時刻的縱向車間距除以跟隨車速度：

```text
TGAP(t) = current physical SGAP(t) / physical follower speed(t)
event TGAP = min(事件內全部有限 TGAP(t))
```

本版本只接受目前的 physical vehicle-center SGAP v5，並從同一份 persisted
`tracking.physical_kinematics_sample` 讀取跟隨車速度。它不使用 normalized CSV、
legacy kinematics、SUMO lane／leader／`minGap` 或 TTC 數值。TTC 只提供 vehicle-pair
interaction 與時間窗 provenance。

FHWA SSAM 沒有 TGAP 原生欄位，因此本方法是影片衍生的縱向 time gap，不能稱為
FHWA TGAP。

## 正式結果

- Processing Run：`09d5d9e4-a14c-4c9c-a748-b3ff396f0189`
- Conflict Point：`75708802-444e-4808-aca1-75c96f72ac19`
- TTC：`a72a751f-ec32-40ea-b8c3-36eb41764e9b`
- SGAP：`6cc73235-ef01-4338-b041-0c59cd10f105`
- TGAP version 1：`1bf43e5f-1a47-4060-b286-f0e397ef9c48`
- metric version：
  `physical-vehicle-center-space-gap-over-follower-speed-tgap-v3-physical-time-v1`
- source signature：
  `c81d6669aaf9222f3b0c32f932b4064aa6b7ce9599bf8d23c1478d17873a2c64`
- physical track：`f658b26e-9017-4a22-97fe-e7e41e088a8a`
- physical kinematics：`2c769b75-2c67-4626-936f-7d9678428c32`
- time basis：`65b61c72-01be-443d-b5ca-7ad7ead6b6ac`

| 項目 | 數量／數值 |
|---|---:|
| vehicle-pair interactions | 40 |
| 有限 TGAP | 20 |
| source SGAP 無 follower-leader 關係 | 14 |
| source SGAP 因 modeled OBB overlap 為 NULL | 6 |
| TGAP = 0 | 0 |
| 同步樣本 | 1,327 |
| 可計算樣本 | 81 |
| source SGAP 不適用樣本 | 1,246 |
| 事件最小值 | 0.019152 s |
| 事件中位數 | 0.224999 s |
| 事件平均值 | 0.260163 s |
| 事件最大值 | 0.632716 s |

81 個可計算樣本的 min／median／mean／max 為
0.019152／0.575000／0.682801／2.642797 秒。所有可計算樣本的 physical follower
speed 都大於零；本批沒有 stationary-follower 或 missing-speed NULL。

## Lineage 與適用性

計算與發布共同核對 TGAP artifact、current SGAP、current Conflict Point 與 current
TTC 的下列欄位，任一缺少或不同即停止：

- `time_basis_id`
- `physical_track_run_id`
- `physical_kinematics_run_id`
- `time_source_kind`
- physical start/end time、seconds per frame、time uncertainty

適用條件如下：

1. current SGAP sample 必須有正的 physical longitudinal bumper clearance；
2. SGAP 已建立同向 follower／leader 關係；
3. 同一 vehicle、frame 的 persisted physical follower speed 必須大於
   `0.000001 m/s`；
4. event value 是所有有限 sample 的最小值。

SGAP 為 NULL 時 TGAP 必須為 NULL。SGAP 因 modeled OBB overlap 而不適用的六個
事件，在 TGAP 保留專屬 applicability 與 QA flags；這不能描述成影片中的實際碰撞，
也不能改寫成 TGAP 0。若未來出現適用 SGAP 但跟隨車未行駛，TGAP 同樣為 NULL，
不保存無限大。

## 空間解析度傳遞

TGAP 的分子使用正式發布的 SGAP，而不是繞過解析度規則改用 raw gap。唯一一個
SGAP 低於 0.03 m/pixel 空間解析度的 sample：

- raw SGAP：`0.0269777439 m`
- published SGAP：`0.03 m`
- physical follower speed：`1.2815769910 m/s`
- raw TGAP：`0.0210504278 s`
- published TGAP：`0.0234086600 s`

artifact 同時保存 raw 值、正式值及
`tgap_derived_from_interval_censored_sgap` flag。這是輸入空間解析度的傳遞，
不是 TGAP 風險 threshold。目前沒有設定正式 TGAP 風險門檻。

## 程式與資料流

```text
current SGAP v5 samples
  + matching physical-kinematics CSV
  -> exact follower vehicle + frame speed lookup
  -> SGAP / follower speed
  -> interaction minimum
  -> transactional PostgreSQL current result
```

| 程式 | 主要責任 |
|---|---|
| `aerialdata/rebuild_tgap.py` | 只重算 TGAP；匯出 current physical kinematics，支援 dry-run 或 publish |
| `aerialdata/video_tgap.py` | lineage 驗證、sample 計算、event aggregation、raw/censored audit artifact |
| `aerialdata/publish_video_tgap.py` | 核對 current SGAP／Conflict／TTC 與 physical lineage，交易式替換 current TGAP |
| `aerialdata/metric_descriptions.py` | physical-time、NULL、overlap QA 與有限值說明 |
| `aerialdata/full_analysis.py` | automatic pipeline 中 SGAP/TGAP 強制使用 physical-kinematics CSV |

正式計算產物位於：

`/home/eric/data/trans/songshan13/projects/runs/09d5d9e4-a14c-4c9c-a748-b3ff396f0189/safety/current-physical-vehicle-center-tgap/`

## PostgreSQL 與驗證

- `analysis.tgap_analysis_run`：每個 Run 只保留一個 current TGAP，compatibility
  `version=1`。
- `analysis.conflict_metric_value`：40 筆事件、20 筆有限值、20 筆 NULL、40 筆專屬
  description。
- `analysis.conflict_metric_sample`：1,327 筆 physical-time samples，其中 81 筆有限。
- TGAP 發布前已在 outer transaction 執行 forced rollback；rollback 後資料庫仍為
  0 個 TGAP run／value。
- committed publication 後，20 個有限事件全部由 persisted selected-sample SGAP、
  follower vehicle/frame 與 physical speed 重建；公式、速度及時間最大誤差均為 0。
- 完整 artifact 的 1,327 個樣本另行獨立重建；SGAP、physical speed、TGAP、raw
  TGAP 與 event minimum 最大誤差均為 0。
- focused tests：26 passed；complete suite：325 passed；
  `workers/analysis_healthcheck.py` passed。

## 後續工作

下一項為 DRAC，其後依序為 MDRAC、PET、PPET、BR。每項都必須先核對公式、適用性
與 current physical lineage，再獨立驗算、測試、forced rollback、發布單一 current
version-1 結果並稽核。除非後續證明來源有明確缺陷，不重算 TTC、Conflict Point、
SGAP 或 TGAP。全程只做後端，不修改或重建前端。
