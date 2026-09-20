# SSAS 影片物理時間軸與安全指標重構設計說明書

狀態：post-verify 物理時間 stage 已完成第一版，migration 尚未套用正式資料庫  
日期：2026-09-11  
適用範圍：本機 SSAS（React/Vite、FastAPI、PostgreSQL、analysis Worker、`aerialdata`）  
不適用：Base44、遠端資源、以容器 FPS 當作正式物理時間的既有流程

## 1. 設計目的

SSAS 的正式交通運動與替代安全指標，必須先把影片影格映射到現場實際經過的
物理時間，再把每輛車的公尺座標與該物理時間配對計算。影片播放時間、容器宣告
FPS 與影格編號不得直接作為正式物理時間。

本設計修正目前下列錯誤基礎：

```text
time_seconds = frame_number / video_declared_fps
```

壓縮、轉檔、抽幀或其他處理可能使 30 分鐘的影片檔代表 1 小時的現場時間。
此時若仍按播放器片長或 FPS 計算，速度可能放大兩倍，所有依賴時間的 TTC、PET、
PPET、TGAP、DRAC、MDRAC、BR、旅行時間、延滯與流率也會連帶錯誤。

正式物理關係定義為：

```text
相機／使用者確認的實際時間  -> 時間軸
homography 公尺座標          -> 空間軸
兩者逐觀測點配對             -> 運動學與安全指標
frame number                 -> 畫面定位與稽核
container FPS/duration       -> 編碼資訊、比較與 QA，不進正式公式
```

## 2. 已決定的需求

1. 優先採用影片畫面上的相機燒錄時間。
2. 畫面沒有時間或 OCR 無法可靠辨識完整起訖時間時，採用建立專案時使用者輸入並
   確認的實際開始與結束時間。
3. 兩者都不存在時，不得開始正式分析；介面要求使用者補齊。
4. 不以 `frame / fps`、MP4 播放長度或網路到達時間作為正式物理時間備援。
5. 人工起訖時間採全片平均映射；若影片有可讀燒錄時鐘，必須保存多個 frame/time
   anchors 並採分段映射，不得只用首尾平均掩蓋中段剪接、漏幀或變速。
6. YOLO 第一次真正命中某輛車的觀測點，才是該車的首次實際偵測時間；入口線時間、
   軌跡推補點或追蹤器預測點都不能取代它。
7. 每筆觀測保留來源影片識別、影格編號、時間來源與不確定性，以供稽核。
8. 舊分析結果不可覆寫；修正時間軸後須產生新的不可變分析版本。

## 3. 名詞與時間模型

### 3.1 名詞

- **實際開始時間**：現場攝影開始的日期、時間與時區。
- **實際結束時間**：現場攝影結束的日期、時間與時區。
- **物理時間基準（time basis）**：一個已確認、不可變且綁定來源影片的時間映射版本。
- **物理相對時間**：相對於實際開始時間的秒數。
- **物理絕對時間**：實際開始時間加物理相對時間所得的 timestamptz。
- **首次實際偵測時間**：某一 stable vehicle ID 最早一筆非 synthetic YOLO 觀測時間。
- **影格時間解析度**：全片平均每一相鄰解碼影格所代表的實際秒數。
- **時間倍率**：實際經過秒數除以容器播放秒數，只用於 QA 與揭露。

### 3.2 正式映射

人工提供完整起訖時間而沒有可靠中段時鐘時，使用線性映射：

令：

```text
N       = 完整解碼後的總影格數
Tstart  = 已確認的實際開始時間
Tend    = 已確認的實際結束時間
Treal   = Tend - Tstart
dt      = Treal / (N - 1)
```

對零起算影格 `i`：

```text
physical_time_seconds(i) = i * dt
physical_timestamp(i)    = Tstart + i * dt
```

必須使用 `N - 1`，因為第一幀與最後一幀之間共有 `N - 1` 個時間間隔。要求
`N >= 2`、`Tend > Tstart` 且時間含明確時區。跨午夜必須由日期正確展開，不得把
負值自行取絕對值。

