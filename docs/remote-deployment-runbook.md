# AI-SSAS 遠端部署 Runbook

更新日期：2026-09-11

本文件記錄由本機 canonical SSAS 主機部署到遠端正式站的標準流程。它適用於
目前的本機與 `carboom.tw` 架構；主機位址、帳號與網域若日後改變，應以部署當時
核准的 inventory 為準。密碼、資料庫連線字串、JWT/OAuth key 與其他機密不得寫進
本文件、命令歷史或 `/var/www/ssas`。

## 1. 不可混用的四個部署層次

一次「部署」可能只包含下列其中一項，也可能同時包含多項。開始前必須明確列出
本次範圍，不能假設同步程式就會連帶同步資料。

| 層次 | 權威來源 | 遠端位置 | 是否會隨 source sync 搬移 |
| --- | --- | --- | --- |
| 程式與前端 build | `/var/www/ssas` | `/var/www/ssas` | 會，但必須使用排除清單 |
| PostgreSQL | 本機或遠端指定的 `ssas` DB | PostgreSQL `ssas` | 不會；必須另行備份、migration 或 restore |
| Artifact／案例資料 | DB `_systeminfo` 指定的 root，現為 `/home/eric/data/trans` | 同一路徑規則 | 不會；必須另行核對與同步 |
| HLS 串流投影 | `/var/lib/nginx/hls/<casename>/<run_id>/` | 同一路徑規則 | 不會；必須另行核對與同步 |

`storage.artifact` 只有檔案登錄資料，不包含檔案內容。搬移或替換 PostgreSQL 後，
必須把每筆需要使用的 local Artifact payload 同步到 `relative_path` 對應的實體位置，
並核對 size、SHA-256、MIME 與讀取權限。2026-09-11 的鳥瞰底圖故障就是 DB row 已
存在、JPEG payload 未同步造成的。

## 2. 固定架構契約

- 唯一 canonical source tree：`/var/www/ssas`。
- 不從 `/home/eric/Projects/aerialdata8` 編輯或部署，也不使用 Base44。
- 前端來源：`frontend/`；Nginx 只提供 `frontend/dist/`。
- API：`/opt/ssas-api/.venv/bin/uvicorn`，Python 3.12，監聽
  `127.0.0.1:8000`。
- 分析 Worker：`/home/eric/anaconda3/envs/earth/bin/python`。
- Worker 長任務必須經 `core.analysis_job` 與
  `ssas-analysis-worker.service`，不可塞進 HTTP request。
- SUMO 使用作業系統的 SUMO Stable 套件與 `/usr/share/sumo`；不要另外安裝
  PyPI `traci`。
- API secrets：`/etc/ssas/ssas-api.env`。
- Worker secrets/runtime config：`/etc/ssas/ssas-worker.env`。
- 上述 `/etc/ssas` 檔案只在遠端建立與維護，不由 source tree 覆蓋或回傳本機。
- HLS 實體根目錄：`/var/lib/nginx/hls`。HTTPS 頁面以同源 `/hls/` 存取；
  內部 streaming server 可使用 port 8088，但瀏覽器不可被導向無效的 HTTPS 8088。

本機與遠端應保持應用程式版本、API dependency lock、Conda `earth` 的核心套件、
SUMO、systemd unit 內容與資料目錄規則一致。Ubuntu 版本不同時，允許 OS 維護的
patch version 不同，但介面與驗證結果必須一致；不要直接複製跨主機 venv 二進位目錄。

## 3. 每次部署前

1. 完整閱讀 `docs/CODEX_HANDOFF.md`，確認目前 live/source 差異與已知限制。
2. 確認本次是 frontend、API、Worker、dependency、DB、Artifact/HLS 中哪些層次。
3. 後端 API 行為、認證、schema/migration、Worker/service 或正式後端設定若要改動，
   先依 `AGENTS.md` 向使用者列出缺口、變更、影響與驗證方法，取得該項明確指示。
4. 在遠端先只讀盤點：OS、磁碟、服務、port、目前 unit、Nginx 完整生效設定、
   Python/SUMO 版本、DB migration 狀態與 queue 狀態。
5. 建立帶時間戳的 scoped backup。至少保存將被替換的 source/config/unit；DB 變更
   必須另做可還原的 PostgreSQL dump。不可把 `.env` 複製到專案 backup。
