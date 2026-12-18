# SSAS／SUMO 安全指標交叉驗證 API 契約 v1

日期：2026-12-18。狀態：**契約草案，尚未實作或部署。**

本文件保存本次對話提出的契約，作為後續交接來源。SUMO 實際計算介面與 TTC／PET 定義相容性須完成核對，不能將本契約視為能力已驗證。
既有自由模擬見 [SUMO 現況模擬契約](sumo-simulation-api.md)；本功能與其分開保存。

## 1. 計算範圍

- 後臺 worker 執行，前臺只建立工作、查進度、播放及查看差異。
- 輸入為指定 Run 的 SSAS 觀測軌跡。
- SUMO 必須按觀測物理時間重播逐車位置、方向及車體尺寸；不得以自由模擬軌跡代替。
- 不修改原始軌跡、現有 TTC／PET 或分析結果。
- 現有自由模擬實驗與本驗證分開保存。

## 2. 前置條件

後臺先驗證：

- 車號、物理時間、座標系、車體參考點及尺寸一致。
- 重播沒有擅自延後進入、吸附直線車道或以模型速度取代觀測速度。
- TTC／PET 定義、事件範圍、缺口處理、插值、閾值及時間精度一致。
- SUMO 版本與實際計算介面支持所選指標。

規則、容許誤差由核定設定提供，無內建預設。不得為通過比較而調整 SSAS 算法。

## 3. 端點

| 方法 | 路徑 | 用途 |
| --- | --- | --- |
| GET | `/api/runs/{run_id}/safety-verification-capabilities` | 可驗指標、規則版本、限制及來源憑證 |
| POST | `/api/runs/{run_id}/safety-verifications` | 建立驗證 |
| GET | `/api/runs/{run_id}/safety-verifications` | 實驗紀錄，游標分頁 |
| GET | `/api/safety-verifications/{id}` | 狀態、進度、錯誤及參數快照 |
| POST | `/api/safety-verifications/{id}/cancel` | 取消 |
| GET | `/api/safety-verifications/{id}/summary` | 重播一致性與指標比較摘要 |
| GET | `/api/safety-verifications/{id}/events` | 逐事件比較，游標分頁 |
| GET | `/api/safety-verifications/{id}/events/{event_id}` | 事件明細與回放時間 |
| GET | `/api/safety-verifications/{id}/artifacts` | HLS、比較報告及診斷檔案 |

沿用現有 session、Run 權限及封存限制。

## 4. 建立請求

Header：`Idempotency-Key: <UUID>`

```json
{
  "source_token": "<capabilities 回傳值>",
  "metrics": ["TTC", "PET"],
  "policy_version": "<核定規則版本>"
}
```

回應 `202`。欄位如下；輪詢間隔由服務設定提供，不設定契約預設值。

| 欄位 | 型別／內容 |
| --- | --- |
| verification_id | UUID |
| status | queued |
| phase | validating |
| poll_after_ms | 正整數，來自服務設定 |

相同 key、相同請求返回同一工作；相同 key、不同請求回 `409`。

## 5. 工作狀態

```text
status：
queued → running → succeeded / failed
queued / running → cancelling → cancelled

phase：
validating → replaying → checking_replay
→ calculating → comparing → rendering → completed
```

- `succeeded` 表示計算完成，不代表結果一致。
- 重播一致性未通過：工作 `failed`，保存診斷，不發布指標一致性結論。
- 來源版本在執行前改變：`409 source_changed`。
- 所選指標或定義不受支持：`422 metric_definition_unsupported`。

## 6. 摘要結果

```text
source：
  run_id、觀測資料簽章、校正版本、尺寸來源、SSAS 指標版本

engines：
  SSAS 版本、SUMO 版本、實際計算介面、規則與參數快照

replay_check：
  passed
  時間／位置／方向最大誤差
  車號與樣本對應數
  缺失／新增／排除樣本數及原因

metrics.TTC / metrics.PET：
  verdict：consistent / different / insufficient_data
  SSAS 事件數、SUMO 事件數
  配對數、僅 SSAS 數、僅 SUMO 數、不可比較數
  差值平均、絕對差平均、最大絕對差、超差事件數
```

無有效樣本時，統計值為 `null`，不得填 `0`。

## 7. 逐事件結果

```text
event_id
metric
vehicle_ids
ssas_event_id
sumo_event_id
ssas_time_s / sumo_time_s
ssas_value_s / sumo_value_s
delta_s                    # SUMO − SSAS
absolute_delta_s
within_tolerance
match_status               # matched / ssas_only / sumo_only / incomparable
reasons
playback_start_s / playback_end_s
```

事件按車輛組合、指標、物理時間與衝突位置配對；規則及容差必須版本化，不以資料列順序配對。

## 8. 回放與前臺

- 後臺產生 SSAS／SUMO 對照 HLS，使用同一物理時間軸。
- 回傳 `stream_path` 及影片時間與物理時間的映射。
- 缺資料處明確標示，不以停留畫面假裝持續有觀測。
- 前臺顯示：實驗紀錄、執行狀態、比較摘要、事件表、事件回放。
- 前臺不計算 TTC／PET，不下載全量軌跡進行比較。

## 9. 驗收

- 相同輸入與版本重跑，數值及事件配對結果可重現。
- 人工可計算案例涵蓋追撞、交叉、無衝突、缺口及截斷。
- 分別驗證 TTC／PET 的公式與定義。
- 注入時間偏移、位置偏移及漏車，重播檢查必須攔截。
- 檢查雙方獨有事件，不能只比較成功配對的事件。
- 驗證前後，原始軌跡與現有安全指標不變。
- 自動驗收僅在隔離環境建立工作。