此模型是「全片平均實際時間映射」。它不宣稱知道未知漏幀的位置，也不宣稱每個
影格間隔在相機端完全相等；其限制與不確定性必須保存並出現在 QA／報告中。

若 `source_kind='burned_in_video_clock'`，則改用至少涵蓋第一幀與最後一幀的
versioned clock anchors。相鄰 anchors 之間以 frame 線性插值，並要求 anchor frame
與 timestamp 都嚴格遞增。全片 `seconds_per_frame` 仍保存為 QA 平均值，但不取代
各分段的實際時間斜率。

### 3.3 時間來源優先序

| 優先 | `source_kind` | 條件 | 是否可正式分析 |
|---:|---|---|---|
| 1 | `burned_in_video_clock` | 起訖 OCR 成功、合理性檢查通過且使用者確認 | 是 |
| 2 | `user_supplied_capture_interval` | 使用者輸入完整起訖時間並確認 | 是 |
| — | `container_metadata_only` | 只有 creation time、FPS 或 duration | 否 |
| — | `missing` | 無有效時間 | 否 |

OCR 與人工時間不得各取一端混用。若 OCR 只有開始或只有結束，整組 OCR 候選即不
合格，改用完整的人工起訖時間。

## 4. OCR 與使用者確認流程

### 4.1 OCR 候選

相機時間位置預設為畫面左上角，但 ROI 必須是每個 Camera／Project 可設定的資料，
不可寫死為單一影片座標。時間辨識至少檢查：

- 開始附近與結束附近的多個畫面，而非只相信單一影格。
- 日期、時間、毫秒／秒格式與 OCR 信心。
- 時間單調性、結束晚於開始、跨午夜展開。
- 中段抽樣時間是否大致落在起訖線性映射附近。
- OCR 原始文字、ROI、抽樣影格與各自信心均保存為稽核資料。

OCR 只產生候選，不直接啟動正式分析。介面顯示辨識結果、來源及差異，要求使用者
確認。若 OCR 不合格，介面帶入建立專案時的人工時間；兩者都沒有則要求輸入。

目前 `aerialdata/burned_clock.py` 的固定燒錄時鐘實作採「同一影片人工審閱標註 ->
各欄位獨立數字模板 -> 留一驗證 -> 相鄰人工端點間單調序列解碼」。固定欄位模板可
避免移動背景污染 OCR；任何一個人工標註在留一驗證中無法被正確辨識時，抽取器拒絕
產生 dense anchors。原始逐秒辨識仍保存作 QA，但不等於正式微分所用的 anchor 密度。

燒錄時鐘只顯示整秒時，逐媒體秒建立 anchors 會把 ±1 秒量化誤差轉成分段斜率跳動，
並放大速度／加速度雜訊。因此 operational basis 必須另外記錄 anchor sampling interval。
`songshan13` 的 QA 結果選擇 30 秒候選：逐秒結果用於驗證單調性和 OCR，30 秒節點用於
物理時間插值。任何影片若改用其他間隔，必須另存參數、比較敏感度並建立新版本。

### 4.2 上傳與分析狀態

現行上傳完成即建立 full-analysis Job 的流程應拆開：

```text
上傳完成
  -> FFprobe/完整解碼取得技術資訊與 N
  -> 非長時 HTTP 的時間辨識工作
  -> waiting_for_time_confirmation
  -> 使用者確認一個 time basis
  -> 才建立 processing_run 與 full-analysis Job
```

不得先用 FPS 跑完再事後替換時間。若既有 API 相容性要求必須先建立 Run，Run 只能
停在明確的 `waiting_for_time_confirmation` 狀態，Worker 不得領取正式分析工作。

## 5. PostgreSQL 設計

### 5.1 建議新增不可變 `core.video_time_basis` 與 clock anchors

不建議只把多個欄位直接塞入 `core.video_asset` 並允許覆寫。時間來源會被 OCR 修正、
人工確認或重新解讀，應保留版本與稽核鏈。

建議欄位：

