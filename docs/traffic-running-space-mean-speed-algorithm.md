# 運行空間平均速度與有效交通指標算法

更新日期：2026-10-05

## 目的與適用範圍

本文件記錄手動重算工具目前實際執行的通用算法，適用於由 `--user`、
`--sitename`、`--projectname` 選出的 Project current Run。地點、影片、Run、
道路長度及物理取樣時間都由資料庫的當前資料取得，不寫入共用案例預設。

算法核心在 `aerialdata/running_space_mean_speed.py`，正式完整分析由
`aerialdata/traffic_analysis.py` 呼叫；`full_analysis.py` 的 Traffic 與 Report
階段使用同一摘要，API 讀取 Traffic current 結果，報表由
`aerialdata/report_artifacts.py` 及 `report_template_20260908.py` 產生。手動重算工具
`tests/recalculate_running_space_mean_speed.py` 仍可針對已完成 Run 預覽或原位更新。

## 輸入資料與母體

1. 讀取所選 Run 的合併軌跡物理時間樣本，計算母體限於 `flag > 0`。
2. 每車使用 `tracking.carlist.direction` 已保存的方向；樣本方向不唯一或方向未知時，不能取得方向資格。
3. 每個樣本提供物理時間、校正後的 X/Y 座標、品質有效狀態及影格序號。
   不重新追蹤、不重合併車輛，也不以 YOLO 原始 ID 改變車輛身份。
4. Run 的道路長度為 `L`。Traffic pipeline 優先使用 Run 已存的
   `verify.aerial_height_meters`；新建 Run 尚未將 Verify 摘要寫回 Run parameters 時，
   以其綁定 Calibration 的 `aerial_grid_height * grid_meters` 取同一校正範圍長度。
   手動重算仍要求已保存的 `verify.aerial_height_meters`。有效軌跡須至少有兩個有效
   位置，並符合方向性 Y 推進量 `>= L/4`。等於四分之一可通過；小於四分之一排除。

方向定義：

| direction | 入口至出口方向 | 合格的 Y 推進量 |
|---:|---|---|
| 0 | LB-RB 至 LT-RT | `first_y - last_y`（Y 遞減） |
| 1 | LT-RT 至 LB-RB | `last_y - first_y`（Y 遞增） |

不要求軌跡恰好在入口線或出口線被偵測到。因此這個母體量稱為**有效交通量**，
是合格合併軌跡的數量；它不等於必須由實際計數線穿越事件計得的正式交通量。
手動重算更新有效交通量欄位，不把它冒充為計數線交通量。

## 六項停走及取樣參數

純算法函式要求呼叫端提供全部六項參數，沒有內部 fallback。手動 CLI 目前使用
下列四個參數預設；使用者可用命令列覆寫：

| 參數 | CLI 預設 | 意義 |
|---|---:|---|
| `stop_speed_mps` | 0.8 m/s | 判定停車的速度上限 |
| `minimum_stop_seconds` | 3.0 s | 確認停車所需持續時間 |
| `resume_speed_mps` | 1.5 m/s | 判定起步的速度下限，必須高於停車上限 |
| `minimum_resume_seconds` | 2.0 s | 確認起步所需持續時間 |
| `smoothing_window_seconds` | 有效取樣間隔中位數 × 3 | 局部線性擬合時間窗 |
| `maximum_observation_gap_seconds` | 有效取樣間隔中位數 × 1.5 | 相鄰觀測可視為同一連續片段的最大時間差 |

取樣間隔中位數由該 Run 中時間遞增、相鄰兩筆座標有效且品質有效的物理時間差
計算。W、G 可分別用 CLI 參數覆寫。這些是目前手動工具的預設值，不表示已證明
適用於所有影片；實際影片仍須核對停車、爬行、起步及遮擋片段。

另有一項獨立的延誤輸入 `free_flow_speed_kmh`：先採用該 Run 已存值，否則可由
`--free-flow-speed-kmh` 明確提供；沒有值時延誤不可用，不代入固定速度。

## 運行空間平均速度

### 1. 切分連續觀測片段

樣本依物理時間及影格排序。無效座標、品質失敗或不遞增時間會中斷片段；相鄰
有效觀測時間差大於 G 時也切開片段。片段間時間列入 UNKNOWN，不跨越間隙估計
速度或路程。

### 2. 估計局部位置與速度

對每個樣本，在同一片段中選取中心時間前後各 `W/2` 秒的資料，分別對 X(t)、
Y(t) 做局部線性最小平方法。斜率為 `vx`、`vy`，速度大小為：

`v = sqrt(vx^2 + vy^2)`

至少需要兩個不同時間點，且擬合結果必須是有限數值；否則該點無可用速度。

### 3. 判定 RUN、STOP、UNKNOWN

