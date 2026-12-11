# 測試流程與結果

這份文件列出所有測試流程，分成四類：正常流程、例外流程、資安測試，以及不經過網站、模擬外部系統與攻擊者的外部操作流程。每個案例都寫明操作步驟、預期結果和實際結果。

- **執行日期：** 2026-12-12（資安強化項目）；其餘 2026-12-10
- **環境：** Windows 11、Python 3.13、Node.js 24、SQLite，本機執行（`ENABLE_SIMULATOR=true`、`SEED_DEMO=true`）
- **結論：** 自動化測試 54 個全部通過；正常流程 5 項、例外流程 11 項、資安測試 22 項、外部操作流程 19 項，實際結果都與預期相符。
- **PostgreSQL（Docker Compose）：** 由 GitHub Actions 在每次推送時啟動並執行並行檢查與 API 流程檢查，見文末「未涵蓋範圍」。

## 如何重跑

```bash
cd backend

# 1. 自動化測試：每個測試使用獨立的暫存資料庫
pytest

# 2. 對執行中的服務跑完本文件所有 API 層級的案例（N、E、S 系列）
#    需要先啟動服務，並開啟模擬器與示範資料
python scripts/verify_flows.py
```

`verify_flows.py` 會建立幾張測試請款單，請只對示範資料庫執行。它的暴力破解案例會讓 `nobody@paymatch.test` 從你的 IP 鎖定 15 分鐘，所以 15 分鐘內重跑時，S13 會直接回 429。

「實際結果」欄的來源分兩種：
- **API：** `verify_flows.py` 對執行中服務的實際輸出。
- **UI：** 以 headless Edge 實際操作介面，並截圖確認。

---

## 一、正常流程

**前置：** 開啟 http://127.0.0.1:8000，點「示範商家 A：小安設計工作室」，再按「登入」。

| 編號 | 操作步驟 | 預期結果 | 實際結果 |
|---|---|---|---|
| N1 | 以商家 A 登入 | 進入請款單列表，右上顯示「小安設計工作室」與收款地址 | 符合：API 200；UI 確認 |
| N2 | 在「建立請款單」按「產生測試地址」，金額填 `500`，送出 | 顯示「已建立請款單 500.00 USDC」，列表多一張「待付款」 | 符合：201，status=pending，amount=500.00；UI 確認 |
| N3 | 點「查看並模擬付款」，在模擬控制台按「只付一半」 | 回應 200，狀態「部分付款」，已入帳 250.00 | 符合：200，partial，paid=250.00；UI 確認 |
| N4 | 按「付清剩餘金額」 | 回應 200，狀態「已入帳」，尚欠 0.00 | 符合：200，paid，remaining=0.00；UI 確認 |
| N5 | 查看左側「狀態歷程」 | 依序為 待付款 → 部分付款 → 已入帳，每筆附原因與事件 ID | 符合：pending → partial → paid；UI 確認 |

## 二、例外流程

延續正常流程那張請款單（E1～E4），其餘案例使用新的請款單或表單。