| 欄位 | 型別／限制 | 用途 |
|---|---|---|
| `id` | uuid PK | 時間基準 ID |
| `video_asset_id` | uuid FK | 來源影片 |
| `version` | integer > 0 | 同影片不可變版本 |
| `supersedes_id` | uuid nullable FK | 前一版本 |
| `status` | candidate/confirmed/rejected/superseded | 狀態 |
| `source_kind` | burned-in/user-supplied | 正式來源 |
| `mapping_kind` | linear/piecewise anchors | frame 到物理時間的映射方法 |
| `actual_start_at` | timestamptz | 實際開始時間 |
| `actual_end_at` | timestamptz | 實際結束時間 |
| `actual_elapsed_seconds` | double > 0 | 稽核值 |
| `decoded_frame_count` | bigint >= 2 | 本版本使用的完整解碼影格數 |
| `seconds_per_frame` | double > 0 | `elapsed/(N-1)` |
| `container_duration_seconds` | double nullable | QA 比較，不進公式 |
| `video_declared_fps` | double nullable | QA 比較，不進公式 |
| `time_scale_ratio` | double nullable | actual/container duration |
| `ocr_confidence` | double nullable, 0..1 | OCR 整體信心 |
| `ocr_evidence` | jsonb | ROI、抽樣幀、原文、個別信心 |
| `uncertainty_seconds` | double >= 0 | 時間解析度／OCR 不確定性 |
| `confirmed_by` | uuid FK | 確認者 |
| `confirmed_at` | timestamptz | 確認時間 |
| `created_at` | timestamptz | 建立時間 |

資料庫 constraint 應再次驗證：

```text
actual_end_at > actual_start_at
actual_elapsed_seconds = actual_end_at - actual_start_at（容許浮點誤差）
seconds_per_frame = actual_elapsed_seconds / (decoded_frame_count - 1)
confirmed 狀態必須有 confirmed_by/confirmed_at
同一 video_asset 同時只能有一個 confirmed 且未 superseded 的版本
```

`core.video_time_anchor` 保存 `time_basis_id`、`frame_number`、
`physical_timestamp`、信心與 evidence。燒錄時鐘 basis 使用 anchors；人工完整
起訖 basis 才使用全片線性映射。

`core.processing_run` 建議新增不可為空的 `time_basis_id` FK。Run 一旦開始，該 FK
不可改，使所有衍生結果可重現。`core.video_asset.captured_at`、`fps`、
`duration_seconds` 與現有 `time_source` 保留為舊欄位／容器資訊，不能再被分析程式
誤認為完整物理時間基準。

### 5.2 軌跡資料

`track_oc.py` 與 `verify.py` 維持現行 ID／frame／位置處理，不把物理時間放進
OC-SORT 或 ID 清理。verify 完成後新增獨立 `physical_time.py` stage，讀取 stable
vehicle ID、frame、道路公尺座標、source kind 與 synthetic provenance，發布：

- `tracking.physical_track_run`：不可變發布版本、time basis、來源 checksum 與摘要；
- `tracking.physical_track_sample`：vehicle/frame、media time、physical time、
  physical timestamp、道路位置與 observation provenance。

此層不修改 `tracking.normalized_track_sample`。同一 verified source 可用不同 time
basis 發布多個版本，且來源 checksum 必須一致，才能直接比較只有時間軸改變後的結果。
後續正式 kinematics 與安全指標只讀 physical-track publication。

`tracking.physical_kinematics_run` 與 `tracking.physical_kinematics_sample`
保存每個 physical-track publication 衍生的不可變運動學版本。run 必須保存來源
checksum、formula version、窗口、插值點權重與門檻；sample 保存平滑位置、速度、
加速度、縱向加速度、方向與 quality flags，並以 restrictive FK 回指原 physical sample。

### 5.3 既有分析結果

所有 metric analysis run 的 parameters 或 calculation inputs 必須保存：

- `time_basis_id`
- `time_source_kind`
- `actual_start_at`、`actual_end_at`
- `decoded_frame_count`
- `seconds_per_frame`
- `time_uncertainty_seconds`
- 容器 FPS／duration 與 time-scale ratio（只供 QA）

任何沒有 `time_basis_id` 的既有分析均標為 `legacy_container_time`，不回填成已確認
物理時間，也不覆寫舊值。

## 6. YOLO 與軌跡處理改造

