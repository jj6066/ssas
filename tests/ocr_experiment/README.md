# 獨立 OCR 模型試驗（2026-11-16）

正式程式、API、服務與資料庫均未修改。僅比較同一組完整圖片，不指定 ROI，
不餵入正確日期、不修補錯誤數字，不依檔名選擇辨識規則。

## 資料與評分

fixtures 為 Songshan13、ShixianRoadSection 的首／末影格，以及使用者提供的圖片。
Songshan 來源為資料庫最新的可用同名上傳；影格位置由影片 metadata 取得。
Shixian 來源為本次故障診斷保留的原始首尾 PNG。圖片 SHA256 存在各結果中。
labels.json 目前僅為助手目視判讀的暫定答案，**等待使用者人工確認**。
程式完成所有辨識後才讀 labels；標籤不參與推論。

逐張完整年月日時分秒完全一致才算正確；無完整可解析日期為未辨識；
輸出完整但錯誤的日期為 false_timestamp。原始 texts 另行保留，
不能把「格式解析拒絕錯字」誤稱為模型沒有讀錯。
這只有五張有時鐘圖片，沒有無時鐘負樣本，不能推估一般成功率或誤報率。
這是單幀比較，並非正式影片首尾窗口成功率：正式流程會繼續嘗試附近幀，
先前 Songshan13 的尾端成功來自倒數第二幀，本試驗刻意各模型使用相同末幀。

## 重跑

獨立環境 `/tmp/ssas-ocr-benchmark-env`，以 earth 的 system-site-packages 為基底，
新增套件只安裝在該 venv；模型下載到 `/tmp/ssas-ocr-models`。
environment.json 記錄版本和模型校驗碼。RapidOCR 3.10.0 預設模型為
PP-OCRv6 small detection/recognition，加 PP-OCRv4 orientation classifier。
EasyOCR 使用英文 CRAFT detector + English recognition，CPU。

```bash
/tmp/ssas-ocr-benchmark-env/bin/python tests/ocr_experiment/run.py \
  --engine rapidocr --images tests/ocr_experiment/fixtures \
  --labels tests/ocr_experiment/labels.json \
  --output tests/ocr_experiment/results/rapidocr.json \
  --model-dir /tmp/ssas-ocr-models/rapidocr --threads 2 --timezone Asia/Taipei
```

EasyOCR 將 engine、output 名稱、model-dir 改成 easyocr。
現有正式函式基準以 earth Python 執行，engine=current，output=current.json。
threads 控制 OpenCV／新引擎的執行緒；現有 Tesseract 子程序仍沿用正式設定。
初始化／首張推論可能含模型下載與首次載入，不代表穩態速度；本輪耗時是探索資料，
不是公平效能排名。後續應在模型已快取、無其他負載下逐引擎測試。

`review.html` 提供完整圖片及三套原始文字供人工核對。確認標籤後再定稿成功率；
任何調參應另存設定與結果，不覆蓋本輪來掩蓋失敗。

## PP-OCRv5 English Mobile 與新增影片

使用者已確認原五張 labels.json 全部正確。新增 MinshengSouthRoad 首尾影格位於
minsheng_fixtures，來源與影格編號記於 minsheng_source.json（資料庫選定最新可用上傳），
其人工答案尚未確認，不納入成功率。

PP-OCRv5 English Mobile 使用 ppocrv5_en_mobile.json 明確指定 v5 mobile detector
與 en_PP-OCRv5_rec_mobile；方向分類沿用 RapidOCR v4 mobile 預設。
run.py 加上 --rapid-config tests/ocr_experiment/ppocrv5_en_mobile.json 可重跑；
原五張加 --labels-confirmed，新影片省略 --labels，只輸出辨識，不評分。
新結果另存 ppocrv5_en_mobile.json 與 ppocrv5_en_mobile_minsheng.json。
第一次設定傳入字串時被 RapidOCR Enum 驗證拒絕，測試工具轉換 Enum 後才執行，
未修改模型或正式程式。

