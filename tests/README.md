# API request test programs

每個 API 的請求測試程式放在 `tests/api_<操作>.py`，共用
`api_client.py` 和 `api_test_runtime.py`。一般 `pytest` 只執行離線回歸
測試，不會啟動這些程式或刪除資料庫中的 Site。

## SSAS 不再代理網站 AI 助理

前臺直接呼叫獨立服務：聊天 `https://carboom.tw/ssasai-line/ssasai/api/chat`，
語音 `https://carboom.tw/ssasai-line/ssasai/api/transcribe`。SSAS FastAPI 不提供聊天
或語音代理，不載入 AI 服務 URL、模型、token 或 timeout，也不讀 OpenClaw 設定。
登入/OAuth 與既有授權資料查詢仍由 SSAS 提供；獨立服務和 CORS 不在此清理範圍。

`api_backend_boundaries.py --user <既有帳號> --sitename <站名>` 使用既有 ApiClient 與
api_test_runtime，唯讀核對身份、Site 存取、OpenAPI 路由與已移除代理的 404。
可用 `--base-url <部署 origin> --live` 驗證部署路由/health/providers（不注入部署身份）。
不發送對話給任何 AI，不提交分析工作。分析與成果合約另由既有離線測試覆蓋。

## 只重算既有 Run 的運行空間平均速度

`recalculate_running_space_mean_speed.py` 是獨立的資料重算程式，不由 pytest
收集，也不啟動追蹤、verify、physical kinematics、安全分析、完整 traffic
pipeline 或 worker job。它依 `--user` 的既有 workspace 權限、完整 `--sitename`
與完整 `--projectname` 找到該 Project 最新 Processing Run 的 current traffic
result；不要求使用者知道 Run ID。它僅讀取 `flag>0` 的已合併物理時間軌跡。

六項參數的預設為：停止速度 `0.8 m/s`、停止確認 `3.0 s`、起步速度
`1.5 m/s`、起步確認 `2.0 s`；這四項沿用 `traffic_analysis.py` 現有 CLI
預設。平滑窗預設為該 Run 有效物理取樣間隔中位數的 `3` 倍，最大觀測間隔為
`1.5` 倍；程式會在預覽輸出這次實際使用的秒數。六項都可由 CLI 覆寫。
`road_length_m` 取該 Run 已保存的 `verify.aerial_height_meters`。程式先輸出
預覽；只有加入 `--apply` 才在一個 PostgreSQL 交易中原位更新 current v1
結果的有效交通量、有效軌跡旅行時間、可計算時的平均延誤與運行速度摘要，
以及該 Run 逐車摘要中的對應數值、資格、排除原因與運行時間欄位。有效交通量
及兩項時間指標使用相同的合格軌跡母體；旅行時間為首末有效物理觀測時間差，
代表部分觀測跨度，不宣稱是完整入口至出口道路旅行時間。平均延誤只有在 Run
已存自由流速度或明確提供 `--free-flow-speed-kmh` 時才計算，否則保留 NULL。
它不重算或改動其他交通分析欄位、時間區間表、報告、安全結果、carlist/flag
或其他 Run。套用前會檢查資料庫角色有這兩張交通結果表的 UPDATE
權限；不授權角色、不變更服務或資料庫權限。

先用預覽確認目標 Run 與逐車 D/T 後，若要寫入，使用相同參數並加 `--apply`：

```bash
cd /var/www/ssas
/home/eric/anaconda3/envs/earth/bin/python tests/recalculate_running_space_mean_speed.py \
  --user '<既有帳號 email 或唯一顯示名稱>' \
  --sitename '<完整地點名稱>' \
  --projectname '<完整 Project 名稱>'
```

如需覆寫參數，使用 `--stop-speed-mps`、`--minimum-stop-seconds`、
`--resume-speed-mps`、`--minimum-resume-seconds`、`--smoothing-window-seconds`、
`--maximum-observation-gap-seconds`。如要計算平均延誤，再提供
`--free-flow-speed-kmh <Run 適用的自由流速度>`。需明確更新 PostgreSQL 時，
在同一命令尾端加 `--apply`。沒有設定
`SSAS_DATABASE_DSN` 時，程式重用本機 API 的資料庫位址與資料庫名稱，並以
`postgres` 維護帳號連線；密碼從 `.pgpass`/`PGPASSWORD` 取得，若都沒有則在
執行時隱藏提示輸入。不要把密碼放在命令列、程式碼或筆記中。明確設定
`SSAS_DATABASE_DSN` 時則使用該 DSN 指定的帳號。程式不會自動重試，也不會用
額外回存步驟隱藏失敗。

## 執行 Site DELETE

在專案的 earth Python 環境中，直接執行：

```bash
cd /var/www/ssas/tests
python api_delete_site.py --user demo@carboom.tw --sitename '臺北市松山路一段'
```

