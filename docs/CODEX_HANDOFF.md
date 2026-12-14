# AI-SSAS current handoff

Read [AGENTS.md](../AGENTS.md). Updated 2026-12-14.
完整前版：[12/10交接](archive/handoff-before-road-engine-20261213.md)。
本次細節：[三階段引擎](universal-tracking-engine.md)。

## Status

12/14 高位相機另做 [songshan13 多尺度實驗](../test/HIGH_CAMERA.md)，短片已驗證，未全片驗收。
民生南路仍依使用者指示暫停，原待查片段保留。
民生南路前180秒已在 test/ 固定位置重放，收工時原 preview.mp4 已不在目錄，現存 [preview-mp4v.mp4](../test/road_tracking_results/current/video/preview-mp4v.mp4)。
逐輪鎖定34個 ID，80個待查，另移除28個不足6幀的短 ID。鎖定僅為算法判定，尚無全片真值。
實驗範圍、命令、判準見 [road_tracking/README.md](../test/road_tracking/README.md)。正式 SSAS 未改動。

## Previous-day carry-over

- 12/13使用者授權在 test/ 自主調整算法和參數，小修改直接覆蓋，固定 road_tracking_results/current/。
- 使用者自行完成民生南路原始3分鐘推論，原快取在 test/results/minsheng-road-engine-180s-20261213/。
- v6有153 ID、841筆未配對，使用者指出仍有錯誤。當時兩組定點回歸通過，v2/v3失敗不能視為修復證據。
- 12/13重進後 GPU 腳本通過 tensor、NMS、YOLO、OSNet，見 test/results/gpu-recheck-after-reentry-20261213/gpu-check.json。
- 同日完成逐輪實驗與短軌刪除，26項程式測試通過，12/14零時完成影片幀數核對。
- 12/10新三階段引擎五組611幀測試完成；完整版1430片段僅接24、留下1406個ID，仍破碎。
- kao1缺匹配SSAS校正與獨立GT；18合成／4 TrackEval案例通過不代表實片精度驗收。
- 使用者認為P38／V25／MAX-3796新方法較好；屬定性觀察，既有錯接證據保留。
- 三支清理字幕H.264影片test/p38.mp4、v25.mp4、max2796.mp4均611幀／61.1秒，舊JSON未改。
- 12/07帳號管理與NMS環境隔離已部署；正式登入後UI驗收未完成，未改正式帳號角色。
- 12/10登入失效連線池修復已部署，服務當時active；本次未重新部署／重啟。
- 11/24台88偵測框失真、跨車關聯問題已重現，正式修正尚未授權。
- 11/23 Tesseract OCR已部署；23片46/46首尾辨識，但新上傳全分析端到端未驗收。
- migration053/054/055已部署；共用上限3、自動辨識預設true，既有影片不補改。
- SUMO／VISSIM下載可用；舊Run不補產、原生VISSIM未驗收；舊聊天代理已移除。

## Today's objective

評估高位相機小機車漏檢，分開比較圖像尺度和低分續追。以下民生南路目標暫停。

固定入口接收 videoname、lt/rt/lb/rb、mode、config、output_dir 與 max_seconds。
沿用四角和原始框底部中心，檢查同車同 ID 由入口到出口。雙向道路以近遠兩邊依方向互換。
確認短軌刪除及輸出完整性，保留未解決的錯接和漏配問題。

## Completed work

- 12/14 高位原尺寸、640、放大道路三視圖推論，離線一對一運動配對，測試弱框續追及跨類重框移除。

- 初始連續配對沿用穩健運動、獨立外觀庫、遮擋與競爭檢查。逐輪只重配未鎖定片段及未指派框。
- 以區外偵測核對兩端，鎖定後仍保留遮擋資訊。未插補虛構觀測。影片綠框代表鎖定，橘框待查。
- 依使用者指示刪除過短 ID，沿用設定 minimum_tracklet_observations=6，接回後按實際觀測幀合計。
- 少於6幀的軌跡不進兩份 CSV 和影片，原始 SQLite 偵測、特徵保留。ID 固定紅底白字白外框。

## Code/data/service changes

- test/high_camera_detect.py、run_high_camera.py、high_camera_trial.json、high_camera_songshan13_points.json、check_high_camera.py 為獨立實驗。

- test/road_tracking/passes.py 實作逐輪鎖定、片段接續、空缺回查與短軌移除，接入 engine、replay、render。
- test/road_tracking_trial.json 明列實驗設定，test/replay_road_tracking.py --replace-replay 可更新同來源快取重放。
- test/check_road_passes.py、test/test_road_tracking_engine.py 與實驗 README 已更新。
- 未修改正式程式、API、schema、worker、前臺、服務、正式資料或既有其他變更。

## Verification evidence

- 12/14 songshan13 第160–279幀，11車50點含3區外點。區內47點原尺寸命中25，另加局部放大29，原尺寸低分43，三尺度低分45且43有ID。
- test/results/high-camera/candidates/ 下 summary.json、tracks.csv、triple-review.jpg。兩支低分預覽各解碼120幀，5項合成測試通過。

