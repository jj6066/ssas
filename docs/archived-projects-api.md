# 封存專案管理 API

兩條路由沿用 SSAS session，每次由資料庫確認帳號仍為 active 且具 is_system_admin。工作區管理員無法用工作區角色取得此權限。前臺的永久刪除確認由前臺負責。原有 DELETE /api/projects/{project_id} 仍只封存。

## 接入

- `GET /api/admin/archived-projects?page=1&page_size=20` 的兩個參數皆為正整數，預設第 1 頁，每頁 20 筆。回傳 `{items,total}`。項目包含 project_id、project_name、site_name、archived_at、size_bytes、can_delete、blocked_reason。依最後一次封存事件時間倒序，再依 UUID 排序。缺事件時採用專案 updated_at。超出末頁仍有 total。
- size_bytes 是預計可移除的本機檔案長度總和，扣除共用路徑與多重硬連結，含獨有上傳、參考影格、分析輸出和 HLS 分段。此值不含 PostgreSQL 空間，也不保證等同磁碟可用容量增量。工作阻擋、無法安全盤點或待續刪時為 null。
- `DELETE /api/admin/archived-projects/{project_id}` 成功回 HTTP 200 和 `{"project_id":"原 UUID","status":"deleted"}`。收到成功才移除該列。已完成後再次刪除回 404。
- 錯誤為 `{"detail":"原因"}`。401 未登入，403 權限不足或跨來源修改，404 不存在，409 未封存、仍有工作、鎖定、相依資料、儲存範圍不明或清理未完成。422 輸入格式錯誤。無法確認資料庫狀態時可回 503，請重新讀取清單。
- 刪除會重新檢查分析、校正、匯入及實際執行中的工作。失敗時保留該列並顯示原因。若已清除專案資料但檔案尚未完成，清單仍會列出同一 UUID，can_delete 為 true，使用者可再次執行同一 DELETE。

## 持久性與範圍

依序套用 [遷移 057](../migrations/057_archived_project_deletion.sql) 和 [遷移 058](../migrations/058_archive_maintenance.sql)，再載入 API 與常駐分析 worker。058 使用 PostgreSQL 的 pgstattuple 擴充套件。需開啟 track_counts 且 worker 帳號須有資料表維護及 pgstatindex 權限。

1. 在單一交易鎖定專案及相關列、確認封存狀態與檔案清單、保護仍有引用的資料。移除各次 Run、觀測、結果、專案任務、時間基準等資料，同時保存獨立的 core.archived_project_deletion 進度和稽核。資料庫失敗時回滾，尚未動到檔案。
2. 進度為 files_pending 時，另起交易鎖定進度，短暫鎖定檔案登錄及影片匯入表以重查共用路徑。資料根目錄取自 _systeminfo，HLS 沿用既有設定。只清理該地點已登記的專案上傳及各 Run UUID 目錄中的清單檔案。保留共用影片、縮圖、校正、地點及其他專案內容。遇到不支援的儲存方式、符號連結或檔案被替換時停下，不沿連結刪除。
3. 檔案操作失敗時記錄剩餘清單和錯誤類型。程序意外退出時，已不存在的清單檔案可跳過。持續報錯需先排除檔案權限、儲存設定或路徑衝突。完成後清空清單，狀態改為 deleted。audit.audit_event 的 project.permanent_delete 紀錄保留 actor_user_id、created_at、object_id 和 after_summary，專案名稱及地點名稱可由進度表查得。

永久刪除包含專案獨有的原始影片、縮圖、參考影格、各次分析影片、影像和 HLS 播放清單及分段。共用或校正仍引用的檔案會保留。成功回應維持 project_id 和 status。新版稽核 after_summary.file_cleanup 記錄成功移除的檔案數 removed_files、最後一個硬連結所對應的檔案長度合計 removed_bytes、續刪時發現已受保護的 protected_files 及已不存在的 missing_files。這些數值不代表實體磁碟可用容量變化，沒有回填舊紀錄。

## 刪除後的自動維護

API 在同一交易內比較清除前後的 pg_stat_xact_user_tables，將實際刪除筆數按專案、資料表寫入 core.archive_maintenance，包含外鍵連帶清除的表。連線可能有尚未刷新的先前交易計數，因此必須取差值。回滾不會留下任務。檔案清理完成、狀態為 deleted 後才會納入維護。

[背景清理](../workers/archive_maintenance.py) 在常駐分析 worker 以獨立執行緒和獨立連線執行。單次或指定任務模式不啟動。每隔 PostgreSQL autovacuum_naptime 檢查，最後一筆成功刪除後須靜置至少一個間隔。現場為 60 秒，正常約 1 至 2 分鐘後開始。以 session advisory lock 避免重複執行，批次只涵蓋取出當下已完成的專案，後來新增的留給下一批。

同批同表只做一次 VACUUM (ANALYZE, TRUNCATE FALSE)。若最後一次刪除後已有清理和統計更新，沿用該次結果。pgstatindex 記錄 B-tree 葉頁密度、空頁、已刪頁及碎片程度。索引大小以位元組記錄。一般清理讓 PostgreSQL 重用空間，不保證磁碟容量立即增加。重建索引及 VACUUM FULL 由管理員透過[手動重整 API](database-maintenance-api.md)明確啟動，不會因刪除自動觸發。

鎖定逾時或維護失敗時保留錯誤及時間，下一輪繼續尚未完成的表，不回滾已完成的專案刪除。finished_at 有值代表成功，last_error 保留最近一次失敗供追查。可唯讀檢查進度和結果。

```sql
SELECT m.project_id, d.status, m.schema_name, m.table_name, m.deleted_rows,
       m.attempts, m.last_failure_at, m.last_error, m.finished_at, m.result
FROM core.archive_maintenance m
JOIN core.archived_project_deletion d USING (project_id)
ORDER BY d.updated_at DESC, m.schema_name, m.table_name;
```

## 驗證

在專案根目錄使用 [HTTP 測試](../tests/api_archived_projects.py)。下列變數由執行者指定。測試身分只在測試程序內注入。

```bash
/opt/ssas-api/.venv/bin/python -B tests/api_archived_projects.py --user "$TEST_USER" --sitename "$TEST_SITE" --exercise-delete
PYTHONPATH=backend:tests /home/eric/anaconda3/envs/earth/bin/python -s -B -m pytest -q -p no:cacheprovider tests/test_archive_files.py tests/test_account_admin.py tests/test_site_deletion.py
```

--exercise-delete 使用 pg_dump --schema-only 建立一次性 PostgreSQL 測試庫，僅用合成帳號、資料及臨時目錄。未加此選項時只讀指定帳號可見的封存清單，需提供已有封存專案的地點。加 --deployment-url 另驗證健康狀態及匿名 GET、隨機 UUID 的匿名 DELETE 均受保護。

隔離測試可加 `--maintenance-rows 4999998`，加上第一個專案的兩筆，共驗證 500 萬筆。測試調整合成刪除時間以跨過等待間隔，故意鎖住 carlist 驗證其他表先完成，再以新連線補做這一表，核對另一專案仍存及索引統計。測試預期出現 55P03 和 23503。
