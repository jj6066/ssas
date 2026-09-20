# Conflict Point 計算問題診斷與修正建議

> **2026-09-12 最終實作決定：** calibrated tracking `bottom_center` 保留為
> 原始 detection anchor；安全分析 canonical coordinate 是依軌跡方向與半車長
> 推導的 vehicle centre。TTC OBB 與 Conflict Point 現在讀取同一組持久化
> `center_x_m/center_y_m`。在不改變 1.0 m 門檻下，重算結果為 200 個 TTC
> 候選、7 個有效 Conflict Points。先前 bottom-center-only 決定已撤回。

## 1. 問題背景

目前道路安全分析系統已將影片資料轉換為真實物理時間與物理空間：

- 時間單位：秒（s）
- 空間單位：公尺（m）
- 有效車輛軌跡：約 500 條
- 影片長度：約 1 小時
- 道路範圍：約 30 × 70 m
- 道路規模：約 6 車道

目前 TTC 模組共產生約 200 個候選事件，但最終只有 7 個事件通過 Conflict Point 幾何驗證並被發布。

目前結果如下：

| 遭遇類型 | TTC 候選 | 通過 Conflict Point |
|---|---:|---:|
| 跟車／變換車道 | 109 | 7 |
| 交叉／匯入 | 73 | 0 |
| 對向 | 18 | 0 |
| **合計** | **200** | **7** |

因此目前的「7 個 Conflict Points」不應直接解讀成：

> 一小時影片中只有 7 個交通安全衝突。

比較正確的解讀是：

> TTC 模組辨識出 200 個 collision-course 候選事件，但只有 7 個通過目前版本的 observed trajectory 幾何驗證。

---

# 2. 目前 TTC 計算方法

目前 TTC 使用：

```text
fhwa-ssam-trajectory-path-obb-ttc-v1
```

其核心不是單純把車輛用直線等速向前延伸，而是：

1. 從影片實測軌跡取得目前位置。
2. 使用目前速度。
3. 沿著該車輛的「實際後續軌跡幾何」向前移動。
4. 依照車長、車寬與 heading 建立 Oriented Bounding Box（OBB）。
5. 搜尋未來時間內兩台車 OBB 第一次發生重疊的位置。
6. 第一次重疊的時間差定義為 TTC。

可表示為：

\[
s_A(\tau)=v_A(t)\tau
\]

\[
s_B(\tau)=v_B(t)\tau
\]

再沿各自實測 future path 找：

\[
P_A(s_A),\qquad P_B(s_B)
\]

並尋找：

\[
\tau^*=
\min
\left\{
\tau>0:
OBB_A(\tau)\cap OBB_B(\tau)\neq\varnothing
\right\}
\]

因此：

\[
TTC=\tau^*
\]

而 TTC 模組本身也會產生：

```text
predicted_collision_x_m
predicted_collision_y_m
```

代表在 critical TTC 狀態下預測的碰撞位置。

---

# 3. 目前 Conflict Point 計算方法

目前 Conflict Point 使用：

```text
observed_polyline_closest_approach_v1
```

它並不直接採用 TTC 預測的碰撞位置，而是重新使用兩輛車的實測鳥瞰軌跡做幾何驗證。

對兩車軌跡中的每一對線段：

\[
A(u)=A_0+u(A_1-A_0),\qquad 0\le u\le1
\]

\[
B(v)=B_0+v(B_1-B_0),\qquad 0\le v\le1
\]

搜尋兩線段上的最短距離：

\[
(u^*,v^*)
=
\arg\min_{u,v\in[0,1]}
\left\|A(u)-B(v)\right\|
\]

得到兩軌跡最近位置：

\[
P_A=A(u^*)
\]

\[
P_B=B(v^*)
\]

以及分離距離：

\[
d=\|P_A-P_B\|
\]

目前只有：

\[
d\le1.0\text{ m}
\]

才認定兩車具有有效的 observed Conflict Point。

發布位置為：

\[
C=
\left(
\frac{A_x+B_x}{2},
\frac{A_y+B_y}{2}
\right)
\]

如果兩條軌跡真正相交：

\[
d=0
\]

則：

\[
C=P_A=P_B
\]

兩車到達該位置的時間則由 physical time 線性內插：

\[
t_A=t_{A0}+u^*(t_{A1}-t_{A0})
\]

\[
t_B=t_{B0}+v^*(t_{B1}-t_{B0})
\]

