# SSAS 單表車輛軌跡設計手冊（審閱稿）

狀態：**設計審閱中；未實作、未套用 migration**  
日期：2026-09-30  
範圍：PostgreSQL `tracking.carlist`、影片分析 Worker 與讀取逐幀軌跡的下游分析

## 1. 要解決的問題

目前同一支影片的車輛逐幀資料會先後寫入 `raw_track_sample`、
`normalized_track_sample`、`physical_track_sample`、
`physical_kinematics_sample` 等表。這些表保有大量相同觀測，只是各階段多了一些欄位。
兩小時影片因而產生數百萬列，增加儲存、備份、刪除與重跑成本。

新設計採用一張逐幀明細表：一個偵測到且位於道路分析範圍內的車輛影像觀測，整個
pipeline 只保存一列；後續階段只補值或更新該列，**不再複製為另一份逐幀 sample**。

## 2. 已定案的資料語意

* `frameid` 是影像影格編號，不是資料列唯一鍵；同一影格會有多輛車，所以不建立
  `(run_id, frameid)` 唯一限制。
* `flag` 是 OC-SORT 聚合後的車輛軌跡 ID。
  * `NULL`：尚未完成追蹤。
  * `>= 0`：有效或待進一步品質判定的車輛軌跡。
  * `-1`：無效軌跡。淘汰時更新既有列為 `-1`，不刪除列也不建立另一張結果表。
* `direction` 使用整數：路段可用 `0`、`1`；路口可擴充為 `0`、`1`、`2`、`3`。
  未能判定時為 `NULL`。
* 車輛在道路範圍外的 YOLO 偵測不寫入正式 `carlist`。
* `bottom_center_*` 是原始偵測錨點；`center_*_m` 是安全分析所用的車輛中心座標，兩者
  語意不同，均需保存。

## 3. 目標表結構

```sql
CREATE TABLE tracking.carlist (
    run_id uuid NOT NULL,

    frameid bigint NOT NULL,
    image_time_seconds double precision NOT NULL,
    physical_time_seconds double precision NOT NULL,

    classid integer,
    confidence double precision,

    bbox_left double precision,
    bbox_top double precision,
    bbox_width double precision,
    bbox_height double precision,

    bottom_center_x_px double precision NOT NULL,
    bottom_center_y_px double precision NOT NULL,

    center_x_m double precision,
    center_y_m double precision,
    latitude double precision,
    longitude double precision,

    heading_rad double precision,
    speed_mps double precision,
    acceleration_mps2 double precision,

    flag bigint,
    direction integer
);
```

這是刻意精簡的表：

* 不設 `PRIMARY KEY`。
* 不設 `UNIQUE` constraint。
* 不以資料庫 `CHECK` 限制 `flag`、`direction` 或數值範圍。
* 正式 migration 僅保留 `run_id -> core.processing_run(id)` 外鍵，以確保刪除 Run 時
  可清理本表；該外鍵不影響同幀多車。

索引不是唯一限制，且只在實測查詢確有需要時建立：

```sql
CREATE INDEX tracking_carlist_run_frame_idx
    ON tracking.carlist (run_id, frameid);

CREATE INDEX tracking_carlist_run_flag_frame_idx
    ON tracking.carlist (run_id, flag, frameid);
```

第二個索引可在資料量與查詢計畫驗證後再決定；它不會限制資料內容。

## 4. 欄位來源與更新階段

| 階段 | 動作 | 寫入／更新欄位 | 不再建立的逐幀副本 |
|---|---|---|---|
| 1. YOLO + 道路範圍判定 | 對範圍內偵測 `INSERT` 一列 | `frameid`、影像／物理時間、類別、信心、bbox、`bottom_center_*`、公尺座標、經緯度 | raw sample |
| 2. OC-SORT | 依偵測關聯結果 `UPDATE` 既有列 | `flag` | normalized sample |
| 3. 軌跡品質淘汰 | 找出無效車輛軌跡後 `UPDATE` | 該軌跡所有列 `flag=-1` | verified／rejected sample |
| 4. 運動學 | 只讀有效軌跡並回寫同列 | `heading_rad`、`speed_mps`、`acceleration_mps2`、`center_x_m`、`center_y_m` | physical、kinematics sample |
| 5. 交通與安全 | 只讀，不複製逐幀軌跡 | `flag >= 0` 的資料 | safety input sample |

