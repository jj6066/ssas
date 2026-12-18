# SUMO 現況模擬與實測比較 API 契約 v1

日期：2026-12-17。狀態：**後臺已在 wenzao1 上線，已驗證正式唯讀查詢與隔離模擬。** [操作與驗收](sumo-simulation-operations.md)。

目的：使用 SSAS 某個已完成 Run 的匯出資料，在伺服器背景執行 SUMO，於網頁回放與比較實測／模擬。第一版限現況基準，不提供改流量、速限、路網、AI 控制、即時 TraCI 操作或衝突指標重算。採離線完成後回放，不需桌面 GUI、WebSocket 或 SSE。

## 1. 歸屬與共通規則

- `run_id`：既有 core.processing_run.id，代表影片分析結果；`simulation_id`：本功能獨立的模擬實驗 UUID。不得混用既有 analysis.sumo_run.id 或改寫其結果。
- 模擬隸屬來源 Run；查詢時沿用 Run → Project → Site → workspace 的權限。已封存或無權限資源回404；有效但非目前 Run 不自動切換，只檢查選定 Run 自身狀態。
- 同源 HttpOnly session。讀取需 workspace 成員；建立／取消需 owner、admin 或 analyst。沒有會員身分回404，已是成員但無寫入角色回403。
- 身分驗證沿用現有機制；任何資料、結果、下載都重新驗權，不用可猜的路徑公開檔案。
- 時間戳用含時區 RFC3339；軌跡時間用來源 Run 的 physical_time_seconds，單位秒，絕不按影片 FPS 重新推算，也不把首個觀測平移成0。
- 機器值一律 m、s、m/s；前臺可轉 km/h。數值必須有限；未知用 null，禁止把 null 轉0或輸出NaN/Infinity。
- GET 不建立任務、不重新產包、不重算。新建立實驗保存自己的輸入與結果，不替換 tracking.carlist、現有安全／交通結果、current_run_id、原 SUMO 下載包或其 Artifact。
- 新端點回應 `Cache-Control: private, no-store`。不接受任意本機路徑、URL、shell參數、XML上傳、SUMO命令列字串。
- 所有 UUID、seed、步長及界線數字由輸入或後臺設定決定；案例名稱／檔案路徑不得寫死。契約沒有隱含的案例或數值預設。

## 2. 前臺流程與端點

| 方法與路徑 | 用途 | 成功 |
| --- | --- | --- |
| GET /api/runs/{run_id}/sumo-capabilities | 可用輸入、前置檢查、參數與服務限制 | 200 |
| POST /api/runs/{run_id}/sumo-simulations | 建立背景實驗 | 202（新建）／200（冪等重送） |
| GET /api/runs/{run_id}/sumo-simulations | 實驗清單 | 200 |
| GET /api/sumo-simulations/{simulation_id} | 狀態、進度、錯誤 | 200 |
| POST /api/sumo-simulations/{simulation_id}/cancel | 請求取消 | 202／200 |
| GET /api/sumo-simulations/{simulation_id}/scene | 共用座標與道路幾何 | 200 |
| GET /api/sumo-simulations/{simulation_id}/trajectories | 按時間窗讀取兩組軌跡 | 200 |
| GET /api/sumo-simulations/{simulation_id}/comparison | 比較摘要 | 200 |
| GET /api/sumo-simulations/{simulation_id}/vehicles | 逐車比較清單 | 200 |
| GET /api/sumo-simulations/{simulation_id}/artifacts | 此次實驗的可下載檔案 | 200 |
| GET /api/artifacts/{artifact_id}/content | 沿用既有下載入口，新增類型需實作 | 200 |

前臺先讀 capabilities 與清單；選輸入及參數後建立；依 poll_after_ms 輪詢詳情。只有 succeeded 才載入場景、回放、比較。失敗／取消停止輪詢，保留錯誤與實驗紀錄。切換 Run、實驗或關閉頁面時取消未完成的HTTP讀取並清除舊畫面。

## 3. 可用能力與輸入檢查

`GET /api/runs/{run_id}/sumo-capabilities`

固定欄位：

