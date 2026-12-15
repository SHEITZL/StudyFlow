import { NavLink, Route, Routes } from "react-router-dom";
import { AuthGate, useCan, useMe } from "./auth";
import { useI18n } from "./i18n";
import ArticlesPage from "./pages/ArticlesPage";
import AssaySetsPage from "./pages/AssaySetsPage";
import AuditPage from "./pages/AuditPage";
import { DeliveriesPage, DeliveryPage } from "./pages/DeliveriesPage";
import DeliveryNewPage from "./pages/DeliveryNewPage";
import { DeliveryImportPage } from "./pages/DeliveryImportPage";
import { ResultImportPage, ResultImportsPage } from "./pages/ResultImportPages";
import { DashboardPage, OpenAssignmentsPage } from "./pages/DashboardPages";
import StockPage from "./pages/StockPage";
import OrderNewPage from "./pages/OrderNewPage";
import OrderPage from "./pages/OrderPage";
import OrdersPage from "./pages/OrdersPage";
import StudiesPage from "./pages/StudiesPage";
import StudyPage from "./pages/StudyPage";
import TemplatesPage from "./pages/TemplatesPage";
import UsersPage from "./pages/UsersPage";

function Shell() {
  const { t, toggle } = useI18n();
  const { user } = useMe();
  const canUsers = useCan("RM-52");
  const canAudit = useCan("RM-13");
  const link = ({ isActive }: { isActive: boolean }) => (isActive ? "active" : undefined);

  return (
    <div className="shell">
      <header>
        <strong>StudyFlow</strong>
        <nav>
          <NavLink to="/dashboard" className={link}>{t("nav.dashboard")}</NavLink>
          <NavLink to="/" end className={link}>{t("nav.studies")}</NavLink>
          <NavLink to="/orders" className={link}>{t("nav.orders")}</NavLink>
          <NavLink to="/deliveries" className={link}>{t("nav.deliveries")}</NavLink>
          <NavLink to="/stock" className={link}>{t("nav.stock")}</NavLink>
          <NavLink to="/results" className={link}>{t("nav.results")}</NavLink>
          <NavLink to="/assignments" className={link}>{t("nav.assignments")}</NavLink>
          <NavLink to="/templates" className={link}>{t("nav.templates")}</NavLink>
          <NavLink to="/articles" className={link}>{t("nav.articles")}</NavLink>
          <NavLink to="/assay-sets" className={link}>{t("nav.sets")}</NavLink>
          {canUsers && <NavLink to="/users" className={link}>{t("nav.users")}</NavLink>}
          {canAudit && <NavLink to="/audit" className={link}>{t("nav.audit")}</NavLink>}
        </nav>
        <span className="spacer" />
        <span className="who">{user.display_name || user.username} ({t(`role.${user.role}`)})</span>
        <button onClick={toggle}>{t("lang.switch")}</button>
      </header>
      <main>
        <Routes>
          <Route path="/" element={<StudiesPage />} />
          <Route path="/studies/:id" element={<StudyPage />} />
          <Route path="/orders" element={<OrdersPage />} />
          <Route path="/orders/new" element={<OrderNewPage />} />
          <Route path="/orders/:id" element={<OrderPage />} />
          <Route path="/deliveries" element={<DeliveriesPage />} />
          <Route path="/deliveries/new" element={<DeliveryNewPage />} />
          <Route path="/deliveries/imports/:id" element={<DeliveryImportPage />} />
          <Route path="/results" element={<ResultImportsPage />} />
          <Route path="/results/:id" element={<ResultImportPage />} />
          <Route path="/assignments" element={<OpenAssignmentsPage />} />
          <Route path="/dashboard" element={<DashboardPage />} />
          <Route path="/deliveries/:id" element={<DeliveryPage />} />
          <Route path="/stock" element={<StockPage />} />
          <Route path="/templates" element={<TemplatesPage />} />
          <Route path="/articles" element={<ArticlesPage />} />
          <Route path="/assay-sets" element={<AssaySetsPage />} />
          <Route path="/users" element={canUsers ? <UsersPage /> : <StudiesPage />} />
          <Route path="/audit" element={canAudit ? <AuditPage /> : <StudiesPage />} />
          <Route path="*" element={<StudiesPage />} />
        </Routes>
      </main>
    </div>
  );
}

export default function App() {
  const { t } = useI18n();
  return (
    <AuthGate
      denied={(reason) => (
        <main className="denied">
          <h1>{t("access.denied")}</h1>
          <p>{reason === "not_registered" ? t("access.not_registered") : t("access.unverified")}</p>
        </main>
      )}
    >
      <Shell />
    </AuthGate>
  );
}
