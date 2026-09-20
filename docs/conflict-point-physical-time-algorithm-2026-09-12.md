# Physical-time Conflict Point 計算算法

> **目前正式方法（2026-09-13 effective-track／geometry-first 重構）**  
> Calibrated tracking `bottom_center` 是保留的原始 detection anchor；安全分析
> 依可靠移動方向、車種 yaw-rate 上限與半車長推導 canonical
> `center_x_m/center_y_m/safety_heading_rad`。TTC OBB 與 Conflict Point 統一
> 使用這組 vehicle pose。Canonical pose 為 `canonical_vehicle_pose_v3`；Conflict
> Zone 方法為 `qualified-trajectory-geometry-first-conflict-zones-v1`；TTC 方法為
> `fhwa-ssam-qualified-conflict-zone-path-obb-ttc-v5`。每個 Run 只保留目前一筆正式
> 安全結果（版本欄固定為 1）。目前由 415 條有效安全軌跡先形成 108 個 Conflict
> Zones／185 筆車對證據，再找到 3 個 raw TTC interactions；2 個低於 0.3 秒只存
> audit，正式發布 1 個 interaction。空間與時間證據分開保存，1.0 m 門檻未為增加
> 數量而調整。

日期：2026-09-13  
正式方法：`qualified-trajectory-geometry-first-conflict-zones-v1`

## 1. 目的與原則

Conflict Point 用來表示兩個交通參與者的**實測鳥瞰路徑共享的位置**。
它與 TTC 是兩個分開的驗證階段：

- 先自動判定可支撐完整替代指標鏈的有效軌跡。
- Conflict Zone 先使用兩車實測軌跡判定是否共同經過同一空間位置／走廊。
- TTC 只評估已有 Conflict Zone 車對證據的互動；TTC 不得反向創造空間候選。
- 對共享走廊，TTC seed 可在已成立的走廊內選擇事件代表位置，但不能取代先行的
  observed-path 空間證據。
- 不得為了視覺顯示而將 Conflict Point 移動一個車長或做其他平移。

目前正式空間容許值為：

\[
\delta = 1.0\ \text{m}
\]

## 2. 輸入資料

每個 geometry-first 候選車對使用：

1. 兩名參與者在事件時間窗內的 physical-kinematics 軌跡。
2. 每筆樣本保留原始 `bottom_center`；幾何計算使用由穩定方向與半車長推導的
   vehicle-centre 平滑鳥瞰座標 \((center_x,center_y)\)。
3. 每筆樣本的 physical time，而不是 `frame / FPS`。
4. 車對共享位置、arrival time、path separation、量測狀態及 per-track precision
   proxy 先寫入 Conflict Zone lineage；之後才允許 TTC 計算。

Conflict Zone 候選搜尋使用 5 秒時間窗降低漏檢，並要求至少 1.5 秒 approach 與
0.3 秒 departure 觀測。這是資料完整性／recall 條件，不是風險門檻。事件幾何連結
仍可在 TTC 事件開始與結束時間向前、向後各延伸 3 秒：

\[
[\max(0,t_{begin}-3),\ t_{end}+3]
\]

無效數值會被移除；樣本依 physical time 排序，相同時間只保留最後一筆。

### 2.1 Canonical vehicle pose

`bottom_center` 不直接當成 OBB 中心。可靠方向只取自速度至少 0.5 m/s、局部
弦長至少 0.75 m 的移動資料；停止或低速資料沿用最近可靠方向。每一步 heading
變化同時受車種最大 yaw rate 與該步實際移動距離限制。最後依固定的 anchor
前／後端角色，沿 `safety_heading_rad` 移動半個車長得到 vehicle center。

因此影像定位 lineage 仍是 `bottom_center`，TTC 與 Conflict Point 的正式座標則
都是 `canonical_vehicle_pose_v3`。若同一軌跡內固定 half-length anchor transform 的
front/rear ground role 已改變，該軌跡保留作 traffic/QA lineage，但不進入正式
surrogate-safety 計算；低速且沒有可靠 motion chord 的樣本不得繼續旋轉 OBB。