如果目前使用的是系統 Python，先執行 `conda activate earth`；系統
Python 沒有安裝這個後端的依賴。這是 Python 環境切換，不需要 sudo。

`--user`、`--sitename` 都是執行時的輸入。程式不預設帳號、地點或 ID。
`--username` 與 `--site-name` 保留為舊參數名稱的別名。

程式優先使用已設定的 `SSAS_DATABASE_DSN`。未設定時，自動取得正在
運行的本機 `ssas-api.service` PID，使用一般使用者可讀取的該程序環境，
只載入資料庫連線設定及 public origin。這台主機的 API 與操作帳號都是
`eric`，已實測不需 sudo。程式不讀取受限的服務設定檔、不呼叫 sudo、
不複製或輸出憑證，也不更改檔案權限或服務設定。API 未啟動且未提供
資料庫設定時，會回報無法取得設定。

## 請求流程

`user` 是既有應用程式帳號的 email 或唯一顯示名稱，無須登入、密碼或
Cookie。程式在本機獨立程序載入既有 FastAPI app，以 TestClient 執行
相同的 API 路徑與 body；只在該測試程序帶入指定使用者。原 API 的 Site
存取權與刪除角色仍照常執行，不改變部署中 API 的登入機制。

1. 取得 user 對應的既有帳號。
2. GET `/api/sites`，以完整名稱找到唯一的未封存 Site，取得回傳的 ID。
3. GET 詳細資料，確認 ID 與名稱相符。
4. DELETE 同一個 Site，記錄耗時，要求 `204`、空 body。
5. GET 同一個 Site，要求 `404`。
6. GET Site 清單，要求 `200` 且不含該 ID。

找不到、只有部分名稱相符、同名多筆或名稱已變更，都不送 DELETE。
清單範圍與現有 API 預設及前臺一致，為最新 200 筆。沒有直接查資料庫
來代替 Site 清單、固定 UUID 或自動建立替代目標的行為。

要使用新建的測試 Site，或已知的 ID，也可執行：

```bash
python api_delete_site.py --user "$SSAS_TEST_USERNAME" --create-site
python api_delete_site.py --user "$SSAS_TEST_USERNAME" --create-site --with-calibration
python api_delete_site.py --user "$SSAS_TEST_USERNAME" --site-id "$SSAS_TEST_SITE_ID"
```

`--create-site` 先 POST 建立唯一名稱的 Site，再由相同清單流程選取名稱，
並確認找到的 ID 與建立時回傳的 ID 一致。`--base-url` 可選填測試請求的
Host/Origin；預設從後端設定取得，不連線至部署中的 HTTP 伺服器。

`--with-calibration` 搭配 `--create-site`，在 API 新建的 Site 中提交測試用
Calibration、Project、Run、Artifact、校正網格及一筆網格資料。網格的
`source_artifact_id` 實際引用 Project／Run 的 Artifact，涵蓋刪除順序的
外鍵問題。DELETE 仍走相同 API 流程，最後額外查核這些資料全部移除。
測試資料初始化只在本機測試程序執行，不建立影片、媒體目錄或 worker
工作；既有按名稱／ID 刪除的用法不受影響。

## 結果

JSON 包含模式、user、名稱、匹配筆數、API 回傳的 ID、每筆請求的狀態
與耗時。成功 exit code 為 `0`，失敗為 `1`，參數錯誤為 `2`。
`passed=true` 代表回應與刪除後的 API 查詢檢查通過。

執行會對設定的資料庫及媒體實際呼叫原 API，沒有測試 rollback、回存、
自動重試或重新建立 Site。檢查的是 API 可見結果，不直接查核全部子表
或檔案；現有後端仍將 case/HLS 資料夾移到 Trash，本程式不改變該行為。
耗時為本機 FastAPI 請求處理時間，不包含 Nginx 或網路傳輸。

## Site 刪除函式的資料庫回歸測試

`site_delete_review_uuid.sql` 另外驗證真正的 PostgreSQL 清除結果。提供
既有 workspace ID，使用具備建立測試資料與切換 `ssas_api` 角色權限的
資料庫連線執行：

```bash
psql -d ssas -v workspace_id="$SSAS_TEST_WORKSPACE_ID" -f tests/site_delete_review_uuid.sql
```

這份 SQL 從專案根目錄執行，建立兩個隨機 ID 的 Site 與 Camera、
Calibration、Project、Run、carlist、Conflict Event、review task 資料。
另建立 Artifact、引用它的校正網格及網格資料，分別涵蓋 Run 擁有與
僅 Project 擁有的來源 Artifact，驗證刪除前須先清除網格引用。
先提交測試資料，再以 `ssas_api` 身分呼叫刪除函式，檢查目標資料清除、
另一 Site 的資料完整，以及既有 Site 未改變；最後刪除另一個測試 Site。
失敗會停止並保留已提交的測試資料，不以測試 rollback 或重試掩蓋問題。
它不建立媒體檔案、不刪除既有 Site，也不由一般 pytest 自動執行。

