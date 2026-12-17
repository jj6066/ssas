# SSAS 地圖車流頁建議（未授權正式整合）

需求：單一地圖頁播放車流，周邊圖資可比觀察範圍大，真實車道線要顯示；
原片／鳥瞰影像僅用校核，不在主頁並排顯示。相機朝西南，近→遠=西南。

## 建議分層

1. MapLibre GL JS 承載可平移縮放的周邊地圖；底圖來源可以是
   國土測繪中心通用電子地圖等合適圖層，亦可切換 OSM。SVG 保留為匯出用途。
2. 場址獨立車道線圖層，採 GeoJSON 線／面及正式座標參考。
   優先採道路主管機關可用且符合拍攝日期的測繪資料；缺資料時從已校正影像
   描繪／辨識候選線，由人確認。保存來源、拍攝日期、校正ID與確認狀態。
   影像抽取或人工描線是對真實可見線條取樣；不能以平均道路寬度自動生線代替。
   正射影像可用來找地標和描線，但須檢查解析度／年份，不能承諾一定看得清楚。
3. 車流圖層沿用已發表 Run 的 canonical center/heading 和物理時間，
   點位／朝向由地圖引擎統一投影。停止車輛沿用合法車姿，不以停車抖動翻轉。
   缺觀測不任意延伸到周邊街道；任何插值需有資料品質與缺口規則。

方向驗收：至少兩種方向的原車連續觀測，近→遠在北向圖為左下（SW），
遠→近為右上（NE）。同時核對黃線左右、至少三個不共線實地對應點，
以及未參與配準的地標。直線黃線不能單獨固定絕對沿路位置。

## 本案已查證資料缺口

- OSM way 563461874 沒有 lanes、width 或 lane_markings；相鄰道路 lanes=4
  不構成本段實測標線來源。SUMO 的白線是推估，現已在試作顯示中隱藏。
- 2026-12-15 唯讀查 core.road_geometry：source=calibration_stage、
  recognition_status=needs_lane_recognition。
- 同校正 core.road_lane_geometry 為0筆，目前沒有可直接當真實車道線的已存幾何。
- 前次為讓整體圖形對齊所做剛體配準／道路寬度修正僅是test示意實驗，
  不得直接改正式校正或當作絕對地理真值。

## 整合前待定

需要確認正式新頁面範圍、車道線資料與確認流程、時間窗批次軌跡讀取API是否足夠。
新API若必要，先列出契約、受影響資料、權限與HTTP驗證再取得方向；目前沒有改正式前後臺。
不必把試作中的SVG文字座標反推或OSM道路吸附寫入正式計算。

## 來源

- MapLibre 圖磚：https://maplibre.org/maplibre-gl-js/docs/examples/add-a-raster-tile-source/
- MapLibre 軌跡動畫：https://maplibre.org/maplibre-gl-js/docs/examples/animate-a-point-along-a-route/
- 國土測繪中心圖層：https://maps.nlsc.gov.tw/S09SOA/pro/Wmts_ajax_list.jsp
- 國土測繪中心WMTS：https://maps.nlsc.gov.tw/S09SOA/pro/Wmts_ajax_spec.jsp
- OSM lanes 定義：https://wiki.openstreetmap.org/wiki/Key:lanes
- OSM lane_markings 定義：https://wiki.openstreetmap.org/wiki/Key:lane_markings