### 6.1 `track_oc.py`

不修改 YOLO、OC-SORT、stable ID、影像座標或 homography 道路座標計算。此階段只
輸出 frame-based observation；容器 FPS 可繼續服務 tracker heuristic 與輸出影片，
但其 legacy `time_seconds` 不得作為下游正式物理時間。

車輛首次實際偵測時間定義：

```sql
min(physical_timestamp)
FILTER (WHERE observation_kind = 'yolo_detection' AND synthetic = false)
```

它與 traffic detection line 的 crossing time 是不同欄位、不同事件，不可互相覆蓋。

### 6.2 `verify.py` 與 post-verify enrichment

`verify.py` 繼續負責去除、拆分或合併不合理 ID，並在目前「路段模式」套用有效軌跡
規則。道路縱向固定為 Y 軸；以首尾各最多五個非 synthetic detection 的 Y 中位數之差
作為 ordered longitudinal progress，必須達到
`aerial_grid_height * grid_meters * 0.25`。X 位移屬車道變換，完整保留於二維軌跡、
速度與衝突計算，但不能湊足有效路長。未達門檻者以
`insufficient_road_coverage` 保留 identity audit，且不發布 normalized track/sample。
未來路口模式另定進出口與轉向規則。verify 的 FPS 用途仍屬 ID 清理 heuristic，
不等於正式物理量測。`physical_time.py` 在 verify 完成後忽略 legacy
`time_seconds=frame/fps`，只依 stable vehicle、frame、位置及 confirmed time basis
建立正式物理時間序列。首次／最後真實 detection 可由 source provenance 在此層聚合。

### 6.3 後續資料輸出

normalized CSV、Run Manifest、Artifact metadata 與報告資料均加入 time basis ID、來源、
實際區間、每影格物理時間與不確定性。任何缺少 provenance 的 CSV 不得進入新版正式
安全指標 publisher。

## 7. 運動學與安全指標規則

### 7.1 共通規則

對相鄰觀測點：

```text
dt = physical_time_seconds_2 - physical_time_seconds_1
ds = observed homography path distance in metres
speed = ds / dt
acceleration = delta_speed / physical_dt
```

所有計算器必須直接讀取樣本物理時間，不接受 FPS 參數代替時間。frame 只可作 join key、
排序輔助與證據定位。正式排序仍需檢查物理 timestamp 單調遞增。

物理時間本身的觀測解析度也必須進入微分 QA。對只顯示整秒的燒錄時鐘，不得直接把
逐秒 OCR 階梯當作連續真值微分；應使用經驗證且可稽核的較寬 anchor interval，或另行
採用能顯示更細時間的小數時鐘。密度選擇屬 time-basis method parameter，不可在同一
已確認版本中原地改變。

### 7.2 指標影響

| 模組 | 必須修正的時間依賴 |
|---|---|
| Kinematics / traffic | 速度、加速度、停止時間、旅行時間、延滯、流率與 headway |
| TTC | 觀測時間、速度、預測接觸時間及事件臨界時間 |
| PET | 前車離開與後車到達衝突區的實際時間差 |
| PPET | 各預測樣本、回看窗口與預測到達／清空時間 |
| SGAP | 純空間值不因時間尺度改變，但事件配對與取樣時刻必須引用物理時間 |
| TGAP | SGAP 除以按物理時間重算的速度 |
| DRAC/MDRAC | closing speed、TTC、反應時間與減速度需求 |
| BR | 中央速度差分的實際 dt |

即使 SGAP 的數值公式是空間公式，也必須隨新 lineage 重新發布，不能把舊時間軸下的
事件配對直接冒充新版結果。

### 7.3 可報告精度

`seconds_per_frame` 是目前全片映射可支持的基本時間解析度。空間插值或連續模型可在
內部保存高精度估計供稽核，但正式介面與報告不得把 `0.001 s` 呈現成相機實際量測
精度。小於一個物理影格間隔的結果至少應：

- 標記 `below_physical_time_resolution`；
- 顯示為「小於一個影格物理時間間隔」或帶明確不確定範圍；
- 保存原始估計、解析度與算法，不以四捨五入後的假精度宣稱碰撞時刻。