這些時間可以進一步提供 PET 類指標使用。

---

# 4. TTC 與 Conflict Point 目前使用了不同的座標基準

這是目前最明確的實作問題之一。

## 4.1 TTC 使用車輛中心座標

`fhwa_ttc.py` 會先從偵測框的底部中心 anchor 出發，再依車輛行進方向與車長，轉換成車輛中心位置。

概念上為：

\[
P_{center}
=
P_{anchor}
\pm
\frac{L}{2}\hat{h}
\]

其中：

- \(L\)：車長
- \(\hat{h}\)：車輛行進方向單位向量

不同車種的半車長約為：

| 車種 | 車長 | 半車長 |
|---|---:|---:|
| Passenger car | 4.5 m | 2.25 m |
| Motorcycle | 2.1 m | 1.05 m |
| Bus | 12.0 m | 6.00 m |
| Truck | 8.0 m | 4.00 m |

也就是 TTC 使用的是：

```text
vehicle centre trajectory
```

---

## 4.2 Conflict Point 驗證仍使用原始平滑軌跡

目前 Conflict Point 幾何驗證使用：

```text
x_smooth_m
y_smooth_m
```

這些位置仍屬於原始 tracking reference point，而不是 TTC 已經轉換過的車輛中心。

因此目前實際上存在：

```text
TTC
↓
vehicle centre trajectory

Conflict Point
↓
raw / smoothed detection reference trajectory
```

兩者雖然單位都為公尺，但其物理位置定義不同。

---

# 5. 為什麼這會嚴重影響交叉與對向事件

假設兩輛 passenger car 都有：

\[
L/2=2.25m
\]

如果兩車行進方向不同，兩個 reference point 轉換到 vehicle centre 時，位移方向也不同。

例如交叉：

```text
                B anchor
                   ↓
                   ●
                   │
                   │  centre shift
                   ▼
                 [B centre]

A anchor ● ───────→ [A centre]
```

因此兩條「車輛中心軌跡」與兩條「原始偵測 anchor 軌跡」可能相差數公尺。

如果 TTC 用 vehicle centre 判定 OBB collision course，但 Conflict Point 又要求原始 reference trajectory：

\[
d\le1m
\]

就可能出現：

```text
TTC：
兩車車體會碰撞

但是

Conflict Point validator：
兩條 reference trajectory 相距 > 1 m

→ Reject
```

這可以合理解釋為什麼目前：

```text
crossing / merging: 73 → 0
oncoming:            18 → 0
```

尤其值得懷疑。

---

# 6. Sensitivity Test 顯示不能只調大距離門檻

目前距離門檻敏感度結果：

| Distance Threshold | 通過數量 |
|---:|---:|
| 1 m | 7 |
| 2 m | 9 |
| 3 m | 55 |
| 5 m | 141 |

結果有一個很明顯的特徵：

\[
1m\rightarrow2m
\]

幾乎沒有增加：

\[
7\rightarrow9
\]

但是：

\[
2m\rightarrow3m
\]

突然：

\[
9\rightarrow55
\]

而 passenger car 的半車長正好約：

\[
2.25m
\]

因此 2–3 m 附近突然出現大量候選，與目前「anchor → centre」的座標轉換尺度高度一致。

這是座標基準不一致的重要跡象。

但這仍應視為：

> 高度可疑的 evidence，而不是單獨證明。

因為其中還可能同時包含：

- 車體寬度效應
- lane offset
- lane-change geometry
- tracking error
- trajectory smoothing error
- OBB 與中心線模型的差異

---

# 7. 不應直接把 1 m 改成 3–5 m

直接把：

```text
distance_threshold = 1.0
```

改成：

```text
distance_threshold = 3.0
```

雖然可以讓 Conflict Points：

```text
7 → 55
```

但這並不能證明多出的 48 個都是有效 Conflict Points。

同樣：

```text
5 m → 141
```

極可能已混入大量只是空間接近、但不是同一衝突位置的事件。

因此：

\[
\boxed{
不能用放大 threshold 的方式補償 coordinate mismatch
}
\]

正確順序應該是：

```text
先修座標基準
↓
重新計算
↓
再研究合理的 geometry criterion
```

而不是：

```text
座標有問題
↓
把 threshold 放大
↓
直到數字看起來合理
```

---

# 8. 1 m 中心線條件本身也不是通用的交通衝突判定

即使修正成完全一致的 vehicle-centre trajectory：