6. 若 Worker 正在處理 Job，不要在 stage 中途更換分析程式或強制重啟。先記錄
   queued/running Job，依任務需求等待、排空或由使用者決定處置。

建議只讀盤點命令：

```bash
lsb_release -ds
df -h /var /home
systemctl is-active ssas-api.service ssas-analysis-worker.service nginx.service
systemctl is-enabled ssas-api.service ssas-analysis-worker.service nginx.service
systemctl show -p ExecStart,User,Group,EnvironmentFiles ssas-api.service
systemctl show -p ExecStart,User,Group,EnvironmentFiles ssas-analysis-worker.service
ss -ltnp
nginx -T
/opt/ssas-api/.venv/bin/python --version
/home/eric/anaconda3/envs/earth/bin/python --version
sumo --version
```

`nginx -T` 可能顯示憑證路徑等非 secret 設定，但輸出仍只供管理檢查，不應整份貼入
公開紀錄。不得輸出 `/etc/ssas/*.env` 內容。

## 4. 本機驗證與 build

先在 canonical source 執行完整後端與分析驗證：

```bash
cd /var/www/ssas
./deploy/ssas-backend.sh --verify
```

它會檢查 API Python 3.12、`deploy/ssas-api-requirements.lock.txt` 與實際
`pip freeze` 完全一致、`pip check`、Python compilation、shell syntax、pytest、
SUMO/TraCI 與 analysis healthcheck。

前端有改動時：

```bash
cd /var/www/ssas/frontend
npm ci
npm run lint
npm run typecheck
npm run build
```

`npm run typecheck` 目前有交接文件記錄的 baseline JSX 問題；必須保留完整輸出，
不可停用或假稱通過。部署前記錄 `frontend/dist/index.html` 及其引用 bundle 的
SHA-256，部署後再比對遠端與公開 HTTP 回應。

## 5. 程式同步

先 dry-run，再進行不刪除的增量同步。以下是命令形狀，`REMOTE_HOST` 應在執行時換成
已核准主機；不要把密碼放在命令列。

```bash
rsync -a --dry-run --itemize-changes \
  --exclude='.env/' \
  --exclude='.git/' \
  --exclude='.codex/' \
  --exclude='.agents/' \
  --exclude='deploy/backups/' \
  --exclude='frontend/node_modules/' \
  --exclude='**/__pycache__/' \
  --exclude='*.pyc' \
  /var/www/ssas/ eric@REMOTE_HOST:/var/www/ssas/
```

核對 dry-run 清單後移除 `--dry-run`。標準 source sync 不使用 `--delete`，避免刪除
遠端 rollback 檔或尚未盤點的正式檔案。它也不得包含以下資料：

- `.env/` 或 `/etc/ssas`；
- `/home/eric/data`；
- `/var/lib/nginx/hls`；
- PostgreSQL data/dump；
- `frontend/node_modules`、cache、Codex/Git metadata 與 deployment backups。

同步後先比對關鍵 source、unit、lock file、`frontend/dist/index.html` 與 bundle
checksum，再操作服務。

## 6. API runtime 對齊

API 永遠使用 `/opt/ssas-api/.venv`，不使用 `earth`。若遠端 venv 不存在或 Python
minor version 不符，使用遠端核准的 Python 3.12 建立新 venv，從 lock file 安裝：

```bash
/opt/ssas-api/.venv/bin/python -m pip install \
  --requirement /var/www/ssas/deploy/ssas-api-requirements.lock.txt
```

不得直接覆蓋既有 venv。先建新目錄、完整驗證，再原子切換，並保留舊 venv 為帶日期
的 rollback。切換前後均執行：

```bash
/opt/ssas-api/.venv/bin/python -m pip check
diff -u \
  <(LC_ALL=C sort /var/www/ssas/deploy/ssas-api-requirements.lock.txt) \
  <(/opt/ssas-api/.venv/bin/python -m pip freeze | LC_ALL=C sort)
```

確認 versioned `deploy/ssas-api.service` 與 installed
`/etc/systemd/system/ssas-api.service` 一致，且 `ExecStart` 明確指向
`/opt/ssas-api/.venv/bin/uvicorn`。

