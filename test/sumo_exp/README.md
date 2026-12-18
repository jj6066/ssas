# 離線 SUMO 實驗工具包

使用者入口見 [操作手冊](toolkit/README.md)。[前臺下載契約](FRONTEND_CONTRACT.md) 僅供後續開發。交付檔案在 release/，工具與場址模型分離。原始碼、測試和建置均在本目錄。沒有正式服務相依性。

## 本機重現

以下指令從本目錄執行，Linux 需有 SUMO、Xvfb 及含 traci 的 SUMO_HOME。範例取用 12/17 松山 e6a4ae81 的既有實驗副本，不代表正式目前的 Run。

~~~sh
python3 -m venv --without-pip .venv
.venv/bin/python package_toolkit.py
mkdir -p results
stage=$(mktemp -d results/stage-XXXXXX)
unzip -q release/SUMO_Experiment_Toolkit.zip -d "$stage"
SUMO_HOME=/usr/share/sumo nice -n 10 xvfb-run -a .venv/bin/python verify.py ../sumo_depart_speed/sumo-export.zip "$stage/SUMO_Experiment_Toolkit" 42 0.1
~~~

## 2026-12-18 驗證

- evidence/first.log 首測需求增加時，同位置複製車輛造成插入碰撞。另存 results/traffic_volume-vroc_l9f/counts.json 與 sumo.log，1063 輛進入、1047 輛完成，16 次碰撞與傳送。改成新增車由車道起點進入，維持原通過條件。
- evidence/second.log 降速到 40 km/h 時，原始出發速度太高，SUMO 中止。速限實驗將出發速度限制在新速限以內，原始模型不改。SUMO 仍可能調整個別速度因子，見輸出警告。
- evidence/third.log 為修正後測試。evidence/release.log 為實際工具 ZIP 解壓至含中文與空白路徑後的驗收。涵蓋 12 個入口、原生模擬、兩組需求與兩個種子、輸入雜湊不變，及損壞模型、非法比例、非有限倍率拒絕。GUI 以 Xvfb 驗證前三個觀測時間點和縮量情境，不含 Windows 或人工互動驗收。
- 只驗證單一測試副本。速度配對 14129/59890，另有 5316 筆無速度。tau 1、1.5 秒共同配對 13396。未驗證其他場址、正式登入流程或獨立模型精度，未重算安全指標。
