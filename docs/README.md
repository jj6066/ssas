# AI-SSAS 文件索引

更新日期：2026-09-12

本目錄同時保存現行操作文件、方法學規格與歷史工作紀錄。判斷目前正式環境
狀態時，以 `CODEX_HANDOFF.md` 為第一順位；不要從日期較早的工作紀錄推斷目前
部署狀態。

## 現行操作與整合文件

- `CODEX_HANDOFF.md`：目前部署路徑、已完成項目、source/live 差異、驗證結果與下一步。
- `remote-deployment-runbook.md`：本機到遠端正式站的程式、runtime、DB、Artifact、
  HLS、驗證與 rollback 標準流程。
- `full-analysis-pipeline.md`：上傳後完整分析入口、stage、目前結果與輸出。
- `ttc-conflict-backend-architecture-2026-09-12.md`：canonical vehicle pose、TTC、
  vehicle-pair interaction、Conflict Point、PostgreSQL 與 API 的程式架構、流程和函數索引；
  也記錄自動 Pipeline 尚待統一的 physical-lineage 缺口。
- `conflict-point-physical-time-algorithm-2026-09-12.md`：目前 stable-pose TTC 與
  observed shared-location Conflict Point 的數學定義和正式結果。
- `physical-time-analysis-design.md`：影片實際起訖時間、YOLO 實際偵測時間、
  PostgreSQL 時間基準與全分析鏈重構設計；post-verify 時間、固定燒錄時鐘辨識及
  物理運動學 stage 已完成第一版，migration 尚未套用正式資料庫。
- `frontend-full-analysis-integration.md`：前端上傳、輪詢、狀態、HLS 與 Artifact API 契約。
- `media-viewer-standard.md`、`ui-layout-standard.md`：現行 UI 顯示準則。
- `storage-key-convention.md`：本機 Artifact／HLS 路徑與未來 object storage key 規則。
- `demo-video-script.md`：不綁定特定案例的正式 Demo 錄製範本。
- `server-environment-inventory.md`：主機盤點快照及目前本機部署修正說明。

## 方法學文件

`ssms.md`、`pet.md`、`ppet.md`、`sgap.md`、`tgap.md`、`drac.md`、`mdrac.md`、
`br.md`、`candidate-descriptions.md` 與 `全時段平均速度_學術與政府實務.md`
描述計算定義、適用性與驗證。正式執行版本仍以 migration、分析程式與每筆
目前 analysis result 保存的 formula／parameters／inputs 為準。

## 歷史紀錄

以下只記錄當時觀察或部署，不是現行操作手冊：

- `worklog-*.md`
- `*-rebuild-2026-09-*.md`
- `songshan13-*-2026-09-*.md`
- `traffic-operation-analysis-deployment-2026-09-05.md`

歷史文件中的舊路徑、舊版本、案例數量或未完成項目應保留以供稽核，不應直接
改寫成今天的狀態。需要執行命令時先回到 `CODEX_HANDOFF.md` 核對。

## 手冊與來源文件

`manuals/build_manuals.py` 是四份 AI-SSAS Word 手冊的產生來源；同名 PDF 由
Word 版本轉換並經頁面渲染檢查。修改內容時先改產生器，再同步重建 `.docx` 與
`.pdf`，不可只手動修改其中一種格式。

`08051.pdf` 與 `manuals/全時段平均速度_學術與政府實務.md` 是研究／引用材料，
不是部署手冊，不因應用程式版本更新而改寫。
