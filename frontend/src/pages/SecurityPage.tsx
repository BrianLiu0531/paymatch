import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { api, ApiError, type AuditEntry } from "../api";
import { Empty, ErrorBox, Loading } from "../components/Feedback";
import { formatDateTime } from "../format";

const ACTION_LABEL: Record<string, string> = {
  "login.success": "登入成功",
  "login.failed": "登入失敗",
  "login.locked": "帳號暫時鎖定",
  logout: "登出",
  "password.changed": "變更密碼",
  "password.failed": "變更密碼失敗",
  "invoice.created": "建立請款單",
  "unmatched.assigned": "手動指派款項",
};
const WARN_ACTIONS = new Set(["login.failed", "login.locked", "password.failed"]);

type Fields = { currentPassword: string; newPassword: string; confirm: string };
type FieldErrors = Partial<Record<keyof Fields, string>>;
const EMPTY: Fields = { currentPassword: "", newPassword: "", confirm: "" };

function PasswordForm() {
  const queryClient = useQueryClient();
  const [fields, setFields] = useState<Fields>(EMPTY);
  const [errors, setErrors] = useState<FieldErrors>({});
  const [done, setDone] = useState(false);

  const change = useMutation({
    mutationFn: (body: { currentPassword: string; newPassword: string }) =>
      api<void>("/api/auth/password", { method: "POST", json: body }),
    onSuccess: () => {
      setDone(true);
      setFields(EMPTY);
      queryClient.invalidateQueries({ queryKey: ["audit"] });
    },
    onError: (err) => {
      if (err instanceof ApiError && err.fields) setErrors(err.fields as FieldErrors);
      queryClient.invalidateQueries({ queryKey: ["audit"] });
    },
  });

  function set<K extends keyof Fields>(key: K, value: string) {
    setFields((f) => ({ ...f, [key]: value }));
    setErrors((e) => ({ ...e, [key]: undefined }));
  }

  function submit(e: FormEvent) {
    e.preventDefault();
    setDone(false);
    const found: FieldErrors = {};
    if (!fields.currentPassword) found.currentPassword = "請輸入目前密碼";
    if (fields.newPassword.length < 10) found.newPassword = "密碼至少需要 10 個字元";
    if (fields.confirm !== fields.newPassword) found.confirm = "兩次輸入的新密碼不一致";
    setErrors(found);
    if (Object.keys(found).length) return;
    change.mutate({ currentPassword: fields.currentPassword, newPassword: fields.newPassword });
  }

  const serverError = change.error instanceof ApiError && !change.error.fields ? change.error.message : null;

  return (
    <form className="card" onSubmit={submit} noValidate>
      <h2>變更密碼</h2>
      <p className="hint">至少 10 個字元，不可是常見密碼或包含 Email 帳號名稱。變更後，其他裝置會被登出。</p>
      <div className="form-grid">
        <label className="field field-wide">
          <span>目前密碼</span>
          <input
            type="password"
            autoComplete="current-password"
            value={fields.currentPassword}
            onChange={(e) => set("currentPassword", e.target.value)}
            aria-invalid={!!errors.currentPassword}
          />
          {errors.currentPassword && <em className="field-error">{errors.currentPassword}</em>}
        </label>
        <label className="field">
          <span>新密碼</span>
          <input
            type="password"
            autoComplete="new-password"
            value={fields.newPassword}
            onChange={(e) => set("newPassword", e.target.value)}
            aria-invalid={!!errors.newPassword}
          />
          {errors.newPassword && <em className="field-error">{errors.newPassword}</em>}
        </label>
        <label className="field">
          <span>再輸入一次新密碼</span>
          <input
            type="password"
            autoComplete="new-password"
            value={fields.confirm}
            onChange={(e) => set("confirm", e.target.value)}
            aria-invalid={!!errors.confirm}
          />
          {errors.confirm && <em className="field-error">{errors.confirm}</em>}
        </label>
      </div>
      {serverError && (
        <div className="alert alert-error" role="alert">
          {serverError}
        </div>
      )}
      {done && (
        <div className="alert alert-success" role="status">
          密碼已變更，其他裝置已登出。
        </div>
      )}
      <button type="submit" className="btn btn-primary" style={{ marginTop: 12 }} disabled={change.isPending}>
        {change.isPending ? "變更中…" : "變更密碼"}
      </button>
    </form>
  );
}

function AuditLog() {
  const audit = useQuery({
    queryKey: ["audit"],
    queryFn: () => api<{ entries: AuditEntry[] }>("/api/audit"),
  });

  return (
    <section className="card">
      <div className="section-head">
        <h2>安全紀錄</h2>
        <span className="muted small">最近 100 筆</span>
      </div>
      <p className="hint">登入、密碼變更與手動指派款項都會留下紀錄。看到不認得的登入，請立即變更密碼。</p>
      {audit.isPending ? (
        <Loading />
      ) : audit.error ? (
        <ErrorBox error={audit.error} onRetry={() => audit.refetch()} />
      ) : audit.data.entries.length === 0 ? (
        <Empty>目前沒有紀錄。</Empty>
      ) : (
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>時間</th>
                <th>動作</th>
                <th>來源 IP</th>
                <th>說明</th>
              </tr>
            </thead>
            <tbody>
              {audit.data.entries.map((e) => (
                <tr key={e.id}>
                  <td>{formatDateTime(e.at)}</td>
                  <td>
                    <span className={WARN_ACTIONS.has(e.action) ? "badge badge-expired" : undefined}>
                      {ACTION_LABEL[e.action] ?? e.action}
                    </span>
                  </td>
                  <td className="mono">{e.ip}</td>
                  <td className="wrap">{e.detail}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}

export default function SecurityPage() {
  return (
    <div className="stack">
      <PasswordForm />
      <AuditLog />
    </div>
  );
}
