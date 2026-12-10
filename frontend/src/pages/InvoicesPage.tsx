import { useQuery } from "@tanstack/react-query";
import { Link, useSearchParams } from "react-router-dom";
import { api, type Invoice, type InvoiceStatus } from "../api";
import CreateInvoiceForm from "../components/CreateInvoiceForm";
import { Empty, ErrorBox, Loading, StatusBadge } from "../components/Feedback";
import { formatDate, progressPercent, shortHex, STATUS_LABEL, usdc } from "../format";
import { POLL_MS } from "../hooks";

const FILTERS: (InvoiceStatus | "all")[] = ["all", "pending", "partial", "paid", "overpaid", "expired"];

export default function InvoicesPage() {
  const [params, setParams] = useSearchParams();
  const filter = (params.get("status") as InvoiceStatus | null) ?? "all";

  const invoices = useQuery({
    queryKey: ["invoices", filter],
    queryFn: () =>
      api<{ invoices: Invoice[] }>(filter === "all" ? "/api/invoices" : `/api/invoices?status=${filter}`),
    refetchInterval: POLL_MS,
  });

  return (
    <div className="stack">
      <CreateInvoiceForm />

      <section className="card">
        <div className="section-head">
          <h2>請款單</h2>
          <span className="muted small">每 3 秒自動更新</span>
        </div>
        <div className="tabs" role="tablist" aria-label="依狀態篩選">
          {FILTERS.map((f) => (
            <button
              key={f}
              type="button"
              role="tab"
              aria-selected={filter === f}
              className={filter === f ? "tab active" : "tab"}
              onClick={() => setParams(f === "all" ? {} : { status: f })}
            >
              {f === "all" ? "全部" : STATUS_LABEL[f]}
            </button>
          ))}
        </div>

        {invoices.isPending ? (
          <Loading />
        ) : invoices.error ? (
          <ErrorBox error={invoices.error} onRetry={() => invoices.refetch()} />
        ) : invoices.data.invoices.length === 0 ? (
          <Empty>{filter === "all" ? "還沒有請款單，先在上方建立一張。" : "沒有符合此狀態的請款單。"}</Empty>
        ) : (
          <ul className="invoice-list">
            {invoices.data.invoices.map((inv) => (
              <li key={inv.id}>
                <Link to={`/invoices/${inv.id}`} className="invoice-row">
                  <div className="invoice-main">
                    <strong>{inv.memo || "（無備註）"}</strong>
                    <span className="muted small mono">付款地址 {shortHex(inv.payerAddress)}</span>
                  </div>
                  <div className="invoice-amount">
                    <span>
                      {usdc(inv.paid)} / <strong>{usdc(inv.amount)}</strong> USDC
                    </span>
                    <div className="progress" aria-hidden="true">
                      <div style={{ width: `${progressPercent(inv.paidUnits, inv.amountUnits)}%` }} />
                    </div>
                  </div>
                  <div className="invoice-meta">
                    <StatusBadge status={inv.status} />
                    <span className="muted small">期限 {formatDate(inv.dueAt)}</span>
                  </div>
                </Link>
              </li>
            ))}
          </ul>
        )}
      </section>
    </div>
  );
}