| 編號 | 情境 | 操作步驟 | 預期結果 | 實際結果 |
|---|---|---|---|---|
| E1 | 同一事件重送（indexer 重試） | 按「重送上一個事件」 | 回應 200，標示「重複事件，未處理」，金額不變 | 符合：200，duplicate，paid 維持 500.00 |
| E2 | 區塊重組（reorg） | 按「reorg 回滾上一筆入帳」 | 回應 200，扣回最後一筆 250，狀態退回「部分付款」 | 符合：200，partial，paid=250.00 |
| E3 | 多付 | 按「多付 5 USDC」 | 狀態「多付（待退款）」 | 符合：200，overpaid，paid=505.00 |
| E4 | 陌生地址付款 | 按「陌生地址付款」，再開「未對應款項」頁 | 回應 200，結果「未對應」，該筆出現在未對應款項 | 符合：200，unmatched，列表中找得到 |
| E4b | 手動指派 | 在「未對應款項」頁選一張請款單，按「指派」 | 顯示「已將 … 入帳到 …」，該筆從清單移除，請款單金額增加、歷程記錄「手動指派」 | 符合（Edge 實測） |
| E4c | 多付顯示 | 對請款單按「多付 5 USDC」 | 詳情頁「尚欠」改為「多付（待退款）5.00」；正常付款按鈕停用並提示原因 | 符合（Edge 實測） |
| E5 | 地址格式錯誤 | 付款地址填 `abc` 送出 | 欄位下方紅字；API 回 400 並附 `payerAddress` 欄位錯誤 | 符合：400，`payerAddress`：錢包地址格式錯誤；UI 確認紅字 |
| E6 | 金額超過 6 位小數 | 金額填 `1.1234567` | 400，`amount`：最多 6 位小數 | 符合：400 |
| E7 | 金額為 0 | 金額填 `0` | 400，`amount`：金額必須大於 0 | 符合：400 |
| E8 | 科學記號 | 金額填 `1e3` | 400，不接受 | 符合：400 |
| E9 | 付款地址填成自己的收款地址 | 付款地址填 `0xa11ce00000000000000000000000000000000001` | 400，付款地址不可與收款地址相同 | 符合：400 |
| E10 | 沒有可回滾的入帳 | 新請款單直接按「reorg 回滾上一筆入帳」 | 409，「這張請款單沒有可回滾的入帳」 | 符合：409 |
| E11 | 請款單不存在 | 開啟 `/invoices/not-a-uuid` | 顯示「找不到這張請款單」，API 404 | 符合：404 |

以下例外情境無法從介面觸發，由自動化測試涵蓋：

| 情境 | 預期結果 | 對應測試 |
|---|---|---|
| 逾期後才付款 | 請款單轉為「逾期」，款項列入未對應，不入帳 | `test_late_payment_to_expired_invoice_is_not_credited` |
| 同一付款地址有兩張未結請款單 | 先入帳到較早那張（先到先付） | `test_oldest_open_invoice_is_paid_first` |
| 同一則 reorg 通知送兩次 | 只回滾一次 | `test_reorg_reverts_the_credit_once` |
| 部分付款後補足 | 部分付款 → 已入帳 | `test_partial_then_top_up` |
| 收款地址不屬於任何商家 | 結果「已忽略」 | `test_payment_to_unknown_receiver_is_ignored` |
| 批次中夾帶不認得的事件類型 | 該筆「已忽略」，同批的付款照常入帳，整批回 200（不會卡住 indexer） | `test_unknown_event_type_does_not_block_the_batch` |
| 入帳時 session 內留有舊的請款單金額 | 以資料庫最新金額計算，不覆蓋別處已提交的入帳 | `test_credit_uses_fresh_amounts_not_a_stale_session_copy` |
| 0.1 + 0.2 付清 0.3 | 剛好「已入帳」，沒有浮點誤差 | `test_float_amounts_are_exact` |
| 付款地址大小寫不同 | 仍能對上 | `test_payer_address_case_does_not_matter` |

## 三、資安測試