| 欄位 | 型別／語意 |
| --- | --- |
| run_id, project_id, site_id | UUID |
| available | boolean；任一可執行輸入存在且執行環境可用 |
| permissions | `{can_read,can_create,can_cancel}`，boolean |
| source_options | InputOption[]；無可用包時空陣列 |
| runtime | `{sumo_version:string|null,worker_available:boolean}` |
| parameter_policy | `{seed:{default:int,min:int,max:int},step_length_s:{default:number,min:number,max:number},drain_time_s:{default:number,min:number,max:number}}` |
| limits | `{max_active_per_run:int,max_queued_per_workspace:int,wall_timeout_s:number,max_output_bytes:int,max_window_s:number,max_points_per_page:int,max_list_limit:int,default_list_limit:int,poll_after_ms:int,source_token_ttl_s:number}` |
| comparison_policy | `{id:string,version:string,max_observed_gap_s:number,max_simulated_gap_s:number}`；門檻需經實作設定，不任意按案例調整 |
| blockers, warnings | Issue[] |

所有 limits、預設與範圍必須來自部署設定，能力查詢不具備授權寫入效果。

InputOption：`{source_artifact_id:UUID,checksum_sha256:string,source_token:string,expires_at:RFC3339,modes:["routes","flows"],ready:boolean,observed_vehicle_count:int,observed_sample_count:int,initial_speed_policy:"first_valid_nonnegative",blockers:Issue[],warnings:Issue[]}`。

Issue：`{code:string,message:string,vehicle_ids:string[],count:int|null}`。例：缺包、Run未完成、缺物理時間、manifest／Run不符、雜湊不符、DB軌跡與來源快照不符、缺有效初速、路網為推估、非目前分析結果。大量車號只回有界樣本，count回總數。

檢查正式 Artifact 所屬 Run 和內容；不以下載資料夾名稱選案例。不把舊 routes/flows 初速0的包自動當修正版，也不在模擬時偷偷改寫。需要重產時回 `source_export_needs_refresh`，另循既有匯出流程處理。

source_token 是後臺核發的來源版本憑證，綁定使用者、Run、Artifact及其SHA256、DB選取軌跡內容簽章、校正快照、匯出器版本、比較政策與期限。不得在回應帶出伺服器憑證／路徑。Token取得不取代後續身分與權限檢查。

## 4. 建立實驗

`POST /api/runs/{run_id}/sumo-simulations`

必填 `Idempotency-Key`：前臺每次「新實驗」產生UUID；網路失敗重送使用同一key。
Body（不接受額外欄位）：

```json
{
  "source_artifact_id": "UUID",
  "source_token": "capabilities回傳值",
  "mode": "routes",
  "seed": 42,
  "step_length_s": 0.1,
  "drain_time_s": 60
}
```

數字僅為格式示例，不是部署預設；三個參數均必填並符合 capabilities。`mode` 只能 routes 或 flows，兩者不會同時載入。第一版不修改車流需求或路網。

同步驗證權限、Run狀態、輸入歸屬、token期限與簽章、參數及佇列容量。固定輸入快照與任務持久化後才回202，Location指向詳情。完整檔案與DB比對、模擬及轉檔由worker進行，不能放在HTTP請求內。

相同使用者＋Run＋key＋相同body回原Simulation；同key不同body回409 idempotency_conflict。並發重送只可建立一筆；key綁定紀錄保留至實驗依正式保留政策刪除，不能過期後悄悄重跑。新key可建立獨立實驗，受容量限制。

若來源在capabilities後更新，回409 source_changed。worker在快照完成時再比對DB內容與token；不一致標failed，不混用新舊資料。輸入固定後，即使來源後續更新，本次仍讀固定快照並標示來源日期。

模擬時間：begin=0（來源物理秒軸）；截止時間=實測最後時間＋drain_time_s。所有原始depart/begin保持不變。記錄實際step與SUMO版本；以明確seed執行，不啟用隨機seed模式。車輛可因步長或間距延遲插入，必須保留差異。

## 5. Simulation 固定結構與生命週期

建立、詳情、取消皆回相同 Simulation：

| 欄位 | 型別／語意 |
| --- | --- |
| simulation_id, run_id, project_id, site_id | UUID |
| status | queued／running／cancelling／succeeded／failed／cancelled |
| phase | queued／validating／simulating／processing／completed／failed／cancelled |
| created_at, updated_at | RFC3339 |
| started_at, finished_at, heartbeat_at | RFC3339或null |
| parameters | 原始mode、seed、step_length_s、drain_time_s |
| source | `{artifact_id,checksum_sha256,observation_signature,calibration_id,exporter_version,snapshot_at}`；未確定值為null |
| runtime | `{sumo_version,worker_version,comparison_policy_id,comparison_policy_version}`；未開始可null |
| progress | `{simulation_time_s:number|null,simulation_end_s:number|null,loaded:int|null,departed:int|null,arrived:int|null,running:int|null,waiting:int|null}` |
| counts | `{expected_vehicles:int|null,observed_samples:int|null,simulated_samples:int|null}` |
| warnings | Issue[] |
| error | null或`{code,message,retryable:boolean,diagnostic_artifact_id:UUID|null}` |
| results_ready | boolean；只在所有產物完整發布且succeeded時為true |
| poll_after_ms | 活動中為設定值，終態為null |
| links | `{self,scene,trajectories,comparison,vehicles,artifacts}`；結果未就緒的連結為null |

