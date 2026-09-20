# SGAP physical vehicle-center 計算與資料規格

日期：2026-09-13  
目前方法：`physical-vehicle-center-obb-longitudinal-bumper-gap-sgap-v5`

## 結論

SGAP 只表示可由影片幾何建立的同向前後車，其領先車車尾至跟隨車車頭的縱向
淨距。原始 detection 的 `bottom_center` 保留作為定位 anchor；正式安全分析只使用
persisted physical kinematics 的 vehicle center、safety heading 與 physical time。

本方法不使用 SUMO lane、leader、路網位置、`minGap` 或 TTC 數值。TTC 只提供
vehicle-pair interaction 與時間窗 provenance。

## 正式結果

- Processing Run：`09d5d9e4-a14c-4c9c-a748-b3ff396f0189`
- Conflict Point：`75708802-444e-4808-aca1-75c96f72ac19`
- TTC：`a72a751f-ec32-40ea-b8c3-36eb41764e9b`
- SGAP version 1：`6cc73235-ef01-4338-b041-0c59cd10f105`
- physical track：`f658b26e-9017-4a22-97fe-e7e41e088a8a`
- physical kinematics：`2c769b75-2c67-4626-936f-7d9678428c32`
- time basis：`65b61c72-01be-443d-b5ca-7ad7ead6b6ac`

| 項目 | 數量／數值 |
|---|---:|
| vehicle-pair interactions | 40 |
| 有限 SGAP | 20 |
| 無同向 follower-leader 關係 | 14 |
| interaction 內出現 modeled OBB overlap，保留 NULL | 6 |
| SGAP = 0 或負值 | 0 |
| 同步樣本 | 1,327 |
| 正式可計算樣本 | 81 |
| interval-censored 事件／樣本 | 1／1 |
| 事件最小值 | 0.03 m |
| 事件中位數 | 0.563957 m |
| 事件平均值 | 0.931182 m |
| 事件最大值 | 3.752359 m |

唯一低於空間解析度的 raw minimum 是 0.026978 m；正式值以 0.03 m 發布，raw
數值與 censor flag 都保留供稽核。

## 座標與資料流

```text
detection bbox bottom_center（保留來源）
  -> image-to-metric calibration
  -> bottom_center_x_m / bottom_center_y_m
  -> stable safety heading + 車長方向的半車長位移
  -> center_x_m / center_y_m / safety_heading_rad
  -> vehicle OBB
  -> 同向、共同縱向走廊、leader/follower 判定
  -> 每個 physical timestamp 的 longitudinal bumper clearance
  -> interaction minimum
  -> transactional PostgreSQL current result
```

計算與發布會共同核對以下 lineage，任一缺少或不一致即停止：

- `time_basis_id`
- `physical_track_run_id`
- `physical_kinematics_run_id`
- `time_source_kind`
- physical start/end time、seconds per frame、time uncertainty

因此自動流程不能再從 normalized CSV 或 legacy kinematics fallback 混入 SGAP。

## 公式與適用性

兩個 vehicle-center OBB 投影到兩車方向向量的正規化和所形成的共同前進軸：

```text
SGAP_raw(t) = leader_rear_projection(t) - follower_front_projection(t)
SGAP_event = min(事件內所有正值且適用的 SGAP(t))
```

樣本必須同時符合：

1. encounter 類型為 `following_or_lane_change`；
2. heading 差不超過 30°；
3. 兩個 OBB 在共同軸的橫向投影有重疊；
4. 沿共同軸可以建立明確的 leader/follower 與正 bumper clearance。

若 longitudinal projection 非正值：

- SAT 確認兩個 modeled OBB overlap：樣本為 `observed_obb_overlap`；
- OBB 未 overlap 但投影順序不能形成正 gap：樣本為
  `ambiguous_longitudinal_order`；
- 兩者都不會被改寫為數值 0。

