# FHWA TTC 重建工作紀錄（2026-09-09）

> 歷史重建紀錄：保留當時版本與數量；現行 Pipeline 請見 `full-analysis-pipeline.md`。

## 結論

本次建立的是獨立 FHWA-style TTC 計算核心，不再以既有 TTC 候選、15 個
observed conflict points、SUMO leader/lane 或 SUMO SSM Device 建立母體。

計算已由 PostgreSQL `tracking.normalized_track_sample` 的直接匯出完成；發布採新增
不可變版本，讓新版本成為 latest，舊版本保留供稽核與回復。

- TTC analysis v2：`bce6db96-3656-4cb2-8880-b6801c6ce9e6`
- conflict analysis v4：`13fc7878-647e-4187-8243-5e856753620c`
- 發布筆數：488 TTC samples、129 events
- 稽核結果：SUMO 綁定 0、lane 綁定 0、leader 綁定 0

## 唯一方法準則

每個觀測影格先從同時存在的所有車輛建立可達車對，再沿各車的觀測未來路徑
幾何，以目前速度推進具有長、寬及方向的 OBB 車身。TTC 定義為兩個原本未重疊
車身第一次發生未來重疊的時間：

`TTC(t) = min { tau > 0 : OBB_A(t + tau) intersects OBB_B(t + tau) }`

- prediction horizon：1.5 s
- path model：current speed along realized future trajectory geometry
- body model：oriented bounding rectangle
- collision search：不大於 0.02 s 的 coarse search，再二分至 0.001 s
- 車長／車寬（m）：小客車 4.5/1.8、機車 2.1/0.8、公車 12.0/2.5、貨車 8.0/2.5
- 觀測當下已重疊：列為 geometry/tracking QA，不保存成 `TTC=0`
- 預測時窗內沒有重疊：TTC 為 NULL，不是安全事件

## 不可使用的輸入

- 既有 TTC 候選事件
- 既有 15 個 observed conflict points
- SUMO lane、edge、route、leader、`pos`、`angle`
- SUMO SSM Device TTC／PET／conflict-area 定義
- SUMO `minGap`

## 正式計算結果

來源為 processing run `09d5d9e4-a14c-4c9c-a748-b3ff396f0189` 的
`tracking.normalized_track_sample`。輸入共 69,537 筆；讀取器不讀取任何 SUMO
路網、lane 或 leader 欄位，方向由影片座標軌跡估算。車身中心模型、影像座標方向、
平滑與停止穩定化參數皆保存在版本 metadata。

結果：

| 項目 | 數量 |
|---|---:|
| 車輛 | 572 |
| 有車影格 | 13,209 |
| 同影格車對 | 210,211 |
| 1.5 s 內具幾何可達性的車對樣本 | 48,325 |
| 有效 TTC samples | 488 |
| 有 TTC 的唯一車對 | 75 |
| TTC events | 129 |
| 觀測當下已重疊 QA samples | 3,786 |
| 觀測當下已重疊 QA 車對 | 73 |

129 件皆以 `needs_review` 發布，不直接稱為人工確認衝突。其中 82 件 critical、
13 件 high、34 件 moderate；90 件 following/lane-change、20 件 crossing/merging、
19 件 oncoming。event minimum TTC 中位數為 0.2175 秒。

## 視覺 QA 產物

- `checks/fhwa-ttc-v1-postgres-normalized/predicted-collision-map.png`
- `checks/fhwa-ttc-v1-postgres-normalized/critical-event-geometry-montage.png`
- `checks/fhwa-ttc-v1-postgres-normalized/summary.json`
- `checks/fhwa-ttc-v1-postgres-normalized/events.json`
- `checks/fhwa-ttc-v1-postgres-normalized/samples.json`

## PostgreSQL 儲存設計

現有 `analysis.ttc_analysis_run` 強制要求 `sumo_run_id`；現有
`analysis.road_section_ttc_sample` 強制要求 lane、leader，且主鍵只容許每輛車
每影格一筆。它不能正確保存任意二車車對、OBB、prediction model 與
predicted collision position。

Migration 026 允許 FHWA analysis run 的 SUMO 與 kinematics FK 為 NULL，並建立
`analysis.fhwa_ttc_sample`：車對是對稱 participant；逐影格保存兩車狀態、尺寸、
方向、碰撞姿態、TTC、predicted collision time/position 與 quality flags；沒有
lane 或 leader 欄位。每次發布新增不可變版本並記錄 `supersedes_id`，不刪除舊版。

## 驗證

- 19 個 unit tests 通過，包含 SAT OBB、追撞接觸時間／位置、不同時通過相同路徑
  不產生 TTC、交叉 OBB、當下重疊只列 QA、事件聚合及 API position semantics。
- Python compile 通過。
- 前端未修改。

## 事件說明 v2（2026-09-10）

TTC 數值與 488 筆 samples 均未重算。新增 metric version
`adf34dfa-d27f-46a7-8fcf-ff608d098ad6`，保留舊版供稽核。新說明改用影片時間，
並直接說明兩車、等速實測路徑假設、OBB 首次接觸時間、位置與事件最低值意義。
全部 129 筆說明為 91–94 字，不顯示影格編號。