不捏造整體完成百分比。waiting指已到需求時間但尚未插入的車，未到需求時間另由expected總量核對。

queued→running→succeeded/failed；queued可直接cancelled；running接受取消後→cancelling→cancelled。worker必須有持久佇列、租約、心跳與超時處理。中斷任務標failed(worker_lost)，不自動重新模擬或覆蓋失敗結果。

取消只終止該實驗子程序／子程序群組，不影響影片分析、其他SUMO或API。queued/running首次取消回202；已cancelling回202，已cancelled回200；已succeeded/failed回409 already_finished。成功發布與取消以原子狀態轉移解決競態，先成功終態不得改寫。

模擬正常完成但仍有未到達／未插入車輛時，可succeeded並附warning與完整計數；程序失敗、缺必要輸出、解析失敗、超時、超出輸出配額則failed。部分結果不供回放；可保留經遮蔽的診斷檔。重跑用新key建立新實驗。

清單：`?limit={int}&cursor={opaque}`，預設／最大值由capabilities給定；created_at DESC、simulation_id DESC穩定排序，回`{items:Simulation[],next_cursor:string|null}`。

## 6. 道路與共用座標

`GET /api/sumo-simulations/{simulation_id}/scene`

回 `{simulation_id,run_id,coordinate_system,time_basis,network,observation_region,vehicle_types,warnings}`。

- coordinate_system：`{id:"ssas_calibrated_m",x_axis:"right",y_axis:"down",position_anchor:"vehicle_center",heading_unit:"radian",heading_zero:"positive_x",heading_positive:"toward_positive_y",bounds:{min_x,min_y,max_x,max_y},grid_meters,calibration_id}`。
- time_basis：`{kind:"physical_time_seconds",observed_begin_s,observed_end_s,simulated_begin_s,simulated_end_s}`；沒有有效模擬樣本時兩個simulated值null。
- network：`{source_sha256,geometry_status:"estimated",edges:[{id,from_node,to_node,lanes:[{id,index,width_m,speed_limit_mps,centerline_m:[[x,y]],polygon_m:[[x,y]]}]}]}`。數字均由本次net.xml取得，未知polygon為null，不畫成已測量邊界。
- observation_region：校正觀測範圍polygon與來源，不以整條模擬路網代替影片可見範圍。
- vehicle_types：`[{type_id,length_m,width_m,dimension_source}]`，尺寸缺值null；類別先驗必須標示。

後臺統一轉換：移除SUMO netOffset、Y軸翻轉、由前保險桿中心扣除半車長回車體中心。車長取本次車種設定，禁止前臺猜；保留轉換版本與原始FCD供稽核。前臺只縮放平移，不自行再翻軸或加半車長。

## 7. 回放軌跡

`GET /api/sumo-simulations/{simulation_id}/trajectories?source={observed|simulated|both}&start_s={number}&end_s={number}&vehicle_id={optional}&limit={optional}&cursor={optional}`

時間窗採 `[start_s,end_s)`，必須start<end且跨度不超max_window_s；limit預設max_points_per_page，可更小不可更大。vehicle_id是來源SSAS車號的十進位字串；不得用SUMO flow生成ID取代。無樣本回空陣列，未知vehicle_id回404。

回應：`{simulation_id,source,start_s,end_s,samples:Sample[],next_cursor,complete:boolean}`。依time_s、source、vehicle_id穩定排序。cursor綁定實驗、來源、時間窗、車號與limit；更改查詢卻沿用cursor回422。單一時間點超出頁面大小仍分頁，前臺收完該時間點才完整繪製；不靜默丟車或抽樣。

Sample：`{source,vehicle_id,sumo_vehicle_id:string|null,time_s,frame_id:int|null,x_m,y_m,heading_rad,speed_mps:number|null,lane_id:string|null,type_id:string,length_m:number|null,width_m:number|null,segment_id:string}`。

