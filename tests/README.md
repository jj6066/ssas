# API request test programs

每個 API 的請求測試程式放在 `tests/api_<操作>.py`，共用
`api_client.py` 和 `api_test_runtime.py`。一般 `pytest` 只執行離線回歸
測試，不會啟動這些程式或刪除資料庫中的 Site。

## AI-SSAS 聊天轉接至本機 OpenClaw

`api_openclaw_chat.py` 以既有帳號在本機 FastAPI 測試程序呼叫 `POST /api/chat`，
再連到已設定的 OpenClaw Gateway。它用隨機 browser session 確認回應保留同一個
session，輸出只記錄答案長度，不列印問題、答案或 Gateway token。執行時需提供
帳號和不含敏感資料的測試訊息：

```bash
python tests/api_openclaw_chat.py \
  --user '<既有帳號 email 或唯一顯示名稱>' \
  --message '請簡短回覆連線測試成功'
```

帳號身份只在本機 FastAPI 測試程序覆寫；不改部署中 API 的登入機制。程式會
實際送出一則 Gateway 對話，不由 pytest 自動收集，不重試請求。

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
