import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { Navigate, useNavigate } from "react-router-dom";
import { api, type LoginResult } from "../api";
import { NOTICE_KEY } from "../components/Layout";
import { useMe } from "../hooks";

const DEMO_ACCOUNTS = [
  { label: "示範商家 A：小安設計工作室", email: "demo@paymatch.test", password: "Demo1234!" },
  { label: "示範商家 B：別家工作室", email: "other@paymatch.test", password: "Other1234!" },
];

export default function LoginPage() {
  const me = useMe();
  const queryClient = useQueryClient();
  const navigate = useNavigate();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [formError, setFormError] = useState<string | null>(null);

  const login = useMutation({
    mutationFn: (body: { email: string; password: string }) =>
      api<LoginResult>("/api/auth/login", { method: "POST", json: body }),
    onSuccess: ({ securityNotice, ...merchant }) => {
      if (securityNotice) sessionStorage.setItem(NOTICE_KEY, JSON.stringify(securityNotice));
      queryClient.setQueryData(["me"], merchant);
      navigate("/", { replace: true });
    },
  });

  if (me.data) return <Navigate to="/" replace />;

  function submit(e: FormEvent) {
    e.preventDefault();
    if (!/^\S+@\S+\.\S+$/.test(email.trim())) return setFormError("請輸入有效的 Email");
    if (!password) return setFormError("請輸入密碼");
    setFormError(null);
    login.mutate({ email: email.trim(), password });
  }

  const error = formError ?? (login.error instanceof Error ? login.error.message : null);

  return (
    <div className="login-wrap">
      <form className="card login-card" onSubmit={submit} noValidate>
        <div className="brand brand-large">
          <span className="brand-mark" aria-hidden="true">PM</span>
          <span>
            PayMatch <small>鏈上收款對帳</small>
          </span>
        </div>
        <p className="muted">USDC 收款自動對應請款單，達確認門檻才入帳，reorg 自動回滾。</p>

        <label className="field">
          <span>Email</span>
          <input type="email" autoComplete="username" value={email} onChange={(e) => setEmail(e.target.value)} />
        </label>
        <label className="field">
          <span>密碼</span>
          <input
            type="password"
            autoComplete="current-password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
          />
        </label>

        {error && (
          <div className="alert alert-error" role="alert">
            {error}
          </div>
        )}

        <button type="submit" className="btn btn-primary btn-block" disabled={login.isPending}>
          {login.isPending ? "登入中…" : "登入"}
        </button>

        <div className="demo-accounts">
          <span className="muted">測試帳號（皆為虛構資料）：</span>
          {DEMO_ACCOUNTS.map((a) => (
            <button
              key={a.email}
              type="button"
              className="btn btn-ghost btn-small"
              onClick={() => {
                setEmail(a.email);
                setPassword(a.password);
                setFormError(null);
              }}
            >
              {a.label}
            </button>
          ))}
        </div>
      </form>
    </div>
  );
}
