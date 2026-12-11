import { Navigate, Route, Routes } from "react-router-dom";
import { ApiError } from "./api";
import Layout from "./components/Layout";
import { ErrorBox, Loading } from "./components/Feedback";
import { useMe } from "./hooks";
import InvoiceDetailPage from "./pages/InvoiceDetailPage";
import InvoicesPage from "./pages/InvoicesPage";
import LoginPage from "./pages/LoginPage";
import SecurityPage from "./pages/SecurityPage";
import UnmatchedPage from "./pages/UnmatchedPage";

function RequireAuth() {
  const me = useMe();
  if (me.isPending) return <Loading text="確認登入狀態…" />;
  if (me.error instanceof ApiError && me.error.status === 401) return <Navigate to="/login" replace />;
  if (me.error) return <ErrorBox error={me.error} onRetry={() => me.refetch()} />;
  return <Layout merchant={me.data} />;
}

export default function App() {
  return (
    <Routes>
      <Route path="/login" element={<LoginPage />} />
      <Route element={<RequireAuth />}>
        <Route index element={<InvoicesPage />} />
        <Route path="invoices/:id" element={<InvoiceDetailPage />} />
        <Route path="unmatched" element={<UnmatchedPage />} />
        <Route path="security" element={<SecurityPage />} />
      </Route>
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  );
}
