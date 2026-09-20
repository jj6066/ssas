# FHWA PET v2 與指標分欄說明（2026-09-09）

> 歷史重建紀錄：保留當時版本與數量；現行 Pipeline 請見 `full-analysis-pipeline.md`。

## 已發布版本

- 來源 conflict analysis：v4 `13fc7878-647e-4187-8243-5e856753620c`
- PET analysis：v2 `74dfb46d-611e-4dc4-864b-5f79a5133644`
- 方法：`fhwa-ssam-observed-obb-occupancy-pet-v2`
- SUMO、lane、leader、kinematics run 依賴：無

## 每項指標自己的事件說明

Migration 027 在 `analysis.conflict_metric_value`、
`analysis.conflict_pet_result` 與 `analysis.conflict_ppet_result` 分別加入
`calculation_description`（最多 100 字）與完整機器可讀的
`calculation_inputs`。TTC 與 PET 不再依賴共用事件說明欄位。

- TTC：129/129 件有說明，長度 64–67 字。
- PET：129/129 件有說明，長度 44–73 字。

## PET 定義與結果

對每個 FHWA TTC 事件，逐一取該事件每個 TTC sample 的 predicted first-contact
position，再從相同影片校正軌跡建立兩車實際 OBB 占用時段。事件 PET 為所有接觸
位置中「後車進入時間－先車離開時間」的最小非負值；占用時段重疊記為 0；在
predicted collision time 後 5 秒內未觀察到兩車共同占用則為 NULL。

| 結果 | 事件數 |
|---|---:|
| 總事件 | 129 |
| PET 有值 | 101 |
| PET > 0 | 19 |
| PET = 0 | 82 |
| PET = NULL | 28 |

82 件 PET=0 代表通用車身尺寸 OBB 在校正軌跡上的占用時段重疊，不等同影片真的
發生 82 次碰撞；每筆均標示 `zero_pet_collision_or_body_geometry_qa`，必須做
車身幾何／軌跡 QA。