## 3. 軌跡線段表示

將第一輛車相鄰的兩個實測位置表示為線段：

\[
A(u)=A_0+u(A_1-A_0),\qquad 0\le u\le1
\]

第二輛車的線段表示為：

\[
B(v)=B_0+v(B_1-B_0),\qquad 0\le v\le1
\]

算法會比較兩條有限軌跡中的所有線段組合，不會把軌跡無限延伸。

## 4. 線段最近位置

對每一對線段，求兩線段上的最近位置：

\[
(u^*,v^*)=
\arg\min_{u,v\in[0,1]}
\left\|A(u)-B(v)\right\|
\]

若兩線段相交，兩個最近位置就是交點。若沒有相交，算法比較各線段端點投影到另一條線段後的候選組合，選擇距離最小者。

對平行或重疊線段，另外把 TTC seed 分別投影到兩條線段，避免任意端點把 Conflict Point 拉到兩車後方。

點 \(P\) 投影到線段 \(Q_0Q_1\) 的比例為：

\[
r=
\frac{(P-Q_0)\cdot(Q_1-Q_0)}{\|Q_1-Q_0\|^2}
\]

並將 \(r\) 限制在 \([0,1]\) 內：

\[
r'=\min(1,\max(0,r))
\]

投影點為：

\[
Q(r')=Q_0+r'(Q_1-Q_0)
\]

## 5. 空間有效性判定

兩條軌跡最近位置的分離距離為：

\[
d=\left\|A(u^*)-B(v^*)\right\|
=\sqrt{(A_x-B_x)^2+(A_y-B_y)^2}
\]

只有符合下式才接受為共同位置候選：

\[
d\le\delta=1.0\ \text{m}
\]

若事件時間窗內所有線段組合均不符合，事件結果為：

- `valid=false`
- `spatial_valid=false`
- `reason=paths_do_not_share_location`
- 不發布鳥瞰圖座標。

若任一參與者不足兩個有效軌跡樣本，結果為：

- `valid=false`
- `spatial_valid=false`
- `reason=insufficient_trajectory`

## 6. Conflict Point 座標

通過空間容許值後，發布點為兩個最近位置的中點：

\[
C=
\left(
\frac{A_x+B_x}{2},
\frac{A_y+B_y}{2}
\right)
\]

因此任一參與者軌跡位置到標記點的最大偏差是：

\[
d_{offset}=\frac{d}{2}
\]

若兩條軌跡真正相交：

\[
d=0,\qquad C=A=B
\]

這個中點只用來表示兩條實測路徑之間的共享位置，不含車長位移或顯示補償。
若兩段橫向相交，`geometry_kind=transverse_path_intersection` 且
`unique_point=true`；平行、同向或重疊路徑則記為
`shared_or_parallel_corridor_representative`，明確表示這只是共享廊道中的代表點，
不是唯一數學交點。

## 7. Physical-time 到達時間

第一輛車到達線段內最近位置的時間，以 physical time 線性內插：

\[
t_A=t_{A0}+u^*(t_{A1}-t_{A0})
\]

第二輛車為：

\[
t_B=t_{B0}+v^*(t_{B1}-t_{B0})
\]

另存：

\[
\Delta t_{arrival}=|t_A-t_B|
\]

`temporally_close` 目前以 1.5 秒作為報告參考，但不會改寫 `spatial_valid`。原因是
駕駛成功煞車或避讓後，實際抵達時間差可能變大；這不能反過來抹除先前 TTC
已辨識出的風險。TTC 是預測階段，arrival gap 是事後觀測證據，兩者不互相冒充。

## 8. 多個合格位置的選擇

如果多個線段組合都符合 1.0 m 容許值，先選擇距離 TTC 預測種子點最近的中點；若相同，再選分離距離較小者：

\[
C^*=\arg\min_C
\left(
\|C-S_{TTC}\|,\ d
\right)
\]

這是字典序比較：

1. 最小化 Conflict Point 中點到 TTC seed 的距離。
2. 第一項相同時，最小化兩條實測軌跡的分離距離。

TTC seed 不能讓 \(d>1.0\) m 的候選通過，也不能替代實測 Conflict Point。

## 9. TTC seed 的來源

TTC 階段沿兩車目前的觀測路徑，以當下速度推進定向車身矩形 OBB，搜尋最早的
車身重疊時間。未來 heading 不能直接跳到下一小段路徑方向，而要再次受車種
yaw rate 與前進距離限制；這消除了停止抖動造成的瞬間 OBB 旋轉。當首次重疊時：

- 若兩個 OBB 有交集，seed 是交集多邊形的幾何中心。
- 若二分搜尋邊界因浮點誤差落在剛接觸之前，seed 使用兩車 pose 中心的中點。

TTC seed 屬於預測幾何；最後發布到鳥瞰衝突圖的座標仍必須通過第 5 節的實測軌跡條件。

連續 samples 是否屬於同一次 interaction，不再只看「相鄰一影格」。規則是同一
unordered vehicle pair，且雙方仍連續可觀測並保持在 TTC broad-phase 可達範圍；
短暫因煞車或量測波動而沒有 TTC sample 不會切成新事件。只有失去連續觀測、
實際分離超出可達範圍，或重新接近不同 conflict region，才開始下一次 interaction。

solver 的連續時間搜尋仍保留原始 `solver_ttc_seconds`。若它小於本片 physical
frame interval，`ttc_interval_censored=true`，正式 `ttc_seconds` 記為該觀測解析度；
因此不再把 0.001 秒或 0.004 秒當作影片可支持的精確數值顯示。

## 10. 目前正式結果

Songshan Run：`09d5d9e4-a14c-4c9c-a748-b3ff396f0189`

- TTC analysis：v1 `a72a751f-ec32-40ea-b8c3-36eb41764e9b`
- Conflict analysis：v1 `75708802-444e-4808-aca1-75c96f72ac19`
- TTC samples：259；vehicle pairs：39；interactions：40
- 低於觀測解析度而 censored 的 TTC samples：36
- 正式最小 TTC：0.265487 秒；最小 solver 值：0.000625 秒
- 1.0 m 空間通過：11；未通過：29
- observed arrival gap 不超過 1.5 秒：2
- 空間通過的分離距離：0.152067–0.963571 m

鳥瞰衝突圖只顯示 `conflict_point.spatial_valid=true` 且具有發布座標的事件。因此
目前顯示 11 個 shared-location markers；其中 10 個明確標成共享／平行廊道代表點，
1 個是橫向 closest approach，不能誤稱為 11 個唯一交叉點。

## 11. 版本與稽核要求

- Conflict geometry 與 TTC 必須分開驗證及發布。
- 每個 Run 只有一個目前 TTC result 與一個目前 Conflict result；重算在同一交易中
  替換，任何失敗都 rollback 回上一個可用結果，compatibility `version=1`。
- 每筆 TTC sample 同時保留正式值、solver 值、觀測解析度與 censor 狀態。
- 每個事件保留方法、容許值、路徑分離距離、幾何種類及兩車到達時間。
- 鳥瞰圖讀取已發布 geometry；API fallback 不得使用另一套座標基準。

## 12. 正式實作位置

- Conflict Point 數學實作：`aerialdata/conflict_point.py`
- Conflict geometry 發布：`aerialdata/conflict_geometry.py`
- TTC／OBB seed：`aerialdata/fhwa_ttc.py`
- Canonical pose：`aerialdata/vehicle_pose.py`
- Pose rebuild：`aerialdata/rebuild_vehicle_pose.py`
- Safety Conflict API：`backend/ssas_api/conflict_routes.py`
- 前端鳥瞰衝突圖：`frontend/src/components/sites/project/ConflictAnalysis.jsx`
- 回歸測試：`tests/test_vehicle_pose.py`、`tests/test_fhwa_ttc.py`、
  `tests/test_conflict_point.py`、`tests/test_conflict_routes.py`
