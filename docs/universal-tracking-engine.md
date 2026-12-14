# 三階段離線車輛身分引擎：實驗初版

2026-12-10。來源位於 `aerialdata/universal_tracking/`，與既有 OC12、tarj、OSNet 實驗程式分開。
尚未部署、未接正式 worker、未修改 API、DB schema、正式軌跡或安全指標。
本文件描述已實作範圍；不是多車正確率驗收報告。

## 運算與資料契約

1. `detect` 使用明確傳入的 YOLO26x、OC-SORT 設定及 OSNet，建立共用快取。
   保存原始 detector 輸出、分組 NMS 保留／抑制來源、原始框、OC-SORT 框及原始 ID。
   五組比較必須使用同一份快取 SHA256，不以之前 YOLO26m 結果替代。
2. `tracklets` 是第一個獨立程序。正常目標先關聯、暫失目標後關聯；每個偵測只配一次。
   正常延續還須符合 OC-SORT 原 ID；競爭框保留，不能由暫失目標搶走。
   配對比較列、欄及全域最佳／次佳差距，允許不配對；不確定或遮擋時凍結 gallery。
   缺測、原 ID 改變或不合理運動可形成新片段，原始 ID 不覆寫。
3. `associate` 是第二個獨立程序。局部競爭產生 K-best 片段接續假設，使用後續 gallery
   與實際偵測候選的前向／反向重播驗證；超出局部規模上限就保留未解。
   此初版是「局部片段接續假設」，不是每幀展開完整 MHT 狀態樹。
4. 離線圖使用含不接續選項的二分圖指派，等價於單位容量最小成本路徑覆蓋。
   嚴格時間有向邊、每節點至多一前置／一後續，避免循環與同時重複位置。
   全域次佳差距不足時棄配兩端，不能刪掉最佳邊後把次佳假裝成高可信配對。
   這是對通過物理／外觀／反向驗證門檻後的圖求解；不保證識別出所有既有 ID Switch。

輸出分開保存：`observed.json`、`predictions.jsonl`、`reidentifications.json`、
`interpolated.json`。初版插值檔為空，不把預測或插值加入觀測／安全計算。
每筆觀測保存 detection index、raw tracker ID、tracklet ID、persistent vehicle ID。
永久 ID 只在第二程序輸出；未解競爭保留獨立片段。短片段保留，不為完整率強行合併。
標註影片只畫實際觀測，黃色框表示未指派；缺測不畫成已確認連續線。
所有結果目錄必須是新目錄且位於 `/var/www` 外，既有結果不覆寫。

## SSAS 物理限制

`ssas_snapshot` 在 READ ONLY 交易中以影片 SHA256 查詢對應 run、校正、物理時間與車道。
路徑以 `_systeminfo` 為權威；多個 run 必須明確指定，不借用另一地點校正。
道路座標採 SSAS aerial metres，影像校正範圍外不外推；不修改 canonical safety pose。
有完整 snapshot 時另須明確提供速度、加速度、位置誤差、車道轉移及類別長寬設定。
類別尺寸是先驗尺寸，尚非逐車實體尺寸量測；觀測錨點是原始框底部中心。
沒有校正時僅能跑像素實驗，不能聲稱驗證公尺速度、可達性或交通安全精度。
kao1 的只讀查詢結果：沒有相同影片 checksum 的 SSAS processing run。

## 五組比較與驗收

`benchmark` 依序以獨立子程序執行 `ocsort / reid / hierarchical / mht / global`，
最後交由 `evaluate` 核對快取、設定及幾何雜湊一致。失敗保留日誌，不覆蓋重試。
`mht` 只允許局部假設確認的接續；`global` 再求解全圖。
`reid` 基準仍採一對一配對與共同類別／運動門檻，但沒有 active/lost 分層。
初版計時是各組 online + offline 關聯時間；共用偵測時間另列快取 manifest。

標準 IDF1、HOTA、AssA、IDSW、Fragmentation 使用官方 TrackEval 的 Identity/HOTA/CLEAR。
官方來源：https://github.com/JonathonLuiten/TrackEval
目前檢查版本：`12c8791b303e0a0b50f753af204249e622d0281a`。
針對舊版 NumPy alias 僅在本程序的 metric 模組提供相容代理，不修改上游檔案。
可選 BURST 的 pycocotools 缺失警告不影響上述三個 metric。

自訂錯誤合併率：空間匹配成功的預測 ID 中，曾對應超過一個人工實體 ID 的比例。
遮擋恢復率：事件遮擋前已匹配者中，遮擋後相同實體仍取得相同預測 ID 的比例。
競爭誤配率：競爭前已匹配者中，其預測 ID 在競爭後配到另一人工實體的比例。
事件遺失與不配對不等於成功；必須同時查看恢復率、標準指標與事件分母。
自訂指標採指定 IoU 的逐幀空間指派，與標準 TrackEval 指標分開報告。