| 編號 | 風險 | 測試步驟 | 預期結果 | 實際結果 |
|---|---|---|---|---|
| S1 | 偽造入帳事件 | 用錯誤金鑰簽章送出事件（UI：「偽造簽章」） | 401「簽章不符」，資料不變 | 符合：401 |
| S2 | 竄改事件內容 | 用正確金鑰簽章後，把金額從 1 改成 999 再送 | 401，簽章涵蓋整個 body | 符合：401 |
| S3 | 重放舊請求 | 正確簽章，但時間戳記是 10 分鐘前（UI：「10 分鐘前的請求重放」） | 401「時間戳記超出允許範圍」 | 符合：401 |
| S4 | 缺少簽章 | 不帶簽章標頭直接 POST `/webhooks/indexer` | 401「缺少簽章標頭」 | 符合：401 |
| S5 | 重複入帳 | 同一事件連送兩次 | 第一次正常處理，第二次標示 duplicate | 符合：第二次為 duplicate |
| S6 | 事件欄位注入 | `from` 欄位填 `0x123'; DROP TABLE invoices;--` | 400「事件格式錯誤」，回應不含 SQL 或堆疊 | 符合：400，回應只有錯誤碼與訊息 |
| S7 | 查詢參數注入 | `GET /api/invoices?status=paid' OR '1'='1` | 400，只接受固定的狀態值 | 符合：400 |
| S8 | 超大請求 | 送出 300 KB 的 body | 413，不讀進記憶體處理 | 符合：413 |
| S9 | 越權讀取（IDOR） | 以商家 A 讀取商家 B 的請款單 ID | 404，與不存在的請款單回應相同 | 符合：404 |
| S10 | 越權操作 | 以商家 A 對 B 的請款單呼叫模擬器 | 404 | 符合：404 |
| S11 | 資料外洩 | 商家 A 的列表 API 回應中搜尋 B 的請款單 ID | 找不到 | 符合：不存在 |
| S12 | 未登入存取 | 不帶 cookie 呼叫 `/api/invoices` | 401「請先登入」 | 符合：401 |
| S13 | 密碼暴力破解 | 同一帳號連續 6 次輸入錯誤密碼 | 前 5 次 401，第 6 次 429 | 符合：401 ×5，第 6 次 429 |
| S14 | Session cookie 被 JS 讀取或跨站送出 | 檢查登入回應的 `Set-Cookie` | 含 `HttpOnly`、`SameSite=lax` | 符合。本機為 HTTP，未加 `Secure`；設 `COOKIE_SECURE=true` 後會加上 |
| S15 | 登出後 token 仍可用 | 登出後用舊 token 呼叫 `/api/auth/me` | 401 | 符合：401 |
| S16 | XSS 與點擊劫持 | 檢查首頁回應標頭 | 有 CSP、`X-Frame-Options: DENY`、`X-Content-Type-Options: nosniff` | 符合：三者都存在 |
| S17 | 金鑰外洩 | 檢查模擬器回應中的簽章 | 只顯示前段並以「…」截斷 | 符合：`sha256=xxxxxxxxxxxxxxxx…` |
| S18 | 模擬端點被濫用 | 以 `ENABLE_SIMULATOR=false` 啟動後呼叫 `/api/dev/simulate` | 404，端點不存在 | 符合：自動化測試 `test_simulator_is_absent_unless_enabled` |
| S19 | 跨站請求偽造（CSRF） | 已登入，但 POST `/api/invoices` 時不帶 `X-CSRF-Token` | 403 `csrf_failed`，沒有建立請款單 | 符合：403 `csrf_failed` |
| S20 | 弱密碼 | 變更密碼時新密碼填 `password123` | 400，`newPassword`「這個密碼太常見，請換一個」 | 符合：400 |
| S21 | 事後追查 | 登入、登出、建立請款單後讀 `/api/audit` | 依時間倒序列出這些動作與來源 IP | 符合：`login.success`、`logout`… |
| S22 | 帳號被盜用卻不知道 | 以錯誤密碼登入商家 B 兩次，再用正確密碼登入 | 畫面顯示「上次登入後，你的帳號有 2 次登入失敗」與時間、IP | 符合（介面截圖確認） |

**介面上的越權存取測試（S9 的人工版本）：**
1. 以商家 B 登入，開啟它唯一的請款單，複製網址。
2. 登出，以商家 A 登入，貼上該網址。
3. 預期畫面顯示「找不到這張請款單」。

這一步已在 API 層級驗證（S9），介面呼叫的是同一個端點。

## 四、外部操作流程（不經過網站，模擬外部系統與攻擊者）

前面的模擬控制台是「伺服器替你簽章」。這一節改由**網站以外的程式**直接打 API，更接近真實情況：
- **角色 A：** 持有金鑰的外部 indexer，扮演合法的事件來源。
- **角色 B：** 沒有金鑰的攻擊者，試圖偽造事件。
- **角色 C：** 繞過前端、直接呼叫 API 的使用者或攻擊者。