v5 在 Shixian 兩張的所有數字正確，但缺少日期與時間間空格；原解析器拒絕，
所以原始 JSON correct=0/5。make_review.py 對所有模型原始輸出使用相同的
空格正規化，另存 whitespace_normalized_summary.json，v5 得 2/5（40%），
v6 仍 3/5（60%）。只插入日期／時間分界空格，不補秒數或替換數字。
v5 將使用者圖片秒數 00 誤讀成 09，屬完整但錯誤時間，不能投入正式服務。
原始輸出不覆蓋。以 `python3 tests/ocr_experiment/make_review.py` 更新人工核對頁。

## OpenCV 模板與多幀試驗（2026-11-16）

正式程式仍未修改。`template_trial_v4/review.html` 為本輪核對頁。
從 DB 讀取三支影片最新可用來源，保存於 template_sources.json。
每端約兩媒體秒均勻抽五幀（Songshan FPS 取整後最遠 2.13 秒），不讀中段。
首幀偵測所得長文字框可沿用到後續幀，位置由 detector 自動取得；
這是假設畫面疊字位置穩定的實驗，並非已驗證移動時鐘或任意影片皆可用。

### 模板分支

`build_template_bank.py` 從使用者已確認的 Shixian／Songshan 首幀建立 28 個字元模板。
只接受 OCR 整串等於已確認訓練標籤的圖片，再由字元框切出模板；
使用者圖片因原始 OCR 錯誤而拒絕當訓練資料。模板只有 0、1、2、5、7、8、9，
缺 3、4、6，而且兩種字型覆蓋不一，contact_sheet 顯示部分切框不理想。
實際執行 cv2.matchTemplate(TM_CCOEFF_NORMED)、多尺度、NMS、分數及差距門檻；
時間由逐字匹配組合，不使用測試圖的答案填值，也不是匹配整串已知日期。
定位仍依賴文字偵測模型，因此本輪不是純 OpenCV 端到端。
兩張訓練原圖以 SHA256 排除測試；同影片相鄰幀仍高度相關，不是獨立泛化測試。
28 張保留影格中模板完整讀取為 0，這個模板建立／切割方案尚未成功，
不能由此斷言模板匹配本身不可行；需改善切字與補齊經人工確認的字形。

### 前處理＋OCR 分支

自動文字框 → OpenCV 原色／灰階／Otsu／三通道對比及投影裁切 → 放大 → v5 English Mobile。
所有候選均保留，不用正確答案挑版本。28 張中 22 張產生完整候選，其中 2 張互相矛盾；
這是讀取覆蓋數，不是準確率。首尾彙整拒絕多候選的單幀，按影格順序檢查非遞減，
再選距離邊界最近的可用結果；不要求等速、不猜缺字、不按 media FPS 合成物理時間。
三支均取得首尾候選；Songshan 尾端僅一張有完整值，可靠性仍不足，須人工確認。
新候選全部標記 needs_visual_confirmation，未把本輪結果回填正式 DB。

6 張受控人工遮擋：在自動偵測文字框中央遮住 12% 寬度，再送同一流程。
兩分支均沒有產生完整時間。這僅涵蓋一種人工遮擋；沒有驗證自然物體遮擋的普遍成功率。
已觀察到 Minsheng 相鄰幀的 01/07 矛盾，重複兩次相同讀數仍不足以保證正確。

重跑（只讀影片、寫試驗目錄）：

```bash
/tmp/ssas-ocr-benchmark-env/bin/python tests/ocr_experiment/build_template_bank.py \
  --config tests/ocr_experiment/template_config_v4.json \
  --labels tests/ocr_experiment/labels.json --models /tmp/ssas-ocr-models/rapidocr \
  --out tests/ocr_experiment/template_bank
/tmp/ssas-ocr-benchmark-env/bin/python tests/ocr_experiment/template_trial.py \
  --config tests/ocr_experiment/template_config_v4.json \
  --sources tests/ocr_experiment/template_sources.json \
  --bank tests/ocr_experiment/template_bank/bank.json \
  --models /tmp/ssas-ocr-models/ppocrv5_en_mobile \
  --out tests/ocr_experiment/template_trial_v4
python3 tests/ocr_experiment/summarize_template_trial.py \
  --results tests/ocr_experiment/template_trial_v4/results.json
```