- 12/13重放原有3240幀，未重跑推論。各輪新增鎖定31、3、0，接回共16次（初始5次、後續11次）。
- 原8790觀測，最終8039已配對、751未配對，後者含28個短 ID 的51筆。保留114 ID。
- 輸出根目錄 test/road_tracking_results/current/。passes.json 含逐輪決策，verification-summary.json 含7組抽查及短軌驗證。
- 兩組 regression-*.json 均通過，原6/9/10共27筆同ID2，v4的34/36共66筆同ID33，鄰車獨立。
- recovery-review.jpg 核對新增32銀車、70白車、113機車。白70與黑64在1571–1578附近分開，黑車仍有縮框疑點。
- crossing-review.jpg 和 association-review.jpg 為抽查。link-review/ 屬先前 v6。兩份CSV、鎖定成員、原始快取雜湊核對通過。
- 12/14跨日 ffprobe 解碼計數 H.264、1920×1080、18 FPS、3240幀、180秒。

## Known issues and risks

- 高位三尺度第196、214幀各漏一個抽查點，另兩點未接軌。第216–221幀 ID35 誤追地面標線。抽查非全片真值。

- 80個未鎖定 ID 中54個局部、14個過線證據不足、7個位置跳變、3個外觀變化、2個遮擋缺口證據不足。
- 缺逐幀獨立真值，ID 數不代表車流量或精度。640輸入可能漏小機車。舊 GPU 診斷只代表重進前情況。
- 新引擎無車牌OCR、獨立顏色特徵或車輛專用ReID；OSNet x1.0仍是行人模型。
- 新引擎為聯合排他追蹤；尚無人工種子單車入口或正式整合。高位實驗未接入該引擎。
- 幾何重疊仍是疑似遮擋；穩定錨點與段內速度也可能受定位／視角影響，未接回事件保留。
- 五組實片已跑完但未證明降低IDSwitch或誤合併；無GT不能計算實際IDF1/HOTA。
- OC-SORT已於快取建立時計算，0.003秒僅回放；各組計時不可當完整追蹤速度比較。
- Stage2是局部片段接續假設，不是逐幀完整MHT；實體尺寸目前只用類別先驗。
- 像素模式不能聲稱公尺速度／可達性；校正成功路徑尚未以真實校正影片驗證。
- 原OSNet為通用行人ReID，汽機車區分能力未驗收；未加入車牌OCR特徵。
- 既有V25最遲31.6秒接錯貨車；P38配對到20.2秒非逐幀身份真值。
- 舊多車OSNet978片段，重複建軌／競爭；OC12舊版約5秒後錯接，失敗證據保留。
- OC191首幀後失追、MAX-3796遠景無車牌真值；單目標成功不代表多目標成功。
- 台88 f6db5465框失真／去重ID互換，fd3e0535人工時間約放大60.68倍未修／未重算。
- 台88速度NULL前臺顯示0未修；堤顶17k+790縱向距離未獨立量測，不按車道寬倍乘。
- 帳號正式登入UI、OAuth停用回JSON、無恢復API／主動推播仍待處理。
- 停用不取消已排程分析或已認證進行中請求；登入池修復不重播中斷交易。
- OCR其他樣式／遮擋、全生命周期、多影片GPU尖峰、八指標人工QA仍未全面驗收。
- 3GP codec、舊Run模擬包、原生VISSIM、操作紀錄API、遠端同步均仍有未完成項。

## Next ordered tasks

高位後續優先在其他片段逐幀檢驗原尺寸低分與多尺度低分的誤報和斷軌，保留等紅燈車。下列為民生南路恢復後及其他待辦。

1. 對照[疑點畫面](../test/road_tracking_results/current/association-review.jpg)與原片，先看 ID 64 第 1571–1578 幀、ID 33 第 298–303 幀，分辨遮擋縮框和實際換車。
2. 查機車 ID 126 第 2245–2251 幀與相鄰騎士，再查 54 條局部軌跡及 14 條過線證據不足的軌跡，區分漏偵測、斷軌與影片截斷。
3. 逐段核對[第二輪接回的 ID 32、70、113](../test/road_tracking_results/current/recovery-review.jpg)。檢查鎖定後是否誤占鄰車的框，保留兩組舊回歸與新增實片檢查。
4. 舊kao1恢復不足、帳號UI、台88修正、OCR全流程、VISSIM與遠端同步仍待各自正式方向。

## Restrictions for the next session

遵守AGENTS：後端範圍、禁Base44，保留.env／DB／備份及所有不相關修改。
本輪後續實驗與結果固定在./test，小修改覆蓋，不新增版本目錄；允許自主改算法與參數；case輸入與參數仍明列，不硬編碼案例。
保持sandbox，勿使用被取消的外部GPU授權；沿用固定入口，ID標籤紅底白字白外框。
不替換正式track_oc.py／verify.py，不部署、不重算正式資料或改安全計算規則。
current version=1、canonical pose、物理時間與1.0m規則保持不變；正式整合需使用者明確授權。