\[
d_{\text{centerline}}\le1m
\]

仍然不應該成為所有 conflict types 的統一必要條件。

原因是 TTC 目前使用的是：

\[
OBB_A\cap OBB_B\neq\varnothing
\]

也就是判斷兩個「有長度、有寬度的車體」是否會重疊。

但 Conflict Point validator 使用的是：

\[
d_{\text{centerline}}\le1m
\]

這兩個條件並不等價。

---

# 9. Rear-end Conflict 的問題

例如：

```text
A  ───────────────────────→

      B  ─────────────────→
```

兩台車可能存在：

\[
TTC=0.6s
\]

甚至 OBB 預測會發生碰撞。

但因為兩車中心軌跡存在一定 lateral offset：

\[
d_{\text{centerline}}=1.2m
\]

目前 validator 就可能拒絕：

```text
1.2 m > 1.0 m
→ Reject
```

這不代表事件不是 safety conflict。

Rear-end 類型本來就比較接近：

```text
Conflict Line
```

而不是一個固定 trajectory crossing point。

---

# 10. Lane Change / Merge 的問題

例如：

```text
Lane 1:
A ───────────────↘
                  ↘

Lane 2:
       B ─────────────────→
```

A 與 B 可能形成非常明確的 lane-change collision course。

但是兩條 vehicle-centre trajectory 未必會真正交叉，也未必在某個位置達到：

\[
d\le1m
\]

所以如果所有 lane-change / merge TTC events 都要求：

```text
observed polyline d <= 1 m
```

才保留，就可能造成大量 false rejection。

---

# 11. Crossing Conflict 才比較適合「共同空間位置」概念

交叉型事件：

```text
          B
          ↓
          ↓
A ─────── X ───────→
          ↓
```

確實可以比較自然地定義：

\[
Conflict\ Point
=
\text{兩條實際 movement path 的共同空間位置}
\]

這時候：

```text
observed_polyline_closest_approach
```

是合理的。

但它比較適合作為：

```text
crossing/common-location spatial validator
```

而不是：

```text
all conflict types universal validator
```

---

# 12. 目前 7 個 Conflict Points 的正確解讀

目前系統有：

```text
200 TTC candidate events
↓
Observed geometry validation
↓
7 published Conflict Points
```

因此目前結果應描述為：

> TTC collision-course detector 共辨識出 200 個候選衝突事件，其中 7 個通過目前版本的 observed polyline closest-approach 幾何驗證。

而不應描述成：

> 一小時影片只有 7 個交通安全衝突。

更精確地說，目前的 7 個只代表：

\[
\boxed{
200 個 TTC events 中，有 7 個同時滿足目前舊版 spatial validation rule
}
\]

---

# 13. 建議建立唯一的 Canonical Vehicle Trajectory

目前最重要的工程修正是：

> 整個安全分析系統只能存在一套正式的 vehicle-centre physical trajectory。

建議 physical kinematics 層直接發布：

```text
vehicle_id
frame_number
physical_time_seconds

anchor_x_m
anchor_y_m

center_x_m
center_y_m

heading_rad
speed_mps

length_m
width_m
```

其中：

```text
anchor_x_m / anchor_y_m
```

只保留做來源追蹤與 QA。

真正安全分析統一使用：

```text
center_x_m / center_y_m
```

---

# 14. 建議的資料流程

應改成：

```text
YOLO / Tracking
      ↓
Image coordinates
      ↓
Physical time + metric coordinates
      ↓
Trajectory smoothing / QA
      ↓
Canonical vehicle-centre trajectory
      ↓
 ┌────────────┬──────────────┬───────────────┐
 │            │              │               │
 TTC          PET      Conflict Geometry   DRAC ...
 │            │              │
 └────────────┴──────────────┴───────────────┘
```

而不是：

```text
TTC.py
↓
自行把 anchor 轉 centre

Conflict Point.py
↓
重新讀 x_smooth_m/y_smooth_m

PET.py
↓
又使用另一組位置
```

這樣不同 safety metrics 的物理基準才會一致。

---

# 15. Predicted Collision Point 與 Observed Conflict Location 應分開存

不要再把 TTC seed 與最終發布點混在同一組欄位。

建議資料庫至少區分：

```text
ttc_predicted_x_m
ttc_predicted_y_m

observed_conflict_x_m
observed_conflict_y_m

observed_path_separation_m
observed_geometry_valid

vehicle_1_arrival_time_s
vehicle_2_arrival_time_s

minimum_ttc_s
minimum_pet_s

encounter_type
```