新版 TTC/PET 方法的最終數值表達（量化值或區間值）須在實作前以測試案例固定，不能
只更換 quality flag 文案。

## 8. API 與前端契約

### 8.1 建立／上傳專案

輸入至少包含：

- `user_actual_start_at`
- `user_actual_end_at`
- 使用者時區

兩欄可在 OCR 成功前作候選，但開始分析前必須有一組完整且已確認的時間。介面顯示：

- OCR 的實際起訖時間與信心；
- 人工輸入候選；
- 最終選用來源；
- 實際經過時間、容器片長、時間倍率、每影格物理秒數；
- 「此時間將用於速度、TTC、PET 等全部正式計算」的確認提示。

### 8.2 建議 API

- `GET /api/video-assets/{id}/time-basis-candidates`
- `POST /api/video-assets/{id}/time-bases`：建立人工候選或確認 OCR 候選
- `POST /api/video-assets/{id}/time-bases/{basis_id}/confirm`
- `POST /api/video-assets/{id}/analysis-jobs`：只有 confirmed basis 才能建立 Run/Job

確認與替換 time basis 是重要 mutation，需 workspace 權限、CSRF/origin 保護及
`audit.audit_event`。已被 Run 引用的 basis 不得原地修改；修正時建立新版本與新 Run。

### 8.3 查詢與顯示

Project、Run、軌跡、事件、Artifact 與報告 API 至少回傳 `time_basis_id` 和時間來源摘要。
車輛軌跡畫面分別顯示：

- 首次／最後實際偵測時間；
- 來源影片 ID；
- 畫面 frame（僅定位）；
- 入口／出口 crossing time（若有，明確另列）；
- 時間基準與解析度。

## 9. 舊資料與版本策略

1. 不改寫任何已發布 TTC、PET、PPET、SGAP、TGAP、DRAC、MDRAC 或 BR 值。
2. 不把現有 `frame/fps` 時間欄位假裝成 physical time。
3. 對舊影片先建立 time-basis candidate；由 OCR 或使用者確認後才允許重算。
4. 每部舊影片須完整重跑 tracking/verify/kinematics/traffic/conflicts/eight metrics，因為
   時間錯誤從 raw track 起已進入整條 lineage。
5. 新 Run 以新 pipeline／metric registry 版本標示，例如
   `full-analysis-v3-physical-time-video-obb`，並以 `supersedes_run_id` 連回舊 Run。
6. 舊 Run 保留 `legacy_container_time` 警告，報告與 UI 不再把它描述成實際時間。
7. 不允許只按倍率直接乘除現有 metric 值作正式遷移；各指標必須從物理時間軌跡重算。

## 10. 實作順序

### Phase 0：只讀盤點與固定案例

- 盤點專案建立頁目前輸入了哪些時間、存到哪裡、是否含結束時間與時區。
- 盤點至少一部有燒錄時鐘及一部無燒錄時鐘的影片。
- 保存舊 Run 的資料量、時間倍率與八指標基準，僅供差異比較。

### Phase 1：資料庫與時間基準服務

- 新 migration 建立 versioned `video_time_basis`、Run FK、狀態與 audit constraint。
- 建立 OCR candidate／人工 candidate／confirm API。
- 調整上傳後狀態機，未確認時間不得 enqueue 正式分析。

### Phase 2：post-verify physical time

- `track_oc.py`、OC-SORT 與 `verify.py` 行為不變。
- verify 後以 confirmed basis 發布 versioned physical tracks。
- 保存 media/physical 雙時間、來源 checksum、clock anchors 與 observation provenance。

### Phase 3：kinematics、traffic

- 正式速度、加速度與交通統計只讀 physical-track publication。
- `frame/fps` 可保留為播放器／legacy 對照，不得進正式物理公式。
- 第一版 `physical_kinematics.py` 已能以不等距 physical timestamps 做局部二次擬合；
  目前只完成純計算與 `songshan13` 唯讀 QA，尚未發布 PostgreSQL kinematics version。

### Phase 4：八項安全指標

