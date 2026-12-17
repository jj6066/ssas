# 地理位置前臺隔離驗證

2026-12-17。此處使用合成專案及簡單矩形 SVG，僅驗證前臺，不代表實際地圖。
瀏覽器已確認多專案選擇、404 缺 API 提示、成功 SVG 預覽、兩專案切換後標題／下載檔名更新及關閉。
正式頁面不含此測試資料。沒有登入正式帳號或呼叫正式產圖 API。

來源 entry.jsx 可使用 frontend/node_modules 的 esbuild 編譯，bundle.js 與 style.css 是隔離頁的產物，不部署至 frontend/dist。
HTTP 契約回歸執行 `node tests/frontend_geographic_map.mjs`。

12/17 地點版驗證使用 site-entry.jsx 與既有地點 API 唯讀回應 site-response.json。已確認直接載入、無專案選單、民權東路-行天宮標題與同名下載。截圖 site-preview.png。測試頁用攔截回應驗證，並非正式登入端到端。
