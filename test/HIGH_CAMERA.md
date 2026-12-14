# 高位固定相機離線實驗

使用原始影片與既有四角，不需要資料庫、正式服務或民生南路快取。
2026-12-14 測試選用 songshan13.mp4 第 160–279 幀（從 0 起算）。
媒體為 1920×1080、3.75 FPS，共取 120 幀。32 秒是播放時間。
四角來自 [songshan13.json](../aerialdata/jsons/songshan13.json)，右下 x 等於影像寬度，
畫遮罩時使用最右像素 1919。原設定未改。

## 重現

從專案根目錄執行。已有快取時跳過推論，直接重放即可。
推論只建立 test/ 下的新目錄。若需另做實驗，請明列影片、四角、幀區間和新輸出位置。

```bash
PY=/home/eric/anaconda3/envs/earth/bin/python
RUN=test/results/high-camera/candidates
"$PY" -s -B test/high_camera_detect.py --video /home/eric/data/videos/songshan13.mp4 \
  --roi aerialdata/jsons/songshan13.json --config test/high_camera_trial.json \
  --start 160 --count 120 --output "$RUN"
"$PY" -s -B test/run_high_camera.py --run "$RUN" --config test/high_camera_trial.json \
  --review test/high_camera_songshan13_points.json --render triple_weak
"$PY" -s -B test/check_high_camera.py -v
```

重放會更新 tracks.csv、summary.json、tracking-config.json 和指定模式的影片。
其他影片或幀區間請省略 --review 或提供同一影片雜湊和區間內的標記。
run.json 保留來源與模型雜湊、推論設定、各視圖範圍及計時。detections.jsonl 是逐幀原始框。
每次重放只更新指定影片，其餘影片可能對應先前參數。CSV 的空 ID 表示未保留的候選。
上層 test/results/high-camera/ 另有初次 0.10 推論記錄，未用於下表。

## 方法和結果

YOLO26m 同幀比較 640 全圖、原尺寸全圖（步幅對齊至 1088×1920）和道路外接矩形
四邊各留 64 像素後裁至影像內，再把長邊放大到 2240（約 1.95 倍）。
原尺寸為正式程式採用的尺寸策略。以下比較使用同一實驗追蹤器，未執行正式管線。
各視圖暖機後 120 幀推論分別約 0.75、1.75、4.38 秒，未計解碼、追蹤、渲染。
多尺度合併時僅對兩輪車追加其他視圖，還原座標後依原框底部中心篩選道路範圍，再做同組去重。
以近期位移中位數預測下一個底部中心，執行一對一配對。連續跨類重框優先保留長軌。
低分模式容許 0.03 至未滿 0.10 的兩輪車框接續既有候選，不能單獨起軌。
至少 6 筆實測且有 1 筆達 0.25 或 3 筆達 0.10 才保留。無插值。
所有參數見 [實驗設定](high_camera_trial.json)。

| 模式 | 道路內 47 點命中 | 有 ID |
| --- | ---: | ---: |
| small | 15 | 13 |
| native | 25 | 23 |
| zoom | 18 | 16 |
| combined（原尺寸＋放大） | 29 | 28 |
| native_weak | 43 | 39 |
| combined_weak | 45 | 42 |
| triple_weak（再加 640） | 45 | 43 |

[人工抽查](high_camera_songshan13_points.json)含雙向 11 輛機車 50 點。
每點落在任一機車框內算命中，該框有保留 ID 才算有 ID。out_black 的第 184、192、200 幀
標記及偵測底部中心超出道路右界，保留於明細，表中排除。抽查同時用於開發，無獨立測試集。
三尺度低分模式下各車有 ID 的抽查點各自維持單一 ID，並排車分為 33 和 38。
第 196 幀 green_helmet、第 214 幀 pair_left 漏檢。第 196 幀 lead_right 和第 220 幀
pair_left 有低分框未建軌。第 216–221 幀 ID 35 把地面標線誤當汽車。
尚未逐幀驗證錯接、重複、漏檢和誤報。點命中無法衡量全片召回率、精確率或 IDF1。
