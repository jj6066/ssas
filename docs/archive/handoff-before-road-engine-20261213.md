# AI-SSAS current handoff

Read [AGENTS.md](../AGENTS.md). Updated 2026-12-10.
完整前版：[今日追蹤前交接](archive/handoff-before-universal-20261210.md)。
本次細節：[三階段引擎](universal-tracking-engine.md)。

## Status

收工決定：使用者表示「這個方法的效果比之前的好」，先記錄，今天不再修改。
此為接續P38／V25／MAX-3796影片的使用者定性觀察，保留目前方法與輸出作後續比較基準；
不將此觀察擴張為全域多車方法已量化驗收，也不抹除既有錯接證據。今天只更新筆記。
最新字幕任務：使用者明確指定輸出test/p38.mp4、v25.mp4、max2796.mp4，屬本次輸出位置例外。
另建render_target_clean.py，移除標題、框說明與初始化頁尾，保留分數／軌跡與舊renderer。
三支均H.264、611幀／61.1秒，完整解碼與畫面抽查通過；原軌跡JSON未改。
最新任務是三階段多車追蹤：可靠片段、局部競爭消解、離線全域身分恢復。
新增獨立模組，保留既有 OC12/tarj/OSNet 程式；尚未接正式系統或部署。
18 項合成回歸與 4 項 TrackEval 解析案例通過；不是實片多車精度驗收。
使用者已明確同意候選參數；五組611幀實片均完成，但完整版仍1406個ID，恢復不足。
kao1 缺對應 SSAS 校正 run 與獨立逐幀 GT，不能宣稱物理限制／準確率已驗收。

## Previous-day carry-over

- 12/07帳號管理與NMS環境隔離已部署；正式登入後UI驗收未完成，未改正式帳號角色。
- 12/10登入失效連線池修復已部署，服務當時active；本次未重新部署／重啟。
- 11/24台88偵測框失真、跨車關聯問題已重現，正式修正尚未授權。
- 11/23 Tesseract OCR已部署；23片46/46首尾辨識，但新上傳全分析端到端未驗收。
- migration053/054/055已部署；共用上限3、自動辨識預設true，既有影片不補改。
- SUMO／VISSIM下載可用；舊Run不補產、原生VISSIM未驗收；舊聊天代理已移除。

## Today's objective

依使用者三階段規格新增引擎，追蹤與最終身分為兩個獨立程序。
一般實驗結果放/home/eric；本次三支字幕清理影片依明確要求存/var/www/ssas/test。
使用相同 YOLO26x 偵測比較五組；不能以 OC12 或一條車軌跡成功驗收多車系統。
使用者追問耗時，已承諾先完成檢查與可檢視初版，不再擴充功能。

## Completed work

- 實作 exclusive active/lost 分層、允許棄配、競爭偵測、外觀庫凍結。
- 比較列／欄及全域最佳與次佳；精確 K-best 局部片段假設及前後向偵測重播。
- 全域可棄配 path cover，時間 DAG、一前置／一後續、模糊時保留斷軌。
- 分開原始 detector、OC-SORT ID、預測、片段、永久 ID、重識別與空插值檔。
- 新增只讀 SSAS snapshot、五組獨立程序 benchmark、官方 TrackEval 與影片 renderer。
- 以相同影片checksum重新查核DB：沒有匹配 processing run，未借用別案例。
- 續作發現先前記錄的cache/v2與geometry目錄不存在；重建v3與geometry-v2，不引用舊檔為證據。

## Code/data/service changes

- 新增 aerialdata/universal_tracking/，未修改舊追蹤程式。
- 新增 tests/test_universal_tracking.py、tests/check_universal_tracking_metrics.py。
- 保留proposed設定，新增test/universal_tracking_trial.approved.json記錄本輪明確批准。
- 無GT時benchmark/evaluate可省略評估IoU；有GT時仍必須明確指定，未引入新評估門檻。
- 新增 docs/universal-tracking-engine.md；原交接完整歸檔並更新本頁。
- 模型使用既有 /home/eric/yolo26x.pt 與 OC12 OSNet x0.25，不修改正式模型。
- 本次無API、schema、worker、服務、前臺、正式軌跡或安全計算變更。
- 原有帳號管理、登入修復、前臺、deploy與test未提交變更均保留。

## Verification evidence

- 本次18項合成測試通過；含指派精確性、競爭凍結、斷軌、物理拒絕及儲存roundtrip。
- 本次4項TrackEval解析案例通過；perfect、ID switch、false merge、事件／缺GT。
- TrackEval commit 12c8791b303e0a0b50f753af204249e622d0281a。
- TrackEval 可選BURST缺pycocotools警告存在，所用HOTA/Identity/CLEAR皆可執行。
- 快取v3完成：/home/eric/kao1-yolo26x-universal-cache-20261210-v3；611幀、22,444保留框、152.72秒。
- cache/raw雜湊、NMS來源與原始ID唯一性核對通過；四支舊程式SHA256保持不變。
- 五組結果/home/eric/kao1-universal-five-20261210；相同cache/config，框與同幀ID唯一性通過。
- 最終ID依序161/358/364/1419/1406；MHT接11、全域接24，完整版1430片段仍破碎。
- 原始及完整版review.mp4皆611幀完整解碼通過；frame342抽查僅供顯示QA。
- 只讀查核：/home/eric/kao1-ssas-geometry-probe-20261210-v2/geometry.json，status unavailable。
- 測試執行方式、GT格式與全部輸出契約見專題文件。
- 12/10先前登入池HTTP驗證：10失效連線後單次登入200、14帳號回歸通過；不是本次重跑。
- 12/07部署與UI模擬、46回歸、Node2項、staging build等證據保留在歸檔交接。

## Known issues and risks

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

以下均留待後續使用者重新指定；今天不再修改程式、參數、重新運算或部署。
1. 五組工程比較及兩支影片已交付；完整身分恢復不足，不得宣稱準確率改善。
2. 下一步應定位1430片段僅接24的原因；修改門檻或演算法仍須使用者指定方向。
3. 建立獨立逐車與遮擋／競爭事件GT；以已校正影片補物理驗證，報未配對與錯合併。
4. 全影片逐車QA後才討論正式worker整合；正式部署與舊資料重算需另行方向。
5. 登入／帳號UI驗收、台88修正、OCR全流程、原生VISSIM與遠端同步需各自授權範圍。

## Restrictions for the next session

遵守AGENTS：後端範圍、禁Base44、保留.env／DB／備份，不動既有前臺變更。
本次只授權獨立新追蹤版本；保留舊程式與失敗結果，產物必須在/var/www外。
上述產物限制例外：使用者最新明確指定三支清理字幕影片存test；不推廣到其他實驗。
本輪候選門檻已明確批准且另存approved；不擴張為放寬門檻或部署授權。
不改安全計算規則、current version=1、canonical pose或物理時間，不為數量調門檻。
