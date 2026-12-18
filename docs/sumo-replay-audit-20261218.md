# 2026-03-25_1：117／118 SUMO 重播差異與容差提案

日期：2026-12-18。狀態：**隔離實測與待核定提案，不作一致／通過判定。**
依 [交叉驗證契約草案](sumo-safety-verification-api.md) 與本次指示，僅讀正式資料，在 `test/sumo_replay_audit/` 建立原型。未修改正式算法、API、前臺、路網、既有實驗、原始軌跡或 TTC／PET；未部署、未建立正式工作。

## 1. 指定來源與可追溯性

- 使用者指定影片：`2026-03-25_1.mp4`；資料庫專案：`2026-03-25_1-d2b49841`，地點：民權東路-行天宮。
- Project：`d2b49841-19c6-4b16-b5af-ea2763b2823e`。
- Current Run：`62ff8bdd-ef84-4875-88ab-2723c7ff9077`。
- 校正：`b62a4238-be41-45e3-8125-40f8e38a8fc9`；Run 快照網格 0.03 m，1104×2138。
- 既有自由模擬：`973c0e25-9f25-4c2c-9653-8ab2db6c6f29`，12/18 15:28 建立，flows／seed 42／step 0.1 s。這是昨天實作產生的今天實驗，沒有另建正式實驗。
- 資料位置由 `_systeminfo` 及 storage artifact 查得，未以其他案例替代。
- 現行觀測簽章與既有實驗快照均為 `c2e2b4e428c283c35cfb5d85b2636b7caf4cacd74666c8779a67e6556a91b34b`。
- 觀測與參數快照、原 FCD 的指定車資料：[source.json](../test/sumo_replay_audit/current/source.json)。

## 2. 已核對的差異清單

| 項目 | 117 | 118 | 意義 |
| --- | ---: | ---: | --- |
| 原始觀測筆數 | 176 | 98 | 幀號各自連續，沒有缺幀 |
| 觀測起點 s | 62.038304 | 62.638352 | 原始物理時間，未平移 |
| 既有 SUMO 首筆／進入 s | 62.1 | 64.2 | 取既有實驗與 FCD |
| 原進入差 s | 0.061696 | 1.561648 | 不是播放倍率問題 |
| 原同時間位置 RMSE m | 4.722216837 | 31.109418640 | 獨立解析原 FCD 重現 |
| 原位置比較筆數 | 114 | 46 | 原比較還限制雙方位於觀測矩形內 |
| 原位置覆蓋率 | 67.06% | 49.46% | 分母為矩形內觀測，非所有原始點 |
| 相對自身起終點直線最大偏離 m | 0.184913 | 0.930057 | 兩端點不能完整代表逐車軌跡 |
| 相對原分配車道線最大偏離 m | 1.396119 | 1.480146 | 不代表實際道路線位誤差 |
| 空速度樣本 | 6 | 6 | 各為首三筆、末三筆；不是 0 m/s |

1. **自由模擬與觀測重播不同**：`backend/ssas_api/sumo/worker.py` 送入 `net.xml`、`demand.xml`，沒有逐步位置控制；輸出模型運動軌跡。初速採首個有效速度，117／118 均比觀測起點晚 0.100008 s，後續速度仍由模型演化。
2. **車道幾何簡化**：原 `net.xml` 的 7 條 lane 全為兩個端點；4 個 junction 全是 dead_end，connection=0。觀測點資料仍在來源中，不能將「車道未表達曲線」說成原觀測已被改寫。車道形狀與逐車實測路徑應分開處理。
3. **118 額外進入延遲**：以既有 0.1 s 時格，第一個不早於 62.638352 的格點是 62.7；實際 64.2，另有 1.5 s。這不是單純時格取整。尚未逐車追查原場景是哪一個插入條件造成，不能聲稱已定位到某一前車或某個跟車參數。
4. **尺寸未完整明列**：原 vType 只指定 length。原生 SUMO 1.27.1 載入後 passenger=4.5×1.8 m，恰與這兩車的 SSAS 類別先驗相同；因此這兩車沒有已確認的尺寸差。另讀出 motorcycle 寬0.9 m／truck寬2.4 m，與此 Run TTC 快照的0.8／2.5 m不同；僅列風險，未擴大修正。
5. **小誤差不證明追蹤真值**：這次驗證的是把既有 canonical pose 傳入 SUMO 的誤差；校正、追蹤及類別尺寸先驗的實際準確度未由本測試證明。