observed保留DB快照原始採樣及NULL，simulated保留模擬採樣；不在此API插值。segment_id依固定比較政策的時間缺口斷段。播放若插值，只允許同車同source同segment內相鄰兩點間，不能外插或穿越缺口；離開有效樣本區間即不顯示該車。圖表NULL斷線，不能填0。v1不提供加速度曲線比較，避免既有加速度量值與SUMO有號縱向值混用。

flows模式需從實際SUMO輸出建立並保存SSAS ID↔SUMO ID映射；不由前臺裁字串猜ID。兩模式都要檢查一對一，重複／缺失映射標failed(identity_mapping_invalid)。

## 8. 比較與逐車清單

`GET /api/sumo-simulations/{simulation_id}/comparison`

回 `{simulation_id,policy,counts,metrics,warnings}`。
- policy包含固定版本、共同觀測polygon、時間範圍、插值與缺口門檻、位置錨點及速度量值定義。
- counts：`expected_vehicles,departed_vehicles,arrived_vehicles,not_departed_vehicles,unfinished_vehicles,teleported_vehicles,collision_count,paired_vehicles,comparable_speed_vehicles,comparable_travel_time_vehicles`。必須能核對 expected=departed+not_departed；departed=arrived+unfinished+removed，另需回removed_vehicles並區分原因；teleport非獨立互斥分類，不相加。
- metrics各為 `{unit,mean:number|null,p50:number|null,p95:number|null,n:int,excluded_count:int}`，使用有限值；n=0全部統計null，禁止以0表示無資料。
- 固定metrics鍵：`entry_delay_s`、`speed_mae_mps`、`position_rmse_m`、`observed_travel_time_s`、`simulated_travel_time_s`、`travel_time_delta_s`。聚合以每車一個值等權，不讓長軌跡車輛權重較大。分位數採排序後線性插值，版本固定。

計算定義：
1. entry_delay=SUMO實際depart－需求設定depart/begin；未插入為null。
2. 速度／位置比對採observed物理時間點作參考，僅在雙方共同有效時段、共同觀測範圍內配對。simulated在相鄰有效點之間線性插值，超過max_simulated_gap_s不配對；不平移時間來消除插入延遲。observed速度NULL不得由位置臨時重算。
3. 每車speed_mae為有效速度配對點的平均絕對誤差；position_rmse為有效位置配對點的二維距離平方平均後開根號。回傳各自paired_sample_count與coverage，兩者分開計數。
4. 旅行時間只比較同一觀測polygon連續進入到離開的一次通過，邊界跨越以相鄰有效車體中心位置線性估計。片頭已在內、片尾仍在內、斷軌跨邊界、缺進出證據、多次通過或teleport等均標不可比較及原因，不以首末觀測／SUMO全程duration冒充完整路段旅行時間。
5. travel_time_delta=simulated－observed；只有兩邊皆合格才納入三個旅行時間metrics，以相同車輛集合計算。若全部不可比較，仍回null統計與原因，不阻止其他比較。
6. position差異反映自主模擬、車道投影與模型差異，沒有自動「通過」閾值；結果不可稱為影片辨識準確率或交通安全驗證。

`GET /api/sumo-simulations/{simulation_id}/vehicles?limit={int}&cursor={opaque}`

以數值vehicle_id ASC排序；回 `{items:VehicleComparison[],next_cursor}`。各列固定：
`vehicle_id, sumo_vehicle_id, type_id, requested_depart_s, actual_depart_s, entry_delay_s, initial_speed_mps, initial_speed_source_time_s, initial_speed_estimation_offset_s, observed_first_s, observed_last_s, simulated_first_s, simulated_last_s, observed_travel_time_s, simulated_travel_time_s, travel_time_delta_s, speed_mae_mps, position_rmse_m, position_paired_sample_count, speed_paired_sample_count, position_coverage, speed_coverage, arrival_status, comparison_reasons`。

arrival_status=not_departed／running_at_end／arrived／removed；其他不適用數值null。coverage分母為該車在比較範圍內observed位置合格筆數或observed非空速度筆數，分母0回null。comparison_reasons為Issue[]。點選車號後沿用軌跡API的vehicle_id，不另建第二套時間基準。

## 9. 產物、儲存與執行

