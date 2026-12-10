import { useQuery } from "@tanstack/react-query";
import { Link, useParams } from "react-router-dom";
import { api, ApiError, type InvoiceDetail } from "../api";
import { Empty, ErrorBox, Loading, StatusBadge } from "../components/Feedback";
import SimulatorPanel from "../components/SimulatorPanel";
import {
  EVENT_TYPE_LABEL,
  formatDate,
  formatDateTime,
  OUTCOME_LABEL,
  progressPercent,
  shortHex,
  STATUS_LABEL,
  usdc,
} from "../format";
import { POLL_MS, useConfig } from "../hooks";

export default function InvoiceDetailPage() {
  const { id = "" } = useParams();
  const config = useConfig();
  const detail = useQuery({
    queryKey: ["invoice", id],
    queryFn: () => api<InvoiceDetail>(`/api/invoices/${encodeURIComponent(id)}`),
    refetchInterval: POLL_MS,
  });

  if (detail.isPending) return <Loading />;
  if (detail.error instanceof ApiError && detail.error.status === 404) {
    return (
      <div className="card">
        <h2>找不到這張請款單</h2>
        <p className="muted">它可能不存在，或不屬於目前登入的商家。</p>
        <Link to="/">← 回到請款單列表</Link>
      </div>
    );
  }
  if (detail.error) return <ErrorBox error={detail.error} onRetry={() => detail.refetch()} />;

  const { invoice: inv, history, events } = detail.data;
  const pct = progressPercent(inv.paidUnits, inv.amountUnits);

  return (
    <div className="stack">
      <Link to="/" className="back">
        ← 請款單列表
      </Link>

      <section className="card">
        <div className="section-head">
          <div>
            <h2>{inv.memo || "（無備註）"}</h2>
            <span className="muted small mono">請款單 {inv.id}</span>
          </div>
          <StatusBadge status={inv.status} />
        </div>
        <div className="summary">
          <div>
            <span className="muted small">應收</span>
            <strong className="big">{usdc(inv.amount)}</strong>
            <span className="muted small">USDC</span>
          </div>
          <div>
            <span className="muted small">已入帳</span>
            <strong className="big">{usdc(inv.paid)}</strong>
            <span className="muted small">USDC</span>
          </div>
          {inv.overpaid !== "0.00" ? (
            <div className="summary-warn">
              <span className="small">多付（待退款）</span>
              <strong className="big">{usdc(inv.overpaid)}</strong>
              <span className="small">USDC</span>
            </div>
          ) : (
            <div>
              <span className="muted small">尚欠</span>
              <strong className="big">{usdc(inv.remaining)}</strong>
              <span className="muted small">USDC</span>
            </div>
          )}
        </div>
        <div className="progress progress-large" role="progressbar" aria-valuenow={pct} aria-valuemin={0} aria-valuemax={100}>
          <div style={{ width: `${pct}%` }} />
        </div>
        <dl className="facts">
          <dt>客戶付款地址</dt>
          <dd className="mono">{inv.payerAddress}</dd>
          <dt>付款期限</dt>
          <dd>{formatDate(inv.dueAt)}</dd>
          <dt>建立時間</dt>
          <dd>{formatDateTime(inv.createdAt)}</dd>
        </dl>
      </section>

      <div className="detail-grid">
        <div className="stack">
          <section className="card">
            <h2>狀態歷程</h2>
            <ol className="timeline">
              {[...history].reverse().map((h) => (
                <li key={h.id}>
                  <div className="timeline-head">
                    <strong>
                      {h.fromStatus ? `${STATUS_LABEL[h.fromStatus]} → ` : ""}
                      {STATUS_LABEL[h.toStatus]}
                    </strong>
                    <span className="muted small">{formatDateTime(h.at)}</span>
                  </div>
                  <span>{h.reason}</span>
                  {h.eventId && (
                    <span className="muted small mono" title={h.eventId}>
                      事件 {shortHex(h.eventId, 24, 6)}
                    </span>
                  )}
                </li>
              ))}
            </ol>
          </section>

          <section className="card">
            <h2>鏈上事件</h2>
            {events.length === 0 ? (
              <Empty>尚未收到這張請款單的鏈上事件。</Empty>
            ) : (
              <div className="table-wrap">
                <table>
                  <thead>
                    <tr>
                      <th>收到時間</th>
                      <th>類型</th>
                      <th>金額（USDC）</th>
                      <th>結果</th>
                      <th>交易</th>
                    </tr>
                  </thead>
                  <tbody>
                    {[...events].reverse().map((e) => (
                      <tr key={e.id}>
                        <td>{formatDateTime(e.receivedAt)}</td>
                        <td>{EVENT_TYPE_LABEL[e.type]}</td>
                        <td className="num">{usdc(e.value)}</td>
                        <td>
                          <span className={`outcome outcome-${e.outcome}`}>{OUTCOME_LABEL[e.outcome]}</span>
                        </td>
                        <td className="mono" title={e.txHash}>
                          {shortHex(e.txHash, 8, 6)}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>
        </div>

        {config.data?.simulatorEnabled && <SimulatorPanel invoiceId={inv.id} status={inv.status} />}
      </div>
    </div>
  );
}
