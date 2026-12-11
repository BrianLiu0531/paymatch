export type InvoiceStatus = "pending" | "partial" | "paid" | "overpaid" | "expired";

export interface Merchant {
  id: number;
  name: string;
  email: string;
  receiveAddress: string;
}

export interface SecurityNotice {
  failedAttempts: number;
  locked: boolean;
  lastFailedAt: string;
  lastFailedIp: string;
}

export interface LoginResult extends Merchant {
  securityNotice: SecurityNotice | null;
}

export interface AuditEntry {
  id: number;
  action: string;
  ip: string;
  detail: string;
  at: string;
}

export interface Invoice {
  id: string;
  payerAddress: string;
  amount: string;
  paid: string;
  remaining: string;
  overpaid: string;
  amountUnits: string;
  paidUnits: string;
  status: InvoiceStatus;
  memo: string;
  dueAt: string;
  createdAt: string;
}

export interface HistoryItem {
  id: number;
  fromStatus: InvoiceStatus | null;
  toStatus: InvoiceStatus;
  reason: string;
  eventId: string | null;
  at: string;
}

export interface ChainEvent {
  id: number;
  eventId: string;
  type: "transfer.confirmed" | "transfer.reverted";
  outcome: "credited" | "unmatched" | "reverted" | "ignored";
  note: string;
  txHash: string;
  blockNumber: number;
  from: string;
  to: string;
  value: string;
  invoiceId: string | null;
  receivedAt: string;
}

export interface InvoiceDetail {
  invoice: Invoice;
  history: HistoryItem[];
  events: ChainEvent[];
}

export type Scenario =
  | "pay_full"
  | "pay_partial"
  | "overpay"
  | "replay"
  | "forged"
  | "stale"
  | "reorg"
  | "unknown_payer";

export interface EventResult {
  eventId: string;
  outcome: "credited" | "unmatched" | "reverted" | "ignored" | "duplicate";
  message: string;
  invoiceId?: string;
}

export interface SimulationResult {
  scenario: Scenario;
  sent: { headers: Record<string, string>; event: Record<string, unknown> };
  response: {
    status: number;
    body: { results?: EventResult[]; error?: { code: string; message: string } };
  };
  invoice: Invoice;
}

export interface PublicConfig {
  simulatorEnabled: boolean;
  chainId: number;
}

export class ApiError extends Error {
  constructor(
    public status: number,
    public code: string,
    message: string,
    public fields?: Record<string, string>,
  ) {
    super(message);
  }
}

interface RequestOptions extends Omit<RequestInit, "body"> {
  json?: unknown;
}

export async function api<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const { json, ...init } = options;
  const headers: Record<string, string> = { Accept: "application/json" };
  if (json !== undefined) headers["Content-Type"] = "application/json";
  const method = (init.method ?? "GET").toUpperCase();
  if (method !== "GET" && method !== "HEAD") {
    // Double-submit CSRF: echo the readable cookie the server set at login.
    const csrf = document.cookie.match(/(?:^|;s*)pm_csrf=([^;]+)/)?.[1];
    if (csrf) headers["X-CSRF-Token"] = decodeURIComponent(csrf);
  }

  let res: Response;
  try {
    res = await fetch(path, {
      ...init,
      headers,
      credentials: "same-origin",
      body: json === undefined ? undefined : JSON.stringify(json),
    });
  } catch {
    throw new ApiError(0, "network_error", "無法連線到伺服器，請確認後端是否已啟動");
  }
  if (res.status === 204) return undefined as T;

  const data = await res.json().catch(() => null);
  if (!res.ok) {
    const err = data?.error;
    throw new ApiError(res.status, err?.code ?? "http_error", err?.message ?? `請求失敗（${res.status}）`, err?.fields);
  }
  return data as T;
}
