import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router-dom";
import { api, ApiError, type InvoiceStatus, type Scenario, type SimulationResult } from "../api";
import { OUTCOME_LABEL, STATUS_LABEL } from "../format";

interface ScenarioSpec {
  id: Scenario;
  label: string;
  expect: string;
}

const NORMAL: ScenarioSpec[] = [
  { id: "pay_full", label: "付清剩餘金額", expect: "預期 200，入帳並轉為已入帳" },
  { id: "pay_partial", label: "只付一半", expect: "預期 200，轉為部分付款" },
  { id: "overpay", label: "多付 5 USDC", expect: "預期 200，標記多付待退款" },
];

const ABNORMAL: ScenarioSpec[] = [
  { id: "replay", label: "重送上一個事件", expect: "預期 200 但標示重複，金額不變" },
  { id: "forged", label: "偽造簽章", expect: "預期 401，什麼都不改" },
  { id: "stale", label: "10 分鐘前的請求重放", expect: "預期 401，時間戳記過期" },
  { id: "reorg", label: "reorg 回滾上一筆入帳", expect: "預期 200，扣回該筆金額" },
  { id: "unknown_payer", label: "陌生地址付款", expect: "預期 200，列入未對應款項" },
];

const LABEL = Object.fromEntries([...NORMAL, ...ABNORMAL].map((s) => [s.id, s.label])) as Record<Scenario, string>;

interface LogEntry {
  key: number;
  scenario: Scenario;
  status: number;
  summary: string;
  after?: string;
  otherInvoiceId?: string;
}

function summarize(result: SimulationResult, invoiceId: string): LogEntry {
  const { response } = result;
  const first = response.body.results?.[0];
  const summary = first
    ? `${OUTCOME_LABEL[first.outcome]}${first.message ? `：${first.message}` : ""}`
    : (response.body.error?.message ?? "");
  return {
    key: Date.now() + Math.random(),
    scenario: result.scenario,
    status: response.status,
    summary,
    after: STATUS_LABEL[result.invoice.status],
    // Matching is first-in-first-out per payer address, so a payment can land on an older invoice.
    otherInvoiceId: first?.invoiceId && first.invoiceId !== invoiceId ? first.invoiceId : undefined,
  };
}

export default function SimulatorPanel({ invoiceId, status }: { invoiceId: string; status: InvoiceStatus }) {
  // Once settled or expired, a payment from this payer has no open invoice to land on.
  const canPay = status === "pending" || status === "partial";
  const queryClient = useQueryClient();
  const [log, setLog] = useState<LogEntry[]>([]);

  const run = useMutation({
    mutationFn: (scenario: Scenario) =>
      api<SimulationResult>("/api/dev/simulate", { method: "POST", json: { invoiceId, scenario } }),
    onSuccess: (result) => setLog((l) => [summarize(result, invoiceId), ...l].slice(0, 8)),
    onError: (err, scenario) => {
      const status = err instanceof ApiError ? err.status : 0;
      setLog((l) => [{ key: Date.now(), scenario, status, summary: err.message }, ...l].slice(0, 8));
    },
    onSettled: () => {
      queryClient.invalidateQueries({ queryKey: ["invoice", invoiceId] });
      queryClient.invalidateQueries({ queryKey: ["invoices"] });
      queryClient.invalidateQueries({ queryKey: ["unmatched"] });
    },
  });

  const button = (s: ScenarioSpec, tone: string, enabled = true) => (
    <button
      key={s.id}
      type="button"
      className={`sim-btn ${tone}`}
      onClick={() => run.mutate(s.id)}
      disabled={run.isPending || !enabled}
    >
      <strong>{s.label}</strong>
      <span>{s.expect}</span>
    </button>
  );

  return (
    <section className="card sim">
      <h2>模擬控制台</h2>
      <p className="muted small">
        事件由伺服器以 webhook 金鑰簽章後，走與真實 indexer 相同的驗證流程。瀏覽器不持有金鑰，只指定情境。
      </p>

      <h3>正常情境</h3>
      <div className="sim-grid">{NORMAL.map((s) => button(s, "tone-normal", canPay))}</div>
      {!canPay && (
        <p className="muted small">這張請款單已結清或逾期，正常付款情境已停用；之後的款項會列入未對應款項。</p>
      )}
      <h3>異常與攻擊</h3>
      <div className="sim-grid">{ABNORMAL.map((s) => button(s, "tone-attack"))}</div>

      <h3>伺服器回應</h3>
      {log.length === 0 ? (
        <p className="muted small">按下任一情境，這裡會顯示 HTTP 狀態碼與處理結果。</p>
      ) : (
        <ol className="sim-log" aria-live="polite">
          {log.map((entry) => (
            <li key={entry.key}>
              <span className={`http http-${String(entry.status)[0]}xx`}>{entry.status || "—"}</span>
              <div>
                <strong>{LABEL[entry.scenario]}</strong>
                <span>{entry.summary}</span>
                {entry.otherInvoiceId && (
                  <span className="sim-warn">
                    這筆款項入帳到同一付款地址較早的未結請款單（先到先付規則）。
                    <Link to={`/invoices/${entry.otherInvoiceId}`}>查看那張請款單 →</Link>
                  </span>
                )}
                {entry.after && <span className="muted small">本請款單狀態：{entry.after}</span>}
              </div>
            </li>
          ))}
        </ol>
      )}
    </section>
  );
}
