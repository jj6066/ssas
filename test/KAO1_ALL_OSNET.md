# kao1：使用者提供方法的多目標版本

日期：2026-12-10。使用者要求另建程式，保留舊程式，所有執行產出放在 `/home/eric`。

新程式：`test/track_all_osnet.py`；檢查程式：`test/check_track_all_osnet.py`。
`tarj.py`、`track_target.py`、`target_reid.py` 與原始 OC12 套件不修改。
本次不連正式資料庫、不改 API、worker、前臺或正式追蹤。

## 方法與差異

沿用原始 `track_target.py` 的 Motion、外觀候選計分、尺寸／位置／不確定度門檻、
初始特徵保留、乾淨樣本庫、近期特徵平滑、暫失門檻與連續三次確認接回。
原單目標關聯測試使用完整 YOLO26 快取，逐幀配對、狀態、框、缺測計數及特徵庫更新一致。

多目標必需新增的部分：

- 未配對且符合既有尺寸門檻的偵測可初始化新 ID；初始化信心 0.25 取自既有
  `road_ocsort.yaml`／基準 run 的 `new_track_thresh`，由 CLI 明確傳入。
- 類別群由 CLI 明確指定：人物、機車、汽車／公車／貨車；不跨群配對。
- 多條軌跡同時競爭一個偵測時，僅較佳且不模糊的配對獲選。
  使用原候選模糊差值 0.025 檢查跨軌跡競爭；不任意使用第二名候選替代。
- 接回確認中的候選暫時保留，避免同時產生另一個新 ID。
- 依影片 FPS 輸出媒體時間，不沿用原單目標函式的固定 10 FPS 換算。

OSNet 是同一個 `osnet_x0_25_msmt17.onnx`，512 維 L2 正規化特徵。
人物／機車直接重用先前 YOLO26 多尺度偵測及 OSNet 快取；汽車、公車、貨車使用
既有全片 YOLO26 去重後偵測，從未標註原片重新提取同一 OSNet 特徵。
各偵測來源保存在新 NPZ 的 `origin`。兩種來源的偵測條件不同，不能直接把與舊版
ID 數量或配對率的差異當成關聯方法的改善幅度。

## 執行

```bash
/tmp/ssas-oc12-reproduce-venv/bin/python -B test/track_all_osnet.py \
  --video /home/eric/Downloads/SSM/kao1.mp4 \
  --cache test/results/oc12-yolo26-reproduced-20261210/detections_osnet_multiscale.npz \
  --result test/results/kao1-tarj-iou-20261210 \
  --runtime-dir OC12_reproducible/runtime \
  --osnet-model OC12_reproducible/models/osnet_x0_25_msmt17.onnx \
  --output /home/eric/kao1-all-osnet-20261210 \
  --class-groups 0 3 2,5,7 --birth-confidence 0.25 --sheet-rows 8
```

輸出必須是不存在的新目錄，程式拒絕 `/var/www` 內的輸出路徑。
上例目錄已有產出時，重現須另傳新的 `--output`，不覆寫前次證據。

## 產出與限制

- `tracking.mp4`：H.264，全片接受觀測與歷史軌跡；缺測不連線。
  `P`／藍框是人物，`V`／綠框是車輛；黃框是未確認配對的偵測。
  人物與機車分開追蹤，不能將 P 和 V 加總當成實體車輛數。
- `tracks.json`：含初始化、觀測、接回、預測、待確認、停止關聯；
  預測框保存在紀錄，影片僅繪製接受觀測，不能將預測當成實測。
- `assignments.csv`：每個偵測的配對 ID 或保留／未配對狀態。
- `all_detections_osnet.npz`：偵測、來源及實際 OSNet 特徵。
- `tracks-*.jpg`：各 ID 首／中／末觀測裁切，僅供人工審查。
- `summary.json`：來源雜湊、原程式雜湊、參數、方法差異與執行結果。

沒有車牌 OCR。OSNet 為原套件的行人 ReID 模型，尚未驗證車輛身份辨識能力。
原方法仍拒絕小於 10×20 像素的候選，失追超過 50 幀停止；不能宣稱全車完整追蹤。
完整人工身分真值仍未建立，不能報告 HOTA、IDF1 或零換接。

## 本次完成結果與驗證

- 611 幀／61.1 秒完成，33,387 個候選均有 512 維 OSNet 特徵；23,896 次接受觀測。
- 978 個軌跡 ID：人物 444、機車 403、汽車群 131。這些是片段 ID，不是實體數量。
  其中 492 條少於基準既有的 6 次觀測，382 條起迄之間有缺測；短片段全數保留，沒有刪掉以美化結果。
- 6 項方法檢查通過：完整單目標重播一致、一對一競爭、模糊配對保留、三次確認接回、
  失追到期、自動初始化後外觀配對。
- 所有接受框與原偵測一致、同幀 ID／偵測索引唯一、類別群一致、特徵正規化、舊程式雜湊均通過。
- H.264/yuv420p 全片 FFmpeg 解碼及 ffprobe 實際解碼計數 611 幀通過。
- 檢視前兩張首中末對照圖及原 OC18 片段：新人物 ID P15 在 1.8 秒仍跟著綠衣乘客，
  沒有像舊 V10/OC18 在這一幀改跟後方藍衣騎士；但 P15 最後接受觀測只有 3.7 秒，
  5.3 秒已是 PREDICTED。這只是局部人物觀測，不能宣稱該車完整追蹤或新版整體比較好。

