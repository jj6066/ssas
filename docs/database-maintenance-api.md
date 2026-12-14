# 手動資料庫重整 API

前臺沿用系統管理員 session，在同一個路徑啟動或查詢工作。離開頁面不會啟動、取消或重送工作。手動重整只處理已永久刪除專案實際涉及的資料表，從 core.archive_maintenance 取得清單。不接受前臺傳入 SQL、表名、檔案路徑或專案 ID。

## POST /api/admin/database-maintenance

傳入 JSON，operation 必填，只能選一種操作。前臺應在管理員確認後才送出。

| operation | 行為 |
| --- | --- |
| `check` | 只檢查表與索引大小、索引有效性和 B-tree 頁面統計。 |
| `reindex` | 檢查後，自動逐一重建有空頁或已刪頁的有效 B-tree 索引，使用 REINDEX INDEX CONCURRENTLY。 |
| `vacuum_full` | 逐表執行 VACUUM (FULL, ANALYZE)，重寫表時已重建其索引，不重複執行 REINDEX。需額外磁碟空間，並會暫時阻擋該表的讀寫，應在維護時段使用。 |

```json
{"operation":"check"}
```

提交時遇到其他維護、派發或刪除衝突，或重整時已有分析、匯入或校正工作，回 HTTP 409 和 detail，未建立任務。前臺顯示原因後停止，不要自動重送。成功受理回 HTTP 202。job_id 為 UUID。queued 代表等待背景程式接手，不能據此顯示重整已完成。

```json
{"job_id":"<UUID>","operation":"check","status":"queued"}
```

## GET /api/admin/database-maintenance

省略參數查最新任務，從未建立時回 `{"status":"idle"}`。可用 `?job_id=<UUID>` 查指定任務。前臺取得 job_id 後可定期查詢，直到 succeeded 或 failed。請勿以重送 POST 的方式取得進度。

| 欄位 | 含意 |
| --- | --- |
| job_id、operation、status | 任務識別、操作及 queued、running、succeeded 或 failed |
| requested_at、started_at、finished_at | 帶時區的時間，尚未發生時為 null |
| total_tables、completed_tables、current_table | 總表數、已完成表數及目前或失敗的表。排隊時表數尚未計算 |
| current_index | 正在重建或失敗的索引名稱。尚未進入單一索引重建或成功完成時為 null |
| results | 每張已完成表的 table、before_bytes、after_bytes、indexes、reindexed、vacuum_full |
| error_code、error | PostgreSQL SQLSTATE 或背景工作錯誤碼，以及可顯示的中文原因。非失敗時均為 null |

### 重建失敗

背景工作在第一個失敗點停止。若受理後才出現工作或維護衝突，任務以 `jobs_busy` 或 `maintenance_busy` 失敗結束，不留在佇列等其他工作結束。GET 成功讀取任務時回 HTTP 200，前臺依 `status` 判斷結果。收到 `failed` 後停止輪詢，顯示 `error`，並列出有值的 `current_table`、`current_index` 和 `error_code`。以下為資料表鎖衝突的部分回傳欄位。

```json
{
  "operation": "reindex",
  "status": "failed",
  "current_table": "tracking.carlist",
  "current_index": "carlist_pkey",
  "error_code": "55P03",
  "error": "無法取得資料庫鎖，本次維護已停止，請由系統管理員另擇時間重新提交"
}
```

解除鎖定或服務重啟後不會自動重試。管理員可稍後重新送出 POST，取得新的 job_id。舊任務的失敗原因及已完成資料表仍可依原 job_id 查詢。當前表內先前已重建的索引不會回滾，重新提交會再次檢查索引狀態。若資料庫連線中斷，待恢復後才可取得最終狀態。

表容量含索引。indexes 的項目包含 name、bytes、valid、ready 及 btree。btree 為 null 或包含 leaf_pages、empty_pages、deleted_pages、avg_leaf_density 和 leaf_fragmentation。reindexed 列出以 REINDEX 重建的索引名稱。vacuum_full 為布林值。沒有符合範圍的表時可成功完成 0 張表。

錯誤回 `{"detail":"原因"}`。401 未登入、403 非系統管理員或跨來源、404 找不到任務、409 已有維護任務或其他工作衝突、422 參數不符、503 暫時無法確認資料庫狀態。

## 執行與保護

- 不允許同時排入多個手動任務。重建和完整重整在送出及開始時檢查分析、校正與影片匯入工作，執行中暫緩派發新工作及永久刪除。一般查詢仍可能因 FULL 等待表鎖。
- 逐表檢查、逐索引重建及 FULL 前使用 [NOWAIT](https://www.postgresql.org/docs/16/sql-lock.html) 檢查現有衝突，發現占用立即失敗。實際重建及 FULL 另行執行，檢查後新出現的衝突仍由背景連線既有的 [lock_timeout](https://www.postgresql.org/docs/16/runtime-config-client.html#GUC-LOCK-TIMEOUT) 限制。手動任務失敗後，僅由系統管理員決定是否另行提交。
- 由常駐分析 worker 的維護執行緒執行，與刪除後的一般清理互斥。任務資料保留 requested_by、時間、逐表結果及錯誤。失敗不會撤回已完成的重整。程序中斷後標記失敗，不自動重跑重操作。
- 此 API 不刪除任何媒體。只有[永久刪除封存專案](archived-projects-api.md)才會移除該專案專屬檔案。保留共用內容、校正引用與其他專案的媒體，不以影片日期或分析狀態作為刪檔依據。

## 部署與驗證

先套用[遷移 059](../migrations/059_database_maintenance.sql)。在工作佇列閒置時依序載入更新後的校正 worker、分析 worker，最後載入 API，確保兩個排程器均已支援維護鎖。需先有遷移 057、058。前臺無需修改認證流程。

從專案根目錄執行隔離驗證。程式建立新的空白測試庫和臨時檔案，透過 HTTP 驗證權限、排隊、查詢、重複提交、實際重建、鎖定失敗、完整重整、檔案刪除及共用資料保護。

```bash
/opt/ssas-api/.venv/bin/python -B tests/api_archived_projects.py --user "$TEST_USER" --sitename "$TEST_SITE" --exercise-delete --maintenance-rows 100000
```