## 完整 Project 分析至報表 API 測試

`api_project_analysis_report.py` 以 `--user`、完整 `--sitename` 及來源影片
`--projectname` 選取一個既有 Project，先以正式 API 排入完整分析工作，等待
durable analysis worker 完成，再透過 Run Traffic API 核對運行空間平均速度，
並確認 HTML、DOCX、PDF 報表 Artifact 已發布。此程式會建立新的 Processing Run
並實際執行完整 pipeline；只可在明確選定可重跑的既有 Project 時手動執行，
pytest 不會收集或啟動它。若執行逾時，可用回傳的 job ID 續查，不會再排入新 Run：

```bash
python tests/api_project_analysis_report.py \
  --user '<既有帳號 email 或唯一顯示名稱>' \
  --sitename '<完整地點名稱>' \
  --projectname '<來源影片檔名>'
```

續查時以 `--resume-job-id '<API 回傳的 analysis_job_id>'` 取代地點與影片參數。
程式使用 `api_client.py`、`api_test_runtime.py`；username 身份只在本機
FastAPI 測試程序覆寫，Route membership/role 檢查維持啟用，不需要登入密碼或
Cookie。完整 pipeline 按既有 durable worker 執行，HTTP 失敗不重送請求。

## 道路標線預覽（尚未接入正式圖片／影片發布）

`aerialdata/road_network_preview.py` 直接讀來源影片和明確提供的 Calibration，
輸出時間中位數影像、候選線段底圖、對位疊圖與 `geometry.json`。目前候選會包含
桿件、路牌等非車道邊緣，狀態固定 `needs_review`；不能視為可通行的 SUMO net.xml，
也不自動寫入道路幾何、Artifact 或取代正式鳥瞰圖。沒有新的預設案例／車道數。

```bash
python aerialdata/road_network_preview.py \
  --video '<來源影片完整路徑>' \
  --calibration-json '<校正 JSON 路徑>' \
  --sample-count '<取樣影格數>' \
  --output-dir '<尚不存在的預覽目錄>'
```

校正 JSON 必須由目標校正提供 `width`、`height`、`grid_meters`、`homography`
（image-to-aerial 3×3 矩陣）。來源影片須與校正相符且為固定鏡頭；本工具不自行
修正攝影機漂移。取樣數必填，實際影格編號與媒體 FPS 都記錄在 manifest。
輸出保留鳥瞰圖的 X 向右、Y 向下；另列 SUMO Y 向上的公尺座標供核對，
不對原本車輛位置套用 SUMO front-bumper 修正或吸附車道中心。

離線驗證使用明確合成影像和軌跡，沒有讀取 PostgreSQL 或呼叫 HTTP API：

```bash
PYTHONPATH=aerialdata python -m pytest \
  tests/test_road_network_preview.py tests/test_aerial_replay.py -q
```

涵蓋校正矩陣／尺度驗證、時間取樣、移動物體抑制、座標對位、空結果拒絕、
不覆寫既有輸出，以及共用 `aerial_replay` 換底圖後維持車輛座標、FPS、影格數與尺寸。
合成測試通過不代表實際影片的語意車道辨識已通過驗收。

## Google Maps 衛星參考取圖能力檢查

`api_google_maps_reference.py` 是明確手動執行的外部 API 測試，沿用 `ApiClient`
所持有的 HTTP client；不呼叫 SSAS API、不替換登入身份，也不寫資料庫。金鑰經既有
`ssas_api.config._google_maps_key` 讀取，禁止在參數或輸出中放入金鑰。僅允許官方
HTTPS Maps API origin，HTTP 錯誤不重試、不將圖片或道路線條當成已確認的車道數。

```bash
python tests/api_google_maps_reference.py \
  --base-url https://maps.googleapis.com \
  --calibration-json '<含 geographic_control_points 的校正 JSON>' \
  --output '<尚不存在的參考圖片檔案>' \
  --size '<標準 API 圖片寬x高>' --scale '<1 或 2>' --timeout '<秒數>'
```

`geographic_control_points` 必須是目標 Calibration 的 LT/RT/RB/LB 四組 `[lat,lon]`。
測試會送出一次計費 API 請求；需要該金鑰的 Google Cloud 專案啟用 Maps Static API。
HTTP 200 仍可能是 Google 錯誤圖片，因此 `lane_count` 始終為 null，接收成功只代表
有取得圖片 bytes，並非完成車道驗證。原圖含 attribution，輸出不移除 attribution。

## 全自動語意路網底圖

`road_semantic_renderer.py` 使用本機 SAM3/CUDA，從影片本身辨識路面、標線、分隔島與
遮擋物，再用原 Calibration 矩陣投影。沒有人工確認步驟、Google Maps 依賴、固定車道數
或車輛吸附；沒有可用的路面／標線時直接失敗。這是繪圖，不建立 SUMO 模擬拓撲。
前述 LSD 預覽的 `needs_review` 只是診斷標記，不是本流程的工作狀態。

