import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link, NavLink, Outlet, useNavigate } from "react-router-dom";
import { api, type Merchant, type SecurityNotice } from "../api";
import { formatDateTime, shortHex } from "../format";

export const NOTICE_KEY = "pm_security_notice";

function readNotice(): SecurityNotice | null {
  try {
    return JSON.parse(sessionStorage.getItem(NOTICE_KEY) ?? "null");
  } catch {
    return null;
  }
}
import { useConfig } from "../hooks";

export default function Layout({ merchant }: { merchant: Merchant }) {
  const config = useConfig();
  const queryClient = useQueryClient();
  const navigate = useNavigate();
  const [notice, setNotice] = useState(readNotice);
  const dismiss = () => {
    sessionStorage.removeItem(NOTICE_KEY);
    setNotice(null);
  };
  const logout = useMutation({
    mutationFn: () => api<void>("/api/auth/logout", { method: "POST" }),
    onSettled: () => {
      sessionStorage.removeItem(NOTICE_KEY);
      queryClient.clear();
      navigate("/login", { replace: true });
    },
  });

  return (
    <div className="app">
      <header className="topbar">
        <div className="topbar-inner">
          <div className="brand">
            <span className="brand-mark" aria-hidden="true">PM</span>
            <span>
              PayMatch <small>鏈上收款對帳</small>
            </span>
          </div>
          <nav className="nav" aria-label="主要導覽">
            <NavLink to="/" end>
              請款單
            </NavLink>
            <NavLink to="/unmatched">未對應款項</NavLink>
            <NavLink to="/security">安全設定</NavLink>
          </nav>
          <div className="account">
            <div className="account-text">
              <strong>{merchant.name}</strong>
              <span title={merchant.receiveAddress}>收款地址 {shortHex(merchant.receiveAddress)}</span>
            </div>
            <button
              type="button"
              className="btn btn-ghost btn-small"
              onClick={() => logout.mutate()}
              disabled={logout.isPending}
            >
              登出
            </button>
          </div>
        </div>
      </header>
      {config.data?.simulatorEnabled && (
        <div className="devbar" role="note">
          開發模式：模擬器已開啟。鏈上事件為測試網格式的模擬資料，不涉及真實資金。
        </div>
      )}
      <main className="container">
        {notice && (
          <div className="alert alert-warn" role="alert">
            <span>
              上次登入後，你的帳號有 {notice.failedAttempts} 次登入失敗
              {notice.locked ? "，並曾因此被暫時鎖定" : ""}。最後一次在 {formatDateTime(notice.lastFailedAt)}
              ，來源 IP {notice.lastFailedIp}。如果不是你本人，請<Link to="/security" onClick={dismiss}>變更密碼</Link>。
            </span>
            <button type="button" className="btn btn-ghost btn-small" onClick={dismiss}>
              知道了
            </button>
          </div>
        )}
        <Outlet />
      </main>
    </div>
  );
}