[完成影片](/home/eric/kao1-all-osnet-20261210/tracking.mp4)；
[有效片段對照](/home/eric/kao1-all-osnet-20261210/validation-person/baseline-event-review.jpg)；
[完整驗證紀錄](/home/eric/kao1-all-osnet-20261210/validation-person/validation.json)。

驗證工具第一次逐筆存取 NPZ 造成反覆解壓，主動中止；修成一次載入後完成檢查。
第一次同類別視覺映射 IoU=0，`validation/` 的 V7 對照不成立，保留作失敗證據，不可當身份比較。
工具已修正：零重疊不指派替代 ID；改以明確指定人物類別的 `validation-person/` 作視覺檢查，
起始 IoU=0.385。這不將人物與機車的 ID 合併，也不把人工對照餵回追蹤器。

檢查命令（輸出目錄需另取未存在路徑）：

```bash
/tmp/ssas-oc12-reproduce-venv/bin/python -B test/check_track_all_osnet.py \
  --cache test/results/oc12-yolo26-reproduced-20261210/detections_osnet_multiscale.npz \
  --seed-frame 9 --seed-box 346 422 505 692
/tmp/ssas-oc12-reproduce-venv/bin/python -B test/check_all_osnet_output.py \
  --result /home/eric/kao1-all-osnet-20261210 \
  --baseline test/results/kao1-tarj-iou-20261210 --baseline-id 10 --review-class 0 \
  --output /home/eric/kao1-all-osnet-validation-new
```

## P38 獨立單目標重播

後續使用者指定只追蹤 P38、忽略其他軌跡。新增 `track_selected_osnet.py`，
由多目標紀錄取得 P38 首次觀測（frame 1／0.1 秒、快取 index 58）作唯一種子，
直接呼叫未修改的 `track_target.run(..., mode="appearance")`。
仍搜尋人物候選，但不建立其他 ID、不做多軌跡競爭，不讀後續舊 ID 當關聯依據。

```bash
/tmp/ssas-oc12-reproduce-venv/bin/python -B test/track_selected_osnet.py \
  --result /home/eric/kao1-all-osnet-20261210 --track-id 38 \
  --output /home/eric/kao1-p38-single-20261210
```

611 幀完成；197 幀接受觀測，最後配對 frame 202／20.2 秒。
18.5–18.9 秒未確認，19.0 秒重新接受；20.3 秒後無新接受觀測，25.3 秒停止關聯。
H.264/yuv420p 全片解碼與實際 611 幀計數通過，原單目標程式 SHA256 未變。
檢視動態選出的 16 個關鍵影格，4.5／6.2 秒仍為紫衣駕駛與綠衣乘客的同台機車；
遠景已模糊，不能據此聲稱全部配對正確。預測框不是接受觀測，跨缺測軌跡連線僅示意。

[P38 影片](/home/eric/kao1-p38-single-20261210/tracking.mp4)；
[關鍵影格](/home/eric/kao1-p38-single-20261210/review.jpg)；
[紀錄](/home/eric/kao1-p38-single-20261210/summary.json)。

## 自選單車 V25

使用者要求由助理自行選一輛車。事先選定起始畫面中央、紅衣騎士左方的灰色掀背車 V25，
近景車牌可見 BZB-0513，僅作人工識別描述，沒有將車牌字串餵入模型。
新增 `track_selected_vehicle_osnet.py`；P38 程式、原單目標、多目標與 tarj 雜湊均未改動。
唯一種子來自既有 V25 frame 0 / detection index 43；之後不讀其他軌跡 ID，
僅用其既有相容類別群 2/5/7 候選執行相同 OSNet／運動配對，沒有調整門檻。

```bash
/tmp/ssas-oc12-reproduce-venv/bin/python -B test/track_selected_vehicle_osnet.py \
  --result /home/eric/kao1-all-osnet-20261210 --track-id 25 \
  --output /home/eric/kao1-v25-single-20261210 --review-samples 8
```

611 幀處理與 H.264/yuv420p 全片解碼通過；559 幀接受配對，程式配對一直到 frame 610。
**人工檢查未通過：最遲 frame 316（31.6 秒）已錯接小貨車，後續多次換車。**
559 次觀測、61 秒配對終點均不是成功追蹤長度；尚未逐幀定位第一次錯接。
檢視圖包含 8 個均勻觀測樣本及所有重新配對幀，共 20 幀，未以另一台車替換失敗案例。
新封裝以 P38 作一致性檢查：全片 611 幀的狀態、配對索引、特徵庫更新與原函式相同。

[V25 實際輸出影片](/home/eric/kao1-v25-single-20261210/tracking.mp4)；
[含錯接的影格對照](/home/eric/kao1-v25-single-20261210/review.jpg)。
本次僅執行指定方法與驗證，沒有加入車牌 OCR、改模型或修改正式系統。