試驗沿革保留：初版遇 RapidOCR use_det 狀態跨呼叫保留而中斷，修正每次顯式指定；
v2 放寬文字長寬比配置；v3 測灰階多尺度模板並沿用自動首幀區域；v4 加通道對比。
各版資料夾獨立保留，初版部分輸出不得列入成功率。程式編譯檢查通過。

## 2026-11-17：第一個可讀影格起，連續五幀

使用者指定「從第一次能辨識到起，讀5幀」。本次解讀：包括第一個可讀影格，
首端向後、尾端向前，固定連續五幀都必須有唯一完整時間；任一失敗則端點失敗，
不重新選一組，不補字或放寬成五幀任一成功。兩端皆成功才回 success。
時間可以跨秒；僅檢查順序，不檢查等速。首次搜尋沿用約兩秒實驗窗口，找到後
讀足五幀（可超出首次搜尋窗口）；沒有找到、影片不足五幀或時間矛盾均 ocr_failed。
此規則僅新增於 five_frame_trial.py，正式後臺尚未套用。實際使用的是前處理＋v5，
未使用失敗的字形模板分支，也不讀 labels。試驗 pass 並不等於人工準確率驗收。

```bash
/tmp/ssas-ocr-benchmark-env/bin/python tests/ocr_experiment/five_frame_trial.py \
  --config tests/ocr_experiment/template_config_v4.json \
  --sources tests/ocr_experiment/template_sources.json \
  --models /tmp/ssas-ocr-models/ppocrv5_en_mobile \
  --out tests/ocr_experiment/five_frame_trial --consecutive-frames 5
```

實測結果保存在 five_frame_trial/results.json（含所有候選及連續五幀）：
Songshan 首端成功、尾端五幀中三幀無法辨識 → ocr_failed；
Shixian 首端五幀中三幀無法辨識、尾端成功 → ocr_failed；
Minsheng 首尾均成功 → success，2021-09-28 17:00:00 至 17:10:00。
編譯檢查通過；未改服務／資料庫／正式程式。

## 最終更正與決定（2026-11-17，使用者要求先記錄、下次再做）

使用者明確否決「連續五幀全部成功」：首尾各自有一幀能完整辨識即算成功，
五幀為嘗試範圍，不是全數通過門檻。five_frame_trial.py 保留原樣作被否決實驗證據，
不得直接接入正式後臺。首次搜尋及五幀取樣的細節待正式實作時確認，不擅自加嚴。

使用者已確認 template_trial_v4 的三支影片首尾候選：
Songshan13：2022-07-29 12:58:09～13:58:06；
Shixian：2021-09-28 10:00:01～10:10:00；
Minsheng：2021-09-28 17:00:00～17:10:00。
先前 JSON 的 needs_visual_confirmation 是當時原始狀態，此段記錄後續人工確認。

決定採 PP-OCRv5 English Mobile＋OpenCV 自動文字區域裁切／放大／對比，
不採尚未成功的字形模板分支。正式程式仍為 Tesseract，今天沒有整合或部署。
下次驗證需包含上述三片、無時間與遮擋；個人地點 auto_recognize_time=false 直接人工，
true 先辨識、失敗才人工。不得硬編日期、座標或答案，不要求等速，不改中段計算。

## 2026-11-23：改選非中國公司 OCR，台88診斷

使用者最新指示取代 11/17 採 PP-OCRv5 的決定：繼續獨立 OCR 實驗，
排除 PaddlePaddle/PaddleOCR 等中國公司方案；RapidOCR 包裝 PP-OCR 權重也不採用。
候選為 Tesseract tessdata_best、docTR、EasyOCR、NAVER CRAFT＋文字辨識模型。
候選不是已驗收結果；原始歷史實驗保留。正式服務、資料庫、前臺均未修改。
先前 /tmp/ssas-ocr-benchmark-env 與 /tmp/ssas-ocr-models/easyocr 已不存在，
新引擎比較需重建隔離環境，不能把歷史結果冒稱本輪實測。