其物理意義為：

## TTC Predicted Collision Point

\[
S_{TTC}
\]

代表：

> 在 critical TTC 狀態下，如果兩車以目前速度沿其 future trajectory 運動，預測的首次 OBB overlap 位置。

---

## Observed Conflict Location

\[
C_{obs}
\]

代表：

> 事後由實測 trajectory 確認的共同道路空間位置。

兩者可能接近，但不是同一個概念：

\[
S_{TTC}\neq C_{obs}
\]

因此不應共用欄位。

---

# 16. 目前另有一個重算資料缺陷

目前幾何驗證存在一個獨立的 recomputation bug：

1. TTC 先產生 predicted collision coordinate。
2. Conflict Point 驗證失敗。
3. 驗證流程清除 predicted coordinate。
4. 下一次重新計算 Conflict Point 時，又嘗試從該 predicted coordinate 取得 TTC seed。
5. 因為 seed 已經被清除，重算結果可能失真。

即使這次將全部 200 個 TTC seed 從 TTC 計算輸入恢復後，仍然重現：

```text
200 → 7
```

因此這個 bug 並不是目前數量過少的主要原因。

但是它仍然必須修正。

---

# 17. TTC 原始結果必須 Immutable

建議：

```text
ttc_predicted_x_m
ttc_predicted_y_m
```

必須視為 TTC detector 的 immutable output。

Conflict Point validator：

```text
只能讀
不能覆寫
不能清除
```

如果 observed geometry validation 失敗：

```text
ttc_predicted_x_m = 原值
ttc_predicted_y_m = 原值

observed_conflict_x_m = NULL
observed_conflict_y_m = NULL

observed_geometry_valid = false
validation_status = "no_observed_common_location"
```

而不是：

```text
predicted_collision_x_m = NULL
predicted_collision_y_m = NULL
```

---

# 18. 修正後第一步不要改 1 m threshold

座標修正完成後，第一個實驗應保持：

```text
distance_threshold = 1.0 m
```

完全不變。

重新跑全部 200 個 TTC events。

比較：

## Before Fix

| Type | TTC Candidates | Valid |
|---|---:|---:|
| Following / Lane change | 109 | 7 |
| Crossing / Merging | 73 | 0 |
| Oncoming | 18 | 0 |
| **Total** | **200** | **7** |

## After Coordinate Fix

| Type | TTC Candidates | Valid |
|---|---:|---:|
| Following / Lane change | 109 | ? |
| Crossing / Merging | 73 | ? |
| Oncoming | 18 | ? |
| **Total** | **200** | **?** |

這樣才能知道：

> 單純 coordinate-basis mismatch 到底淘汰了多少事件。

---

# 19. 修正後應輸出 Distance Distribution

不要只看最終通過數量。

應輸出每個 TTC event 的：

```text
minimum_observed_path_distance_m
```

再統計：

| Distance Range | Count |
|---|---:|
| 0–0.5 m | ? |
| 0.5–1.0 m | ? |
| 1–2 m | ? |
| 2–3 m | ? |
| 3–5 m | ? |
| >5 m | ? |

而且必須分 encounter type：

```text
following_or_lane_change
crossing_or_merging
oncoming
```

這樣才能看出：

- 哪種類型受到 1 m criterion 最大影響
- 是否仍存在 2–3 m 系統性偏移
- 修正 coordinate basis 後分布是否整體向 0 移動

---

# 20. 更合理的長期方案：使用 Vehicle Body Swept Area

從物理意義來看，更合理的 observed geometry 驗證應該從：

\[
d_{\text{centerline}}\le1m
\]

升級成：

\[
\text{vehicle body swept area overlap}
\]

對車輛 A：

\[
S_A=\bigcup_t OBB_A(t)
\]

對車輛 B：

\[
S_B=\bigcup_t OBB_B(t)
\]

如果：

\[
S_A\cap S_B\neq\varnothing
\]

則代表兩台車的實際行駛空間存在共同 occupancy zone。

可以定義：

\[
Z=S_A\cap S_B
\]

為 observed conflict zone。

概念如下：

```text
Vehicle A swept body
================================
                 ███████
                 █  Z  █
                 ███████
                     │
                     │
                     │
              Vehicle B swept body
```

這比：

```text
centre trajectory distance <= 1 m
```

更符合 TTC 本身的 OBB 車體模型。

---