## 7. Analysis runtime、SUMO 與共用檔

Worker 永遠使用 Conda `earth`。至少核對 Python、NumPy、OpenCV、PyTorch、
Ultralytics、FastAPI/Uvicorn/Psycopg，以及 healthcheck 實際 import 結果。套件有差異時，
先產生本機/遠端清單與差異，再按明確 dependency 變更處理；不要整個複製 Conda 目錄。

遠端必須有：

- SUMO 與 `sumo-tools`，版本符合已驗證的本機 runtime；
- `/usr/share/sumo/tools` 可供同一套 TraCI 匯入；
- `/home/eric/data/trans/car.png`；
- `/home/eric/data/trans/motorcycle.png`；
- 可寫的 `/home/eric/data/trans` 與 `/var/lib/nginx/hls`；
- `/etc/ssas/ssas-worker.env`，owner/mode 依 installed unit 與既有正式設定維持。

安裝 systemd unit 前先確認 queue。安裝時從 versioned source 複製、
`systemctl daemon-reload`、enable/restart，最後比對 unit checksum 與 ExecStart。不要在
未知 queue 狀態下直接 restart Worker。

## 8. Nginx、TLS 與 HLS

遠端正式站已有 TLS 與 HLS 設定。部署前以 `nginx -T` 找到真正生效的 server block，
確認：

- `/` 的 root 是 `/var/www/ssas/frontend/dist`；
- `/api/` proxy 到 `127.0.0.1:8000`；
- HTTPS `/hls/` 能讀取 `/var/lib/nginx/hls` 或代理到內部 streaming server；
- m3u8 與 TS MIME 分別正確；
- 既有憑證、domain 與 forwarding headers 保留。

`deploy/activate-integrated-layout.sh` 會替換固定 Nginx site/unit，適合其設定完全符合
目標主機時使用。遠端有額外 TLS/HLS server block 時，不可盲目執行；先把差異合併到
可版本化的遠端方案或只安裝此次需要的 unit/source。任何 Nginx 修改都必須：

1. 備份生效設定；
2. `nginx -t`；
3. 成功後才 `systemctl reload nginx`；
4. reload 後重新測首頁、API、playlist 與第一個 segment。

## 9. PostgreSQL、Artifact 與 HLS 資料同步

DB migration、restore 或資料替換是獨立且高風險的部署項目，必須有使用者對該次
後端/資料變更的明確指示。操作前建立 protected custom-format dump，停止會寫 DB 的
服務或採取已驗證的一致性策略，準備自動 rollback，並核對 schema、grants、migration、
row counts 與 API health。

DB 完成後，不可就此宣告部署完成。必須做 Artifact reconciliation：

1. 從 `_systeminfo` 取得權威 `root_path` 與 `trans_directory`。
2. 查出本次 Site/Project/Run 所需、`available=true` 且
   `storage_backend='local'` 的 `storage.artifact`。
3. 對每筆 `relative_path` 組成實體路徑，確認檔案存在。
4. 比對 `size_bytes` 與 `checksum_sha256`。
5. 確認 API service user 可以逐層 traverse 並讀取檔案。
6. 缺檔時只同步對應的 immutable payload 到 DB 已登記路徑；不要另建 Artifact row、
   覆寫其他版本或猜測檔名。

校正鳥瞰底圖、來源影片、thumbnail、報告、衍生 PNG/MP4/JSON/CSV 都在此檢查範圍。
共用車輛圖示雖不一定登記為 Artifact，也要列入資料根 preflight。

HLS 另以 Run 為單位同步完整目錄，不能只搬 `index.m3u8`。playlist 內的每個 segment
都必須存在，並比對本機/遠端相對檔案清單與 checksum。標準新 Run 路徑為：

```text
/var/lib/nginx/hls/<casename>/<run_id>/tracking/index.m3u8
/var/lib/nginx/hls/<casename>/<run_id>/aerial/index.m3u8
/var/lib/nginx/hls/<casename>/<run_id>/network/index.m3u8
```

舊 Run 可能由 Artifact `stream_path` 指向 legacy 路徑；必須以 DB/API 回傳為準，不可
只依新規則推測。

## 10. 依變更類型啟用

