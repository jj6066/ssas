# PostgreSQL 與 SUMO 匯出一致性驗證

2026-12-17，以 PostgreSQL REPEATABLE READ / READ ONLY 交易直接查詢 tracking.carlist。
對象為使用者先前提供的 `/home/eric/Downloads/sumo-export (9).zip`，
專案 songshan14-423a49d0，Run e6a4ae81-a6ab-4159-ae37-fe7eca8930d7。
沒有重新匯出、修改正式程式、資料庫、服務或原 ZIP。

## 結果

- 資料庫此 Run 98,313 筆；其中 flag<0 共33,107筆，被現行匯出條件排除。
- 符合 flag>=0 AND classid IS NOT NULL 的65,206筆、886個車輛ID，與 source-observations.json 所有11個欄位逐筆完全一致。
- 以 flag/frameid 配對無重複、漏筆或多筆；物理時間也逐筆相同。
- observed.fcd.xml 的車輛ID與時間集合完全一致，共65,206筆。
- 依SUMO前保險桿中心、Y軸翻轉及netOffset逆轉回DB車體中心，最大位置誤差7.993605777301127e-15 m。
- 車種、方向角、非空速度、非空加速度一致；速度缺值在DB及FCD均為5,316筆，沒有補成0。
- 校正網格與manifest一致；包內19項manifest雜湊吻合。
- routes與flows各886輛，ID、車種、需求起始時間與每車首筆觀測一致。

## 發現與界線

1. routes/flows的departSpeed全部是0。DB全部886輛首筆speed_mps均為NULL；0是匯出器設定，不是實測速度。因此此項不能判為實測初速一致。
2. 這裡驗證需求設定時間，未驗證SUMO實際插入時間；壅塞可能使插入延後。
3. flag<0排除符合現有匯出規則，並不表示已獨立驗證該篩選規則適當。
4. 路網、車道分配、投影後departPos及真實影片追蹤精度尚未納入本輪驗收。
5. 車長與車種映射讀取目前既有程式常數；車長是類別假設，不是每輛實測尺寸。
6. 結論只適用這份ZIP與本次DB快照，不能推論其他Run或所有匯出版本正確。

## 重現

在 /var/www/ssas 執行：

```bash
PYTHONPATH=tests /home/eric/anaconda3/envs/earth/bin/python test/sumo_db_consistency/check.py --zip '/home/eric/Downloads/sumo-export (9).zip' --output test/sumo_db_consistency
```

檢查程式直接讀ZIP，不執行匯出器，也不使用匯出包中的source-observations作為DB真值。詳細數據與ZIP SHA256見report.json。DB設定從既有執行中API私下取得，不輸出憑證。
