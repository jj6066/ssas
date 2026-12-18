# AI-SSAS current handoff
Read [AGENTS.md](../AGENTS.md). Updated 2026-12-18.
完整前版見 [12/15 前臺及歷史驗證](archive/handoff-before-archived-projects-20261215.md)。
## Status
12/18 依最新指示移除SUMO實驗分頁內重複的模型下載，保留右上角「導出 SUMO」及分頁工具包下載。流量增減／速限線上實驗留待下版本，本輪不開發或新增契約。
12/18 22:54 依使用者「按你的意思做」完成並發布 SUMO 實驗分頁：模型／工具包下載、簡短操作說明、既有紀錄預設收合並按需載入；移除新增線上模擬入口，保留原模型／VISSIM下載及歷史播放。共用工具包1.0.0公開靜態資產不含場址模型；[契約v1.2](../test/sumo_exp/FRONTEND_CONTRACT.md)。未改後臺、工具算法或正式資料。
12/18 20:25 使用者授權後，[SUMO觀測重播API](sumo-observed-replay-api.md)已在wenzao1上線：新增 observed_replay 與獨立SUMO worker執行路徑。SSAS分析／校正worker、正式觀測、安全算法和前臺不動。規則／容差未核定，只報差異；[安全交叉驗證契約](sumo-safety-verification-api.md)的獨立端點／TTC／PET比較／HLS仍未實作。
12/18 依新指示完成結果頁精簡並發布：移除已確認時間列、標題改目前專案名稱、分頁與底圖／觀察區域合併一列。SUMO頂部亦收為一行，移除來源清單／UUID／重複標題，僅多次顯示實驗紀錄。僅前臺，未改資料或後臺。
12/17 23:46 依使用者指示收工。SUMO前臺與後續搜尋、縮放／全螢幕、純數字車號及疊合標籤去重均已發布並驗證；下次待使用者續作指示，正式登入完整模擬仍待驗收。API、分析 worker、SUMO worker、Nginx 均 active。台88與國3保留原包，等使用者確認後再處理，不自動重跑。
12/17 23:22 按指示更新目前 Run SUMO 下載，排除 songshan13。松山14、民生南路、堤頂已替換，行天宮兩案 94b3e02e／248a57f9 利用快取路網新增獨立下載（原 HLS 失敗未改）。5 包 XSD、原生兩模式、正式成員下載及 capabilities 通過，堤頂僅縮減 JSON 空白，隔離兩模式各3938輛完成。見 test/sumo_refresh/ 及備份 deploy/backups/sumo-refresh-20261217-232220/。未重跑影片或修改軌跡。
12/17 [SUMO 現況比較](sumo-simulation-api.md) 第1至11節已實作。使用者確認正式值，23:17 在 wenzao1 套用060、啟動使用者級 worker 及 API HUP。未送正式實驗。前臺於23:24發布，新增建立／取消、同步回放、逐車比較與下載；見[前臺驗收](sumo-simulation-frontend.md)與[後臺設定](sumo-simulation-operations.md)。
12/17 SUMO 估計初速已在 wenzao1 發布。sumo_display_export.py、export_existing_sumo.py 共用 sumo_depart_speed.py，按物理時間取第一筆非空、有限、非負速度，保留真零，無有效速度列出 ID 並中止。新匯出程序直接載入。未改 VISSIM、DB、舊 Run 下載或服務。備份 deploy/backups/sumo-depart-speed-20261217-201134。
12/17 GET /api/sites/{site_id}/geographic-map 已在 wenzao1 發布，舊 GET /api/projects/{project_id}/geographic-map 保留。前臺已切換地點API，取消專案選單，標題及下載使用地點名稱；顯示框最大寬與圖片高度放大20%（受螢幕限制），見[地理位置圖](geographic-map-api.md)。東西中心沿用地點，南北改以觀測區上下界中點置中，四周各至少 85 m，松山擴至 108 m。
12/17 依使用者指示直接修正正式 SUMO 車道推估並在 wenzao1 發布。只影響新建路網，未重算既有 Run、快取或下載包。歷史 songshan13 僅供對照，附圖吻合 Run e6a4ae81。
12/16 使用者已續作，授權測試songshan13 SUMO匯出，僅測試不改正式程式。先前收工狀態解除。wenzao1 map2svg 已在127.0.0.1:7999發布5層與物件清單，SUMO模擬轉向虛線已移除；21項測試及線上產圖通過。國土測繪中心與交通部道路設施圖資僅做可行性查詢，尚未介接或確認指定路口涵蓋率。
12/16 map_flow最新：使用者指出藍框未貼黑線，查出校正四角與SUMO定寬道路邊界不同。觀察區路面現直接採同一校正四角，四點展平後黑色左右路緣與矩形藍框重合。刪除4車道目視假設，真實車道數未知。8424筆原始經緯度不動、路外0；SVG邊界202點最大差2.4e-9px，原毫米級失敗保留。只標路段200.1°／20.1°，每車只ID。入口test/map_flow/current/index.html；僅test與交接文件，正式資料／服務未改。原片逐車核對、絕對定位與真實標線仍待驗收。
12/15 校正鳥瞰圖更新修正已發布。既有 artifact ID 不變時，圖片 URL 現依 checksum 更新，並重設圖片檢視尺寸；日間新產物已核對。
12/15 速度偏低討論僅做唯讀診斷。堤顶 17k+790 目前 Run 的 V0019，時間及速度計算內部一致；約 44 m 的道路縱向尺度尚待獨立核實，未修改算法、校正或正式結果。
12/15 01:27 依新指示，前臺「系統設定 → 資料庫重整」已在 wenzao1 發布，名稱不加「手動」。僅管理員可進入，接 GET/POST、確認、輪詢及失敗明細。線上 OpenAPI 當次仍無此路由，未部署後臺或執行任何重整。
12/15 [手動資料庫重整 API](database-maintenance-api.md) 及永久刪除檔案統計已完成隔離驗證。01:28 已依使用者指示套用 059，校正與分析 worker 已重啟，API 已滾動重載。使用者指定只做後臺，未動前臺，未對正式庫執行重整或刪除。
12/15 00:28 wenzao1 已上線永久刪除後的[背景維護](archived-projects-api.md)。遷移 058、API 與常駐 worker 均已啟用，前臺契約不變。部署驗證時尚無正式永久刪除。
12/15 00:20 依使用者明確授權，[封存專案管理 API](archived-projects-api.md) 已在 wenzao1 上線。正式庫已套用 057，API 滾動重載完成。未刪除正式專案。
12/15 使用者通知後臺完成並明確授權啟用；前臺「系統設定 → 封存資料管理」已發布啟用版，ARCHIVED_PROJECTS_API_ENABLED=true。只驗證讀取，未刪除正式專案。
## Previous-day carry-over
- 12/16 松山歷史包與新包原生模擬通過，車道估計仍有落差。map_flow 為獨立試作，實際標線及地圖定位未驗收。
- 12/15 已完成下列封存／維護與校正頁變更；map_flow改用正式經緯度後使用者指出底圖錯位，12/16僅處理此test顯示退步。
- 12/14 完成地點跟蹤模式前後臺與分析分流、描邊 OCR、軌跡分頁優化並本機啟用；新片完整分析及算法獨立驗收仍待完成。封存仍保留資料，永久清理沒有執行。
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
- 12/14 新分析及排隊快照用地點模式，未設定或 1 用新版低位，2 用多尺度高位。舊任務無快照保留 OC-SORT。見[模式契約](site-tracking-mode-api.md)。前臺已發布，NULL 預選低位，按儲存才寫入。
- 12/14 [高位實驗](../test/HIGH_CAMERA.md)用 ./test/high_camera.py test/diting.json。堤頂限前 180 秒，已交付 first-180s/triple_weak.mp4，ID13 定點修正後 206 個 ID。勿續跑全片。松山僅短片。
- 低位自動迭代後 102 個 ID，34 鎖定、68 待查，27 組抽查通過。test/road_tracking_results/current/ 有 preview-mp4v.mp4 與 low-review.jpg，舊 H.264 preview.mp4 已不在目錄。見[低位說明](../test/road_tracking/README.md)和[三階段引擎](universal-tracking-engine.md)。
## Today's objective
12/18 已完成授權的SUMO API／worker觀測重播與部署；117／118及全案例隔離實測完成。待使用者核定容差與另行授權前臺接入；不改SSAS算法。以下保留既有工作記錄。
新增獨立 SUMO 背景實驗、回放、比較與下載 API，沿用原 Run 權限，不重算既有分析。
完成地點版地理位置圖後臺。依地點與相機共用校正產圖，無校正仍出圖，無額外可見說明。
修正正式 SUMO 推估中路緣實線壓過虛線、相鄰誤分窄車道問題。
## Completed work
- 12/18 新模式按物理時間逐車控制中心位置、方向與Run尺寸，保留曲線折線、缺口重入及空速度；不調播放倍率。來源版本於建立／執行／發布檢查，失敗留私有診斷；自由模式維持原行為。
- 12/17 SUMO播放器已補原檢視器風格的符合寬度／完整顯示／縮放／重設／全螢幕，數字車號、疊合標籤去重（保留兩來源位置）。瀏覽器全螢幕進出、同步縮放及標籤驗證、lint/build通過，typecheck仍236項。已發布 index-B0Y1UH88.js，Nginx位元組一致，備份 deploy/backups/sumo-player-20261217-234119。
- 12/17 修正 SUMO 搜尋車號逐鍵強制格式化，改為保留輸入原文並獨立配對；瀏覽器逐鍵、退格、清空、純數字及場景選車通過，lint/build通過、typecheck既有236項不增。已發布 index-JATbYpc0.js，Nginx位元組一致，備份 deploy/backups/sumo-search-20261217-233658。
- 12/17 完成 [SUMO現況模擬API契約](sumo-simulation-api.md) 後臺與隔離驗收。已確認松山14舊包拒絕，松山13來源可用。
- 12/17 最新指示地理位置 SVG 頂部只留指北針及 N，已移除可見標題、說明與比例尺，保留 title、desc 來源，對外發布需另附可見 OSM 署名。9 專案 HTTP、Chrome 解碼、8 項回歸通過，藍框不變。備份 deploy/backups/geographic-header-20261217-133826，驗證 /tmp/ssas-map-header-Ui19jG/。
- 12/17 已移除地理位置 SVG 底部整行署名，將 OpenStreetMap 連結及 ODbL 併入原有上方圖資列。9 專案 HTTP、Chrome 解碼、8 項回歸通過，藍框與比例不變。備份 deploy/backups/geographic-credit-20261217-133637，驗證 /tmp/ssas-map-credit-jHX0Fn/。未改前臺或 7999。
- 12/17 依使用者指定移除地理位置視窗副標與圖下警告清單，保留 API warnings、SVG 署名與錯誤提示。SiteGeographicMap.jsx 已發布，備份 deploy/backups/geographic-copy-20261217-133221。lint、build、前臺契約、Chrome 隔離視窗與 Nginx HTML/JS/CSS 逐位元組驗證通過，typecheck 仍有 236 項既有錯誤，修改檔無錯誤。證據 /tmp/ssas-map-copy-2Wx9O3/。
- 12/16 使用者指出路口密集虛線遮擋，已移除SVG及物件清單中的SUMO內部轉向連接，保留net.xml模擬路徑及connection_count。21項測試及線上HTTP200通過、服務active，民權／松江產圖目視確認路口中央無密集虛線。未補造照片中的兩條實際導引線。證據 /tmp/map2svg-no-guides-tests.log、/tmp/map2svg-no-guides.svg、/tmp/map2svg-no-guides.png；備份 /home/eric/pr_llm/thb168/deploy-backups/no-sumo-guides-20261216。現為5層，取代前次6層。
- 12/16 使用者授權修改 wenzao1 /home/eric/pr_llm/thb168/map2svg.py 並更新7999，OSM標識自動顯示且分層／列物件。實作車道線、號誌、路面標識等6個SVG/Inkscape圖層，唯一物件ID、JSON/API清單及內嵌metadata；取消三個設施選項和無OSM依據的補畫。獨立OSM設施索引由原PBF及roads.sqlite行政範圍建立，保留原共用資料。符號大小位置示意、號誌無即時燈色；relation設施未支援、缺車道及重疊道路問題未變更。詳細見 /home/eric/pr_llm/thb168/LOCAL_OSM.md。已發布127.0.0.1:7999，服務active。20項測試、JS語法、線上HTTP200與SVG唯一ID／圖層清單檢查通過；瀏覽器指定民權東路／松江路產圖及逐項清單通過，後續crossing_ref=zebra補修已回歸及重啟並目視HTTP產圖。共用features.sqlite共159605設施。證據 /tmp/map2svg-layer-tests.log、/tmp/map2svg-layers.svg、/tmp/map2svg-layers.png；備份 deploy-backups/osm-layers-20261216。原無來源仍補號誌的舊測試首輪失敗，依新需求改為提供明確OSM號誌節點，另驗證缺資料不補畫。未改SSAS服務／前臺或ai-system1，未push。
- 12/16 map_flow最新依指示改四點共同單應性展平為真正矩形（不再僅旋轉），SVG／車流／尾跡同轉換，原經緯度不動；移除每車方位，僅標整段近→遠與反向方位。矩形、8424筆映射／原值、播放縮放及MP4解碼通過。內部4車道仍為早先目視試作假設，非OSM或3m反推；已向使用者說明，推估白線隱藏。
- 12/16 map_flow改回遠端上／近端下的直立視角，整體純旋轉、座標原值不變。使用者澄清要車流相對正北方位角而非指北針，已於車輛ID旁標示觀測移動角（北0°順時針），沿用既有位移門檻。HTML／MP4同步，正式程式不動。
- 12/16 map_flow依指示移除上方文字，預設等比例放大觀察區、置中、控制列移下方；MP4採同樣裁切放大，保留完整地圖切換。僅test顯示改動，不改座標／配準。
- 12/15 map_flow 最新指示：單地圖車流頁，不顯示原片／鳥瞰。test已加位移箭頭／短尾跡，隱藏無來源的SUMO推估白線；真實車道線仍待圖資。相機朝SW；實際序列抽查107近→遠SW、100遠→近NE，尚非全車驗收。唯讀校正road_lane_geometry=0、needs_lane_recognition。正式方案見 [地圖頁建議](../test/map_flow/SSAS_MAP_PAGE.md)，未改正式前後臺。
- 12/15 map_flow 再依澄清改擴大實際地理範圍：觀察區四周各約50m，依最新澄清不為特定路口另擴範圍，預設完整範圍、無鳥瞰影像。(3).svg為另一場址，僅作呈現參考。黃線整體剛體配準、四點推導不對稱道路寬度，僅test視覺層；絕對沿路位置仍待獨立地標驗證。
- 12/15 20:26 依使用者授權，只在wenzao1將 /home/eric/pr_llm/thb168 改為本地OSM查詢，切換7999服務至該來源。共用資料 /home/eric/data/osm/taiwan 保留Geofabrik原始PBF（334682648 bytes、MD5通過、資料時間12/14 21:21:21 UTC）及804MiB roads.sqlite，21縣市／573672筆道路／缺失節點0，排除連江。Conda thb168已安裝osmium4.4.0。15項測試、禁止Python網路連線的臺北／高雄／金門／澎湖產圖及上線四案HTTP200通過，SVG/SUMO可解析。初版漏高雄因來源缺遠方外島關係成員，已改用來源內完整閉合環，保留診斷，未上線不完整索引。索引原子替換、唯讀R-tree查詢，不回退網路。Google底圖仍需網路，原PBF範圍依Geofabrik、道路索引依指定行政區。詳見 /home/eric/pr_llm/thb168/LOCAL_OSM.md 與 /home/eric/data/osm/README.md。服務備份 /home/eric/pr_llm/thb168/deploy-backups/local-osm-20261215-202600，enabled/active。未push GitHub、未改ai-system1或SSAS API/worker，既有tai88.py修改保留。
- 12/15 20:10 依指示將 GitHub jj6066/thb168 更新到 wenzao1 /home/eric/pr_llm/thb168。新歷史無法直接合併舊repo，先保留舊.git與受影響檔於 /home/eric/pr_llm/thb168-git-backup-20261215-201023，再接入main/origin並pull --ff-only確認最新。保留tai88.py既有字幕fontsize=24本機修改（上游40），.env雜湊未變，.venv及錄影保留。舊repo獨有environment.yml、map2svg-usage.txt、兩份map2svg備份、tai88.json保留為未追蹤檔。8項map2svg測試通過。本次僅更新指定工作目錄，127.0.0.1:7999仍執行/var/www/ssas/map2svg/map2svg.py，未同步或重啟服務。
- 12/15 20:08 使用者授權重建 GitHub 專案。登入後發現 jj6066/thb168 已是空白 public repo，已上傳 ai-system1 /home/eric/pr_llm/thb168 的8個來源／設定／說明檔與新增.gitignore，共9檔、單一全新提交。重新clone逐檔位元組核對通過，8項測試通過。GitHub已顯示 jj6066/thb-168 刪除成功。ai-system1 工作目錄已換用新repo的Git歷史與origin，來源/.env/錄影等資料不變，工作樹乾淨；舊Git歷史保存在 /home/eric/pr_llm/thb168-git-backup-20261215-200732/git（父目錄0700）。新repo排除.env、錄影、日誌、IDE/cache及部署備份，舊公開.env金鑰仍建議輪替，未代換。未改服務或wenzao1 Git remote。
- 12/15 部署目標更正為 wenzao1 的 http://127.0.0.1:7999。先前誤更新 ai-system1，已從上述備份還原原 SHA256 04c31912f0325a743f654ecb8931541eac1628927dcbadd5f87ab13157d10e3c，遠端首頁 HTTP 200。指定來源與 /var/www/ssas/map2svg/map2svg.py 雜湊一致，本機以後者執行，讀取原金鑰檔且不複製秘密。8項測試通過。最初 nohup 程序隨工具命令結束停止，HTTP 連線失敗，已改為持久 user systemd ssas-map2svg.service，Restart=on-failure、enabled、Linger=yes，僅綁定127.0.0.1。HTTP產圖測試通過，6條道路及有效SVG/SUMO XML。單元檔 /home/eric/.config/systemd/user/ssas-map2svg.service。Google地圖互動未做瀏覽器驗收。
- 12/15 19:52 依使用者指示，將 wenzao1 的 /home/eric/pr_llm/thb168/map2svg.py 原樣部署到 ai-system1 既有 /home/eric/pr_llm/thb-168/map2svg.py，公開埠 7999。來源與已暫存的 map2svg/map2svg.py 相同，SHA256 f313c1ddc3e0e96aa9ff9f036ad216392b7432aaf2809577572a186b0a02d454。保留遠端 .env，沿用原 Python 與背景啟動方式，未修改 SSAS 服務。遠端備份 /home/eric/pr_llm/thb-168/deploy-backups/20261215-195231。既有 8 項測試全通過，tests/api_map2svg.py --base-url http://118.163.207.42:7999 驗證首頁及實際產圖 HTTP 200、6 條道路、SVG/SUMO XML 可解析。未驗證 Google 地圖瀏覽器互動，既有啟動方式沒有 systemd 自動重啟保障。
- 12/15 使用者授權僅在 test/ 測試民生南路 map2svg 底圖車流。已完成[離線回放](../test/map_flow/README.md)：180秒 HTML 與對照 MP4，使用既有軌跡和唯讀校正四點。正式程式／資料／服務未改。
- 12/15 補齊地點校正入口的尺寸副標，取代共用校正說明，並同步接收校正更新。無專案且 API 未提供網格尺寸時顯示「尚無路寬與道路長度資料」。
- 12/15 使用者明確授權修改校正頁副標。已改為 API 網格寬高 × grid_meters 的校正路寬與道路長度，兩位小數；缺資料顯示尚未完成計算，校正結果更新時同步刷新。堤頂目前為7.98m × 43.98m，屬校正換算值，並非獨立實測。已建置發布前臺，未改後臺或校正資料。
- 手動重整遇忙 POST 回 409 不建立任務。受理後才發生衝突，進度 GET 回 failed、current_table、current_index、error_code 和中文 error。以非阻塞鎖及 NOWAIT 預檢，後續競態沿用 lock_timeout。解鎖不自動重送，由管理員決定下次時機。與一般清理的失敗補做機制分開。
- POST /api/admin/database-maintenance 接受 check、reindex 或 vacuum_full，GET 同路徑以 job_id 或最新任務查詢。範圍限永久刪除曾影響的表。重建只處理有空頁或已刪頁的有效 B-tree。FULL 直接重建表及索引，不再重複 REINDEX。原一般清理不變。
- 成功刪除後靜置一個 autovacuum_naptime，按表合併清理和檢查索引。現場約 1 至 2 分鐘後開始。維護結果與最近錯誤保留在 core.archive_maintenance，僅補做未完成表。
- 沿用系統管理員驗證。已封存且無排隊或執行工作才能刪除。資料庫清除與 files_pending 同交易，之後清理獨有檔案。失敗仍列在清單，重送同 UUID 可續刪。保留獨立稽核，原封存 API 不變。
- 12/14 軌跡查詢先以 Run 和車輛 ID 取首筆，再彙總當頁。民生南路描邊時鐘補救沿用原有時間驗證，使用者自行重新上傳，勿代跑。
## Code/data/service changes
- 12/18 前臺工具發布副本 frontend/src/assets/sumo-toolkit/；Vite建置核對SHA-256與大小，版本化ZIP。修改SumoSimulation／SumoExportButton／ProjectWorkspace，新增ToolkitDownload與下載驗證；正式服務不重啟。更新工具須同步複製release兩檔並重新建置。
- 12/18 僅backend/ssas_api/sumo的routes.py、worker.py及新增replay.py／replay_source.py；無migration／政策預設變更。只重啟使用者SUMO worker及API HUP。備份deploy/backups/sumo-observed-replay-20261218-202448；原分析PID3865、校正PID3866未變。
- 12/17 migration 060、backend/ssas_api/sumo/、worker unit 範本及測試。main.py 讀 deploy/sumo-policy.json，run_artifacts 分離下載，archived_projects 檢查模擬工作。systemctl --user 的 ssas-sumo-worker 已 enabled/active，linger=yes。正式庫新增 simulation 五表及封存觸發器。
- 12/17 地點新路由使用 geographic_map.py、map2svg.py 與 project_map.py。不查專案、影片或 Run，缺校正時 calibration_id=null，省略藍框。API HUP 重載，備份 deploy/backups/site-geographic-map-20261217-134559。本輪未改前臺或正式 DB，未排程分析。
- 12/17 後臺 main.py 註冊 geographic_map.py，依成員與專案所屬地點校正讀取。map2svg/ 更新為離線版，runtime.json 沿用本地 thb168 環境和兩個唯讀 SQLite 索引。產圖不依賴 7999。只對 API 主程序 HUP，兩子程序均換新。備份 deploy/backups/geographic-api-20261217-132423。後臺工作未改前臺、DB、校正或分析。
- 12/17 本輪前臺新增 SiteGeographicMap.jsx、api/geographicMap.js，修改 SiteOverviewTab.jsx；契約 docs/geographic-map-api.md。只發布前臺，備份 deploy/backups/geographic-map-ui-20261217-125348，保留舊資產。其他並行來源修改未納入本輪後臺部署。
- 12/17 aerialdata/automatic_sumo_network.py 以各種已觀察車寬去重後的中位數排除靠邊及過近候選，縱向連通區高度改用平方根加權。tests/test_automatic_sumo_network.py 新增混合車流回歸。每次匯出另起 Python 程序，原子替換單檔，未重啟服務。備份 deploy/backups/sumo-lanes-20261217-125143。
- 059 新增 core.database_maintenance_job。database_maintenance.py、main.py、job_scheduler.py、archive_maintenance.py 實作請求、派發互斥和進度。archive_files.py、archived_projects.py 在原刪檔流程加入 file_cleanup 稽核，不變更 DELETE 回應。已有 49 筆歷史刪除沒有逐檔大小，未回填。
- 12/15 [058](../migrations/058_archive_maintenance.sql) 新增 pgstattuple 和維護紀錄。archived_projects.py 以交易內刪除計數差額排程。常駐 full_analysis_worker.py 獨立執行緒載入 [archive_maintenance.py](../workers/archive_maintenance.py)，加入 analysis_healthcheck。API 滾動重載，分析 worker 在無工作及可恢復任務時重啟。無前臺修改。
- 前臺開關已啟用；備份 deploy/backups/archive-ui-enabled-20261215-002240，assets 先發布、index 最後替換，舊資產保留；本輪未改後臺或重啟服務。
- 新增 backend/ssas_api/archived_projects.py、archive_files.py、migrations/057_archived_project_deletion.sql。main.py 註冊兩路由並沿用 HLS 根目錄。未修改前臺、正式專案、分析 worker 或服務設定。
- 前臺另案新增 ArchivedProjectManagement、api/archivedProjects.js 和 Settings 分類，停用版備份 deploy/backups/archive-ui-disabled-20261215-000621。
## Verification evidence
- 12/18 移除重複模型入口：lint/build通過，typecheck仍234項與前版完全相同；來源與發布bundle確認分頁文案消失、原下載保留，Nginx HTML/JS/CSS位元組一致。發布 index-DE25Wv1I.js，備份 deploy/backups/sumo-remove-model-20261218-230423。
- 12/18 SUMO工具下載：lint/build、下載錯誤與雜湊／建置檢查、既有回放回歸通過；typecheck前後234項完全相同。隔離瀏覽器收合／空歷史／無Run／HTML錯誤／320px及實際ZIP下載雜湊通過。Nginx HTML/JS/CSS/ZIP逐位元組一致 index-CobvgksY.js；備份 deploy/backups/sumo-toolkit-ui-20261218-225417。證據 test/sumo_toolkit_ui/，未驗正式會員登入端到端。
- 12/18 test/sumo_exp/evidence/release.log 松山測試副本 886 車、1.2 倍 1063 車完成。自由模擬速度配對僅 14129/59890，不能作精度驗收。插入碰撞與速限初速失敗見 first.log、second.log。Linux Xvfb 通過，Windows 及其他場址未驗。
- 12/18 速度圖補SSAS藍線／SUMO橘線圖例及時間／速度軸；逐車截斷原因收至旅行時間ⓘ。瀏覽器圖例／軸／跳轉／展開說明、lint/build及回放回歸通過，typecheck既有234項無新增。發布 index-C5EXU_Rw.js，備份 deploy/backups/sumo-speed-label-20261218-202807，Nginx位元組一致，test/sumo_ui/speed-label-verified.png。此次亦包含前輪已驗但晚完成建置的連續切窗版本，未改計算／後臺。
- 12/18 API環境隔離HTTP含原生FCD獨立核對、冪等／權限／取消／來源改變／缺口重入／空速度／可重現；自由模式回歸及7項pytest、analysis_healthcheck完成。全案例368車、51490觀測、742未配對；117／118 RMSE為0.000203945／0.000333980m，各2端點未配對。證據test/sumo_replay_api/及[說明](sumo-observed-replay-api.md)。
- 12/18 線上OpenAPI含新模式、Nginx健康200／匿名401、程序內成員GET重播ready。正式實驗仍4筆，未送POST；前臺dist／workers檔案雜湊不變。sudo無密碼不可用，核對同帳號API程序後直接HUP成功；無改權限。
- 12/18 test/sumo_replay_audit/：libsumo1.27.1兩次重播數據同雜湊，9067 tick讀回與FCD核對。117／118原RMSE 4.7222／31.1094m；原時間重採樣RMSE 0.203945／0.333980mm，274原樣本有4個端點未配對，首筆取整差+0.696／+0.648ms。8表與31檔雜湊未變。保留socket啟動失敗、初版時鐘標記問題及原生警告；僅兩車量測，非安全指標驗收。完整證據與限制見[報告](sumo-replay-audit-20261218.md)。
- 12/18 修復SUMO小數時間窗：2026-03-25_1既有實驗成功，0.4秒起點使120.4−60.4略超60，前臺連續切窗修復回放與逐車曲線。邊界回歸／mock HTTP／相同0.4–438範圍瀏覽器通過；lint/build通過，typecheck無新增。發布 index-D6WJRhou.js，備份 deploy/backups/sumo-window-20261218-153041；未改後臺、原資料或重跑實驗。
- 12/18 SUMO頂部精簡：單次／多次切換／排隊進度瀏覽器通過，test/sumo_ui/compact-verified.png；lint/build通過，typecheck仍234項既有診斷。Nginx位元組一致 index-CVEemI1P.js，備份 deploy/backups/sumo-compact-20261218-152443。未送正式模擬。
- 12/18 緊湊結果頁 lint/build、隔離瀏覽器切換底圖／觀察區域／往返分頁及1887px同列檢查通過，test/compact_ui/verified.png。typecheck既有236→234項、無新增；Nginx位元組一致 index-BTOaXMjO.js，備份 deploy/backups/compact-results-20261218-151514。未另驗正式登入畫面。
- 12/17 SUMO前臺：隔離原生SUMO 2車185樣本、分頁／缺口／NULL／角度插值測試及瀏覽器選車、播放、排序、相同鍵重試、取消、未啟用狀態通過；lint/build通過，typecheck仍236項既有診斷。Nginx HTML/JS/CSS位元組一致（index-DRQMUdBV.js），備份 deploy/backups/sumo-ui-20261217-232440。未送正式POST，正式登入完整模擬尚待驗收。
- 12/17 deploy/backups/sumo-simulations-20261217-231659/ 有部署前版本及 preflight.log、migrate.log、live.log。33 項、隔離 HTTP、獨立 worker、CPU/CUDA、正式 OpenAPI 10 操作、Nginx 健康、匿名12次401、程序內會員6案兩種GET通過，正式實驗0。
- 12/17 test/sumo_api/ 的 regression.log 33項、check-wSP4lt 隔離 HTTP、worker.log 常駐程序、case.log 原生兩模式通過。配額失敗初版誤分類保留 check-X5LY7d、check-yQwkzI，已修復。松山13 ca078512 隔離副本 949 輛全部完成，917位置／904速度／0完整旅行時間。松山14 e6a4ae81 當時為舊包，後已更新。兩支影片 FPS 不同造成 verify 切割2與1702，是否改物理時間另需指示。
- 12/17 test/sumo_depart_speed/sumo-export.zip 用松山 e6a4ae81 原 (9).zip 路網重產，兩 XML 各886車只改 departSpeed，FCD及其他非manifest檔逐位元組相同。兩模式原生 SUMO 完成各886，平均延遲1.40秒，最大19.67秒。獨立入口隔離驗需求段，未重建其路網。tests.log 首次 pytest 路徑先載舊版失敗，指定候選優先後 candidate.log 32通過，live.log 12通過，兩XML XSD、包內19雜湊及worker健檢通過。舊sumocfg根節點限制仍在。
- 12/17 依使用者要求，VideoTrajectory 圖表「縱向加速度」改為「加速度」並發布。建置前核對來源與線上資產一致，新舊 bundle 僅此文案差異；lint/build通過，typecheck前後同為236項既有錯誤。Nginx HTML/JS/CSS逐位元組驗證通過，未修改數據或算法。備份 deploy/backups/acceleration-label-20261217-201116。
- 12/17 地點版前臺發布，備份 deploy/backups/site-geographic-ui-20261217-134833。民權東路-行天宮既有 HTTP 測試200，實際回應隔離瀏覽器顯示／同名下載／無選單通過，test/geographic_map_ui/site-preview.png。前臺契約、lint/build通過，typecheck仍236項既有錯誤，新檔0。Nginx HTML/JS/CSS逐位元組核對通過（index-Ung6fo8O.js）。本輪未改後臺或重啟服務，正式登入分頁未另驗。隔離頁首次沿用舊CSS快取而圖片過大，版本化測試CSS後確認完整顯示；正式發布用雜湊資產。
- 12/17 地點版 tests/api_geographic_map.py --site-id 通過。成員程序內 7 地點及 9 舊專案 200，線上匿名 16 個 401，OpenAPI 雙路由及健康正常。隔離 PostgreSQL 零至多專案、封存、校正切換、缺校正、特殊字、權限及 422/503/504 通過。Chrome 17 張解碼、產圖 8 項、worker 健檢通過，抽驗產圖無外部連線。證據 /tmp/ssas-site-geo-AtPuIw/ 下 first.log、live.log、renderer-connect.log、dom。未測正式登入操作。
- 12/17 使用者指出松山藍框偏下。map2svg.py 與 project_map.py 已同步平移南北視窗與本地 OSM 查詢範圍，按請求載入，未重啟服務。9 專案 HTTP、Chrome 解碼及 8 項產圖回歸通過，各案四角 X 與比例不變，藍框 Y 中心均 500，松山原約 750。證據 /tmp/ssas-center-S1oNsn/deltas.log、maps.png、live.log，備份 deploy/backups/geographic-center-20261217-133007。
- 12/17 [HTTP 測試](../tests/api_geographic_map.py) 兩環境 7 地點 9 專案程序內 200，匿名 401、非成員 404、缺資料與無路網 422、特殊字元通過。系統 Python 缺 httpx，改用 API venv 完成線上 Nginx 9 個匿名 401。OpenAPI GET、健康 200、服務 active。產圖回歸 8 項、worker 健檢、前臺契約、Chrome 實圖驗證與 Blob 解碼 9/9 通過。證據 /tmp/ssas-geographic-RuavBu/ 下 live.log、maps.png 與各 SVG。尚未用正式登入分頁驗收。
- 12/17 地理位置前臺 mocked HTTP tests/frontend_geographic_map.mjs、lint/build通過；typecheck仍236項既有錯誤，新檔0。隔離瀏覽器確認選擇／切換專案、SVG預覽、名稱／下載、404提示與關閉，SVG解析／被動內容5項通過。證據 test/geographic_map_ui/，正式帳號端到端未驗收。Nginx HTML/JS/CSS與候選逐位元組相符，index-fhPCIkjE.js。8000 OpenAPI確認尚無 geographic-map；初查 /api/openapi.json 404，改正至既有8000路徑確認。
- 12/17 /tmp/ssas-sumo-8whkhE/ 保留舊程式失敗 check.log、候選 23 項通過 candidate.log、上線 9 項通過 live.log。worker 健檢及 CPU/CUDA NMS 通過，API、worker、Nginx active。以既有遮罩、軌跡離線 netconvert 與 SUMO-GUI 產圖，松山 e6a4ae81 左4右2→各3、民生南路 088550fd 左2右1→各2。未做實測線位或新片全流程驗收，窄專用道可能漏判。重產舊包需另授權。
- 12/16 使用者指定Downloads/sumo-export (9).zip再測，該包Run e6a4ae81屬songshan14，已分開測試。ZIP CRC／19個包內雜湊、6資料XML通過；兩sumocfg舊根節點仍不符新XSD但SUMO1.27.1兩模式886車全部完成、0碰撞／teleport。65206觀測、5316缺speed；manifest另列182項未打包媒體，依匯出器設計排除MP4/HLS，不影響模擬。證據test/sumo_export_check/uploaded/README.md及report.json；未改正式資料／程式。
- 12/16 songshan13歷史匯出（11/03、Run16896604）驗證見 [SUMO測試](../test/sumo_export_check/README.md)。現行庫無同名project，未以songshan14代替。SUMO1.27.1兩模式457車全完成，0碰撞／teleport；5個資料XML XSD通過，2個sumocfg舊configuration根節點不符新XSD但原生可執行，保留failed報告。32雜湊相符、47968觀測／457ID、2742筆缺speed、座標誤差1.42e-14m。未重分析／部署／寫正式資料。
- 12/16 最新共用路緣：check_shared_boundary直接讀SVG黑線對藍框202點最大差2.4e-9px；check_road_overlap 8424筆出界0、重疊100%，原始經緯度／映射與瀏覽器通過。刪除4車道假設，補回SVG中文字型。原36筆毫米級失敗存before-shared-boundary.json，未改測試期待。
- 12/16 map_flow：原始8424筆身份／經緯度保留、8327連續幀方向及瀏覽器播放／四倍率等比例檢查通過；180秒MP4重新產生。嚴格路面檢查36筆超界最大1.646mm，失敗保留於road-overlap-check.json，未改期待。藍框重疊99.9795%，邊界50m。詳見test/map_flow/README.md。
- 12/15 context_map：8055筆繪製路面外0／黃線反側0，剛體轉換不改車間距離；四周最少50m、完整路網及播放通過，180秒MP4完整解碼。初次對稱寬度125筆出界證據保留，改四點推導左右7.5455／7.1859m後通過；未改軌跡或放寬檢查。四車道為試作判讀，正式道路／絕對位置尚未驗收。
- 12/15 指定SVG原始489元素／屬性及位元組副本核對；四倍率等比例與Canvas對齊、播放拖曳通過。原片MPEG-4無法瀏覽器解碼，於test轉H.264前三分鐘後通過。來源SVG與正式影片未改。見 test/map_flow/current/svg-check.json。
- 12/15 map_flow 修正版：8055筆觀測的近遠／黃線左右側反轉0筆，影像回投影最大2.60e-12px；三背景切換與播放無pageerror。三欄MP4 1920×1080、1080幀／180秒完整解碼通過。僅影像平面一致性驗證，原始OSM地理配準仍待獨立驗收。 使用者續要求兩端各30m，已在test示意圖延伸並置中觀察區（60.27m／總120.27m）；長度與置中核對通過。
- 12/15 map_flow：影片雜湊及 ROI 核對，8055筆觀測／102實驗ID；瀏覽器播放、拖曳、ID切換無錯誤，MP4 1080幀／6FPS／180秒完整解碼通過。OSM缺車道寬度與數量，推估6.5m雙向兩車道，目視與影片不符且點落道路外，地圖對齊尚未驗收。證據 test/map_flow/current/。
- 12/15 使用者否決 map_flow 前版：方向反轉、影像對應失敗。已新增四點對照圖 alignment-audit.jpg；現有四點把影片遠端置於西南、近端置於東北，使用者續澄清 lt遠端、lb近端、黃線為分隔線。試作改影像遠端朝上，黃線由15幀中位數影像抽取，影像／觀測點共用四點展平。OSM獨立切換作未對齊比較，未改地理點／正式校正。
- 12/15 行天宮12:40完成的鳥瞰圖已目視確認為白天，1060×2042；來源為白天3GP。舊圖原因為相同 artifact ID 導致 img src 不變。新增URL回歸與校正follow-up共5項通過，既有HTTP程式檢查原URL及checksum URL均200且與當前檔案一致。lint/build通過，typecheck仍236項。Nginx資產核對通過（index-DYVUNPs3.js），備份 deploy/backups/calibration-image-refresh-20261215-124156。可用瀏覽器沒有使用者的已登入分頁，未驗證該分頁重載畫面。
- 診斷首次API venv缺PIL，改用earth；最初選用無該workspace權限的管理員得到404，改用既有workspace成員後HTTP檢查通過。讀取舊產物路徑時使用者已再次校正，舊路徑不存在，重新查詢現行產物後檢視成功。未改權限、後臺及正式校正資料，未代送重算。
- 地點校正尺寸顯示 lint/build 通過，typecheck 仍236項。入口回歸6/7通過，失敗的原始碼相鄰條件正則在未修改 HEAD 也失敗，證據 /tmp/ssas-site-calibration-baseline-test.log；未改測試期待。calibrationFollowup 2/2通過。Nginx HTML/JS/CSS位元組核對通過，舊文案已不在發布 JS，index-DYgSXpFg.js。備份 deploy/backups/site-calibration-dimensions-20261215-123554。正式登入畫面未另做瀏覽器驗證。
- 12/15 校正尺寸顯示 lint/build 通過，typecheck 仍236項既有錯誤。Nginx index/JS/CSS 與候選建置逐位元組相符（index-CdFhqtPy.js）。備份 deploy/backups/calibration-dimensions-*。正式登入畫面未另做瀏覽器驗證。
- 12/15 當次 Run 4b19e847-f385-48ce-9ed6-a0a8f1f7531e，V0019 第302–457幀共156筆連續觀測。物理7.751636秒、影片7.750秒；座標路徑44.175m，路徑／時間20.516km/h，已存有效導數平均20.323km/h。影像底部中心直接投影到地面為44.185m，空照網格投影為44.130m。校正兩側縱向均43.98m。原片15.1–21.1秒抽查時鐘07:00:16、18、20、22，未見此段時間倍率偏差。原片標示19K+790，地點命名17k+790，需核對同一實體路段。V0021平均20.46、V0023平均24.14km/h；尚無獨立測速真值，不能據此判定全系統偏差倍率。
- 12/15 01:28 部署驗證完成。隔離 HTTP 100,002 筆測試、21 項回歸及 analysis_healthcheck 通過。上線前無工作、候選及可恢復任務。Nginx 健康 200、OpenAPI 有 GET/POST、匿名 GET 401、程序內管理員 GET idle。四服務 active，維護執行緒 ready。project、processing_run、analysis_job 筆數及全列雜湊未變，手動任務 0 筆，未執行正式重整或刪除。
- 部署過程查核腳本誤用 core.artifact 表名，首次遷移未執行；worker 提早重啟短暫記錄 UndefinedTable。修正查核、套用 059 並重啟後 ready。API venv 缺 pytest，改用既有 earth 環境通過；管理員查核修正測試客戶端呼叫後通過。隔離證據 /tmp/ssas-059-deploy-test.log。
- 資料庫重整前臺 lint/build、tests/frontend_database_maintenance.mjs 模擬 HTTP 契約檢查通過；typecheck 仍 236 項既有錯誤，新檔無錯誤。Nginx index/JS/CSS 位元組核對通過（index-BzPs2H47.js）。備份 deploy/backups/database-ui-20261215-012743。尚未完成正式登入端到端驗收，沒有送出真實 POST。
- 059 隔離測試覆蓋送出前後的排程與維護衝突、重複 worker、資料表 NOWAIT 鎖衝突。GET 確認 55P03、失敗索引及結束時間。解鎖後再次輪詢未重建，另建任務成功重建 3 個索引，舊失敗紀錄仍一致。
- 手動重整隔離 HTTP 測試含 100,002 筆軌跡、3 個真實索引重建、FULL、鎖逾時、重啟不重跑、進度、權限、刪檔統計及共用檔案保護。另 78 項回歸及健康檢查通過。首次併發實驗發現等待排程鎖的快照與並行索引重建死鎖。改為派發先嘗試共享維護鎖，互斥時延後，併發測試通過。
- 01:00 唯讀查核正式庫 49 個專案、44 張表共 6,287,559 筆刪除，含 5,915,938 筆 carlist，兩批維護已完成。這些是既有操作紀錄。其他仍存在的專案即使分析失敗或被取代也不可擅自清除媒體。
- 12/15 058 隔離 HTTP 測 100,002、1,000,002、5,000,000 筆合成觀測，兩專案合併 13 張表。刻意鎖定 carlist 後其餘表完成，解鎖僅補做 carlist，保留另一專案觀測。模擬靜置時間，實際 VACUUM ANALYZE 和 pgstatindex。上線後依新結構再測 2 筆通過。41 項回歸及分析健康檢查通過。
- 首次隔離測試發現回滾後同連線 pg_stat_xact_user_tables 尚留 2 筆，觸發器將實際 2 筆計為 4。已改為清除前後差額，測試保留此斷言。失敗測試庫核對後已清除。
- 00:28 worker 日誌 archive maintenance ready, interval 60s。Nginx 健康 200、匿名 GET/DELETE 401、程序內管理員 GET 46 筆。正式專案、Run、工作、檔案表雜湊未變，刪除及維護各 0 筆。刪前 carlist 主鍵、Run+車輛、Run+幀三索引葉頁密度分別為 30.78%、43.21%、44.48%。
- 前臺啟用 lint/build 通過；沿用 tests/api_archived_projects.py 程序內管理員唯讀 GET 通過，共46個封存專案。未帶 --exercise-delete 或 --deployment-url，沒有送出 DELETE。Nginx index/JS/CSS 位元組核對通過（index-C6cp3EeI.js）。正式瀏覽器登入刪除尚未驗證。
- 12/15 上線前重驗 21 項回歸、隔離 HTTP 刪除及分析環境健康檢查通過。上線後 OpenAPI 有兩條路由，Nginx 健康 200，匿名 GET 和隨機 UUID DELETE 均 401，程序內管理員 GET 共 46 個封存專案。正式 project、processing_run、analysis_job、artifact 筆數及全列雜湊均未變，進度表 0 筆。API、分析 worker 和 Nginx 均 active。
- 12/15 [HTTP 測試](../tests/api_archived_projects.py) --exercise-delete 在隔離 PostgreSQL 與臨時目錄驗證權限、分頁、工作及鎖、兩次 Run、時間基準、外鍵失敗回滾、共用影片與校正、部分失敗、替換保護、續刪、稽核與空頁。首次測試工具未指定 PGDATABASE，空庫缺 core；修正後驗證通過，空測試庫已清理。55P03 與 23503 是刻意製造的失敗。
- 12/15 [檔案測試](../tests/test_archive_files.py)、帳號管理及地點刪除共 21 項通過。analysis_healthcheck 通過。唯讀盤點 46 個封存專案，6 支校正來源影片均排除在清理清單外。指定帳號為 active 系統管理員。
- 12/15 前臺另案 lint/build 通過，typecheck 仍 236 項既有錯誤。Nginx 資產核對通過，停用建置無封存 API 路徑。
- 12/14 軌跡 14 項測試及三案分頁 HTTP 通過，次頁命中 carlist_run_flag_frame_idx。OCR 回歸 27 項，民生南路離線首尾及台88舊46張通過。跟蹤分流回歸 74 項，低高位 180 秒快取與移植結果一致。完整證據見前版。
## Known issues and risks
- 12/18 重播API已接，前臺已移除建立入口，既有自由模擬可查閱、尚無HLS。缺口／端點／空速度策略須請求明示，無核定容差或一致結論。仍要求既有匯出包有效；TTC／PET人工案例未做、定義不等價。原路網7條兩點lane／0 connection未改。待核定[誤差預算](sumo-replay-audit-20261218.md)，不得判SSAS錯誤。
- 當次唯讀盤點 7,330,376 筆 carlist，45 個封存專案占 4,770,508 筆。封存保留結果及檔案，本輪已授權實作永久刪除 API，未授權實際清理正式資料。
- 兩模式仍待獨立精度驗收和新片完整分析至報表驗證。未測長片並行 GPU／記憶體峰值。低位 OSNet 權重為本機部署檔，未納入 Git。兩模式沿用實驗類別，未含行人類別。
- 堤頂 ID311 與13同組已排除。弱分停車、替換車與光照變動可能影響定點判斷，遠端標籤仍會重疊。無機車類保留軌跡，未逐幀核身，ID數非流量。
- 高位三尺度第196、214幀各漏一個抽查點，另兩點未接軌。第216–221幀 ID35 誤追地面標線。抽查非全片真值。
- 68個未鎖定 ID 中38個局部、12個過線證據不足、7個位置跳變、3個外觀變化、2個覆蓋不足、6個遮擋缺口。7個碰到片頭或片尾。
- 原軌跡起訖內合計缺幀418→409。計入延伸後合計缺429幀，缺口102→118段。ID22最長缺口40→14幀，後段類別誤判仍保留。
- ID126和128抽查分開，但第2247幀126缺框、2248–2250框含鄰車。ID118與121遮擋後仍有混框風險，1517幀60框也包含鄰車。
- 缺逐幀獨立真值，ID 數不代表車流量或精度。640輸入可能漏小機車。舊 GPU 診斷只代表重進前情況。
- 新引擎無車牌OCR、獨立顏色特徵或車輛專用ReID；OSNet x1.0仍是行人模型。
- 獨立三階段引擎尚無人工種子單車入口或正式整合。高位實驗未接入該引擎。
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
- 台88速度NULL前臺顯示0未修；堤顶17k+790縱向距離未獨立量測。12/15 V0019 已排查本段時間倍率、單位與平滑大幅壓低的跡象，校正尺度仍為待驗假說，不按車道寬或預期車速倍乘。
- 帳號正式登入UI、OAuth停用回JSON、無恢復API／主動推播仍待處理。
- 停用不取消已排程分析或已認證進行中請求；登入池修復不重播中斷交易。
- OCR其他樣式／遮擋、全生命周期、多影片GPU尖峰、八指標人工QA仍未全面驗收。
- 3GP codec、舊Run模擬包、原生VISSIM、操作紀錄API、遠端同步均仍有未完成項。
- 堤頂 17k+790 時間辨識問題仍待處理，先前抽查畫面標示 19K+790，本輪未改 OCR 或重送影片。
## Next ordered tasks
- SUMO目前方向改為離線改善方案實驗，先用工具包完成一案；Windows及其他場址尚未驗收。觀測重播容差／安全等價仍未核定，不自動接入或重跑正式紀錄。
- 台88 33 ID／611筆、國3 ID274／29筆全無物理時間與速度。依 ID+幀核對原快照與DB一致，原 FCD 已排除。待核准排除政策及驗證調整，保留兩案原包。勿代送正式模擬。前臺已發布，正式登入完整操作待使用者續作驗收。
- 待前臺另行切換地點路由後驗收登入視窗。堤頂觀測區與本地地面路網未重疊，SVG 與 API 已警告，未補高架路網或變更校正，另需指示。
- 明天待使用者續作指示，再核對民權／松江路口的國土測繪正射影像日期、解析度，以及交通部道路設施向量圖資涵蓋／取得條件。尚未授權自動更換資料源，勿自行排程。既有缺車道數與道路重疊問題仍待處理。
- 前後臺已啟用。待使用者在頁面選擇實際要刪除的專案並確認，不代刪正式資料。
- 待明確授權上線 059。先確認無工作與可恢復任務，再套用遷移、載入校正與分析 worker，最後重載 API。勿代送正式重整或刪除。前臺已接入並發布，待後臺部署後聯調。
高位後續在其他片段逐幀檢驗原尺寸低分與多尺度低分的誤報和斷軌，保留等紅燈車。低位待辦如下。
1. 以未參與調參且有獨立標註的低位片段驗證漏追、誤合併、斷軌與換車，保留兩組舊回歸與27組抽查。
2. 檢查混框、位置跳變和38條局部軌跡、12條過線證據不足的軌跡，區分漏偵測、斷軌與影片截斷。
3. 前臺已接入 PUT，待正式登入操作驗收。分流已上線。待有授權的新影片確認全流程，勿用舊結果重算驗收。
4. 舊kao1恢復不足、帳號UI、台88修正、OCR全流程、VISSIM與遠端同步仍待各自正式方向。
## Restrictions for the next session
12/15 起，後續已授權的正式變更通過相關測試與上線前檢查後，直接部署並驗證，無需再次詢問。範圍依 [AGENTS.md](../AGENTS.md)。
遵守AGENTS：後端範圍、禁Base44，保留.env／DB／備份及所有不相關修改。
本輪後續實驗與結果固定在./test，小修改覆蓋，不新增版本目錄；允許自主改算法與參數；case輸入與參數仍明列，不硬編碼案例。
保持sandbox，勿使用被取消的外部GPU授權；沿用固定入口，ID標籤紅底白字白外框。
本次已授權按地點切換兩算法、描邊時鐘 OCR 修正及車輛軌跡分頁優化，後續正式變更另需指示。不得重算舊分析或改安全計算規則。
current version=1、canonical pose、物理時間與1.0m規則保持不變；正式整合需使用者明確授權。
