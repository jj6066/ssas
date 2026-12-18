# 指定Run的SUMO受控重播量測

只讀正式來源、僅寫此test目錄；沒有API建立工作、發布或正式算法修改。結果是差異報告，無容差判定。
完整說明與待核定容差：[報告](../../docs/sumo-replay-audit-20261218.md)。

從 `/var/www/ssas` 執行（所有case及實驗控制值明列）：

```bash
/home/eric/anaconda3/envs/earth/bin/python test/sumo_replay_audit/audit.py \
  --run-id 62ff8bdd-ef84-4875-88ab-2723c7ff9077 \
  --simulation-id 973c0e25-9f25-4c2c-9653-8ab2db6c6f29 \
  --vehicle-ids 117 118 --output test/sumo_replay_audit/current \
  --sumo-home /usr/share/sumo --sumo-binary /usr/bin/sumo --step-s 0.001 \
  --speed-mode 96 --lane-change-mode 0 --keep-route 2 \
  --interpolation linear-consecutive-frames \
  > test/sumo_replay_audit/run.log 2>&1

/home/eric/anaconda3/envs/earth/bin/python test/sumo_replay_audit/analyze.py \
  --directory test/sumo_replay_audit/current \
  --inject-position-m 0.5 --inject-time-s 0.01 --omit-id 118 \
  > test/sumo_replay_audit/analysis.log
```

`audit.py`讀取本機API的既有DB設定而不輸出秘密；所有資料庫交易均READ ONLY。
libsumo直接執行原生引擎，實際版本在summary中。`--sumo-binary`是SUMO options入口名，實際載入引擎為指定SUMO_HOME的libsumo，並非另外啟動CLI子程序。

`current/source.json`保留原始選定樣本、原自由模擬FCD與參數。`replay-a/b.json`保存每一引擎tick讀回值；`.fcd.xml`為原生引擎獨立輸出。
`paired-*.json`保留原幀號與前後引擎tick，兩車各2個端點明列未配對原因。
`differences.json`保存原自由模擬重算值、相同配對集合的受控重播誤差、幾何偏離、插值誤差上界與離線注入量測。
`source-protection.json`保存前後DB／檔案雜湊；`comparison.png`為可分享圖。

原型只在連續幀之間插值。實際來源沒有缺幀，本輪不宣稱缺口重入已驗收。空速度不補值，不執行TTC／PET；警告原樣保留。
