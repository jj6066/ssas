# SUMO 現況實驗後臺

依 [v1 契約](sumo-simulation-api.md) 第 1 至 11 節。2026-12-17 已在 wenzao1 註冊新端點。沒有變更前臺、原始匯出、車輛跟蹤或安全指標。

## 組件與設定

- [060](../migrations/060_sumo_simulation.sql) 增設 simulation schema。experiment 同時保存工作狀態、參數快照與冪等鍵。source_check 是背景檢查結果，runtime 為 worker 心跳，vehicle 為逐車摘要，file 連結 storage.artifact。封存觸發器取消待執行或執行中的實驗。
- wenzao1 使用[獨立使用者服務](../deploy/ssas-sumo-worker.user.service)，eric 的 systemd linger 已啟用。以 systemctl --user status ssas-sumo-worker 檢查。正式 [sumo-policy.json](../deploy/sumo-policy.json) 已核定。API 以 SSAS_SUMO_POLICY 優先，未指定時按專案相對位置讀取 deploy/sumo-policy.json。若兩者皆無便不註冊新路由。worker 單元明確指定同一設定檔。測試檔 [sumo_policy.fixture.json](../tests/sumo_policy.fixture.json) 僅供隔離驗收。公用範圍、配額與缺口政策見 capabilities。內部參數 lease_s、heartbeat_s、cpu_s、memory_bytes、max_input_bytes、issue_limit 分別為租約、輪詢心跳、子程序 CPU 秒、位址空間、輸入包容量、車號範例數。
- API 使用現有 session。來源憑證與游標採不同用途簽章，綁定使用者與查詢。相同 key 重送須帶原請求，包含原 token。新實驗使用新 key。
- 目前 worker 若沒有直接提供 DSN，依 SSAS_SUMO_API_UNIT 定位同帳號、同 backend 工作目錄的 API 主程序，啟動時在記憶體讀取既有資料庫設定。未寫入密碼。API 尚未啟動時由 systemd 在租約間隔後重新啟動服務。設定更新時先停止接單並確認無工作，再重啟使用者服務與滾動重載 API。停用時要移除 API 的政策檔及設定，保留備份。不要同時啟用兩份 worker 單元。
- 以下是[系統級服務](../deploy/ssas-sumo-worker.service)替代部署方式。先核對執行帳號、原生 SUMO、prlimit、資料庫權限、磁碟容量與 _systeminfo。備份後套用 060，依現有 API 帳號和群組、核定政策檔及 _systeminfo 的實際 trans 絕對路徑展開 worker 範本。若採系統級服務，API 和 worker 必須用同一份設定。啟動 worker，確認來源預檢與心跳後才啟用 API。環境變數變更需要 systemd 重新載入設定並重啟 API。既有影片分析 worker 不需要改動。
- 若要停用，先停止新建並待活動實驗結束，移除 API 的 SSAS_SUMO_POLICY 及預設位置政策檔後重啟 API，停用獨立 worker。保留歷史實驗、資料表與檔案，勿直接刪除資料列或解除封存保護。

## 來源及回放

背景檢查驗證註冊包與來源快照，API 核對選定 Run 的觀測簽章和檔案版本。首次檢查前顯示 source_not_ready。舊版全零初速或缺估計初速標記會回 source_export_needs_refresh。無完整物理時間、車體姿態或 FCD 對應的包不能模擬。GET 與建立實驗都不會重產包。

執行只讀取選定需求與 net.xml，不載入包內設定檔。輸入以本次分析校正四角對應的鳥瞰矩形為比較範圍，寬高分別為網格欄列數減一乘網格公尺數。所有時間均為來源物理秒。啟動參數見 experiment.parameters，實際步長由 summary 前兩步讀取。單步不足時為 null。

每次實驗存於 Run 下的 simulations／實驗 UUID。工作在同檔案系統暫存，發布前鎖定專案與實驗。只開放已成功且驗權通過的模擬 FCD、tripinfo、comparison JSON。SQLite 索引供時間及逐車查詢，保留原始模擬 FCD、輸入觀測和需求。舊 Run 檔案清單排除模擬。永久刪除沿用原 Run 目錄盤點及檔案清理。

沒有完整進出觀測時，三項旅行時間統計的 n 為 0，平均與分位數為 null。請顯示 comparison_reasons。配對位置或速度不能推論辨識準確率。

## 驗證

在專案根目錄使用 earth Python。正式分支只讀取指定 Run 的能力與清單，需使用已核定設定與具權限的會員。測試帳號只在本機 TestClient 生效。

```bash
python tests/api_sumo_simulations.py --user "$USER_NAME" --sitename "$SITE_NAME" --run-id "$RUN_ID"
python tests/api_sumo_simulations.py --user "$USER_NAME" --sitename "$SITE_NAME" --run-id "$RUN_ID" --isolated
python -m pytest -q tests/test_sumo_simulation.py
PYTHONPATH=tests:backend python test/sumo_api/daemon.py "$WORKER_PYTHON"
PYTHONPATH=tests:backend python test/sumo_api/large.py --run-id "$RUN_ID"
```

--isolated 僅複製 schema，建立一次性資料庫和合成輸入。large.py 唯讀複製指定來源到隔離環境後才送 POST。daemon.py 驗證獨立 worker 啟動、心跳、來源預檢與領取工作。不得對正式庫自動送出模擬。
