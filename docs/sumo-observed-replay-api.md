# SUMO 觀測軌跡重播 API

2026-12-18。新增既有 SUMO API 的 `observed_replay` 模式；與 `routes`／`flows` 自由模擬分開建立紀錄。SSAS 原分析 worker、原始觀測與 TTC／PET 算法均不修改。[安全交叉驗證契約](sumo-safety-verification-api.md)的獨立端點、事件比較及 HLS 尚未實作。

## 建立與查詢

沿用 [SUMO API](sumo-simulation-api.md) 的 session、Run 權限、冪等鍵、背景工作、取消、封存限制及結果查詢。GET `/api/runs/{run_id}/sumo-capabilities` 的每個 `source_options` 新增 `replay`：包含 ready、blockers、source_token、source_snapshot；可用時 modes 包含 observed_replay。建立請求必須用 **replay.source_token**。

POST `/api/runs/{run_id}/sumo-simulations`，Header `Idempotency-Key: <UUID>`：

```json
{
  "source_artifact_id": "<所選來源 UUID>",
  "source_token": "<replay.source_token>",
  "mode": "observed_replay",
  "seed": 42,
  "step_length_s": 0.001,
  "drain_time_s": 0.0,
  "replay": {
    "interpolation": "linear_consecutive_frames",
    "max_gap_s": 0.5,
    "endpoint_policy": "inside_observed_interval",
    "missing_speed_policy": "preserve_null",
    "assessment": "measurements_only"
  }
}
```

上述數字僅為本輪隔離實驗的明示請求，**不是新增預設或核定容差**。seed 沿用既有政策；step 必須為正整數毫秒且不超過既有服務上限；drain 必須為零；max_gap_s 必須由呼叫方明示正值。所有 replay 欄位必填，不接受一致性評定。回應及輪詢沿用現有 simulation_id 和 links。

## 重播與差異語義

- 輸入沿用 Run 有效觀測查詢（class 非空、flag 非負），以車號及物理時間排序。保留完整連續軌跡折線，逐步控制位置，不將路網兩點直線當作觀測軌跡。
- 座標為 canonical center，方向為 safety_heading_rad；從此 Run 已登錄 TTC summary 的版本化車種尺寸快照取得長寬。轉換為 SUMO 車頭參考點及導航角，經 libsumo.moveToXY 執行，再讀引擎實際狀態量測。
- 只在相鄰幀且間隔不超過請求 max_gap_s 的觀測之間插值；缺口移除車輛，重新出現沿用原 ID、另建 segment。方向以最短角差插值。
- 不提前外推、不延後補尾。觀測端點不在引擎時間網格時，起點取區間內第一步，終點取區間內最後一步；無法配對的原始觀測逐筆列原因。無網格樣本的短片段不偽造重播。
- 空速度不填零、不以模型值當觀測值；native_speed_mps 僅供診斷，對外 speed_mps 保留 null。關閉自由車流速度／換道控制對受控位置的干擾。
- 物理時間不平移，播放映射 origin_shift_s=0、playback_rate=1。引擎步後時鐘另存 clock_after_step_s，狀態時間使用該步起點，已與原生 FCD 核對。
- comparison 提供 measurements_only、每步位置／時間／方向／尺寸誤差、原觀測時間上的位置比較、配對數和未配對原因；無樣本統計為 null。不提供 passed、consistent 或容差內判定。
- succeeded 只代表工作完成。車號集合不符或來源改變會失敗；來源包含觀測、校正、匯出包及尺寸版本，發布前再次檢查。失敗／取消的私有診斷保留於該實驗目錄，不發布比較結果。
- `simulated.fcd.xml` 是明示來源為 libsumo getters 的稀疏回讀檔，保留原觀測時間兩側的引擎步；不是 SUMO 原生全步 FCD。每一步仍量測並累計誤差。tripinfo 為觀測區間摘要，arrived 搭配 completion_reason=observation_interval_ended，不代表行駛到自由路線終點。
- TTC／PET 標示不可用，metrics 為空；定義差異見[原始差異清單及容差建議](sumo-replay-audit-20261218.md)。不能據此判定 SSAS 算錯。

## 驗證及限制

指定案例 `2026-03-25_1.mp4`、Run `62ff8bdd-ef84-4875-88ab-2723c7ff9077`：唯讀複製到隔離庫，HTTP 建立工作後由 SUMO worker 執行。51,490 筆有效觀測、368 輛全部有重播紀錄；102,185 筆保留引擎樣本，742 筆觀測未配對。工作與結果查詢共約 14.10 秒；不代表所有案例的效能保證。

| 車號 | 舊自由模擬位置 RMSE | 新重播位置 RMSE | 新進入時間差 | 配對／觀測筆數 |
|---|---:|---:|---:|---:|
| 117 | 4.7222 m | 0.000203945 m | +0.000696 s | 174／176 |
| 118 | 31.1094 m | 0.000333980 m | +0.000648 s | 96／98 |

各有兩筆端點未配對；新重播最大位置差分別 0.000647705、0.001271450 m。舊比較取樣範圍不同，完整覆蓋資訊見原差異報告。這些是受控回讀／離散插值誤差，不是地面真值精度。容差仍待核定。

證據：`test/sumo_replay_api/case/`、`first.log`、`api-runtime.log`、`native-audit.log`、`free-regression.log`。可重跑程式（自動寫入限隔離環境）：

```bash
python tests/api_sumo_replays.py --user "$USER_NAME" --sitename "$SITE_NAME" --run-id "$RUN_ID" --isolated
python tests/api_sumo_replay_case.py --user "$USER_NAME" --sitename "$SITE_NAME" --run-id "$RUN_ID" --step-s 0.001 --output test/sumo_replay_api/case
PYTHONPATH=backend python -m pytest -q tests/test_sumo_simulation.py
```

目前仍要求既有 SUMO 匯出包通過來源驗證，包含其初速資料要求；尚非完全獨立於匯出包的重播入口。引擎採系統 SUMO／libsumo，未另裝 pip 引擎。前臺未改，原按鈕仍提交既有自由模式；需另行授權前臺接入新模式才能從頁面建立重播。沒有自動修改或重跑既有正式實驗。

## 部署記錄

2026-12-18 20:25 wenzao1：僅重啟使用者級SUMO worker並滾動重載API；正式OpenAPI、健康端點、匿名401及程序內成員能力查詢已驗證。SSAS分析／校正worker PID不變，無正式新工作。備份 `deploy/backups/sumo-observed-replay-20261218-202448/`。隔離原生測試曾產生 emergency braking 警告；位置／時間回讀核對仍完成，該引擎模型警告不作觀測加速度或安全結論。