每個連續片段起始狀態為 UNKNOWN。符合低速條件持續達最低時間後，確認 STOP，
並回填至低速候選起點；符合起步速度條件持續達最低時間後，確認 RUN，並回填
至起步候選起點。尚未確認的候選區間維持原狀態或 UNKNOWN。

| 情況 | 條件／結果 |
|---|---|
| 停車候選 | `v <= stop_speed_mps` 持續至少 `minimum_stop_seconds` |
| 起步候選 | `v >= resume_speed_mps` 持續至少 `minimum_resume_seconds` |
| 中間速度帶 | `stop_speed_mps < v < resume_speed_mps`；不建立新轉換，未完成的候選取消 |
| 缺速度或片段中斷 | 不以缺值當作停車或行駛；中斷後重新由 UNKNOWN 判定 |

持續時間以實際物理時間計算，不用樣本數乘名義 FPS。未確認的候選不回填；
尚未確認的初始狀態及品質不足區間是 UNKNOWN。

### 4. RUN 距離、時間及整體速度

對每一對相鄰樣本區間，使用區間起點的已確認狀態。只有 RUN 區間兩端都有有效
局部擬合位置時，才把兩個擬合位置間的 XY 直線距離計入 RUN 路程；否則該段時間
轉列 UNKNOWN。各有效車輛的 RUN 路程與 RUN 時間分別加總，最後計算：

`運行空間平均速度 (km/h) = 3.6 × Σ RUN XY 路程 (m) / Σ RUN 時間 (s)`

這是距離與其對應 RUN 時間的 pooled ratio，不是逐車速度的算術平均。STOP 路程
及時間、UNKNOWN 時間另行保存，不放進此主公式。分母為零時速度為 NULL，原因為
`no_classified_running_time`，不回傳 0 km/h。

每車時間分解須符合：`T_span = T_run + T_stop + T_unknown`。各方向、全體彙總均
使用同一有效軌跡母體與區間規則。

## 有效軌跡旅行時間與延誤

這兩項與運行空間平均速度分開計算，但使用相同的合格軌跡（方向性 Y 推進至少
四分之一道路長度）。它們描述部分觀測，不推算首次偵測前或末次偵測後的路程。

### 有效軌跡旅行時間

對具有正觀測跨度與正方向性 Y 推進的合格軌跡：

- 單車觀測跨度：`T_span = last_valid_physical_time - first_valid_physical_time`
- 單車方向性距離：`D_y = 合格方向上的首末有效 Y 推進量`
- 有效軌跡旅行時間摘要：對每車 `T_span` 做統計摘要
- 配套 pooled 觀測速度：`Σ D_y / Σ T_span`（m/s），需要 km/h 時乘 3.6

這不是完整入口至出口旅行時間。完整道路旅行時間只有在入口、出口穿越時間都可
得時才能成立；未穿越兩條線的部分軌跡不補造完整旅行時間。

### 平均延誤

只有存在有限正自由流速度時，對每一個有效觀測軌跡計算：

`單車延誤 (s) = max(0, T_span - D_y / v_free_flow)`

其中 `v_free_flow = free_flow_speed_kmh / 3.6`。平均延誤是可計算單車延誤值的
算術平均；自由流速度缺失時，平均延誤為 NULL，原因為
`free_flow_speed_not_configured`。

## 寫入行為

工具預設為唯讀預覽；只有明確指定 `--apply` 才寫入。套用時：

- 原位更新所選 Run 既有 succeeded/current Traffic 結果，不新增 Traffic 分析列。
- 更新該結果的有效交通量、速度/旅行時間/延誤摘要、availability 與實際參數。
- 更新對應逐車摘要的 `running_speed_mps`、`travel_time_seconds`、
  `travel_speed_mps`、`delay_seconds`、資格及排除原因。
- 不重算正式計數線穿越數，不改追蹤、verify、運動學或安全結果。
- 資料表相容欄位 `version` 固定為 1；重算覆蓋 current 值，不建立算法版本歷史。

## 已知執行紀錄與限制

2026-10-05 對本機一個 Run 的紀錄：457 條合併軌跡、444 條符合有效軌跡資格、
13 條排除；運行空間平均速度為 22.7681356 km/h，逐車摘要有 436 條具 RUN 時間
的速度值。444 條合格不保證每條都有可分類 RUN 時段。另一次唯讀摘要中，有效
軌跡首末觀測跨度平均 26.7035 秒、P85 為 81.2194 秒；該 Run 未配置自由流速度，
因此平均延誤不可用。這些數字是該次資料結果，不是算法預設或其他 Run 的參考答案。

正式 `full_analysis.py` pipeline 已接入此算法。輸出品質仍須以影片片段核對
門檻、平滑窗、停車/爬行、換道和中斷情況。正式計數線交通量、有效交通量、完整
入口至出口旅行時間與部分軌跡旅行時間必須維持不同名稱與口徑。