```bash
python aerialdata/road_semantic_renderer.py \
  --video '<來源影片完整路徑>' \
  --calibration-json '<width/height/grid_meters/homography 校正 JSON>' \
  --config '<語意繪圖設定 JSON>' \
  --output '<尚不存在的底圖 PNG>'
```

設定 JSON 必須明確提供本機 `model_path`、`device`（CUDA）與 `prompts`。
`prompts` 包含 `road`、`markings`、`islands`、`occluders` 四個非空文字陣列；相對
model_path 相對於設定檔目錄解析。可提供正整數 `sample_count`，省略時由實際總影格數
推得奇數的對數取樣量，均勻涵蓋影片；實際影格編號記錄於輸出 `.png.json`。
模型必須預先完整下載，推論使用 local_files_only，不能自動下載或轉 CPU。

照片鳥瞰圖一律由 `geocord.draw_aerialmap` 使用該校正來源影片第一幀與映射產生；
`geocord.py`、`drawroad.py` 不接受語意底圖選項，校正 worker 不發布語意繪圖 metadata。
`SSAS_ROAD_RENDER_CONFIG` 僅供末端獨立 SUMO 輸出使用，不改一般鳥瞰或報表。
`tests/test_photographic_aerialmap.py` 用不同來源影片與校正驗證實際輸出像素及環境隔離。

```bash
PYTHONPATH=aerialdata:tests:workers python -m pytest \
  tests/test_road_semantic_renderer.py tests/test_road_network_preview.py \
  tests/test_aerial_replay.py tests/test_geocord.py tests/test_drawroad.py \
  tests/test_calibration_job.py tests/test_full_analysis.py tests/test_report_artifacts.py -q
```

已提供 `deploy/road-render.json` 作為本機明確設定，模型目錄相對於設定檔解析。
`surface_fill_prompts` 可選擇 occluders 內的提示，只在這些遮擋物下插值路面顏色；
預設不選擇任何類型。標線一律以原像素對比細化，不插值；大面積樹木不在部署填色清單。
辨識紀錄含實際 model_mask_shape、取樣影格、提示／分數與色塊插值方法。

模型已校驗、真實影像 QA 與 runtime healthcheck 通過後，由有系統權限的操作者啟用：

```bash
sudo /var/www/ssas/deploy/enable-road-render.sh /var/www/ssas/deploy/road-render.json
```

啟用程式只安裝 calibration/analysis worker 的 `road-render.conf` override，重載 systemd
並重啟這兩個服務；不改秘密環境檔、API、前端、資料庫或舊媒體。既有不同內容的 override
會停止且保留。需停用時移除這兩個專用 override，再 daemon-reload／重啟 worker；模型與
已產生的媒體可保留。實際部署是否已啟用，以每日 CODEX_HANDOFF 記錄與服務環境為準。

## 既有專案的路網顯示補產

`workers/backfill_road_display.py` 只繪製既有鳥瞰媒體，不啟動 tracking、安全或交通分析。
預設列出數量；明確 `--apply` 後才產生及發布。`--run-id` 可重複提供以限定既有 Run；
省略代表所有既有鳥瞰媒體，並更新其共用校正圖片。資料庫設定由 runtime 環境取得，
未設定時使用 `api_test_runtime.running_api_environment` 讀取目前本機 API 的可讀設定。

```bash
python workers/backfill_road_display.py \
  --config '<已驗證繪圖設定 JSON>' --hls-root '<既有 HLS root>' \
  --work-dir '<尚不存在的工作目錄>' --apply
```

工具只更新既有 `storage.artifact` 的媒體 checksum/size/metadata/updated_at，保留 ID、
路徑及版本。更新前後對 analysis/tracking、Run/stage、校正與道路幾何的全部欄位做列數／
資料摘要核對；使用者原先的 failed/superseded/qa_required 狀態不變。已完成清單、驗證及
舊媒體保存於工作目錄；不自動重試失敗。MP4/HLS 先完整產生再發布；失敗還原屬正式媒體
發布保護，不是 API 測試的 rollback。沒有 HTTP/API 呼叫，也不重建報表中的分析數據。

```bash
PYTHONPATH=workers:aerialdata python -m pytest tests/test_backfill_road_display.py tests/test_aerial_replay.py -q
```

### Appended SUMO display variant

The existing analysis, aerial image, and `aerial_replay_hls` remain unchanged.
`Pipeline.run()` appends `sumo_display_export` after its original finalization.
The additional stage publishes `sumo_network_image`, `sumo_replay_video`,
`sumo_replay_hls`, `sumo_export_bundle`, and `sumo_display_manifest` in a separate
Run `sumo` directory and `/hls/<casename>/<run-id>/sumo/index.m3u8` stream.
The artifact list exposes the two HLS URLs through their distinct types. A SUMO
export failure is recorded separately and does not invalidate the original analysis.
The original run manifest remains the original pipeline's snapshot; supplemental
files and all HLS segments are checksummed in `sumo_display_manifest`.