**前置：**
- 服務已啟動。
- 在 `backend` 資料夾執行指令。Windows 請用 Git Bash，因為 PowerShell 5.1 的 `curl` 是另一個指令，傳 JSON 時引號也會被吃掉。
- `send_webhook.py` 只用 Python 標準函式庫，金鑰從 `backend/.env` 讀取。

```bash
B=http://127.0.0.1:8000
P=0x$(openssl rand -hex 20)        # 這次測試用的客戶付款地址
```

### 角色 A：外部 indexer（合法、持有金鑰）

| 編號 | 指令 | 預期結果 | 實際結果 |
|---|---|---|---|
| X1 | `curl -c jar -H 'Content-Type: application/json' -d '{"email":"demo@paymatch.test","password":"Demo1234!"}' $B/api/auth/login && CSRF=$(awk '/pm_csrf/{print $7}' jar)` | 商家以指令登入，200，cookie 存進 `jar`，CSRF token 存進 `$CSRF`（之後的 POST 都要帶） | 符合：200 |
| X2 | `curl -b jar -H "X-CSRF-Token: $CSRF" -H 'Content-Type: application/json' -d "{\"payerAddress\":\"$P\",\"amount\":\"600\",\"dueInDays\":7,\"memo\":\"external flow\"}" $B/api/invoices` | 201，建立 600 USDC 的請款單，記下回傳的 `id` | 符合：201 |
| X3 | `python scripts/send_webhook.py pay --payer $P --amount 250` | 200，`credited`；請款單 部分付款、paid=250.00 | 符合：partial，paid=250.00 |
| X4 | `python scripts/send_webhook.py pay --payer $P --amount 350 --repeat 2` | 模擬 indexer 重試：第一次 `credited`，第二次 `duplicate`；請款單 已入帳、paid=600.00 | 符合：credited、duplicate；paid，600.00 |
| X5 | `python scripts/send_webhook.py revert --tx <X4 印出的 txHash> --block-hash <X4 印出的 blockHash> --payer $P --amount 350 --repeat 2` | 模擬區塊重組：第一次 `reverted`，第二次 `duplicate`；退回 部分付款、paid=250.00 | 符合：reverted、duplicate；partial，250.00 |
| X6 | `python scripts/send_webhook.py pay --payer 0x$(openssl rand -hex 20) --amount 10` | 陌生地址付款，`unmatched`，出現在網站的「未對應款項」 | 符合：unmatched |

查詢請款單狀態：`curl -b jar $B/api/invoices/<id>`

### 角色 B：沒有金鑰的攻擊者（偽造或重放事件）

每一項之後都用 `curl -b jar $B/api/invoices/<id>` 確認金額沒有變。

| 編號 | 指令 | 攻擊手法 | 預期結果 | 實際結果 |
|---|---|---|---|---|
| A1 | `python scripts/send_webhook.py pay --payer $P --amount 350 --wrong-secret` | 用猜測的金鑰簽章 | 401「簽章不符」，金額不變 | 符合：401；paid 維持 250.00 |
| A2 | `python scripts/send_webhook.py pay --payer $P --amount 350 --stale` | 截獲合法請求，10 分鐘後重放 | 401「時間戳記超出允許範圍」 | 符合：401 |
| A3 | `python scripts/send_webhook.py pay --payer $P --amount 1 --tamper 999` | 對 1 USDC 簽章後，把金額改成 999 再送 | 401「簽章不符」，金額不變 | 符合：401；paid 維持 250.00 |
| A4 | `curl -H 'Content-Type: application/json' -d '{"events":[]}' $B/webhooks/indexer` | 不帶簽章 | 401「缺少簽章標頭」 | 符合：401 |
| A5 | `curl -H "X-Indexer-Timestamp: $(date +%s)" -H 'X-Indexer-Signature: sha256=deadbeef' -d '{"events":[]}' $B/webhooks/indexer` | 亂填簽章 | 401「簽章不符」 | 符合：401 |

### 角色 C：繞過前端，直接呼叫 API

