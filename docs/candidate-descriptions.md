# 候選事件計算說明

## 資料庫

每筆候選事件的短篇繁體中文說明保存在：

```text
analysis.conflict_event.calculation_description
```

型別為 `text`。內容由 `candidate_descriptions.py` 根據版本化計算結果產生，
不使用 AI。指標值本身不會因為產生說明而改變。

每段說明包含 TTC 候選分級、TTC 公式輸入、TTC/SGAP/TGAP/DRAC/MDRAC/BR、
PET/PPET 適用狀態、1 m conflict-point 幾何結果、人工 QA 狀態與最終有效性。
沒有適用值的指標會直接寫明「對本事件不適用」或「沒有可用數值」。

## API

下列端點的每個事件都會回傳 `calculation_description`：

```text
GET /api/runs/{run_id}/conflicts
GET /api/runs/{run_id}/conflicts/{event_id}
```

人工 QA 更新回應也會回傳已同步的說明：

```text
PATCH /api/runs/{run_id}/conflicts/{event_id}/qa
```

人工排除只改寫說明中的 QA 句子與最終結論，不重算八個安全替代指標。
正常安全指標流程在 BR 完成並通過稽核後，自動執行說明產生器。

## 前臺顯示

前臺直接將 `calculation_description` 放入唯讀 multiline form：

```tsx
<textarea
  value={event.calculation_description ?? ""}
  rows={9}
  readOnly
/>
```

保留資料庫中的換行，不在前臺重新計算、分級或組合句子。
