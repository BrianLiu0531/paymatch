# PayMatch：USDC 收款入帳與對帳

替收海外 USDC 款項的接案者和小型工作室，把鏈上轉帳自動對應到請款單。只在轉帳達到確認門檻後才入帳，同一事件只入帳一次，區塊重組（reorg）時自動回滾。

- **應徵方向：** 後端工程師（Python / FastAPI）。前端只是讓流程可以實際操作的最小介面。
- **作品來源：** 延伸自本人的開源作品 [base-usdc-indexer](https://github.com/BrianLiu0531/base-usdc-indexer)（Go，負責偵測鏈上轉帳與處理 reorg）。本專案是它的下游，直接接收它的簽章 webhook，格式完全相同。
- **本次新增：** 請款單模型、比對與入帳規則（少付、多付、逾期、reorg 回滾）、商家隔離、模擬控制台與中文介面，全部以 Python 重新實作。

```mermaid
flowchart LR
    IX[base-usdc-indexer<br/>或模擬器、指令腳本] -->|HMAC 簽章 webhook<br/>transfer.confirmed / reverted| WH[/webhooks/indexer/]
    WH --> RC[對帳規則<br/>reconcile.py]
    RC --> DB[(PostgreSQL / SQLite<br/>請款單、入帳分錄、事件、歷程)]
    UI[中文前端<br/>React] -->|httpOnly cookie| API[/api/*/]
    API --> DB
    UI -->|只指定情境| SIM[/api/dev/simulate<br/>伺服器端簽章/]
    SIM --> WH
```

## 環境需求

- Python 3.12 以上（開發時使用 3.13）
- Node.js 20 以上（開發時使用 24），只有建置前端時需要
- 選用：Docker 與 Docker Compose（改用 PostgreSQL 時）

## 啟動方式

### 方式一：本機執行（SQLite，最快）

```bash
# 1. 後端
cd backend
python -m venv .venv
.venv/Scripts/activate          # macOS / Linux: source .venv/bin/activate
pip install -r requirements-dev.txt
cp ../.env.example .env         # 填入 WEBHOOK_SECRET（至少 32 字元）
#   產生金鑰：python -c "import secrets; print(secrets.token_hex(32))"

# 2. 前端（建置一次，由後端直接提供）
cd ../frontend
npm ci
npm run build

# 3. 啟動
cd ../backend
echo "FRONTEND_DIST=../frontend/dist" >> .env
uvicorn app.main:create_app --factory --port 8000
```

開啟 <http://127.0.0.1:8000>。API 文件（Swagger）在 <http://127.0.0.1:8000/docs>；正式環境可設 `ENABLE_DOCS=false` 關閉。

想邊改前端邊看結果，可以另開終端機在 `frontend` 執行 `npm run dev`，再開啟 <http://127.0.0.1:5173>（`/api` 會代理到 8000）。

### 方式二：Docker Compose（PostgreSQL）

```bash
cp .env.example .env    # 填入 WEBHOOK_SECRET 與 POSTGRES_PASSWORD
docker compose up --build
```

> 這個方式由 GitHub Actions 在每次推送時實際建置與啟動，並對容器跑並行測試與 API 流程檢查（見 `.github/workflows/ci.yml`）。

## 測試資料

啟動時若 `SEED_DEMO=true`，會建立兩個虛構商家。Email 使用保留網域 `.test`，錢包地址也是虛構的：

| 商家 | Email | 密碼 | 收款地址 |
|---|---|---|---|
| A：小安設計工作室 | demo@paymatch.test | Demo1234! | 0xa11ce…0001 |
| B：別家工作室 | other@paymatch.test | Other1234! | 0xb0b00…0002 |

登入頁有一鍵填入按鈕。商家 A 預設有兩張請款單，商家 B 有一張，B 的這張用來示範越權存取防護。

## 驗收步驟

> 完整的測試流程與實際結果（正常 5 項、例外 11 項、資安 22 項，以及不經過網站、模擬外部 indexer 與攻擊者的外部流程 19 項）見 [TESTING.md](TESTING.md)。對執行中的服務執行 `python backend/scripts/verify_flows.py`，可以一次重跑所有 API 層級的案例。

### 正常流程

| 步驟 | 操作 | 預期結果 |
|---|---|---|
| 1 | 以商家 A 登入，在「建立請款單」按「產生測試地址」，金額填 `500`，送出 | 出現「已建立請款單 500.00 USDC」，列表多一張「待付款」 |
| 2 | 點「查看並模擬付款」，在模擬控制台按「只付一半」 | 伺服器回應 200；狀態變成「部分付款」，已入帳 250.00 |
| 3 | 按「付清剩餘金額」 | 200；狀態變成「已入帳」，尚欠 0.00；狀態歷程多兩筆 |

### 異常流程

| 步驟 | 操作 | 預期結果 |
|---|---|---|
| 4 | 按「重送上一個事件」 | 200，結果為「重複事件，未處理」，金額不變 |
| 5 | 按「偽造簽章」 | **401**，請款單完全沒變 |
| 6 | 按「10 分鐘前的請求重放」 | **401**，時間戳記超出允許範圍 |
| 7 | 按「reorg 回滾上一筆入帳」 | 200；扣回最後一筆入帳，狀態退回「部分付款」 |
| 8 | 按「陌生地址付款」，再到「未對應款項」頁 | 那筆 10 USDC 出現在未對應款項 |
| 9 | 建立請款單時金額輸入 `1.1234567` 或地址輸入 `abc` | 欄位下方顯示錯誤，不會送出；直接打 API 會回 400 並附欄位錯誤 |
| 10 | 登出，改以商家 B 登入，複製 B 請款單網址；再登回 A，貼上該網址 | 顯示「找不到這張請款單」（API 回 404，與不存在的請款單回應相同） |

### 不用前端也能驗收

```bash
cd backend
# 付 600 給商家 A 的第一張請款單，並把同一事件重送一次：只入帳一次
python scripts/send_webhook.py pay --payer 0xc0ffee0000000000000000000000000000000001 --amount 600 --repeat 2
# 用錯誤的金鑰簽章：回 401
python scripts/send_webhook.py pay --payer 0xc0ffee0000000000000000000000000000000001 --amount 600 --wrong-secret
```

### 自動化測試

```bash
cd backend
pytest
```

共 54 個測試，涵蓋：正常入帳、部分付款後補足、多付、重複事件只入帳一次、reorg 回滾（重複的回滾通知也只處理一次）、同一付款地址先到先付、未對應款項、逾期後付款不入帳、浮點數精度、偽造或竄改或過期的簽章、越權存取、登入失敗次數限制、登出後 session 失效、輸入驗證，模擬器關閉時端點不存在、未知事件類型不阻塞批次，不使用過期快取的金額、未對應款項手動指派（含逾期、跨商家、重複指派、reorg 前後），以及 Swagger 可關閉、依 IP 的登入限制、CSRF 防護、密碼規則與變更密碼、登入失敗警示、安全紀錄。

## API

| 方法 | 路徑 | 說明 |
|---|---|---|
| POST | `/api/auth/login` | 登入，設定 httpOnly cookie |
| POST | `/api/auth/logout` | 登出並撤銷 session |
| GET | `/api/auth/me` | 目前登入的商家 |
| POST | `/api/auth/password` | 變更密碼 `{currentPassword, newPassword}`，成功後登出其他裝置 |
| GET | `/api/audit` | 自己帳號的安全紀錄（最近 100 筆） |
| GET | `/api/invoices?status=` | 列出自己的請款單 |
| POST | `/api/invoices` | 建立請款單 `{payerAddress, amount, dueInDays, memo}` |
| GET | `/api/invoices/{id}` | 請款單、狀態歷程與鏈上事件 |
| GET | `/api/unmatched` | 未對應款項 |
| POST | `/api/unmatched/{id}/assign` | 把未對應款項手動指派到自己的請款單 `{invoiceId}` |
| POST | `/webhooks/indexer` | 接收 indexer 事件（HMAC 簽章） |
| POST | `/api/dev/simulate` | 模擬器，只在 `ENABLE_SIMULATOR=true` 時存在 |

錯誤一律回傳 `{"error": {"code", "message", "fields"?}}`，不含 SQL 或堆疊資訊。

除了登入以外，`/api/*` 的寫入請求（POST）都要帶 `X-CSRF-Token` 標頭，值為登入時設定的 `pm_csrf` cookie；前端會自動帶上。用 curl 時，登入後執行 `CSRF=$(awk '/pm_csrf/{print $7}' jar)`，之後的 POST 加上 `-H "X-CSRF-Token: $CSRF"`。

## 業務規則

- 金額一律以 USDC 最小單位（6 位小數）的整數儲存，不使用浮點數。
- 入帳對象：同一商家、同一付款地址、最早建立的未結請款單（待付款或部分付款）。也就是先到先付。
- 對帳前會先把超過期限的請款單轉為「逾期」，逾期的請款單不再自動入帳。這類轉帳會列入未對應款項。
- **手動指派：** 商家可把未對應款項指派到自己待付款、部分付款或逾期的請款單（例如客戶換錢包付款、逾期後才付）。指派沿用同一筆帳本紀錄，所以同一筆轉帳仍只能入帳一次；之後若發生 reorg，指派的金額也會被回滾。已被回滾的未對應款項會自動從清單移除，不能再指派。
- 多付的金額會在請款單上標示為「多付（待退款）」，退款需商家自行處理（PayMatch 不經手資金）。
- 冪等性由資料庫保證，不靠「先查再寫」：`chain_events.event_id` 是唯一值，`ledger_entries (transfer_key, kind)` 也是唯一值。所以同一筆轉帳最多一次入帳、一次回滾。
- reorg 回滾只扣回那一筆轉帳入帳的金額，並依剩餘金額重新判斷狀態。
- 每次狀態變更都寫入 `invoice_history`，作為審計紀錄。
- **並行處理：** SQLite 沒有 `FOR UPDATE`，所以每個交易以 `BEGIN IMMEDIATE` 開始、依序執行（並行測試曾抓到 20 筆同時入帳少算 7 USDC 的問題，已修正）。PostgreSQL 則在入帳和回滾前，先鎖定該商家的資料列（`SELECT … FOR UPDATE`），讓同一商家的變更依序執行。只鎖請款單不夠：PostgreSQL 的 `LIMIT 1 FOR UPDATE` 在等到鎖之後，若那一列已不符合條件，會回傳 0 筆，而不是改找下一張未結請款單。
- **不認得的事件類型只記錄、不拒絕。** 若回 4xx，indexer 會無限重試整批，卡住後面所有事件。

## 哪些是真的，哪些是模擬

| 項目 | 狀態 |
|---|---|
| 簽章驗證、對帳、入帳、回滾、權限、輸入驗證 | 真實運作，有測試 |
| 鏈上事件 | 模擬。格式與 base-usdc-indexer 相同，由模擬器或腳本產生，沒有連到區塊鏈 |
| 與 base-usdc-indexer 實際串接 | 未實測。簽章與事件格式依它的原始碼實作，需要把它的 webhook URL 指到 `/webhooks/indexer` |
| PostgreSQL / Docker Compose | 真的。CI 每次推送都以 Docker Compose 啟動並測試 |
| 台幣換算、通知、出金 | 未實作（見下一步） |

## 資訊安全

| 風險 | 防護措施 | 驗證方式 | 實際結果 |
|---|---|---|---|
| 偽造入帳事件 | HMAC-SHA256 簽章，涵蓋時間戳記與整個 body，以 `compare_digest` 比對 | `test_wrong_secret_is_rejected_and_changes_nothing`、`test_tampered_body_is_rejected`、控制台「偽造簽章」 | 401，請款單未改變 |
| 重放攻擊 | 時間戳記只接受前後 5 分鐘；同一 `eventId` 只處理一次 | `test_stale_timestamp_is_rejected_even_with_valid_signature`、`test_same_event_twice_is_credited_once` | 過期請求回 401；重送的事件標記為重複，金額不變 |
| 越權存取（IDOR） | 每次查詢都在後端檢查請款單是否屬於目前商家；不屬於時回 404，與不存在相同 | `test_cannot_read_another_merchants_invoice`、`test_cannot_simulate_on_another_merchants_invoice`、驗收步驟 10 | 404 |
| 金額精度錯誤 | 整數最小單位加上 `Decimal` 解析；拒絕超過 6 位小數和科學記號 | `test_float_amounts_are_exact`、`test_invoice_input_is_validated` | 0.1 + 0.2 剛好付清 0.3 |
| SQL Injection | 全部使用 SQLAlchemy 參數化查詢；狀態篩選只接受固定值 | `test_status_filter_rejects_unknown_values`、`test_malformed_event_is_400_without_internals` | 400，回應不含 SQL |
| 密碼暴力破解 | scrypt 雜湊；同一帳號與 IP 15 分鐘內失敗 5 次即鎖定；未知帳號也跑一次雜湊，避免從回應時間推測帳號是否存在 | `test_login_is_throttled_after_five_failures` | 第 6 次回 429 |
| Session 被竊或濫用 | 隨機 token，資料庫只存 SHA-256；cookie 設 httpOnly 與 SameSite=Lax，HTTPS 時加 Secure；登出即刪除 | `test_session_cookie_is_httponly`、`test_logout_revokes_the_session` | 通過 |
| 跨站請求偽造（CSRF） | Double-submit cookie：登入時另設一個 JS 可讀的隨機 `pm_csrf` cookie（SameSite=Strict），所有 `/api/*` 寫入請求都要在 `X-CSRF-Token` 標頭帶回相同的值，以 `compare_digest` 比對。其他網站能讓瀏覽器送出 cookie，但讀不到它的值 | `test_state_change_without_csrf_header_is_refused`、`test_wrong_csrf_header_is_refused` | 403 `csrf_failed`，偽造的登出沒有生效 |
| 弱密碼 | 依 NIST SP 800-63B：至少 10 字元、最多 128；擋常見密碼、重複字元與包含 Email 帳號名稱的密碼。變更密碼要輸入目前密碼，失敗 5 次即暫停；成功後登出其他裝置 | `test_password_policy`、`test_change_password_logs_out_other_devices`、`test_change_password_is_throttled` | 通過 |
| 帳號被盜用卻不知道 | 登入成功時回報上次成功登入後的失敗次數、是否曾被鎖定、最後一次的時間與 IP，畫面顯示警示 | `test_failed_logins_are_reported_at_next_login` | 只顯示一次 |
| 事後無法追查 | 稽核日誌集中在 `audit_logs` 資料表：登入成功／失敗／鎖定、登出、變更密碼、建立請款單、手動指派、被拒絕的 webhook；每筆同時以一行 JSON 寫到 `paymatch.audit` logger，可交給 log 收集器轉送集中保存。商家在「安全設定」只看得到自己的紀錄；不記錄 webhook 內容與嘗試登入的 Email | `test_audit_log_records_security_events`、`test_audit_log_is_private_to_each_merchant`、`test_rejected_webhooks_are_audited_without_the_body` | 通過 |
| 模擬端點被濫用 | 預設關閉，只在 `ENABLE_SIMULATOR=true` 時掛載；需要登入，只能操作自己的請款單；webhook 金鑰只在伺服器端 | `test_simulator_is_absent_unless_enabled` | 關閉時回 404 |
| 金鑰外洩 | 金鑰只放 `.env`（已列入 `.gitignore`）；`WEBHOOK_SECRET` 未設定或短於 32 字元時拒絕啟動；日誌不記錄 body 與金鑰；模擬器回應只顯示部分簽章 | `test_signature_is_not_returned_in_full`、人工檢查 | 通過 |
| XSS 與點擊劫持 | React 預設跳脫輸出；備註拒絕控制字元；CSP、`X-Frame-Options: DENY`、`nosniff` | 以 curl 檢查回應標頭 | 標頭存在 |

**前端隱藏按鈕不等於後端授權：** 例如商家 B 的請款單 ID 不會出現在 A 的畫面上，但真正擋住 A 的是後端的歸屬檢查（驗收步驟 10）。

## AI 協作紀錄（草稿，請本人確認後用自己的話改寫）

本專案使用 Claude（Claude Code）協助市場分析、提案撰寫、程式產生與測試。以下是開發過程中實際發生的事：

1. **省最多時間的一次：** 依「對齊 base-usdc-indexer webhook 格式」的需求，AI 先讀了 indexer 的 Go 原始碼（`internal/outbox/webhook.go`、`internal/store/store.go`），取得簽章標頭與事件欄位，再一次產出 Python 後端與 27 個測試，第一次執行就全部通過。
2. **AI 產生了不適合的內容：**
   - 提案初稿寫「寫入複式帳」，但實作其實是只增不改的單式入帳分錄。我比對程式碼後，把提案改成與實作一致。
   - 用 headless Edge 截圖做端到端檢查時，發現兩個問題：
     - 手機版的表格把整頁撐出橫向捲動。
     - 模擬控制台按「只付一半」，入帳的卻是同一付款地址較早的另一張請款單。這是先到先付規則的正確行為，但畫面看起來像沒有反應。
3. **如何發現並修正：**
   - 版面問題靠截圖發現，修正 CSS（`min-width: 0`）。
   - 對帳規則維持不變，因為有測試保護。改成在控制台明確顯示「入帳到另一張請款單」並附上連結，同時把這點列為已知限制。

（請補上 2～3 段你自己的代表性提示詞，以及你採納、修改或拒絕 AI 建議的理由。）

## 已知限制與下一步

- **同一付款地址同時有多張未結請款單時，自動入帳只能先到先付。** 未對應款項已可手動指派；若要讓同一地址的多張請款單也自動分開，下一步可替每張請款單加上唯一的金額尾數。
- 沒有資料庫遷移工具，啟動時以 `create_all` 建表。上線前要改用 Alembic。
- 登入失敗次數記在記憶體（同一帳號＋IP 5 次、同一 IP 20 次），只適用單一程序；多台機器時要改用 Redis。
- 並行測試（`scripts/concurrency_check.py`：同一事件同時送 20 次、20 筆轉帳同時搶兩張請款單）在 SQLite 本機與 CI 的 PostgreSQL（Docker Compose）上都已通過。
- 錢包地址只檢查格式，沒有做 EIP-55 大小寫校驗。
- 登入警示目前只顯示在畫面上；接上 Email 或 LINE 後，可以在帳號被鎖定的當下主動通知。
- 稽核日誌已集中寫入資料表與 JSON 日誌；正式環境還需要設定保存期限，並把日誌轉送到外部儲存。
- 下一步功能：
  - 入帳時以 LINE 通知商家（可沿用本人的 line-claude-bot）。
  - 匯出含入帳當下台幣價值的 CSV。
  - 支援多條鏈。
