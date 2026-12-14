# 帳號管理 API

僅系統管理員可讀寫；後端每次查驗資料庫的 `is_system_admin`，不以 workspace 角色判斷。
本次沒有新增／升級管理員功能、沒有變更既有帳號角色，也沒有新增唯一管理員資料庫約束。

## 清單

`GET /api/admin/users?page=1&page_size=20&search=文字&status=active`

page、page_size 為正整數，預設 1、20。search 不分大小寫比對姓名／Email 的字面子字串。
status 可省略，或為 pending、active、suspended、disabled。
回傳 `{items: [...], total, page, page_size}`；依建立時間由新到舊、ID 排序。
每項包含 id、email、full_name、is_system_admin、status、created_at、last_login_at、workspaces。
workspaces 每項為 `{id, name, role}`。無密碼及雜湊。回應禁止快取。

## 停用

`POST /api/admin/users/{user_id}/disable`，不需 body。
成功 200：`{"id":"UUID","status":"disabled"}`。
同一交易鎖定目標帳號、撤銷全部 session、設定 disabled 並寫入 audit.audit_event。
禁止停用自己或任何系統管理員（403）；不存在為 404；UUID／參數格式錯誤為 422。
重複停用仍成功，但不重複記錄狀態轉換事件。
不刪除帳號、workspace、成員、影片、分析結果；不取消既有排程或執行中工作。
本次不提供恢復帳號 API。

## 已停用帳號的前臺處理

登入（密碼正確時）、註冊、重寄 OTP、驗證 OTP、OAuth callback，以及有效但已撤銷的舊
session 存取受保護 API，均回傳 HTTP 403：

```json
{"detail":{"code":"account_disabled","message":"此帳號已停用，請聯絡系統管理員。"}}
```

前臺以 detail.code 判斷，清除前臺登入狀態、返回登入頁並顯示訊息；登入／註冊頁直接顯示。
OAuth callback 也回傳此 JSON，尚未修改前臺導頁處理。
無效、過期或不存在的 session 維持 401；有效 session 對應 suspended 帳號回傳 account_suspended。
停用完成後的新認證請求失效；不強制中斷已通過認證、執行中的請求。
閒置頁面須下一次請求才知道，沒有主動推播。

## 驗證

- `/home/eric/anaconda3/envs/earth/bin/python -m pytest -q tests/test_account_admin.py`
  使用模擬 DB 的 HTTP 回歸，涵蓋權限、停用、session、註冊、OTP、OAuth。
- `/home/eric/anaconda3/envs/earth/bin/python tests/api_account_admin.py --user <現有帳號>`
  透過共用 local_api_as_user 在本機測試 app 注入身分，執行真實 DB 清單查詢。
- 一般帳號加 `--expect-forbidden` 驗證 403。
- 明確加 `--disable-user-id <UUID>` 才會真正停用該帳號；不還原、不自動重試。

前一輪後端工作沒有修改前臺、資料庫 schema 或服務；本輪接入狀態見下節。

## 2026-12-07 前臺接入與驗收更新

- `Settings` 帳號管理接入 `AccountManagement`，僅提供清單與停用，不新增帳號、
  不提供升級管理員或 workspace 共用編輯。支援姓名／Email、四種狀態、每頁20/50/100筆。
- 清單顯示姓名、Email、系統角色、狀態、工作區與成員角色、註冊及最後登入時間。
  管理員／自己／已停用帳號不能點停用；確認框告知保留資料及目前不能恢復。
- `api/client.js` 收到 `403 account_disabled` 時發出事件；AuthProvider 清除使用者、
  登入狀態與 query cache，受保護頁以 replace 返回 `/login?reason=account_disabled`。
  登入與註冊頁維持當頁並顯示 API message；一般403與401不誤判成帳號停用。
  SUMO／VISSIM下載與同源影像匯出也套用停用處理。
- 只讀核對正式DB：目前唯一系統管理員為 `admin@carboom.tw` 且 active。
  沒有改角色、設唯一約束、停用正式帳號或刪除既有資料。
- 2026-12-07 23:27已部署至wenzao1；正式OpenAPI已含兩支管理路由，首頁與新dist一致。
  建置輸出位於 `/tmp/ssas-accounts-build`，沒有替換 `frontend/dist` 或重啟服務。

### 本次驗證證據

- 後端帳號與資源測試：26 passed；前端 `node --test tests/account_disabled_client.mjs`：2 passed。
- `tests/check_account_admin_integration.py --run`：獨立PostgreSQL資料庫、真實HTTP路由通過。
  涵蓋權限、搜尋／分頁、稽核失敗交易回滾、同時重複停用、session撤銷、
  重註冊／登入／OTP封鎖、過期session維持401；含影片／專案／Run／artifact保留比對。
  測試成功才刪除測試資料庫，未操作正式資料。
- 擴充資料保留fixture時第一次漏填camera.name造成setup失敗；已修正測試資料。
  失敗DB `ssas_account_test_2d452059b26b4ce3ae65ababeb464b2b` 留存供診斷，未自動刪除。
- 正式DB只讀HTTP：管理員清單200、一般使用者403。
- 獨立UI fixture以23筆模擬帳號驗證第二頁、Email搜尋重設頁碼、停用確認、
  成功後disabled與按鈕不可操作、狀態篩選與空結果。
  [畫面證據](evidence/account-admin-20261207/ui-fixture.png)僅為測試資料，不是正式帳號。
- lint通過；staging build通過（既有large chunk／Browserslist提示）。
  typecheck修改前後均236項，除行號外診斷一致，沒有弱化檢查。
- 部署前NMS失敗源於~/.local的Torch覆蓋Conda套件；worker已套用PYTHONNOUSERSITE=1。
  部署後正式worker完整healthcheck、CPU/CUDA NMS皆通過；API／worker均active，health 200。
- 正式登入後端到端畫面仍待管理員登入驗收；OAuth callback仍直接回一致JSON。
