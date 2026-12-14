# OC12 遮擋追蹤實測

日期：2026-12-10。輸入影片為使用者提供的 `kao1.mp4`。

## 實際結果

全片 61.1 秒、10 FPS（每秒影格數）、611 幀、1270 × 720 像素均已完成模型推論。追蹤由第 9 幀／0.9 秒初始化，目標是原圖標示 OC12 的同一組騎乘者：白／淺色安全帽、紫色袖子的駕駛，以及黑色安全帽、綠色上衣、黑色背包的乘客。

| 影片時間 | 自動輸出與檢視結果 |
| --- | --- |
| 0.9 秒 | 人工提供一次初始範圍，選取重疊的人物偵測；之後沒有人工補框或指定軌跡。 |
| 5.4–6.0 秒 | 受到後方淺藍上衣騎士部分遮擋。外觀範本在這段不更新。 |
| 5.8 秒 | 一幀未接受新偵測配對，輸出 PREDICTED（僅預測）。 |
| 5.9 秒 | 自動輸出 REACQUIRED（重新配對），檢查確認仍是 OC12。 |
| 6.3–6.6 秒 | 目標從跟車騎士左側重新露出，身分持續一致。 |
| 19.4 秒 | 最後接受的實際偵測配對；當時人框約 14.6 × 25.7 像素。 |
| 19.5–24.4 秒 | 沒有可靠的新配對，僅保留預測與暫失狀態。 |
| 24.5 秒起 | EXPIRED（停止關聯），不再將其他機車接成 OC12。 |

由 0.9–19.4 秒的 186 幀中，185 幀有偵測配對，1 幀只有預測。這是輸出狀態統計，**不是 99.5% 正確率**。本次人工檢查涵蓋 58 幀：第 54–66 幀逐幀、第 160–194 幀逐幀，以及 10 個較早代表影格。受檢影格中未發現最終外觀方法誤接其他騎士；沒有建立全片逐幀精確真值，因此不報告正式 IDF1、HOTA 或全片零 ID 切換。

最後配對不是目標離開畫面的時間。人工藉由前後連續性，在約 22 秒仍能推測目標位置；自動方法沒有足夠證據繼續可靠配對，因此從 19.5 秒保留不確定狀態。

## 用了什麼方法

本次是 **YOLOv10n＋OSNet 外觀特徵＋自行實作的卡爾曼運動關聯**，並未執行 BoT-SORT 或 Deep OC-SORT 套件。

1. YOLOv10n ONNX（640 × 640）在全畫面、固定道路區域與固定遠景區域推論。各候選框均還原至原片座標。
2. 道路區域：`[280,180,1080,720]`；遠景區域：`[700,100,1130,340]`。裁切區域不是人工目標軌跡，整片均採用相同區域。
3. 保留 `person=0`、`motorcycle=3`，偵測門檻 0.08；依類別合併並以 IoU 0.65 去除重複框。關聯本目標使用人物偵測，門檻 0.10。
4. 剔除距人工裁切邊界 3 像素內的局部框，避免裁切掉頭部的框搶走完整目標。真正的原圖邊界另行處理。
5. OSNet x0.25 ONNX 對未畫框的原始影格裁切提取 512 維、L2 正規化外觀特徵；RGB 128 × 256、ImageNet 正規化。此模型為社群 ONNX 匯出，來源與 SHA256 見 `models/provenance.json`。
6. 僅在清楚、尺寸足夠、與前景人物重疊較少且關聯穩定時更新外觀特徵庫。保留初始特徵與多張近期可靠外觀，避免遮擋物污染範本。
7. 使用卡爾曼預測的位置、大小與不確定度限制候選，結合外觀、短期重疊與偵測分數。弱外觀分數不能支持大幅位置跳躍或大小突變。
8. 暫失後採較嚴格外觀門檻；失蹤達 3 幀以上須累積 3 次連續一致的候選才能重新確認。超過 50 幀沒有可靠配對就停止關聯。

CSV 的 `appearance_similarity` 是 `0.75 × 特徵庫最高餘弦相似度 + 0.25 × 平滑近期特徵餘弦相似度`，是配對用的外觀分數，不是正確機率。畫面上的 `detection_confidence` 也不是追蹤 ID 正確率。

最終的近遠景偵測與特徵共有 14,704 筆，所有候選先計算並快取，再執行目標關聯。人工檢查的 `review/anchors.json` **從未作為追蹤器輸入**。

## 比較與實際修正

