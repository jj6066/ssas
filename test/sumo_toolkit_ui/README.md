# SUMO 實驗下載前臺驗收

從專案根目錄將本目錄 toolkit-check.html、toolkit-check.jsx 暫複製到 frontend/，在 frontend 執行 npm run dev -- --host 127.0.0.1 --port 8766 --strictPort，開啟 /toolkit-check.html。驗畢移除兩個暫存檔，不發布測試頁。

參數 no-run 測無 Run，failure 回傳假 HTML，narrow 將容器限制為 320px。API 完全攔截，不送正式模擬。預設紀錄收合時 #requests 為空，展開才讀 capabilities/history。

2026-12-18：確認預設收合、展開空紀錄、使用說明、無 Run 模型停用、工具下載可用、HTML 錯誤提示與恢復、320px 換行。瀏覽器實際下載 16247 bytes ZIP，SHA-256 與 release 一致。下載事件等待工具逾時，但實際檔案已落地並另行核對。

自動檢查：node tests/frontend_sumo_toolkit.mjs；node tests/frontend_sumo_simulation.mjs。前者包含合法下載、404、HTML、空檔、截斷、錯誤檔頭、雜湊不符、401/403、斷線、無 Web Crypto 與建置阻擋。未進行正式會員登入頁面端到端驗收；工具 Windows 執行及跨場址模型驗證仍沿用原交付限制。
