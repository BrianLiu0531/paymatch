import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { Link } from "react-router-dom";
import { api, ApiError, type Invoice } from "../api";
import { randomAddress } from "../format";

type Fields = { payerAddress: string; amount: string; dueInDays: string; memo: string };
type FieldErrors = Partial<Record<keyof Fields, string>>;

const EMPTY: Fields = { payerAddress: "", amount: "", dueInDays: "14", memo: "" };

// Mirrors the server rules for fast feedback; the server still validates everything.
function validate(f: Fields): FieldErrors {
  const errors: FieldErrors = {};
  if (!/^0x[0-9a-fA-F]{40}$/.test(f.payerAddress.trim()))
    errors.payerAddress = "錢包地址格式錯誤：需為 0x 開頭的 40 位十六進位字元";
  if (!/^\d{1,7}(\.\d{1,6})?$/.test(f.amount.trim())) errors.amount = "請輸入正數，最多 6 位小數";
  else if (Number(f.amount) <= 0) errors.amount = "金額必須大於 0";
  if (f.memo.length > 200) errors.memo = "備註最多 200 字";
  return errors;
}

export default function CreateInvoiceForm() {
  const queryClient = useQueryClient();
  const [fields, setFields] = useState<Fields>(EMPTY);
  const [errors, setErrors] = useState<FieldErrors>({});
  const [created, setCreated] = useState<Invoice | null>(null);

  const create = useMutation({
    mutationFn: (body: object) => api<Invoice>("/api/invoices", { method: "POST", json: body }),
    onSuccess: (invoice) => {
      setCreated(invoice);
      setFields(EMPTY);
      queryClient.invalidateQueries({ queryKey: ["invoices"] });
    },
    onError: (err) => {
      if (err instanceof ApiError && err.fields) setErrors(err.fields as FieldErrors);
    },
  });

  function set<K extends keyof Fields>(key: K, value: string) {
    setFields((f) => ({ ...f, [key]: value }));
    setErrors((e) => ({ ...e, [key]: undefined }));
  }

  function submit(e: FormEvent) {
    e.preventDefault();
    setCreated(null);
    const found = validate(fields);
    setErrors(found);
    if (Object.keys(found).length) return;
    create.mutate({
      payerAddress: fields.payerAddress.trim(),
      amount: fields.amount.trim(),
      dueInDays: Number(fields.dueInDays),
      memo: fields.memo.trim(),
    });
  }

  const serverError = create.error instanceof ApiError && !create.error.fields ? create.error.message : null;

  return (
    <form className="card" onSubmit={submit} noValidate>
      <h2>建立請款單</h2>
      <div className="form-grid">
        <label className="field field-wide">
          <span>客戶付款地址</span>
          <div className="input-row">
            <input
              value={fields.payerAddress}
              onChange={(e) => set("payerAddress", e.target.value)}
              placeholder="0x…"
              aria-invalid={!!errors.payerAddress}
              spellCheck={false}
            />
            <button type="button" className="btn btn-ghost btn-small" onClick={() => set("payerAddress", randomAddress())}>
              產生測試地址
            </button>
          </div>
          {errors.payerAddress && <em className="field-error">{errors.payerAddress}</em>}
        </label>
        <label className="field">
          <span>金額（USDC）</span>
          <input
            inputMode="decimal"
            value={fields.amount}
            onChange={(e) => set("amount", e.target.value)}
            placeholder="例如 1200 或 350.5"
            aria-invalid={!!errors.amount}
          />
          {errors.amount && <em className="field-error">{errors.amount}</em>}
        </label>
        <label className="field">
          <span>付款期限</span>
          <select value={fields.dueInDays} onChange={(e) => set("dueInDays", e.target.value)}>
            <option value="7">7 天</option>
            <option value="14">14 天</option>
            <option value="30">30 天</option>
          </select>
        </label>
        <label className="field field-wide">
          <span>備註（選填）</span>
          <input
            value={fields.memo}
            maxLength={200}
            onChange={(e) => set("memo", e.target.value)}
            placeholder="例如：官網改版第二期"
            aria-invalid={!!errors.memo}
          />
          {errors.memo && <em className="field-error">{errors.memo}</em>}
        </label>
      </div>

      {serverError && (
        <div className="alert alert-error" role="alert">
          {serverError}
        </div>
      )}
      {created && (
        <div className="alert alert-success" role="status">
          已建立請款單 {created.amount} USDC。<Link to={`/invoices/${created.id}`}>查看並模擬付款 →</Link>
        </div>
      )}

      <div className="form-actions">
        <button type="submit" className="btn btn-primary" disabled={create.isPending}>
          {create.isPending ? "建立中…" : "建立請款單"}
        </button>
      </div>
    </form>
  );
}
