# SSAS SUMO 離線實驗工具包 1.0.0

## 第一次操作

1. 從 SSAS 的「導出 SUMO」下載自己的模型 ZIP，保留壓縮狀態。另把本工具包完整解壓縮到可寫入的目錄。請只使用可信任的 SSAS 匯出檔。
2. 電腦需有 Python 3.11 以上及 SUMO，將 SUMO 的 bin 目錄加入 PATH。基本模擬只用 Python 標準函式庫。觀測點 GUI 重播另需將 SUMO_HOME 指到含 tools/traci 的 SUMO 安裝目錄。已測試 Linux、Python 3.12、SUMO 1.27.1。
3. Windows 雙擊 menu.bat，Linux 執行 sh menu.sh，也可直接執行 python menu.py。選 1，貼入模型 ZIP 完整路徑，確認 Run、可用車種與來源檢查。每完成一項可重新啟動選單。
4. 選 3 執行現況，輸入步長（秒）與種子。選 1 開啟 GUI，選 2 無畫面運算，選 3 只產生設定。GUI 自動執行至結束，可調整延遲或暫停。若要從頭慢慢觀察，先選 3，再用 SUMO GUI 開啟產生的 scenario.sumocfg，設定播放速度後按播放。請保留同目錄的路網與車流檔。
5. 選 6 測試需求倍率，例如 1.2。使用與現況相同的種子和步長。選 12，分別指定兩個含 summary.json 的結果目錄。只產生設定或手動開啟設定檔不會自動產生統計，請用選單的 GUI 或無畫面運算取得完整結果。

工具不連線至 SSAS。GUI 觀測重播僅用本機 TraCI。每次在 results 下建立獨立資料夾，可用 --out 指定其他父目錄。輸入模型不覆寫。產生的軌跡和報告含場址資料，請依原資料權限保存。批次依序執行，請先確認磁碟空間。

## 十二個入口

在工具目錄執行。以下假設模型名為 model.zip。請替換實際路徑、車種、種子、步長及候選值。路徑有空白時請加雙引號。Linux 可把 python 改成 python3，Windows 可使用 py -3。各指令支援 --help。

~~~text
python check_environment.py --model model.zip
python replay_observed.py --model model.zip --gui --rate 1
python run_baseline.py --model model.zip --seed 42 --step 0.1
python compare_observed.py --model model.zip --step 0.1 --result results/run_baseline-實際目錄
python calibrate_model.py --model model.zip --seed 42 --step 0.1 --values 1 1.5
python traffic_volume.py --model model.zip --seed 42 --step 0.1 --factor 1.2 --gui
python speed_limit.py --model model.zip --seed 42 --step 0.1 --speed-kmh 40 --prepare
python vehicle_mix.py --model model.zip --seed 42 --step 0.1 --vehicle-type motorcycle --ratio 0.6
python car_following.py --model model.zip --seed 42 --step 0.1 --tau 1.5
python lane_changing.py --model model.zip --seed 42 --step 0.1 --cooperative 0.5
python batch_run.py --model model.zip --step 0.1 --experiment traffic_volume --values 0.8 1 1.2 --seeds 42 43
python compare_scenarios.py results/run_baseline-實際目錄 results/traffic_volume-實際目錄
~~~

## 輸入與方法

- 接受根目錄含 display-manifest.json 的 SSAS 模型。只讀取 manifest 及其列出的 net.xml、routes.rou.xml、observed.fcd.xml，核對三檔 SHA-256。不執行包內腳本，亦不混載 flows。包內雜湊僅供檢查檔案一致性，不能驗證來源身分。
- 自由模擬檢查車號集合、無排除觀測與實測首個有效非負初速。若不符，請確認 ZIP 版本，不自動補值。可另用重播檢視已有觀測，排除數寫入 source.json。
- 重播匯出 observed.csv，保留實測物理時間及空速度。可指定 --start 和 --end（原始秒，含端點）。--gui 以紅點顯示 FCD 車頭位置，未觀測時移除，沒有插補車體。GUI 時鐘顯示到毫秒，播放速度受電腦負載影響。這是位置檢視，不能用來驗證 SSAS 車體姿態或安全指標。
- 需求倍率以原始車數乘倍率後取最近整數，按路徑、出發車道及車種用最大餘數法分配。減量抽樣，增量沿用抽中車的時刻、車種與速度，另配識別碼，從車道起點（base）進入。這種重抽樣可能形成群聚，新增車與原車的行程距離可能不同。請檢查出發延遲，勿視為容量預測。
- 速限套用到整個路網，出發速度取原值和新速限的較小值。SUMO 的個別速度因子仍可能影響行駛速度。車種比例以全體車數為分母，抽換類型，降低比例時按其他觀測車種組成抽樣。車身尺寸改變可能影響插入。
- 跟車實驗改全車種 tau（秒），不得低於步長。變道實驗改全車種 lcCooperative（0 至 1）。單車道路網無法藉此評估變道。未建立出口支線、匯出需求、號誌或機車次車道模型。
- 批次 --experiment 可指定上述五個實驗的英文檔名去掉 .py。車種實驗另傳 --vehicle-type。--values 與 --seeds 做所有組合，每組只執行一次。遇到失敗停止，已完成目錄保留。

## 如何讀結果

- settings.json 保存來源 ZIP 雜湊、Run、工具版本及輸入。完整執行另有 sumo.log、sim.xml、trips.xml、stats.xml、counts.json 與 summary.json。requested 是需求數，entered 是實際插入數，completed 是抵達且未被移除的數量。未全部完成不產出成功摘要。請另查 teleports 和 collisions，兩者是 SUMO 診斷，並非 SSAS 安全指標。
- comparison.csv 列各次結果，groups.csv 按情境列平均與樣本標準差。duration_s 是完成車輛平均行程秒數，departDelay_s 是平均出發延遲，timeLoss_s 是 SUMO 平均損失時間。單次無標準差。只合併相同模型雜湊、版本與步長，同情境不重複種子，跨方案請自行選擇相同種子集合。
- compare_observed 只接受同源現況結果。paired.csv 按車號與原始觀測時間配對速度，在連續模擬時間步之間做線性內插，不外推。observed.json 列有效數、缺速數、配對數、覆蓋率及平均絕對誤差（m/s）。未配對留空，沒有設定合格門檻。
- calibrate_model 只在各候選 tau 都配到的共同樣本上按速度平均絕對誤差排序，見 calibration.json。採樣涵蓋率低時，排名可能不代表全體。未做獨立驗證，不會套用到原模型或 SSAS。
