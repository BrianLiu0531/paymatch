import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router-dom";
import { api, type ChainEvent, type Invoice } from "../api";
import { Empty, ErrorBox, Loading } from "../components/Feedback";
import { formatDateTime, shortHex, STATUS_LABEL, usdc } from "../format";
import { POLL_MS } from "../hooks";

const ASSIGNABLE = new Set(["pending", "partial", "expired"]);

function AssignControl({
  event,
  invoices,
  onAssigned,
}: {
  event: ChainEvent;
  invoices: Invoice[];
  onAssigned: (invoice: Invoice, event: ChainEvent) => void;
}) {
  const queryClient = useQueryClient();
  const [invoiceId, setInvoiceId] = useState("");
  const assign = useMutation({
    mutationFn: () =>
      api<Invoice>(`/api/unmatched/${event.id}/assign`, { method: "POST", json: { invoiceId } }),
    onSuccess: (invoice) => {
      // The row leaves the list on refresh, so the confirmation lives on the page, not in the row.
      onAssigned(invoice, event);
      queryClient.invalidateQueries({ queryKey: ["unmatched"] });
      queryClient.invalidateQueries({ queryKey: ["invoices"] });
      queryClient.invalidateQueries({ queryKey: ["invoice", invoiceId] });
    },
  });

  if (invoices.length === 0) return <span className="muted small">沒有可指派的請款單</span>;

  return (
    <div>
      <div className="assign">
        <select
          value={invoiceId}
          onChange={(e) => setInvoiceId(e.target.value)}
          aria-label="選擇要入帳的請款單"
        >
          <option value="">選擇請款單…</option>
          {invoices.map((inv) => (
            <option key={inv.id} value={inv.id}>
              {(inv.memo || "（無備註）").slice(0, 16)}｜尚欠 {usdc(inv.remaining)}｜{STATUS_LABEL[inv.status]}
            </option>
          ))}
        </select>
        <button
          type="button"
          className="btn btn-primary btn-small"
          disabled={!invoiceId || assign.isPending}
          onClick={() => assign.mutate()}
        >
          {assign.isPending ? "指派中…" : "指派"}
        </button>
      </div>
      {assign.error && <span className="row-msg err">{assign.error.message}</span>}
    </div>
  );
}

export default function UnmatchedPage() {
  const unmatched = useQuery({
    queryKey: ["unmatched"],
    queryFn: () => api<{ events: ChainEvent[] }>("/api/unmatched"),
    refetchInterval: POLL_MS,
  });
  const invoices = useQuery({
    queryKey: ["invoices", "all"],
    queryFn: () => api<{ invoices: Invoice[] }>("/api/invoices"),
  });
  const assignable = (invoices.data?.invoices ?? []).filter((i) => ASSIGNABLE.has(i.status));
  const [done, setDone] = useState<{ invoice: Invoice; event: ChainEvent } | null>(null);

  return (
    <section className="card">
      <div className="section-head">
        <h2>未對應款項</h2>
        <span className="muted small">每 3 秒自動更新</span>
      </div>
      <p className="muted">
        已確認打到你收款地址、但沒有自動對上請款單的轉帳。常見原因：客戶換了錢包付款、請款單已逾期，或已付清後又多轉一筆。
        確認是哪張請款單的款項後，可以手動指派入帳；被 reorg 回滾的轉帳會自動從這裡移除。
      </p>

      {done && (
        <div className="alert alert-success" role="status">
          <span>
            已將 {usdc(done.event.value)} USDC 入帳到「
            <Link to={`/invoices/${done.invoice.id}`}>{done.invoice.memo || "請款單"}</Link>」，目前狀態：
            {STATUS_LABEL[done.invoice.status]}
          </span>
        </div>
      )}

      {unmatched.isPending ? (
        <Loading />
      ) : unmatched.error ? (
        <ErrorBox error={unmatched.error} onRetry={() => unmatched.refetch()} />
      ) : unmatched.data.events.length === 0 ? (
        <Empty>目前沒有未對應款項。</Empty>
      ) : (
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>收到時間</th>
                <th>付款地址</th>
                <th>金額（USDC）</th>
                <th>交易</th>
                <th>說明</th>
                <th>處理</th>
              </tr>
            </thead>
            <tbody>
              {unmatched.data.events.map((e) => (
                <tr key={e.id}>
                  <td>{formatDateTime(e.receivedAt)}</td>
                  <td className="mono" title={e.from}>
                    {shortHex(e.from)}
                  </td>
                  <td className="num">{usdc(e.value)}</td>
                  <td className="mono" title={e.txHash}>
                    {shortHex(e.txHash, 8, 6)}
                  </td>
                  <td className="wrap">{e.note}</td>
                  <td>
                    <AssignControl event={e} invoices={assignable} onAssigned={(invoice, event) => setDone({ invoice, event })} />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
