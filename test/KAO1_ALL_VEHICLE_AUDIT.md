# kao1 全車追蹤檢查 — 2026-12-10

結論：目前不能完整追蹤每輛車。全片處理完成不代表身分追蹤成功。
本次重用 `results/kao1-tarj-iou-20261210` 的全部 611 幀偵測與 ID，
未重新推論、修改門檻、合併 ID 或變更正式 SSAS。

## 全量資料檢查

| 項目 | 結果 |
| --- | ---: |
| 車輛逐幀偵測（既有分類 2/3/5/7） | 20,793 |
| 未取得原始 OC-SORT ID | 4,133 |
| 未取得最終軌跡 ID | 4,672（22.47%） |
| 最終 ID 數 | 210 |
| ID 起迄範圍內存在缺測 | 114 |
| 缺測區間 | 236 |
| 各 ID 內缺測幀次合計 | 696 |

以上均不是實體車數或召回率。未偵測的車輛不在分母；缺測可能含遮擋，
沒有缺測也可能換車。person 框不當成機車框，不能據此估算機車總數。

## 已目視確認的錯接

`V10 / OC18` 在第 0 幀框住紫衣騎士及綠衣乘客的機車；
第 18 幀（1.8 秒）已框住後方淺藍衣騎士的另一機車，第 53 幀仍跟著後者。
同一原始 ID 已換接，不能將這條線當作同一車輛的完整軌跡。

[原片全景對照](/home/eric/kao1-all-vehicle-audit-20261210/v10-identity-evidence.jpg)。
這是確定反例，足以否定「全部成功」；本輪尚未逐車逐幀建立完整人工真值。

## 交付與驗證

產出已移至 `/home/eric/kao1-all-vehicle-audit-20261210`；原 test/results 產出目錄已移除。
後續輸出必須在來源樹外，使用者指定放在 `/home/eric`。

- [全片軌跡影片](/home/eric/kao1-all-vehicle-audit-20261210/review.mp4)：
  綠框為既有最終 ID，黃框為未取得最終 ID 的車輛偵測。
  保留歷史觀測軌跡，但缺測區間不畫連線；線條也可能包含原有錯接。
- [統計](/home/eric/kao1-all-vehicle-audit-20261210/summary.json)、
  [逐 ID 資料](/home/eric/kao1-all-vehicle-audit-20261210/tracks.json)、
  [缺測區間](/home/eric/kao1-all-vehicle-audit-20261210/gaps.json)。
- 同目錄 `tracks-001.jpg` 到 `tracks-027.jpg` 涵蓋全部 210 個 ID，
  依缺測幀數排序；每列依序為首／中／末觀測及最大缺測區間前／後。
  對照表已全部產生，本輪目視檢查首張及 V10 全景，非全數身分驗收。
- 影片 H.264/yuv420p、611 幀、61.1 秒，FFmpeg 全片解碼通過。
  輸入 33,736 筆全部偵測、210 個 ID、236 段／696 幀次缺測及27張圖交叉核對通過。

重現（輸出目錄必須不存在）：

```bash
/home/eric/anaconda3/envs/earth/bin/python -s test/audit_vehicle_tracks.py \
  --result test/results/kao1-tarj-iou-20261210 \
  --output /home/eric/kao1-all-vehicle-audit-new \
  --vehicle-classes 2 3 5 7 --sheet-rows 8
```

下一步先定位 OC18 首次錯配的偵測與關聯過程，再決定實驗修正方式。
調整關聯演算法或門檻須另取得方向；不直接重跑正式資料。