New Runs automatically recognize their own source video using the deployed
`SSAS_ROAD_RENDER_CONFIG` (or explicit `--road-render-config`). They build a
Run-local `sumo-network/net.xml` before rendering; a pre-existing Project network
is no longer required. `--network-export` is an optional explicit import for a
verified existing network. Automatic cached geometry is bound to the Run,
Project, calibration, homography, canvas, and checksums.

The local model finds road, islands and occluders; source contrast and Otsu
longitudinal paint support identify separators. Robust repeated-median fits
regularize the longitudinal road section without case-specific lane counts or
width presets. Vehicle dimensions only reject impossible paint slivers. This is
an image-estimated observation-window model, not surveyed geometry or inferred
intersection/signal connectivity. Source images, masks, fits and recognition
scores remain in the evidence. No observations are moved or snapped.

Routes and flows describe first-observed single-edge demand. Both HLS variants
replay the same measured detection anchors, trails, labels, frame count and FPS.

Standalone generation, with database credentials supplied by the worker environment:

```sh
python aerialdata/sumo_display_export.py --run-id "$RUN_ID" \
  --road-render-config "$ROAD_RENDER_CONFIG" --output "$OUTPUT_DIRECTORY" \
  --playlist "$HLS_DIRECTORY/index.m3u8"
```

This command only reads PostgreSQL. It refuses existing output/playlist directories,
checks SUMO loading before rendering, and decodes the completed HLS to verify frame
count, dimensions and FPS. Pipeline publication registers all additional artifacts
in one transaction; interrupted registration can reuse a checksum-verified complete
export without rerendering. No automatic bulk backfill is performed.

After a Run has both variants, the read-only frontend-style API check is:

```sh
python tests/api_sumo_display.py --user "$SSAS_TEST_USER" \
  --sitename "$SSAS_TEST_SITE" --projectname "$SSAS_TEST_VIDEO"
```

The local HTTP test uses `api_test_runtime` and `api_client.py`, preserves route
membership checks, and needs no password, Cookie, sudo, or manually sourced service
configuration. It verifies distinct playlist URLs and downloads/checksums of the
SUMO image, bundle and display manifest. HLS decoding is verified by the exporter;
the API test does not claim to test the nginx stream transport.

Focused regression checks:

```sh
PYTHONPATH=aerialdata:backend:tests python -m pytest \
  tests/test_automatic_sumo_network.py tests/test_sumo_display_export.py tests/test_aerial_replay.py \
  tests/test_full_analysis.py tests/test_run_artifact_routes.py \
  tests/test_video_hls.py tests/test_run_manifest.py tests/test_rendersumonetvideo.py -q
```

For a reference/calibration Project omitted by `project-videos`, select its exact
Run instead of resolving a potentially reused video filename:

```sh
python tests/api_sumo_display.py --user "$SSAS_TEST_USER" \
  --sitename "$SSAS_TEST_SITE" --run-id "$SSAS_TEST_RUN_ID" \
  --stream-base-url "$SSAS_TEST_NGINX_ORIGIN"
```

The exact-Run mode checks its Site binding read-only and retains HTTP route
membership checks. `--stream-base-url` tests the actual nginx playlists and first
and last segments for both variants; it does not inject test identity into nginx
or the deployed API.

Automatic network recognition also uses the inscribed footprints of actually
observed canonical vehicle centres (dimensions from the existing vehicle model)
to supply road evidence beneath traffic occlusion. Direction is determined per
vehicle over its observed track, rather than from a single stopped heading.
This does not modify any stored observation or calculated safety result.

Some stored observations have an aerial anchor but no qualified physical pose.
They remain in both HLS displays. FCD omits those samples explicitly, records each
reason in `fcd-exclusions.json`, and reports FCD source/exclusion counts in the
display manifest. `source-observations.json` retains the original input rows.
Simulation demand assignment distances and direction compatibility are recorded
in `demand-assignments.json`; these assignments never alter the HLS positions.

Direction ribbons share a data-derived longitudinal orientation and disjoint
bounds, avoiding false crossings caused by different occlusions on each side.
Connected source-paint components are weighted by longitudinal elongation before
Otsu separation, so transverse paint is not itself a lane separator. The result
remains an estimated straight observation-window model; generated lane counts are
not a claim of surveyed or manually verified road geometry.
# 正式 worker 的 SUMO 模型環境檢查

`check_sumo_worker_runtime.py` 是手動唯讀檢查，不會提交或重試 job：

```bash
/home/eric/anaconda3/envs/earth/bin/python tests/check_sumo_worker_runtime.py \
  --worker-service "$WORKER_SERVICE" --run-id "$RUN_ID"
```