| 變更 | 必要動作 | 不需要的動作 |
| --- | --- | --- |
| Frontend source | lint/typecheck/build、同步 source+dist、HTTP bundle 驗證 | 不需 restart API/Worker |
| API source | backend verify、同步、restart API、health/OpenAPI/log 驗證 | 不需重啟 Worker，除非共用分析 code 受影響 |
| Analysis/Worker source | backend verify、queue 檢查、同步、restart Worker、health/log 驗證 | 不需 reload Nginx |
| systemd unit | backup/install、daemon-reload、restart 對應服務 | 不應重啟無關服務 |
| Nginx | backup、`nginx -t`、reload、public smoke tests | 不需 reboot 主機 |
| DB/schema/data | 明確授權、dump、migration/restore、grants與資料驗證 | 不代表 Artifact/HLS 已同步 |
| Artifact/HLS only | 精準同步、checksum/權限/HTTP 驗證 | 不需改程式、DB 或重啟服務 |

服務操作後檢查 `ActiveState`、`SubState`、`ExecMainStatus`、`NRestarts`、最近 journal，
並確認實際 process command line 使用正確 runtime。

## 10.1 報告產生器專用部署

只更新分析報告版型或資料彙整邏輯時，遠端正式執行所需的程式檔限於：

- `/var/www/ssas/aerialdata/report_artifacts.py`
- `/var/www/ssas/aerialdata/report_template_20260908.py`

`tests/test_report_artifacts.py` 是本機驗證檔，不是遠端正式執行依賴；除非本次另有
測試環境對齊需求，否則不需同步。同步前後均應比對兩個正式程式的 SHA-256。若遠端
已與 canonical local 完全一致，不要為了形式再次覆蓋檔案。

只同步 Python 檔不會更新已存在的報告。程式確認後，必須針對指定 Run 重新執行正式
`report_artifacts` stage，讓同一次流程完成下列工作：

1. 重新讀取遠端 PostgreSQL 的 Site、Project、影片、交通、衝突與八項替代安全指標；
2. 產生 `report-data.json`、HTML、DOCX、PDF、封面與圖表；
3. 以 `Pipeline.report()` 相同的 transaction 與 `_register_artifact()` 邏輯登錄
   `storage.artifact`；
4. 建立新的 `core.run_stage` attempt，保留先前成功或失敗 attempt 供稽核。

不可只在 shell 直接執行 `report_artifacts.py` 後便宣告完成；該 CLI 只產生檔案，
不負責把整組報告 Artifact 登錄到 PostgreSQL。若已有成功的 report stage 而本次需要
強制重跑，不得刪除、改寫或把舊 attempt 改回 pending；應建立新 attempt，並重用正式
report stage 的完整產生與登錄邏輯。

執行前先確認 `core.analysis_job` 沒有 queued/running Job，避免分析進行中更換報告
程式。遠端 DB 認證只從 `/etc/ssas/ssas-worker.env` 或既有 Worker process environment
取得，不得把密碼寫在命令列、暫存腳本、文件或輸出。SSH 正式帳號目前是 `eric`；
SSH 與 sudo 密碼不記錄在本文件。

遠端 Ubuntu 22.04 的 LibreOffice 7.3 可能因報告程式指定 `SAL_USE_VCLPLUGIN=gen`
而在無 X display 時失敗。不要因此直接安裝 Xvfb、升級 LibreOffice 或修改正式服務。
可先用 task-scoped `/tmp` wrapper，在單次報告子程序中將 VCL plugin 切換為 `svp`
並呼叫 `/usr/bin/libreoffice`；完成後刪除 wrapper 與相關暫存目錄。失敗 attempt 必須
保留，後續成功重試建立新的 attempt。

報告完成後至少驗證：

- 最新 report stage 為 `succeeded`，`quality_summary.registered_files` 符合預期；
- HTML、DOCX、PDF、JSON 與所有圖片均已登錄且 `available=true`；
- 每個 Artifact 的 `size_bytes`、SHA-256 與實體 payload 完全相符；
- DOCX 是完整 OOXML ZIP，PDF header、Letter page size 與頁數有效；
- `.document-qa/page-*.png` 頁數與 PDF 一致，並逐頁檢查空白頁、裁切、重疊、破表、
  缺字、頁首頁尾與分頁；