第一輪使用全畫面和道路裁切時，5–7 秒的部分遮擋段，純運動方法與外觀融合方法都能維持目標。但約 17 秒，目標變小且頭部超出道路裁切上界，第一輪純運動方法於 16.8 秒、外觀方法於 17.1 秒誤接到後方紅衣騎士。

加入遠景偵測、排除裁切邊界框，並補上尺度與卡爾曼不確定度限制、較嚴格的失蹤恢復條件後，最後版本在受檢影格維持正確身分至 19.4 秒，之後停止接受不可靠配對。

同樣採最終多尺度偵測輸入的純位置／重疊基準，在 21.9 秒可確認誤接到較下方的其他騎士群。20.1 秒的框混入其他騎士，但仍涵蓋 OC12，不能僅憑該幀判定已換錯 ID。這個基準是本程式的簡單卡爾曼＋IoU 單目標關聯，**不是完整 OC-SORT 實作**。

本次有在同一支影片上診斷、調整關聯條件，因此屬於探索性案例實驗，不是獨立測試集上的泛化評測。自然發生的是部分遮擋，沒有觀察到長時間完全不可見後再出現，不能據此宣稱已驗證長時間完整遮擋的恢復能力。

## 檔案

- `track_target.py`：最終自動關聯，從快取讀取所有候選；只在第 9 幀初始化一次。
- `render_result.py`：標記影片，實線為接受的配對、虛線為預測；沒有手動畫回正確軌跡。
- `make_keyframes.py`：實際輸出關鍵畫面。
- `runtime/onnx_models.py`：模型前處理與 ONNX 推論。
- `runtime/extract_cache.py`：全畫面＋道路區域的快取。
- `runtime/extend_far_roi_cache.py`：補遠景區域並處理裁切邊界。
- `runtime/detections_osnet_multiscale.npz`：最終全部候選與特徵，可直接重跑關聯，不必重新推論。
- `models/`：本次實際使用的兩個 ONNX 模型與來源、SHA256。
- `outputs/final/appearance.csv`、`.json`：外觀融合方法完整 611 幀紀錄。
- `outputs/final/motion.csv`、`.json`：相同候選輸入的純位置／重疊基準。
- `review/final_review.json`：受檢影格列表、輸入檔 SHA256 與人工審查結果。
- `review/`：獨立檢視圖與稀疏參考框；不作演算法輸入。
- `archive/`：第一版程式及第一輪輸出，用於追溯錯接問題。

輸入原片另由使用者持有，未重複放入套件。輸入 SHA256：

`1f13040087507fd0b4947577cbc4a036b045325f09173489b022aec39ccbcf18`

## 在自己的電腦重跑

本次實測環境是 Python 3.12.16、NumPy 2.5.5、OpenCV 5.1.0、ONNX Runtime 1.32.0、Pillow 13.0.0，使用 CPU。影片輸出另需系統的 FFmpeg；中文字體預設使用 Ubuntu 的 `NotoSansCJK-Regular.ttc`，路徑在 `render_result.py`。

解壓縮並進入套件目錄後，可建立環境：

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
```

先使用附上的最終推論快取，重現自動關聯：

```bash
python track_target.py --cache runtime/detections_osnet_multiscale.npz --output outputs/replayed
```

把原始 `kao1.mp4` 放在套件目錄，即可輸出標記影片：

```bash
python render_result.py --video kao1.mp4 --tracks outputs/replayed/appearance.json --out outputs/OC12_tracking_result.mp4
python make_keyframes.py --video kao1.mp4 --tracks outputs/replayed/appearance.json --out outputs/OC12_keyframes.png
```

若要由原始影片重新執行全部模型推論：

```bash
python runtime/extract_cache.py --video kao1.mp4 --output runtime/detections_osnet_merged.npz --roi 280 180 1080 720
python runtime/extend_far_roi_cache.py --video kao1.mp4 --input-cache runtime/detections_osnet_merged.npz --output runtime/detections_osnet_multiscale.npz
python track_target.py --cache runtime/detections_osnet_multiscale.npz --output outputs/replayed
```

上述初始框、時間與裁切區域針對這支 1270 × 720、10 FPS 影片。換其他影片需重新設定初始化、攝影機區域及時間基準，不宜直接把這次數值視為通用設定。

## 對後續交通分析的限制

此實驗保留的是騎乘者群的身分。遮擋時人物框會縮到可見部分，因此框底部或中心不一定是車輪接地點，也不代表機車完整尺寸。若接入 SSAS 的速度、距離或衝突分析，需另處理車體／接地點與影像到道路座標的轉換；預測框不得當成實測車輛位置。