詳細數字：[differences.json](../test/sumo_replay_audit/current/differences.json)。

## 3. 隔離重播方式

使用系統 `/usr/share/sumo/tools/libsumo`，實際版本回報 **SUMO 1.27.1、TraCI protocol 22**。libsumo 使用原生 SUMO 引擎及相同車輛控制介面，不是把 Python 期望值直接當成 SUMO 輸出。

- 從 `tracking.carlist` 取 `flag`、`frameid`、`physical_time_seconds`、`center_x_m/y_m`、`safety_heading_rad`、`speed_mps`。
- 只重播指定兩車的完整觀測區間；不包含其他車輛，不模擬它們的交互作用。
- 本次明列實驗參數：1 ms step、keepRoute=2、speedMode=96、laneChangeMode=0、collision.action=none、time-to-teleport=-1。這些是讓位置受觀測控制的測試設定，不是用自由模擬調參追近結果，也不是已核定的正式設定。
- 連續 frame 之間，位置作線性插值、方向作最短角差插值；缺幀不跨接，起訖外不外插。此插值選擇仍待核定，不宣稱與正式安全算法所有內部插值等價。
- 車長與車寬取**該 Run 已保存 TTC summary 的類別尺寸**，這兩車均4.5×1.8 m；不使用 SUMO 隱含尺寸作為權威。
- SSAS 是車中心、X向右Y向下；SUMO `moveToXY` 是前保險桿中心、北0°順時針。先依 heading 加半車長，Y反轉並套用 netOffset，傳入後由原生 getter 與 FCD 分別還原車中心。[介面定義](https://sumo.dlr.de/docs/TraCI/Change_Vehicle_State.html#move_to_xy_0xb4)
- 有有效速度時逐步指定；速度為空的區間仍保留空值，解除 scalar speed 控制、量測但不採用引擎自生速度作觀測值，也不計算安全指標。每一步位置仍由 moveToXY 指定。正式指標計算前，這些區間必須有核定的不可比較／缺值規則。
- 不移動時間原點、不調播放倍率、不把每車起點各自歸零。

**時間介面實測**：`simulationStep()` 完成後的 getter 時鐘已到下一 tick，而當次 FCD 姿態標記為本步起始 tick。原型分別保存 `time_s`（FCD姿態時間）與 `clock_after_step_s`，9067筆都以原生 FCD 重新核對。不能直接把後者當作姿態時間。

## 4. 實測誤差（尚未套用容差判定）

「同時間」欄在原始觀測時間，使用其前後原生引擎 tick 的輸出插值比較；兩個端點沒有雙側tick，保留為未配對，不外插。

| 量測 | 117 | 118 |
| --- | ---: | ---: |
| 原生引擎姿態筆數 | 5834 | 3233 |
| 引擎首筆 s | 62.039 | 62.639 |
| 相對觀測首筆差 ms | +0.696 | +0.648 |
| 引擎末筆 s | 67.872 | 65.871 |
| 相對觀測末筆差 ms | −0.105 | −0.945 |
| 原觀測同時間比較筆數 | 174／176 | 96／98 |
| 未配對原觀測 | 2（起、終點） | 2（起、終點） |
| 同時間位置 RMSE mm | 0.203945 | 0.333980 |
| 同時間位置最大誤差 mm | 0.647705 | 1.271450 |
| 同時間方向最大誤差 ° | 0.00127614 | 0.000961624 |
| 僅取原自由模擬相同配對集合之重播 RMSE mm | 0.226853（114筆） | 0.409775（46筆） |
| 引擎 tick 位置對指定插值位置最大差 m | 7.32×10⁻¹⁵ | 8.55×10⁻¹⁵ |
| 引擎 tick 方向對指定方向最大差 rad | 8.88×10⁻¹⁶ | 2.00×10⁻¹⁵ |
| 車長／寬差 m | 0／0 | 0／0 |
| 有效插值速度最大差 m/s | 0（5634 tick） | 0（3033 tick） |

車號使用字串 `117`／`118`，未變成 flow ID。期待引擎時間集合內漏車樣本0、新增車樣本0；插值 tick 與原始樣本是不同集合，**9067不是新增的原始觀測數**。原始274筆仍全部保存，只有270筆具雙側tick可作同時間比較，剩餘4筆明列原因。

原生 FCD 與 getter 的9067筆依車號＋FCD時間對照，未配對0，還原中心位置最大差3.55×10⁻¹⁵ m。兩次重播 JSON 的SHA256相同，見 [repeatability.json](../test/sumo_replay_audit/current/repeatability.json)；非聲稱跨版本／平台重現已驗收。

![軌跡與同時間誤差](../test/sumo_replay_audit/current/comparison.png)

原始量測：[summary-a.json](../test/sumo_replay_audit/current/summary-a.json)、[117逐樣本](../test/sumo_replay_audit/current/paired-117-a.json)、[118逐樣本](../test/sumo_replay_audit/current/paired-118-a.json)。

## 5. 容差與規則建議：全部待核定

不以原本31.11 m誤差選容差，也不以放寬閾值取得通過。建議把數值傳遞、時間離散化、觀測不確定性分開。

| 對象 | 提案 | 依據／限制 |
| --- | --- | --- |
| 車號／幀號／來源簽章 | 精確對應；缺失、新增、排除逐筆列原因 | 身分是離散值，不適合百分比或位置容差代替；目前尚未核准排除4個端點 |
| 原始物理時間 | 原值不改；引擎以整數毫秒另記時間映射 | 不能把影像時間、引擎時間混用 |
| 進出端點時間 | 若接受1 ms格點，單側取整差應小於1 ms；原端點仍列不可直接配對 | 不提議偷偷提前插入、延後退場或重標原時間；SUMO文件給定最小step為0.001 s |
| 同tick數值位置 | 候選計算誤差上限10⁻⁶ m | 僅針對double傳遞與轉換，實測約10⁻¹⁴ m；非實際定位精度 |
| 原觀測時間重採樣位置 | 動態上界 `step/4 × max‖相鄰線段速度差‖ + 10⁻⁶ m` | 由分段線性函數的折點插值誤差推導，不以實測最大值反推閾值 |
| 方向 | 同tick候選10⁻⁹ rad；重採樣另加 `step/4 × max|相鄰角速度差|` | 最短角差，先展開方向；不是用固定數度掩蓋車身參考點問題 |
| 長／寬 | 來源類別與尺寸明確相同；數值傳遞候選10⁻⁶ m | 實際尺寸仍是類別先驗，測得0差不能證明車體真實大小 |
| 速度 | 有效來源值傳遞候選10⁻⁶ m/s；空值不可比較 | 不從模型速度補觀測，也不以0取代NULL |
| TTC／PET | 目前不提數值「等價容差」 | 先完成定義、事件集合及有效樣本範圍對照；不同定義的差異無法靠容差消除 |

時間步長依據：[SUMO Basic Definition](https://sumo.dlr.de/docs/Simulation/Basic_Definition.html#defining_the_time_step_length)。這個 Run 的物理觀測間隔約0.033336 s，時間來源另記1 s不確定性；這些是來源解析度／不確定性，**不能直接拿1秒當重播對齊容差**。

上界推導：原觀測折點位於兩引擎tick之間，距離分別為a、b，重採樣誤差為 `ab/(a+b) × (v後−v前)`，且 `ab/(a+b) ≤ step/4`。本案step小於各觀測間隔，所以每格至多一個折點；若不滿足此條件須另推導，不能沿用。位置上界未加數值項為117：1.073959 mm，118：2.222763 mm；方向上界為2.816972×10⁻⁵、2.719717×10⁻⁵ rad。這是本次插值模型的誤差預算，不是實際道路精度。

建議先核定：插值方式、端點不可比較規則、空速度規則，以及上表分層誤差預算。核定前輸出只保存差值、筆數、原因，不設定 `within_tolerance`／`passed`／`consistent`。

## 6. TTC／PET 定義與能力對照

SSAS 定義以**該 Run 保存的 summary 參數**為準，不以舊 `ttc.py`／`pet.py` 推測現行算法。

| 項目 | 此Run SSAS | SUMO 1.27.1 與待驗項 |
| --- | --- | --- |
| 實際介面 | TTC `fhwa-ssam-path-obb-ttc-v6`；PET `fhwa-ssam-physical-vehicle-center-observed-obb-occupancy-pet-v3` | 原生SSM裝置提供TTC／PET參數；本次僅查binary help、版本與release原碼，未執行SSM數值驗收 |
| TTC幾何與預測 | canonical中心OBB、沿路徑以當前速度預測、方向變化受限；第一個未來矩形重疊時刻 | 跟車分支為縱向gap／正接近速度；交叉分支依路網衝突區與預計進出時間。一般情境不等價 |
| 已重疊處理 | 初始車體重疊列QA，不作TTC=0 | release `computeTTC` 的gap≤0分支回0；事件集合可能不同 |
| PET參考幾何 | 對TTC預測接觸點重建實際OBB占用，取後車進入減前車退出之非負最小值；獨立於觀測Conflict Point的1 m規則 | 依路網衝突區進出；跟車不計PET。1.27.1 `determinePET` 對merging亦無計算分支，不能只依文件概述宣稱支援合流PET |
| 此案路網 | SSAS安全計算不使用車道／network欄位 | 4個dead_end、0 connection，沒有交叉路口foe矩陣；不能拿這個簡化路網驗收交叉PET |
| 範圍與時間 | TTC候選≤1.5 s、運作下限0.3 s、PET最大5 s；TTC／PET報告解析度0.033336 s；solver tolerance0.001 s | 原生預設不等於SSAS規則。必須顯式快照閾值、range、extratime及事件拆合政策，不能照預設跑後直接比數量 |
| 缺值與連續性 | 有物理時間、有效導數、canonical pose與既有互動分組要求 | 重播位置正確不代表SSM內部路網關係、加速度與事件持續性也等價；仍待人工案例及裝置更新時序實測 |

依據：[SUMO SSM說明](https://sumo.dlr.de/docs/Simulation/Output/SSM_Device.html)、[固定v1_27_1的MSDevice_SSM.cpp](https://github.com/eclipse-sumo/sumo/blob/v1_27_1/src/microsim/devices/MSDevice_SSM.cpp)（`computeTTC`、`determinePET`、`classifyEncounter`）、[SSAS fhwa_ttc.py](../aerialdata/fhwa_ttc.py)、[SSAS fhwa_pet.py](../aerialdata/fhwa_pet.py)。同一指標名稱不構成定義等價；數值不同不能據此判為SSAS錯誤。

## 7. 證據、限制與後續

- 原始來源前後查核：該Run全部65371筆carlist完整列、TTC分析／樣本、conflict事件／參與者、PET分析／結果及既有simulation experiment共8表的筆數與全列雜湊未變；31個來源／安全檔案雜湊未變。[source-protection.json](../test/sumo_replay_audit/current/source-protection.json)
- 離線注入+0.01 s時間偏移量得0.01 s、+0.5 m位置偏移量得0.5 m、移除118量得3233個缺失tick。這只檢查差異量測器，不是正式API阻擋／failed狀態機驗收，也沒有套用核定容差。
- 原生引擎保留84條warning（含強制軌跡／速度導致的emergency braking），不把這些當作實際急煞事件。[replay-a.log](../test/sumo_replay_audit/current/replay-a.log)。本輪未檢驗加速度一致性，所以不能直接拿此原型輸出計算依賴加速度的SSM。
- 首次socket TraCI啟動尚未就緒而連線失敗，保留 [startup-failure.log](../test/sumo_replay_audit/startup-failure.log)，後改用同套已安裝libsumo直接啟動，沒有重試正式工作。初版時鐘標記對FCD相差一tick，保留 [initial-clock-label-summary.json](../test/sumo_replay_audit/initial-clock-label-summary.json)；目前版本已分開記錄時鐘並新增FCD讀回量測。
- 沒有測完整場景所有車、沒有重建路口拓撲、沒有HLS、沒有安全驗證API、沒有人工可計算TTC／PET案例，也尚未測缺幀重入／跨版本。兩車量測不替代這些驗收。
- 下一步由使用者核定第5節規則；再依核定範圍處理完整重播與缺口案例。定義不相容的TTC／PET應呈現能力限制與原因，不能偽造一致性結論。
- 重現命令：[實驗README](../test/sumo_replay_audit/README.md)。