執行順序為：

```text
YOLO 偵測
  -> 道路範圍判定、標定與物理時間
  -> INSERT tracking.carlist（每個範圍內 detection 一列）
  -> OC-SORT UPDATE flag
  -> 無效軌跡 UPDATE flag = -1
  -> 運動學 UPDATE 同一列
  -> traffic / TTC / conflict / report 讀取同一張表
```

## 5. 為何仍保留 `center_x_m`、`center_y_m`

`bottom_center_x_px/y_px` 是畫面中的偵測框底部中心；它是 YOLO 原始輸出錨點，不能取代
道路平面上的車輛中心。`center_x_m/y_m` 是經標定、航向與車長修正後供速度、車間距、
TTC、Conflict、PET 等公式共用的座標。若移除它，各計算器會各自重新推算車輛中心，
結果可能不一致。

`heading_rad`、`speed_mps`、`acceleration_mps2` 也直接回寫同列，避免另存一套逐幀
kinematics 表。

## 6. 下游讀取規則

| 使用者 | 必讀條件 | 所需欄位 |
|---|---|---|
| 軌跡影片／地圖 | `run_id`；通常排除 `flag=-1` | bbox、`bottom_center_*`、`flag`、`direction` |
| 交通統計 | `flag >= 0` | 時間、位置、類別、方向、速度 |
| 運動學 QA | `flag >= 0` | 時間、`center_*_m`、航向、速度、加速度 |
| TTC／Conflict／PET 等 | `flag >= 0` 且必要位置、航向、速度已完成 | `center_*_m`、`heading_rad`、`speed_mps`、物理時間 |

`flag=-1` 保留給稽核與重跑診斷，但不進交通或安全計算。

## 7. 實作與切換方式

1. 新 migration 建立 `tracking.carlist` 與 `run_id` 外鍵；不刪既有表。
2. 改 `track_oc`：只寫入範圍內 detection 到 `carlist`。
3. 改 `verify`／OC-SORT：在同一批列上寫入或修正 `flag`，淘汰軌跡設為 `-1`。
4. 改 physical-time、kinematics 與 canonical vehicle-pose 程式，改為更新 `carlist`。
5. 改 traffic、TTC、conflict、PET、PPET、SGAP、TGAP、DRAC、MDRAC、BR、報告與影片產生器，全部改讀 `carlist`。
6. 用一支短影片跑舊、新流程，對照每幀車數、有效 `flag` 軌跡、時間、位置、速度與安全結果。
7. 新流程確認後，停止舊 sample 表寫入；舊表保留到回退期限結束，再以另一份 migration 移除。

第 6 步是結果正確性驗證，不是新增資料限制；它用來確保減少重複資料後，交通與安全
結論沒有改壞。

## 8. 成功標準

* 一支影片的逐幀車輛觀測僅存於 `tracking.carlist` 一次。
* 同一 `frameid` 可包含任意多輛車，沒有唯一鍵衝突。
* 無效軌跡可由 `flag=-1` 明確查出。
* 刪除一個 Processing Run 只需清理 `carlist` 與分析結果，不再面對多份逐幀副本。
* 所有交通與安全模組對同一車、同一影格使用一致的物理時間、中心座標、航向與速度。

## 9. 尚待你確認的兩個資料規則

1. 有效的 OC-SORT `flag` 是否從 `0` 起算；本手冊暫定 `flag >= 0` 均有效。
2. 需要保留多少 YOLO 原始偵測資訊：本稿依你的要求，只保留道路範圍內的偵測；
   範圍外偵測不進正式 PostgreSQL 表。

在這兩點確認前，不會修改 migration、資料表、worker 或既有 pipeline。