服務名稱與 Run 由呼叫者提供。程式讀取該 worker 的環境，使用 Pipeline 相同的子程序
環境建立方式排除 Python user site，執行 healthcheck，再對該 Run 來源影片的時間中位
影格做實際 SAM3 道路推論。只輸出套件來源與推論摘要，不列印環境或連線秘密。
此檢查不代表完整分析或 SUMO/HLS 已重跑成功。

## SUMO 本機 XSD 與附加成果補產

`sumo_runtime.py` 優先使用明確的 `SUMO_HOME`；缺少時，從 PATH 中 SUMO 執行檔的
OS 套件清單解析 XSD 位置。檢查 routes/net/config 與其本機 include/import；設定錯誤
直接失敗，不切換到網路下載或關閉 XML 驗證。匯出 CLI 在模型推論前先檢查。
net/routes/flows 使用 xmllint --nonet 對本機 XSD 驗證完整檔案；設定檔由 native SUMO
parser 載入。xmllint 若不在 PATH，從實際 Python 環境的 bin 取得，不依賴 Conda activation。

只補產已完成分析 Run 的 SUMO 成果，使用獨立手動 mutation 程式（不由 pytest 收集）：

```bash
/home/eric/anaconda3/envs/earth/bin/python tests/repair_sumo_display.py \
  --worker-service "$WORKER_SERVICE" --run-id "$RUN_ID" --apply
```

程式讀取正式 worker 的 Python、分析根目錄、HLS 根目錄及環境，先執行 healthcheck，
僅呼叫 `Pipeline.sumo_display_export`。前後核對原 Run/job/非 SUMO stage/artifact rows
不變；保留原失敗 attempt 與 job 歷史摘要。成功後以 `tests/api_sumo_display.py`
的 `--user --sitename --run-id --stream-base-url` 驗證兩版 HTTP 成果。


## 原生 SUMO / emoji 顯示檢查

新 SUMO 匯出需 OS `sumo-gui`、`Xvfb` 及同安裝的 TraCI tools。每次使用獨立虛擬
顯示器擷取 standard scheme，再以實際 viewport 座標映射到校正畫布；原鳥瞰不變。
emoji 從 DB 指定的 trans 目錄讀取既有 `car.png`、`motorcycle.png`。

唯讀既有匯出作為 QA 輸入，只將一幀中位觀測影格預覽寫到指定新目錄：

```bash
/home/eric/anaconda3/envs/earth/bin/python tests/check_sumo_native_display.py \
  --worker-service "$WORKER_SERVICE" --export-dir "$EXPORT_DIR" \
  --asset-dir "$ASSET_DIR" --output-dir "$PREVIEW_DIR"
```

此程式使用正式 worker 環境並執行 healthcheck；產生 native 路網、emoji MP4/HLS 與
對齊證據，不提交 job 或寫資料庫。不是完整分析驗收，也不得用來暗中補產正式媒體。

## VISSIM 2020～2024：輸入準備（尚未原生驗收）

`aerialdata/vissim_export.py` 僅讀取指定 Run 的既有 SUMO 匯出，核對來源 checksum，
產生 `simulation-inputs.zip` 與 `replay-inputs.zip`。這是輸入資料包，尚非可直接執行
的 INPX 或外部控制程式；不得宣稱兩套 VISSIM 功能已完成。已接 pipeline/Artifact API。

```bash
PYTHONPATH=aerialdata python aerialdata/vissim_export.py \
  --run-id "$RUN_ID" --sumo-export "$SUMO_EXPORT_DIRECTORY" --output "$NEW_OUTPUT_DIRECTORY"
PYTHONPATH=aerialdata:tests python -m pytest tests/test_vissim_export.py -q
```

路網由 OS netconvert 輸出 OpenDRIVE 1.4；較新 schema 不直接改版號冒充相容。
重播資料保存原 physical time、frameid、canonical center/heading，轉為來源 net.xml
的 Y-up/offset 座標，附前後車身端點。車長沿用既有 class-based 計算規則，不聲稱實測
每車尺寸；沒有資料的車寬不捏造。缺 pose 明列排除，缺 speed/acceleration 留空。
兩包都有各自可完整驗證的 manifest/checksum，不覆寫既有成果。

後續須取得安裝版本 COM Help、API/DriverModel_DLL 的 Interface_Description.pdf、
DriverModel.h 及可執行驗證的 Windows 環境，完成需求匯入、原始 XY 外部控制與各版本
實機測試。現有下載僅代表輸入資料準備完成；COM MoveToLinkPosition 不能充當精確 XY 重播。

官方依據：
- https://www.cgi.ptvgroup.com/vision-help/VISSIM_2020_ENG/Content/5_Netzbearbeiten/Import_openDRIVE.htm
- https://cgi.ptvgroup.com/vision-help/VISSIM_2024_ENG/Content/5_Netzbearbeiten/Import_openDRIVE.htm
- https://cgi.ptvgroup.com/vision-help/VISSIM_2024_ENG/Content/15_Schnittstellen/COMSchnittstelle_einsetzen.htm

