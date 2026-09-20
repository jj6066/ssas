# BR physical-time v3 計算與資料規格

## 結論

BR 已依 current physical kinematics 與 current TTC interaction 重建並發布。
方法為 `physical-two-participant-central-speed-br-v3`。每個同步時刻分別以兩個
參與車的 PostgreSQL physical speed 與 physical time 做中央差分，時刻 BR 取兩車
較大值，事件 BR 再取全部時刻最大值。

BR 表示影片軌跡實際觀測到的縱向速度下降率；DRAC／MDRAC 表示消除預測 OBB
重疊所需的理論減速度，兩者不可混用。FHWA SSAM 沒有名為 BR 的原生輸出，本指標
是專案自訂的觀測量。

## Current version 與血緣

- Processing Run：`09d5d9e4-a14c-4c9c-a748-b3ff396f0189`
- Conflict Point／interaction：`75708802-444e-4808-aca1-75c96f72ac19`
- TTC：`a72a751f-ec32-40ea-b8c3-36eb41764e9b`
- physical track：`f658b26e-9017-4a22-97fe-e7e41e088a8a`
- physical kinematics：`2c769b75-2c67-4626-936f-7d9678428c32`
- time basis：`65b61c72-01be-443d-b5ca-7ad7ead6b6ac`
- BR compatibility version 1：`142920a6-746f-4128-b726-15ca9b92ffaa`
- source signature：`6138992f75400deacd3c343fcb8b8ea530d47b174a82c4e6cff98ea09536dc3f`

資料庫每個 Run 只保留一筆 current BR。重新計算時，觸發器會在同一交易內移除舊
BR event values、samples 與 analysis row；發布失敗則整筆回滾。本次發布前與發布後
均完成強制回滾測試，發布後仍只保留上述同一筆 version 1。

## 來源與公式

速度直接讀取 `tracking.physical_kinematics_sample.speed_mps`，時間直接讀取
`tracking.physical_kinematics_sample.physical_time_seconds`。只使用
`derivative_valid` 且車輛未標為 unusable 的 physical samples。不得回退至
normalized CSV、SUMO、TraCI acceleration、lane、路網或 `minGap`。

對每個參與車及當前 frame `t`：

```text
acceleration_i(t) =
    [physical_speed_i(frame+1) − physical_speed_i(frame−1)]
    / [physical_time_i(frame+1) − physical_time_i(frame−1)]

participant_BR_i(t) = max(0, −acceleration_i(t))
frame_BR(t) = max(participant_BR_A(t), participant_BR_B(t))
event_BR = max(事件內全部有限 frame_BR(t))
```

中央差分使用前後樣本的實際 physical timestamp，不假設固定 FPS。前後 frame 不
連續、時間不遞增或速度無效時，該 participant 為 NULL；只要另一 participant 可算，
時刻仍可保留其 BR。兩車皆不可算時該時刻才是 NULL；事件沒有任何有限時刻時才是
NULL。

BR 是在明確前後觀測區間上計算的 rate，不是小於一個影像 frame 的預測時間，因此
不套用 TTC/PET/PPET 的 sub-resolution interval censoring。

## Current 結果

| 項目 | 數量／數值 |
|---|---:|
| interaction 總數 | 40 |
| 有 BR 值 | 40 |
| BR = 0 | 3 |
| BR = NULL | 0 |
| 同步時刻樣本 | 1,327 |
| participant evaluations | 2,654 |
| 可計算 participant evaluations | 2,650 |
| 軌跡邊界 participant evaluations | 4 |
| 時刻 BR > 0 | 998 |
| 時刻 BR = 0 | 329 |
| BR ≥ 3.0 m/s² 的事件／時刻 | 2／2 |
| 事件最小值 | 0 m/s² |
| 事件中位數 | 1.156197 m/s² |
| 事件平均值 | 1.197678 m/s² |
| 事件最大值 | 3.231546 m/s² |

1,327 個時刻值的 min／median／mean／max 為
0／0.077329／0.226354／3.231546 m/s²。

最大值事件 key 為 `21:24:289:291:291`。物理時間 62.424779 秒時，V21 的前後
physical speed 由 2.663726 降至 1.005057 m/s，中央差分加速度為
-3.231546 m/s²，因此 BR 為 3.231546 m/s²。`BR ≥ 3.0 m/s²` 只加上
`br_at_or_above_3_mps2` 供 QA 搜尋，不是核准或風險判定門檻，數值也不裁切。

`BR = 0` 是有效觀測值，表示事件內所有可計算時刻的兩車均未出現速度下降；不可把
NULL 改填為零。本次 40 個事件都有值。

## PostgreSQL 與相容欄位

- `analysis.br_analysis_run`：current BR、公式、方法、來源與摘要。
- `analysis.conflict_metric_value`：40 筆事件最大值、發生時間、說明與輸入。
- `analysis.conflict_metric_sample`：1,327 筆時刻 BR。
- `source_ttc_analysis_run_id`：只提供 interaction／時間窗血緣；TTC 數值不進入
  BR 公式。
- `source_kinematics_run_id=NULL`：此舊欄位 FK 指向 legacy SUMO kinematics；真正的
  physical kinematics ID 保存在 `parameters.physical_lineage`。
- `source_sumo_run_id=NULL`、`sumo_dependency=false`、`network_fields_used=[]`。

## 驗證

- BR／full-analysis／physical-lineage focused tests：20 passed。
- 完整 Python suite：338 passed。
- `workers/analysis_healthcheck.py`：passed。
- 初次 forced rollback 後資料庫仍為 0 BR rows。
- committed publication 後為一筆 current version 1、40 event values、1,327 samples。
- post-commit replacement rollback 保留 current BR ID，沒有產生累積版本。
- 獨立程式未匯入 production BR functions，逐筆重建 2,654 次 participant
  evaluations、1,327 個時刻與 40 個事件；加速度、BR、participant 選擇、事件最大值
  與發生時間的最大誤差均為 0。
- PostgreSQL 與 JSON 的 40 個 event values、1,327 個 samples、QA flags、說明與
  calculation inputs 完全一致。
- Worker 重啟後為 active、PID 36781、零 restart；Nginx `/api/health` 回傳 HTTP
  200，`status=ok`、`database=ssas`。

實作位於 `aerialdata/video_br.py`、`aerialdata/publish_video_br.py` 與
`aerialdata/rebuild_br.py`。稽核產物保存在
`/home/eric/data/trans/songshan13/projects/runs/09d5d9e4-a14c-4c9c-a748-b3ff396f0189/safety/current-physical-br/`。

本次為 backend-only 變更，沒有修改或重建任何 frontend 檔案。