GT JSON 必填 `video_sha256`、`annotation_provenance`、`annotated_frames`、`observations`。
每筆 observation：`frame`（從 0 起）、`vehicle_id`、`bbox`（xyxy）、`class_id`。
`occlusion_events` 與 `competition_events` 每筆含 `vehicle_id / before_frame / after_frame`。
所有標註影格的汽機車都須標，不以 tracker ID 或單目標成功當真值。
缺 GT 時各項準確率是 null；缺事件標註時事件率是 null，不能填零。
kao1 目前無獨立逐幀人工真值，尚未完成要求的實片多車精度驗收。

## 設定與執行

`test/universal_tracking_trial.proposed.json` 已列出完整候選設定。
原提案保留 `proposed_not_authorized_for_real_video`；入口拒絕拿它跑實片新引擎。
使用者已明確同意該提案，另存 `test/universal_tracking_trial.approved.json`，記錄批准來源。
批准範圍只限本次離線試驗，不代表正式部署或後續門檻調整。
候選上限：局部 4 軌跡、8 候選、4 假設、10 幀後續證據、50 幀離線間隔。
完整成本、門檻與物理設定缺值見該 JSON；不是經驗證的最佳參數。

批准後可用（路徑皆為明確參數，輸出放家目錄）：

```sh
python -B -m aerialdata.universal_tracking.benchmark \
  --cache <YOLO26x-cache> --config <approved-config.json> \
  --output <new-output-directory> --trackeval-dir <TrackEval-checkout> \
  --iou-threshold <approved-evaluation-IoU> \
  --ground-truth <independent-annotation.json>
```

沒有 GT 可省略 GT 與 IoU 參數，只產工程比較，不能驗收準確率。
有完整且同影片的幾何資料才可加入 `--geometry <snapshot.json>`。
兩程序亦可分別透過 `tracklets --help`、`associate --help` 使用。
正式 SSAS 接入仍須獨立授權，並沿既有 analysis_job/worker 執行，不掛長 HTTP。

## 已完成檢查與產物

- 18 項合成回歸：精確最佳／次佳與 K-best、允許棄配、框唯一性、gallery 凍結、
  暫失不搶正常目標、跳躍切段、圖唯一接續、模糊棄配、逆向與可達性、只讀查詢、
  未批准設定拒絕執行，以及保存／載入片段再建立永久 ID。
- 4 項 TrackEval 解析案例：完美、ID Switch、錯誤合併、事件與缺標註行為。
- 合成檢查命令：`python -B -m unittest discover -s tests -p test_universal_tracking.py`。
- 指標檢查：`python -B tests/check_universal_tracking_metrics.py --trackeval-dir <checkout>`。
- 當前共用快取重建目錄：`/home/eric/kao1-yolo26x-universal-cache-20261210-v3`。
  已完成 611 幀、27,674 原始框、22,444 保留框、5,230 抑制框；152.72 秒。
  cache SHA256：`bf787613e67a35bbd75cc22142df7ad4b3030573c9f48a0780e5a280b8d83d4d`。
- 當前只讀查核：`/home/eric/kao1-ssas-geometry-probe-20261210-v2/geometry.json`。
- 續作時前次記錄的 cache/v2 與 geometry 目錄不存在；不得引用它們作可交付證據。

## 已批准實片試驗結果

輸出 `/home/eric/kao1-universal-five-20261210`；五組611幀均完成，cache/config雜湊一致。

|模式|短片段|最終ID|已指派觀測|未指派觀測|離線接續|
|---|---:|---:|---:|---:|---:|
|OC-SORT|502|161|17746|4698|0|
|+ReID|1293|358|18076|4368|0|
|+分層|1430|364|16373|6071|0|
|+局部假設|1430|1419|16373|6071|11|
|完整離線|1430|1406|16373|6071|24|

最終離線ID為不連通路徑重新編號；前三組保留online provisional ID，可能跨斷段。
所以不能用ID總數直接替代IDSwitch或Fragmentation。完整版本仍非常破碎，未達完整恢復。
檢查通過：框唯一性、同幀永久ID唯一性、接續時間順序、一前置／一後續、無插值冒充觀測。
局部假設報告37 confirmed／70 unresolved；confirmed報告可能重複支持同一接續，非37個成功恢復。
原始與完整版H.264影片完整解碼611幀通過，frame342抽查標籤可見，非身分正確率驗證。
結果含 `README.md`、`structural_validation.json`、`evaluation/comparison.json`、批准設定副本。
共用快取152.72秒包含YOLO、OSNet與OC-SORT；五組關聯／回放約0.003/7.97/5.62/6.23/6.34秒。
原OC-SORT的0.003秒只是讀取既有結果，不能當完整演算法速度；端到端公平計時尚未完成。
無GT，IDF1/HOTA/AssA/IDSW/Fragmentation與事件準確率全部null；未選任意IoU填值。

剩餘：定位過度斷段／低接續原因、人工逐車標註、已校正實片、密集競爭與完全遮擋QA、
完整公平計時與長影片成本評估。調整門檻／演算法需另行方向，未證明降低錯誤合併。
