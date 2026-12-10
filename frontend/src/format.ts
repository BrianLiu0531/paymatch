import type { ChainEvent, EventResult, InvoiceStatus } from "./api";

export const STATUS_LABEL: Record<InvoiceStatus, string> = {
  pending: "待付款",
  partial: "部分付款",
  paid: "已入帳",
  overpaid: "多付（待退款）",
  expired: "逾期",
};

export const OUTCOME_LABEL: Record<EventResult["outcome"], string> = {
  credited: "已入帳",
  unmatched: "未對應",
  reverted: "已回滾",
  ignored: "已忽略",
  duplicate: "重複事件，未處理",
};

export const EVENT_TYPE_LABEL: Record<ChainEvent["type"], string> = {
  "transfer.confirmed": "轉帳確認",
  "transfer.reverted": "reorg 回滾",
};

const dateTime = new Intl.DateTimeFormat("zh-TW", {
  timeZone: "Asia/Taipei",
  year: "numeric",
  month: "2-digit",
  day: "2-digit",
  hour: "2-digit",
  minute: "2-digit",
  second: "2-digit",
  hour12: false,
});

const dateOnly = new Intl.DateTimeFormat("zh-TW", {
  timeZone: "Asia/Taipei",
  year: "numeric",
  month: "2-digit",
  day: "2-digit",
});

export const formatDateTime = (iso: string) => dateTime.format(new Date(iso));
export const formatDate = (iso: string) => dateOnly.format(new Date(iso));

export function shortHex(value: string, head = 6, tail = 4): string {
  return value.length <= head + tail + 1 ? value : `${value.slice(0, head)}…${value.slice(-tail)}`;
}

export function usdc(amount: string): string {
  const [whole, frac = "00"] = amount.replace("-", "").split(".");
  const sign = amount.startsWith("-") ? "-" : "";
  return `${sign}${Number(whole).toLocaleString("en-US")}.${frac}`;
}

export function progressPercent(paidUnits: string, amountUnits: string): number {
  const paid = BigInt(paidUnits);
  const amount = BigInt(amountUnits);
  if (amount <= 0n || paid <= 0n) return 0;
  return Math.min(100, Number((paid * 100n) / amount));
}

export function randomAddress(): string {
  const bytes = crypto.getRandomValues(new Uint8Array(20));
  return "0x" + Array.from(bytes, (b) => b.toString(16).padStart(2, "0")).join("");
}