台88本輪直接使用已保存的 start.jpg/end.jpg 全圖，未指定 ROI、未改圖片、
未指定正確日期，執行系統 tesseract INPUT stdout --psm MODE：
- 首幀 psm 11、12 均讀出 2026-11-23 12:17:39 UTC+08；psm 6 未讀出時間。
- 尾幀 psm 11、12 漏掉時間；psm 6 讀出 2026-11-23 12:41:47 UTC+08。
- 所以此影片有文字定位／版面模式問題，不是數字模型完全不能辨識。
  正式 read_clock 先用 11/12，再依模式11文字框找日期區域；
  模式11漏掉日期時，後續自動裁切也可能無候選，應獨立驗證定位策略。
- 這僅兩張、三模式診斷，不是通用成功率，也未部署模式fallback。

本輪唯讀 DB 診斷：目前 Run 人工時間為 11/23 00:17:40.025 至
11/24 00:41:46.007 +08，與影像字樣不符；物理跨度 87845.982 秒，
每幀 6.068387814 秒。250 條有效軌跡 RUN 時間為零，速度 NULL；
前臺 Number(null) 顯示 0。修正時間、重算及前臺變更尚未執行。

## 2026-11-23：使用者指定目錄的 23 支影片實測

新增 video_timestamp_trial.py，輸入目錄、ROI、首尾嘗試影格數、模式、縮放均為
必要命令列參數；不由檔名取得日期、不把答案餵入辨識。可選 --tessdata-dir。
使用者已明確指定這批日期時間在左上角，以下 ROI 是這次實驗的明示參數，
不是正式服務預設。原圖裁切後灰階反相、放大，PSM 6/7；有矛盾候選拒選。

```bash
/home/eric/anaconda3/envs/earth/bin/python tests/ocr_experiment/video_timestamp_trial.py \
  --input-dir /home/eric/pr_llm/thb168/recordings/20261123_121739--20261123_124739 \
  --output-dir tests/ocr_experiment/thb168_tesseract_trial_rerun \
  --roi 0 0 0.6 0.12 --attempt-frames 5 --psm 6 7 --scale 2 --timezone Asia/Taipei
```

輸出目錄必須不存在，避免覆蓋證據。此次結果在 thb168_tesseract_trial/：
23/23 支兩端成功，46/46 端點在第一個候選影格成功（首幀／metadata末幀）；
助手檢視全部46張原始裁切圖與辨識時間一致，詳 visual_review.json、contact_*.jpg。
使用現有 Tesseract 5.3.4 系統 eng，未下載／測試 tessdata_best。
每端最多5幀但任一幀成功即停止，不要求5幀全通過。以 OpenCV metadata frame count
定位尾幀，未做全片解碼完整性驗證；未檢查中段或時間等速，不宣稱一般成功率。
review.html 可檢視裁切圖與各模式原始輸出，results.json 保留影格號、影像hash及參數。
台88 0K+900 為 12:17:39 至 12:41:47，均 2026-11-23。
沒有改正式程式、服務、資料庫或重算既有結果。

## 2026-11-23：正式OCR修正部署

使用者後續明確授權流程修改。video_timestamp_trial.py 新增 --production，
讀完整影格呼叫正式read_clock，--roi僅供檢視裁切，不控制正式定位。
_v3為最終版本，23/23影片、46/46時間與原目視核對試驗相同，15.28秒；
前兩版保留失敗證據。正式暗底面板採影像閾值／連通區定位，無固定案例ROI。
找不到時改以PSM6日期文字行框裁切，再fallback原有流程。
check_production_ocr.py以--images、--output、--timezone比較新舊正式函式。
原五fixture新舊相同：一張成功、四張無完整時間，不能說所有舊影片已解決。
實際Tesseract負樣本與非左上角測試、intake共20 passed，健康檢查通過。
本機worker已正常重啟載入；未更新既有時間或重算資料，詳docs/CODEX_HANDOFF.md。