# 21. 建議依 Encounter Type 使用不同 Conflict Geometry

不建議所有 interaction 強制產生同一種 Conflict Point。

## Crossing

建議：

```text
TTC collision-course event
↓
Observed common movement location
↓
Conflict Point
```

適合使用：

```text
point
```

---

## Rear-end / Following

建議：

```text
TTC event
↓
critical interaction segment
↓
Conflict Line / Critical Location
```

不應要求兩條中心 trajectory 必須：

\[
d\le1m
\]

---

## Lane Change / Merge

建議：

```text
TTC event
↓
shared vehicle occupancy region
↓
Conflict Region / Critical Location
```

比單一 polyline intersection 更合理。

---

## Oncoming

應依實際情境區分：

- head-on collision course
- turning/oncoming conflict
- opposite traffic with lateral separation

不能僅因「兩條中心線沒有在 1 m 內」就全部淘汰。

---

# 22. 建議的最終分析架構

```text
500 Valid Physical Trajectories
              │
              ▼
Simultaneously Observed Vehicle Pairs
              │
              ▼
Broad-phase Spatial Screening
              │
              ▼
Path-constrained OBB TTC
              │
              ▼
      Collision-course Samples
              │
              ▼
          Event Grouping
              │
              ▼
        TTC Conflict Events
              │
     ┌────────┼────────┐
     │        │        │
     ▼        ▼        ▼
  Crossing  Rear-end  Lane-change / Merge
     │        │        │
     ▼        ▼        ▼
 Conflict   Conflict   Conflict
  Point       Line      Region
     │        │        │
     └────────┼────────┘
              ▼
     Representative Location
              │
              ▼
      PET / DRAC / DeltaS / etc.
```

---

# 23. 建議修正優先順序

## Priority 1 — 修正座標基準

讓 TTC、Conflict Point、PET、DRAC 等全部使用：

```text
canonical vehicle-centre physical trajectory
```

---

## Priority 2 — 修正 recomputation bug

TTC predicted coordinates 必須 immutable。

Conflict Point 驗證失敗不能清除 TTC seed。

---

## Priority 3 — 保持 1 m 不變重新測試

確認 coordinate-basis mismatch 對：

```text
200 → 7
```

到底造成多少影響。

---

## Priority 4 — 分類分析 geometry rejection

分別查看：

```text
following / lane-change
crossing / merging
oncoming
```

的 path distance distribution。

---

## Priority 5 — 取消所有 conflict types 共用 `d <= 1 m`

至少應將：

```text
d <= 1 m
```

限定為：

```text
crossing/common-location spatial matching criterion
```

而不是所有 TTC conflict event 的 universal validity criterion。

---

## Priority 6 — 升級為 body-based observed geometry

逐步改成：

```text
vehicle OBB swept-area geometry
```

並建立：

```text
Conflict Point
Conflict Line
Conflict Region
```

三種空間表示。

---

# 24. 最終結論

目前：

```text
200 TTC candidates
→
7 published Conflict Points
```

不能直接表示：

```text
影片中只有 7 個交通安全衝突
```

目前至少存在兩個需要修正的問題：

1. **TTC 與 Conflict Point 使用不同的 reference coordinate。**
2. **Conflict Point 對所有事件統一要求中心軌跡距離 ≤ 1 m，與 OBB collision-course TTC 的物理定義不完全一致。**

另外還存在：

3. **Conflict Point 驗證會破壞 TTC predicted coordinate，造成重算 seed 遺失。**

因此目前 7 個結果應定義為：

> 在 200 個 TTC collision-course candidate events 中，目前只有 7 個通過舊版 `observed_polyline_closest_approach_v1` 幾何驗證。

現階段不應透過直接將 threshold 放大至 3–5 m 來提高事件數量。

正確做法應為：

```text
統一 vehicle-centre coordinate basis
↓
修復 immutable TTC seed
↓
重新計算 200 events
↓
分析各 encounter type 的 distance distribution
↓
再重新定義 Conflict Point / Conflict Line / Conflict Region
```

最終系統應將：

\[
\boxed{
TTC
=
\text{是否存在 collision course，以及風險有多高}
}
\]

與：

\[
\boxed{
Conflict Geometry
=
\text{該交通互動發生在道路的哪個空間位置或區域}
}
\]

明確分離。

這樣才能避免把「TTC safety conflict」與「中心軌跡是否在 1 m 內經過同一點」誤認為同一件事。
