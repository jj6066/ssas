# API request test programs

每個 API 的請求測試程式放在 `tests/api_<操作>.py`，共用
`api_client.py` 和 `api_test_runtime.py`。一般 `pytest` 只執行離線回歸
測試，不會啟動這些程式或刪除資料庫中的 Site。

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