VISSIM 的 OpenDRIVE 匯入不自動補齊本案需求、號誌或速度設定，不能把路網匯入稱作
完整交通模擬配置；不新增虛構號誌、畫面外路口或車流。

### VISSIM 資料包下載 API

使用現有登入與 Site/Run 權限：

1. `GET /api/runs/{run_id}/artifacts`，按 `artifact_type` 選擇
   `vissim_simulation_bundle`、`vissim_replay_bundle` 或 `vissim_export_manifest`。
2. `GET` 該項回傳的 `content_url`（`/api/artifacts/{artifact_id}/content`），下載附件。

三種項目包含 `export_validation`：`status=prepared_not_native_validated`、
`format_scope=input_data_only`、`target_versions=[2020,2021,2022,2023,2024]`，
各版本 `native_validation=not_run`。目標版本不是已通過相容性認證。
新分析在 SUMO 匯出後執行附加 `vissim_export` stage；stage succeeded 僅表示資料包
生成與註冊成功。附加匯出失敗保留原分析結果。GET 不生成或重跑分析。
既有 Run 不自動補產；需明確執行以下獨立寫入工具（只增補 VISSIM 成果）。

```bash
/home/eric/anaconda3/envs/earth/bin/python tests/publish_vissim_export.py \
  --user "$SSAS_USER" --sitename "$SITE_NAME" --run-id "$RUN_ID" --apply
/home/eric/anaconda3/envs/earth/bin/python tests/api_vissim_export.py \
  --user "$SSAS_USER" --sitename "$SITE_NAME" --run-id "$RUN_ID"
```

第二個程式是唯讀 HTTP API 驗證，檢查權限、下載標頭、大小、SHA256、ZIP 內檔案
checksum、Run lineage 與原生未驗證標記；使用本機 TestClient 的身份覆寫，不改正式認證。

### 部署後唯讀 API 檢查

`api_deployment_readonly.py --user "$SSAS_USER" --sitename "$SITE_NAME" --run-id "$RUN_ID"`
使用既有成員與成果，檢查 Site/Run 關聯、Artifact 清單及 run_manifest 附件的大小與 SHA256，
不新建工作、不重算資料。沿用 api_test_runtime 的 runtime DSN / 身份注入規則。

公開代理若只轉送 `/api/`，先在伺服器以 `api_backend_boundaries.py --live --base-url
http://127.0.0.1:8000` 驗證 OpenAPI，再以 `--live --base-url "$PUBLIC_ORIGIN" --skip-openapi`
驗證公開 health/providers 與舊 AI 路由 404；不為測試更動 Nginx。

## 3GP upload format checks

`api_video_upload_format.py --user USER --sitename SITE [--base-url ORIGIN]`
runs in-process HTTP checks against the real upload handlers using existing membership.
Empty probes create no Project or Artifact. To explicitly upload and retain a real video,
add `--file PATH --upload`; this writes data and is never run by pytest. No retries or rollback.
`test_video_upload_format.py` checks the real handler format gates and viewer rejection offline.


## Video intake and physical time (2026-11-13)

Contract: [video-physical-time-api.md](../docs/video-physical-time-api.md).

Run as the normal development user; the runtime reads the running API's accessible
database settings. No password, login Cookie, sudo, or environment sourcing is needed.

Read-only list/resume and deployed authentication boundary checks:

```bash
/home/eric/anaconda3/envs/earth/bin/python tests/api_video_physical_time.py \
  --user "$SSAS_TEST_USER" --sitename "$SSAS_TEST_SITE" \
  --deployment-url "$SSAS_TEST_DEPLOYMENT_URL"
```

Explicit live mutation (successful uploads, Site/Project and time basis are retained):

```bash
/home/eric/anaconda3/envs/earth/bin/python tests/api_video_physical_time.py \
  --user "$SSAS_TEST_USER" --sitename "$SSAS_TEST_SITE" \
  --file "$SSAS_TEST_VIDEO" --upload --expected-status input_required \
  --start-at "$SSAS_TEST_START_AT" --end-at "$SSAS_TEST_END_AT"
```

Use --expected-status invalid or time_confirmed for invalid-file / OCR-success tests.
For an isolated new Site, add --create-site --timezone "$SSAS_TEST_TIMEZONE".
The program stops on unexpected responses, retains failed-job evidence, and never
rolls back/restores or automatically retries a failed request. Normal GET polling
waits for the worker. Keep this manual program outside automatic pytest collection.


## Frontend video intake browser contract checks

Start the local Vite development server from `frontend/`, then run the standalone
browser program with explicit runtime paths. It uses mocked HTTP responses and
synthetic data, and does not upload to the deployed backend or mutate PostgreSQL.