- v2 八指標報告有 `safety-metric-distributions.png`，且淘汰的
  `ttc-distribution.png` 不存在；
- `AnalysisReport.jsx` 已支援 `analysis_report_html` Artifact iframe 預覽。

遠端 LibreOffice 版本與字型度量可能使頁數不同。2026-09-11 的相同 v2 HTML 在本機
新版 LibreOffice 為 20 頁，在 remote LibreOffice 7.3 為 21 頁；remote 第 21 頁是
完整參考資料頁而非空白頁，21 頁均通過視覺檢查。不得只以固定頁數判定成功，亦不得
忽略與核准版型的頁數差異；必須同時記錄 runtime 差異與逐頁檢查結果。

若遠端 `frontend/src/components/sites/project/AnalysisReport.jsx` 已會選取最新
`analysis_report_html`，報告更新不需同步前端、不需 `npm run build`，也不需重啟
Nginx、API 或 Worker。只有遠端仍是舊版 React 報告、尚未支援 HTML Artifact 預覽時，
才另按 frontend 部署流程同步 source、lint/typecheck/build 並驗證正式 bundle。

## 11. 最終驗收

最低驗收清單：

```bash
/var/www/ssas/deploy/ssas-backend.sh --verify
systemctl is-active ssas-api.service ssas-analysis-worker.service nginx.service
systemctl is-enabled ssas-api.service ssas-analysis-worker.service nginx.service
curl --fail http://127.0.0.1:8000/api/health
curl --fail https://carboom.tw/api/health
curl --fail https://carboom.tw/
```

另外依本次範圍完成：

- 前端：公開 `index.html` 引用預期 bundle，bundle HTTP 200 且 checksum 正確。
- API：live OpenAPI 有預期 route，登入/授權行為正常，journal 無新 exception。
- Worker：queue claim、stage 狀態與 log 正常；不得用長分析只做一般 smoke test。
- Artifact：使用登入後 UI 或授權 API 實際載入圖片、影片、報告；檔案 checksum 匹配。
- HLS：公開 playlist HTTP 200、首段與抽樣 segment HTTP 200，MIME 正確，播放器能播放。
- DB：schema、grants、row counts、immutable version 與 audit query 全部符合預期。
- UI：至少實際檢查 Site、Project result、軌跡鳥瞰圖、安全衝突鳥瞰圖與下載項目。

若無可用的已登入瀏覽器，必須在交接中明確標記 UI 點擊尚未驗證，不能用 health 200
代替視覺驗收。

## 12. Rollback 與收工

- 保留每次部署前的 scoped source/config/unit backup，文件中寫明位置。
- DB 操作保留 protected dump，並在變更前驗證 restore 方案。
- 前端回復時回復 `frontend/dist/index.html` 與它引用的完整資產集合，不能只換單一 JS。
- API/Worker 回復時同時考慮 source、unit、dependency runtime 與 migration 相容性。
- HLS/Artifact 是 immutable payload；錯誤同步應回復正確版本，不可覆寫 DB 中其他版本。
- 完成後刪除本次在 `/tmp` 建立的暫存檔，保留正式 backup。
- 每次 material implementation/deployment 後更新 `docs/CODEX_HANDOFF.md`，記錄範圍、
  checksum/版本、驗證、未驗收項目與 rollback 位置。

## 13. 最容易漏掉的檢查

1. 本機與遠端 API 都是 `/opt/ssas-api/.venv`；只有 Worker 使用 `earth`。
2. source sync 排除 `.env`，但遠端 `/etc/ssas` 必須已存在且權限正確。
3. PostgreSQL row 不等於 Artifact payload 已存在。
4. HLS 目錄不在 `/var/www/ssas`，而在 `/var/lib/nginx/hls`。
5. HLS 必須同步 playlist 加所有 segments。
6. `car.png`、`motorcycle.png` 位於 `/home/eric/data/trans`，不是 source tree。
7. HTTPS player 使用同源 `/hls/`；不要寫死 HTTPS port 8088。
8. 遠端 TLS/HLS Nginx 設定不能被通用 HTTP site file 意外覆蓋。
9. frontend source 修改後必須 build；只同步 `src/` 不會改變正式頁面。
10. backend source 修改後必須重啟正確服務；只同步 `.py` 不會更新既有 process。
