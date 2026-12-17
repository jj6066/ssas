# 民生南路：SSAS 已存逐幀經緯度核對

2026-12-15 使用者再次指出左右／南北反向，要求依每車每幀經緯度顯示。
查核發現前版用了 test 實驗像素軌跡，再做影像換算和剛體配準，並非直接讀正式經緯度。
現使用相同影片SHA256的正式當前Run唯讀匯出，車輛經緯度直接投影。
12/16 修正上次移除底圖配準／路寬造成的退步：只將完整道路背景剛體對齊影像黃線，恢復依校正四角決定的左右道路寬度；車輛座標不動。

12/16 顯示調整：移除上方標題／說明，預設等比例放大並置中觀察區；控制列移至下方。完整路網仍可由「完整範圍」切換。MP4同樣裁切放大觀察區、移除上方文字，座標與底圖幾何不變。

12/16 最新：使用者要求藍框為真正矩形、只標整段路方位角。現以校正四點做共同單應性展平，矩形寬高沿用校正公尺尺度；SVG路徑／裁切區、車流、尾跡與箭頭全部同樣轉換。這是顯示展平，不再聲稱只有純旋轉或地圖全域等比例；後續縮放仍等比例。原始經緯度與北向projected.csv不變。
路段方位以展平前的近端→遠端中線計算，正北0°順時針；僅控制列及MP4顯示往遠／近端兩個互反方位，車輛標籤僅ID。沒有指北針。
目前已刪除 observed_total_lanes=4 的目視假設，total_lanes回報null。SUMO仍用方向帶作周圍路網的繪圖結構，不當成真實車道數；無來源白線保持隱藏。觀察區內的路面直接使用校正四角多邊形，黑色左右路緣與藍框共用邊界；區外仍用原路網。
矩形四邊水平／垂直、共同單應性映射8424筆、原始座標保留、瀏覽器播放及等比例縮放、MP4解碼通過。先前毫米級出界已由共用校正邊界修正；舊失敗保留於road-overlap-check-before-shared-boundary.json。未移動單車或放寬檢查。

## 現行入口

- `current/raw-geographic.html`：新入口，與 index.html 相同，避免誤看前版。
- 單地圖、選車、時間軸、位移箭頭；選車後顯示原始lat/lon與前一連續幀增減方向。
- `current/preview.mp4`：180秒單地圖，使用同批正式車輛ID。
- `current/persisted-observations.csv`：唯讀匯出的原始資料。
- `current/projected.csv`：原始observation_id／frame／vehicle／lat／lon，加上SVG座標。
- `current/persisted-source.json`：影片SHA256、run／calibration及匯出檔雜湊。
- `current/persisted-check.json`：逐筆身分、座標值與連續幀方向核對。

正式Run 088550fd-1653-42cc-ac81-040cf7964496，來源影片
/home/eric/data/videos/MinshengSouthRoad.mp4，SHA256與core.video_asset完全一致。
前三分鐘3240幀、8424筆已指派觀測、97個正式ID；與前版102個實驗ID不能直接對號。
沒有以道路或觀察框裁除這8424筆資料。未指派flag<0不當作可識別車輛。

## 映射鏈

tracking.carlist.latitude/longitude（已存值）
→ map2svg同一個AEQD投影，固定輸入順序longitude,latitude
→ SVG x=30+(east-x_min)*scale，y=110+(north_max-north)*scale。

車輛沒有影像座標重算、旋轉、鏡射、額外平移配準或吸附道路。
底圖使用黃線擬合的反向剛體轉換（不縮放、不鏡射），各道路相對關係保留。
黃線由設定中的15幀中位數影像抽取，以同一校正的鳥瞰四角雙線性地理映射定位。
背景位移與旋轉記於 alignment.json.background_registration，這是示意圖配準，不是測量圖資。
底圖及車流共用精確投影metadata，不從SVG文字反推。
SVG原點在左上，因此north增加時y減少，Y軸僅反轉這一次。
四周約50m，保留單地圖及未確認白線不顯示的設定。

## 驗證結果與尚未結案事項

- 8424筆observation_id、frame、vehicle_id、lat/lon與資料庫匯出逐項相同。
- 8327組連續幀：緯度／經度增減與畫面上下／左右符號反轉0組；時間序列遞增。
- 正式ID2幀0→1：lat 23.463023253→23.463018502，lon 120.444452012→120.444450701；
  SVG x343.746→343.103，y433.776→436.303，實際向西南（左下）移動。
- 正式ID1幀0→1緯經度皆增加，SVG右上，向東北。
- 瀏覽器選ID2幀1顯示南／西；播放拖曳、等比例縮放、無video元素核對。
- 12/16 共用邊界後路面與藍框重疊100%；8424筆嚴格零出界檢查通過，四周最少50m，車輛直接投影誤差0。
- 直接讀取SVG黑色路緣path與藍框左右邊202個抽樣點，最大差2.4e-9 SVG像素；見current/shared-boundary-check.json。
- 補回SVG中文字型，MP4遠端／近端及路名不再顯示方框。
- MP4完整解碼通過。

**以上只證明地圖忠實播放資料庫，不證明原始校正與影片實景完全一致。**
使用者指出的具體反向車仍待同一車、同一幀的原片核對；已詢問ID／時間。
不能再次拿公式自洽、道路內點數或兩車範例宣稱整體問題已解決。
若已存lat/lon本身與原片相反，必須查原始四點配對／校正資料；不能在畫面再翻轉遮掩。
相機朝西南時，影像左右與北向地圖左右不同，亦須分清視角旋轉與地理方向反轉。
原追蹤的身份問題、絕對沿路地理位置及真實車道線仍未獨立驗收。

## 執行

```bash
/home/eric/anaconda3/envs/earth/bin/python -s test/map_flow/export_persisted.py test/map_flow/case.json
/home/eric/anaconda3/envs/earth/bin/python -s test/map_flow/build.py test/map_flow/case.json
/home/eric/anaconda3/envs/earth/bin/python -s test/map_flow/check_persisted.py
/home/eric/anaconda3/envs/earth/bin/python -s test/map_flow/check_road_overlap.py
/home/eric/anaconda3/envs/earth/bin/python -s test/map_flow/check_shared_boundary.py
node test/map_flow/check_browser.cjs
```

export_persisted.py 使用 BEGIN READ ONLY，SELECT與COPY TO STDOUT；無資料庫寫入。
正式程式、服務、資料、原影片未改。
context_map.py 現供 persisted_map.py 產生對齊背景；supplied_svg.py／aligned_map.py與舊check_context不接現行入口。
先前4車道推估、125筆邊界失敗、影像剛體配準證據保留於既有檔案，但不驗收本版。
正式SSAS新頁面與真實車道圖層建議見 [SSAS_MAP_PAGE.md](SSAS_MAP_PAGE.md)。