| 編號 | 指令 | 攻擊或情境 | 預期結果 | 實際結果 |
|---|---|---|---|---|
| A6 | `curl $B/api/invoices` | 不登入直接讀資料 | 401「請先登入」 | 符合：401 |
| A7 | `curl -b "pm_session=guess123" $B/api/invoices` | 偽造 session cookie | 401 | 符合：401 |
| A8 | `curl -b jar -H "X-CSRF-Token: $CSRF" -H 'Content-Type: application/json' -d '{"payerAddress":"<script>alert(1)</script>","amount":"-1","dueInDays":999,"memo":"x","admin":true}' $B/api/invoices` | 跳過前端驗證，送入惡意值，並多塞 `admin` 欄位 | 400，四個欄位各自回中文錯誤，`admin` 被拒絕 | 符合：400；payerAddress、amount、dueInDays「不可大於 90」、admin「不允許的欄位」 |
| A9 | 以 Big5 編碼的 body 送出（見下方說明） | 非 UTF-8 編碼的請求 | 400「請求內容不是有效的 JSON，請確認使用 UTF-8 編碼」 | 符合：400，`invalid_json` |
| A10 | `curl -b jar -H "X-CSRF-Token: $CSRF" -H 'Content-Type: application/json' -d "{\"payerAddress\":\"0x$(openssl rand -hex 20)\",\"amount\":\"1\",\"dueInDays\":7,\"memo\":\"<img src=x onerror=alert(1)>\"}" $B/api/invoices` | 在備註塞入 XSS 字串 | 201，原樣存成文字；網站以純文字顯示，不執行 | 符合：201，存為原字串。React 會跳脫輸出，CSP 也禁止 inline script |
| A11 | 以商家 B 登入取得其請款單 `id`，再執行 `curl -b jar $B/api/invoices/<B 的 id>` | 用 A 的身分讀 B 的資料（IDOR） | 404，與不存在相同 | 符合：404 |
| A12 | `curl -b jar -H "X-CSRF-Token: $CSRF" -H 'Content-Type: application/json' -d '{"invoiceId":"<B 的 id>","scenario":"pay_full"}' $B/api/dev/simulate` | 用 A 的身分操作 B 的請款單 | 404 | 符合：404 |
| A14 | 商家 A 登入後，`curl -b jar -H "X-CSRF-Token: $CSRF" -H 'Content-Type: application/json' -d '{"invoiceId":"<B 的 id>"}' $B/api/unmatched/<A 的款項 id>/assign` | 把自己的未對應款項指派到別家的請款單 | 404 | 由 `test_cannot_assign_across_merchants` 自動驗證 |
| A13 | `for i in 1 2 3 4 5 6; do curl -s -o /dev/null -w "%{http_code} " -H 'Content-Type: application/json' -d '{"email":"attacker@paymatch.test","password":"guess'$i'"}' $B/api/auth/login; done` | 用腳本暴力猜密碼 | 前 5 次 401，第 6 次 429 | 符合：401 401 401 401 401 429 |

**A9 的做法：** 把 Big5 位元組寫進檔案再送出，不能直接放在命令列參數裡。在 Windows 上，命令列參數會先被轉成 `??`，實際上測不到。

```bash
printf '{"payerAddress":"0x1111111111111111111111111111111111111111","amount":"1","dueInDays":7,"memo":"\xa4\xa4\xa4\xe5"}' > big5.json
curl -b jar -H "X-CSRF-Token: $CSRF" -H 'Content-Type: application/json' --data-binary @big5.json $B/api/invoices
```

**這一節實際發現並修正的問題：**
- 用 Git Bash 送出含中文的備註時，Windows 沒有以 UTF-8 編碼，伺服器原本回英文的 `There was an error parsing the body`。現在改回中文提示，錯誤碼為 `invalid_json`。
- 部分欄位錯誤原本是 pydantic 的英文原文，例如 `Input should be less than or equal to 90`。現在統一翻成中文。
- 以上兩點都已加入自動化測試 `test_direct_api_calls_get_server_side_validation_in_chinese`。