```bash
node tests/frontend_video_intake.mjs \
  --base-url "$SSAS_FRONTEND_TEST_URL" \
  --playwright-module "$PLAYWRIGHT_MODULE" \
  --browser "$BROWSER_EXECUTABLE" \
  --screenshots "$SSAS_SCREENSHOT_DIRECTORY"
node --test frontend/src/lib/physicalTime.test.js frontend/src/workers/calibrationUpload.worker.test.js
```

Covers structured upload errors without a white screen, the size header and 202
receipt flow, restoration, invalid/failed states, OCR, manual time in the Site
zone, retained input after 422, explicit reference recheck after 409, and no
frontend-triggered analysis POST. Real API verification remains the separate
`api_video_physical_time.py` program above.

### 首尾時鐘 OCR 唯讀驗證

`check_video_clock.py` 不呼叫 API、不寫 DB、不建立分析；全片解碼驗證後只辨識首尾各一個媒體秒的影格。
目標影片與時區必須由參數提供，不預設案例。

```bash
/home/eric/anaconda3/envs/earth/bin/python tests/check_video_clock.py \
  --file "$VIDEO_FILE" --timezone "$SITE_TIMEZONE" --expected-status confirmed \
  --expected-start-at "$CHECKED_START" --expected-end-at "$CHECKED_END"
```

沒有可靠首尾時間時使用 `--expected-status input_required`。輸出含實際辨識影格、
起訖時間及近似標記；兩個邊界 anchor 沿用既有線性內插，不辨識中間或驗證等速。
HTTP 狀態／人工輸入仍以既有 `api_video_physical_time.py --user ... --sitename ...` 驗證。


## System settings UI preview

With the frontend Vite server running, execute:

```bash
node tests/frontend_settings.mjs --base-url "$SSAS_FRONTEND_TEST_URL" \
  --playwright-module "$PLAYWRIGHT_MODULE" --browser "$BROWSER_EXECUTABLE" \
  --screenshots "$SSAS_SCREENSHOT_DIRECTORY"
```

Checks real Settings UI navigation, concurrency input validation, OCR strategy,
reset, unavailable save, health empty states and mobile width. PUT 僅送至測試內攔截的模擬回應，不修改正式資料。
實際 API 驗證使用 api_system_resources.py；瀏覽器涵蓋管理員儲存、唯讀、輪詢保留編輯、
422/403、null 建議與傳輸錯誤。

### 帳號註冊／登入（明確執行）

`python tests/api_account_registration.py --base-url "$BASE_URL" --user "$EMAIL" --create`
透過既有 HTTP API 建立並保留帳號，驗證登入、本人資料與登出；密碼用 getpass 隱藏輸入。
省略 `--create` 只測試既有帳號登入。不自動重試，不覆寫或清除帳號，不加入 pytest 收集。

### 工作與資源 API／全域並行排程

- `python tests/api_system_resources.py --user "$USER"`：唯讀 in-process HTTP。
- 加 `--save --concurrency-limit "$LIMIT" --time-acquisition-mode "$MODE"` 才保存，保留結果不還原。
- `--expect-forbidden` 驗證普通帳號 PUT 403；`--deployment-url "$URL"` 驗證未登入邊界。
- `--live --base-url "$URL"` 使用真實登入，密碼由 getpass 隱藏輸入。
- `python tests/check_system_resources_integration.py --run` 建立隔離測試 DB，
  實測多連線共用額度／降上限不中止／連線死亡回收／真正 thread 並行及 HTTP 契約。
  正式資料不變；成功刪除本次隔離 DB，失敗保留以供診斷，不自動重試。
- `test_system_resources.py` 與 `test_video_intake.py` 覆蓋輸入驗證、權限、量測故障及 OCR 策略。

### 使用者＋地點影片日期時間選項

`python tests/api_video_time_settings.py --user "$USER" --sitename "$SITE_NAME"`
驗證 GET、地點權限、輸入錯誤；`--deployment-url "$URL"` 檢查正式未登入 GET/PUT 401。
加 `--save true` 或 `--save false` 才修改，保留結果、不自動回復或重試。
`python tests/check_site_video_time_settings.py --run` 使用一次性隔離 DB，
測試預設勾選、兩使用者／兩地點隔離、保存及上傳快照不受後續修改影響；正式資料不變。


## Site video time checkbox UI

```bash
node tests/frontend_site_time_settings.mjs --base-url "$SSAS_FRONTEND_TEST_URL" \
  --playwright-module "$PLAYWRIGHT_MODULE" --browser "$BROWSER_EXECUTABLE" \
  --screenshots "$SSAS_SCREENSHOT_DIRECTORY"
```

Uses the actual SiteDetail page with mocked HTTP. Covers member access, GET state,
boolean PUT, pending upload gate, saved state on reload, read/write failures and
mobile width. No real settings or Project data are changed.