Artifacts端點回 `{simulation_id,items:[{id,simulation_id,artifact_type,filename,mime_type,size_bytes,checksum_sha256,content_url}]}`。結果可提供模擬FCD、tripinfo、比較JSON／CSV及可重現輸入包；診斷日誌必須遮蔽憑證與主機內部路徑。不提供伺服器絕對路徑。

沿用storage.artifact與已驗權content入口需擴充下載類型及模擬歸屬驗證；**現有入口不代表已支援新類型**。新模擬Artifact須以simulation_id關聯，既有Run artifacts清單必須維持原意，不將任一新模擬檔當成原影片分析結果或原SUMO匯出包。

後臺實作建議新增專用 simulation／job／artifact關聯與逐車摘要，不直接重用具有其他分析語意與唯一限制的analysis.sumo_run。模擬多次是獨立實驗，不改現有安全計算version=1規則。大量軌跡存索引分塊檔案，避免每個網頁請求整包掃描FCD或塞入tracking.carlist。

檔案路徑由_systeminfo權威目錄與後臺UUID配置決定。每次實驗獨立目錄，暫存完成後原子發布。驗證XML／路徑參照僅限固定輸入快照，禁外部實體、外部檔案、任意路徑及網路資源。worker只用受控參數啟動既有SUMO，受CPU／記憶體／時間／輸出配額與佇列設定限制。

封存阻止新建與一般讀取，已執行任務取消且不得再發布；永久刪除前須確認任務已終止，納入既有正式刪除生命週期。v1沒有自動清理歷史實驗或公開分享功能。

## 10. 錯誤契約

新端點業務錯誤統一：`{"detail":{"code":"...","message":"可顯示的中文","fields":{}}}`。既有驗證／認證仍可能回detail字串或驗證陣列，前臺需保留相容處理。

| HTTP | 情況 |
| --- | --- |
| 401 | 未登入／session失效 |
| 403 | 成員無建立／取消權限 |
| 404 | 不存在、封存、非成員、非此實驗的Artifact／車號 |
| 409 | source_changed、source_not_ready、source_export_needs_refresh、idempotency_conflict、results_not_ready、already_finished、active_limit |
| 422 | 無效UUID、參數、過大時間窗、cursor不符、initial_speed_unavailable、資料不完整 |
| 429 | workspace佇列滿，回Retry-After秒數 |
| 503 | worker／SUMO不可用，不能回202假裝已排入可執行流程 |

非同步檢查／執行失敗由Simulation.error表達，GET狀態仍200。來源資料錯誤、XML不合法、超時、缺少輸出、worker失聯必須有不同code；前臺不可統一顯示「無資料」。

## 11. 必要驗收

依 docs/API_TESTING.md 建立可執行 `tests/api_sumo_simulations.py`，接受 --user、--sitename、--run-id。正式資料只讀；建立／取消與失敗注入於隔離測試環境進行，禁止測試自動送正式模擬。實作後才宣稱HTTP驗證通過。

- 權限：匿名、非成員、只讀成員、analyst／admin／owner；跨Run、跨實驗Artifact與cursor不可讀取。
- 輸入：同名專案不混用；manifest、校正、DB、檔案簽章對齊；token過期或來源更新；舊初速包明確拒絕，不改來源。
- 任務：雙擊／並發同key只建一次；同key異body衝突；排隊、取消、完成競態、worker失聯、超時與限額；失敗保留原因。
- 初速：逐車第一筆有限非負速度，真0保留；無有效值不補0；來源時間、位置、車道及observed FCD保持不變。
- 結果：兩模式逐車映射；實際插入延遲與未插入／未完成車輛計數；成功不等同949或任何固定車數，計數取來源。
- 座標：前保險桿／車體中心、Y軸、heading、offset及網格；實測與模擬共同座標；不同Run的校正不互借。
- 時間：不同影片FPS、非零起始物理秒、缺速度、斷軌、延遲插入；不補0、不外插；旅行時間有截尾或缺邊界證據回null。
- 分頁：跨頁無重複／漏點，密集同時間點、空區間、車號篩選、大資料量；未完整頁面不得顯示成完整車流。
- 回放：完成後才發布；切換實驗不殘留舊資料；檔案可下載且符合雜湊；原DB軌跡與既有Run artifacts不變。

## 觀測重播擴充（2026-12-18）

新增獨立 `observed_replay` 模式，請求、差異語義與限制見 [觀測重播API](sumo-observed-replay-api.md)。原 `routes`／`flows` 保持自由模擬；不得將自由模擬結果當作觀測同步重播。