### 角色 D：用 Swagger 操作

1. 開啟 <http://127.0.0.1:8000/docs>。
2. 先執行 `POST /api/auth/login`：按「Try it out」，填入 `{"email":"demo@paymatch.test","password":"Demo1234!"}`。cookie 會由瀏覽器自動帶上。
3. 之後就能直接試 `GET /api/invoices`、`POST /api/invoices`、`GET /api/invoices/{id}`。
4. `POST /webhooks/indexer` 需要 HMAC 簽章，Swagger 無法自動計算，所以請改用 `send_webhook.py`。

實際結果：`/docs` 回 200，頁面可以開啟。

### 角色 E：接上真正的 base-usdc-indexer（未實測）

以下設定依 indexer 原始碼（`internal/config/config.go`）整理，**尚未實際串接過**：

```bash
# base-usdc-indexer 的 .env
NETWORK=base-sepolia                                     # 對應 PayMatch 的 CHAIN_ID=84532
WATCH_ADDRESSES=<商家的真實收款地址>
OUTBOX_WEBHOOK_URL=http://127.0.0.1:8000/webhooks/indexer
OUTBOX_WEBHOOK_SECRET=<與 PayMatch 的 WEBHOOK_SECRET 相同>   # indexer 要求至少 16 字元，PayMatch 要求至少 32 字元
```

PayMatch 的商家收款地址也必須改成那個真實地址。示範資料的地址是虛構的，在鏈上不會有轉帳。

## 五、自動化測試清單（54 個，全部通過）