只要同一次 interaction 內出現 modeled OBB overlap，整個事件 SGAP 為 NULL 並加
`event_contains_observed_obb_overlap`。這是模型 QA 狀態，不代表真實影片已碰撞；也
不能挑 overlap 前的正值冒充該事件 minimum。

空間解析度為 calibration grid 的 0.03 m/pixel。若
`0 < SGAP_raw < 0.03 m`，正式值發布為 0.03 m，並記錄
`sgap_interval_censored=true` 與 raw 值。這表示「低於可宣稱的解析度」，不是把
距離放大，也不是風險 threshold。

## 主要程式與函數

| 程式 | 主要責任／函數 |
|---|---|
| `aerialdata/rebuild_sgap.py` | `compute()`：只重算 SGAP；`main()`：載入 current Run、輸出 physical CSV、選擇 dry-run 或 publish |
| `aerialdata/video_sgap.py` | `longitudinal_bumper_gap()`：OBB 投影、走廊與前後關係；`interval_censor_sgap()`：空間解析度；`calculate_event()`：sample 與 interaction aggregation；`main()`：lineage 驗證與 JSON 輸出 |
| `aerialdata/safety_lineage.py` | `physical_lineage()`：解析 physical lineage；`require_matching_physical_lineage()`：拒絕 legacy/mixed lineage |
| `aerialdata/publish_video_sgap.py` | `publish()`：核對 current Conflict/TTC、40 個 event key、交易式 current-result 寫入與筆數 audit |
| `aerialdata/metric_descriptions.py` | `sgap_description()`：正值、interval-censored、overlap QA 與不適用說明 |
| `aerialdata/full_analysis.py` | `SAFETY_ANALYSIS_METHODS` 與 SGAP stage orchestration |

## PostgreSQL

- `analysis.sgap_analysis_run`：每個 Run 僅保留一個 current SGAP，compatibility
  `version=1`。
- `analysis.conflict_metric_value`：40 筆事件，20 筆有限值、20 筆 NULL；保存
  description、flags 與 selected-sample calculation inputs。
- `analysis.conflict_metric_sample`：1,327 筆 physical-time samples，其中 81 筆有
  正式 SGAP 值。
- `analysis.metric_version`：保存 method、formula、parameters 與 physical-time
  metric version；`sumo_version=NULL`。

發布會在單一 transaction 內替換 prior current SGAP。任何驗證或 insert 失敗都
rollback，保留上一份可用結果。SGAP 替換時會讓依賴舊 SGAP 的 TGAP、DRAC 與
MDRAC current results 失效，必須依序重算。

## 驗證

- focused tests：25 passed；complete suite：323 passed。
- `workers/analysis_healthcheck.py`：passed。
- PostgreSQL forced-rollback publish：passed。
- committed publication audit：40 event values、20 finite values、0 zeros、1,327
  samples、40 descriptions（63–93 字）。
- 20/20 有限事件的 selected sample 均由保存的 center、heading、length、width
  重新建立 OBB；重算 raw minimum、published minimum、follower、lateral overlap
  與 heading difference 全部一致。

實作連結：[video_sgap.py](../aerialdata/video_sgap.py)、
[publish_video_sgap.py](../aerialdata/publish_video_sgap.py)、
[rebuild_sgap.py](../aerialdata/rebuild_sgap.py)、
[test_video_sgap.py](../tests/test_video_sgap.py)。

## 後續工作

TGAP 已於 2026-09-13 依此 SGAP current result 完成並發布；詳見 `docs/tgap.md`。
剩餘順序為 DRAC、MDRAC、PET、PPET、BR。每項分開檢查公式、適用性與 physical
vehicle-center/time lineage，完成獨立驗算、測試、PostgreSQL forced rollback、
current version-1 發布及提交後稽核。除非後續發現明確來源錯誤，不重算已完成的
TTC、Conflict Point、SGAP 與 TGAP。全程只做後端，不修改前端。