- 依序 TTC、衝突幾何、PET、PPET、SGAP、TGAP、DRAC、MDRAC、BR。
- 每項發布新 immutable version，完成公式與時間 lineage 稽核後才進下一項。

### Phase 5：Manifest、報告與前端

- 顯示時間來源、實際時段、時間倍率、解析度與首次 detection。
- 舊 Run 顯示 legacy 警告，新 Run 顯示 confirmed basis。
- 報告不得把容器 duration/FPS 描述成實際觀測時間。

### Phase 6：案例重算與部署

- 先用 fixture 與短片跑完整 staging 流程。
- 再由使用者確認真實案例 time basis。
- 建立新 Run 和八項新版本；比對但不覆寫舊結果。

## 11. 驗證與驗收標準

### 11.1 時間映射單元測試

- 30 分鐘容器影片、60 分鐘實際時間，倍率為 2。
- `N` 幀使用 `N-1` 個間隔，第一幀等於 start，最後一幀等於 end。
- 跨午夜、含時區、夏令時間（若來源地適用）。
- OCR 只成功一端時不得混用。
- 無 OCR 且無人工完整時間時拒絕分析。
- declared FPS 改變時，同一 time basis 的物理時間與指標結果不變。

### 11.2 YOLO／軌跡測試

- 第一筆真實 detection 決定 `first_detected_at`。
- 先前或中間 synthetic row 不得改變首次／最後 detection。
- 每筆 observation 的 video/time-basis FK 正確。
- verify 合併 ID 後仍能追溯所有真實 detection。
- normalized sample 時間不由 FPS 重算。

### 11.3 指標測試

- 把實際 elapsed 加倍而空間軌跡不變：速度應減半；時間型結果按其定義改變。
- PET 直接由兩個物理事件時間相減。
- BR/DRAC/MDRAC 使用重算速度與實際 dt。
- 小於 `seconds_per_frame` 的 TTC 不呈現假毫秒精度。
- 八項 analysis parameters 與每筆 calculation inputs 可追溯同一 time basis。

### 11.4 資料庫與端到端稽核

- confirmed basis constraint、immutability、supersession 與 audit event 全部通過。
- Run 缺少 confirmed time basis 時 Worker 明確拒絕。
- 新舊 Run 並存，舊資料 checksum／row count／值完全未變。
- Manifest、CSV、raw JSON、PostgreSQL 與報告的 time-basis ID 一致。
- 完整 `pytest`、analysis healthcheck、API route tests、frontend lint/build 通過。
- 服務重啟後直接與 Nginx health check 通過；用已登入瀏覽器完成確認流程與結果顯示 QA。

## 12. 風險與防護

- **OCR 誤讀**：多幀抽樣、格式／單調性檢查及使用者確認；保存原始證據。
- **錯誤時區／跨午夜**：強制 timezone-aware timestamptz，禁止模糊 local datetime。
- **解碼影格數改變**：time basis 綁定來源影片 checksum 與 decoded frame count；不一致即失敗。
- **混用新舊時間語意**：Run 強制 time-basis FK，新 pipeline/version 名稱，舊 Run 明示 legacy。
- **假精度**：保存不確定性及解析度，UI/報告限制顯示，測試低於解析度的結果。
- **長時間 OCR／解碼卡住 HTTP**：使用 durable worker，不在 API request 內跑長影片分析。
- **只修 TTC 未修上游**：按 phase 從影片時間、YOLO、verify、kinematics 起改，八指標全部重算。

## 13. 明日開始前的變更控制清單

這份文件是設計，不是後端變更授權。開始實作前應再次向使用者確認下列具體範圍：

1. PostgreSQL migration 與既有欄位相容策略。
2. 上傳／建案 API 狀態機及新的時間確認 API。
3. OCR 工作與前端確認流程。
4. YOLO、verify、kinematics、traffic 及八項安全指標重構。
5. 舊影片重算的指定案例與執行時間。
6. 本機服務部署；遠端 `carboom.tw` 不在本設計的自動授權範圍。

實作期間每完成一個 phase，必須更新 `docs/CODEX_HANDOFF.md`，並在進入下一 phase 前
保留可重現的測試證據。任何正式結果都只能建立新版本，不可覆寫既有資料。