| 檔案 | 測試 | 驗證內容 |
|---|---|---|
| test_reconcile.py | test_exact_payment_marks_invoice_paid | 付足額轉為已入帳，歷程正確 |
| | test_same_event_twice_is_credited_once | 同一事件只入帳一次，第二次回 200 讓 indexer 停止重試 |
| | test_partial_then_top_up | 部分付款後補足 |
| | test_overpayment_is_flagged | 多付標記 |
| | test_reorg_reverts_the_credit_once | reorg 回滾，重複通知只處理一次 |
| | test_oldest_open_invoice_is_paid_first | 先到先付 |
| | test_payment_without_open_invoice_is_unmatched | 未對應款項 |
| | test_late_payment_to_expired_invoice_is_not_credited | 逾期不入帳 |
| | test_payment_to_unknown_receiver_is_ignored | 非商家收款地址忽略 |
| | test_float_amounts_are_exact | 金額精度 |
| | test_unknown_event_type_does_not_block_the_batch | 未知事件類型不阻塞批次 |
| | test_credit_uses_fresh_amounts_not_a_stale_session_copy | 不使用過期快取的金額（已確認拿掉修正時此測試會失敗） |
| | test_payer_address_case_does_not_matter | 地址大小寫 |
| test_security.py | test_wrong_secret_is_rejected_and_changes_nothing | 偽造簽章 |
| | test_missing_signature_is_rejected | 缺少簽章 |
| | test_stale_timestamp_is_rejected_even_with_valid_signature | 防重放 |
| | test_tampered_body_is_rejected | 竄改內容 |
| | test_malformed_event_is_400_without_internals | 格式錯誤不洩漏內部資訊 |
| | test_cannot_read_another_merchants_invoice | IDOR 讀取 |
| | test_cannot_simulate_on_another_merchants_invoice | IDOR 操作 |
| | test_api_requires_login | 未登入 |
| | test_logout_revokes_the_session | 登出撤銷 |
| | test_session_cookie_is_httponly | Cookie 屬性 |
| | test_login_is_throttled_after_five_failures | 暴力破解 |
| | test_login_is_throttled_per_ip_across_accounts | 換帳號猜同一密碼，同一 IP 20 次後擋下 |
| | test_docs_can_be_turned_off | `ENABLE_DOCS=false` 時 Swagger 與 OpenAPI 不存在 |
| | test_invoice_input_is_validated | 8 種輸入錯誤 |
| | test_direct_api_calls_get_server_side_validation_in_chinese | 繞過前端直接呼叫 API 仍受後端驗證，錯誤訊息為中文 |
| | test_status_filter_rejects_unknown_values | 查詢注入 |
| | test_simulator_is_absent_unless_enabled | 模擬端點預設不存在 |
| test_assign.py | test_payment_from_a_new_wallet_can_be_assigned | 客戶換錢包付款，手動指派後轉為已入帳 |
| | test_late_payment_to_expired_invoice_can_be_assigned | 逾期後才付款可指派 |
| | test_partial_assignment_to_expired_invoice_stays_expired | 逾期請款單只補部分仍維持逾期 |
| | test_same_payment_cannot_be_assigned_twice | 同一筆款項不能指派兩次（409） |
| | test_cannot_assign_to_a_settled_invoice | 已結清的請款單不能再指派（409） |
| | test_cannot_assign_across_merchants | 不能指派別家的款項，也不能指派到別家的請款單（404） |
| | test_reorged_unmatched_payment_leaves_the_list_and_cannot_be_assigned | 被回滾的未對應款項自動移除、不能指派 |
| | test_reorg_after_manual_assignment_reverts_it | 指派後發生 reorg，金額會被扣回 |
| | test_overpaid_amount_is_reported | 多付金額會回報 |
| test_hardening.py | test_login_sets_a_readable_csrf_cookie | CSRF cookie 可讀、SameSite=Strict；session cookie 仍是 httpOnly |
| | test_state_change_without_csrf_header_is_refused | 不帶 CSRF 標頭的寫入請求回 403，且仍帶安全標頭 |
| | test_wrong_csrf_header_is_refused | 猜錯的 CSRF 值回 403，偽造的登出沒有生效 |
| | test_reads_and_webhooks_do_not_need_csrf | 讀取與 webhook（改用 HMAC）不需要 CSRF |
| | test_me_reissues_a_missing_csrf_cookie | 舊 session 沒有 CSRF cookie 時會自動補發 |
| | test_password_policy | 長度、常見密碼、重複字元、包含 Email 帳號名稱 |
| | test_change_password_logs_out_other_devices | 變更密碼後本裝置保持登入，其他裝置被登出，舊密碼失效 |
| | test_change_password_rejects_weak_or_wrong | 目前密碼錯誤或新密碼太弱回 400 |
| | test_change_password_is_throttled | 目前密碼猜錯 5 次後回 429 |
| | test_failed_logins_are_reported_at_next_login | 下次登入回報失敗次數、鎖定與 IP，只回報一次 |
| | test_audit_log_records_security_events | 安全紀錄依時間倒序 |
| | test_audit_log_is_private_to_each_merchant | 只看得到自己的紀錄 |
| | test_rejected_webhooks_are_audited_without_the_body | 被拒絕的 webhook 留下紀錄，但不記錄內容 |
| test_simulator.py | test_scenarios_end_to_end | 8 個模擬情境串成完整流程 |
| | test_signature_is_not_returned_in_full | 簽章截斷 |

## 六、未涵蓋範圍

- **PostgreSQL / Docker Compose：** 本機未跑（Docker 引擎沒有回應），改由 GitHub Actions 在每次推送時以 Docker Compose 啟動，跑 `concurrency_check.py` 與 `verify_flows.py`，已通過。
- **與真實 base-usdc-indexer 和區塊鏈的串接：** 未實測。事件與簽章格式依它的原始碼實作，並由模擬器和指令腳本驗證。
- **並行壓力測試：** `python scripts/concurrency_check.py` 以 20 條執行緒同時送 webhook。SQLite 本機已通過（修正前會少算 7 USDC，見下方）；PostgreSQL 由 CI 在 Docker Compose 上執行。
  - 發現的問題：SQLite 的 Python 驅動預設在第一次寫入才開始交易，兩個請求會讀到同一個已付金額，後寫的蓋掉先寫的。修正為每個交易以 `BEGIN IMMEDIATE` 開始。
- **瀏覽器相容性：** 只在 Edge（Chromium）上確認，以及 390px 寬的手機版面。
