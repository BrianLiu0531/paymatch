import { useMutation, useQueryClient } from "@tanstack/react-query";
import { NavLink, Outlet, useNavigate } from "react-router-dom";
import { api, type Merchant } from "../api";
import { shortHex } from "../format";
import { useConfig } from "../hooks";

export default function Layout({ merchant }: { merchant: Merchant }) {
  const config = useConfig();
  const queryClient = useQueryClient();
  const navigate = useNavigate();
  const logout = useMutation({
    mutationFn: () => api<void>("/api/auth/logout", { method: "POST" }),
    onSettled: () => {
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
        <Outlet />
      </main>
    </div>
  );
}
