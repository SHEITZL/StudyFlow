import { lazy, Suspense, useState } from "react";
import { Route, Routes, useLocation } from "react-router-dom";
import { AuthGate, useCan } from "./auth";
import { useI18n, type MessageKey } from "./i18n";
import AppHeader from "./components/AppHeader";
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

const FeedbackComposer = lazy(() => import("./components/FeedbackComposer"));
const FeedbackPage = lazy(() => import("./pages/FeedbackPages").then((pages) => ({ default: pages.FeedbackPage })));
const FeedbackEntryPage = lazy(() => import("./pages/FeedbackPages").then((pages) => ({ default: pages.FeedbackEntryPage })));
const feedbackAreas: Record<string, MessageKey> = {
  dashboard: "nav.dashboard", studies: "nav.studies", orders: "nav.orders", deliveries: "nav.deliveries",
  stock: "nav.stock", results: "nav.results", assignments: "nav.assignments", templates: "nav.templates",
  articles: "nav.articles", "assay-sets": "nav.sets", users: "nav.users", audit: "nav.audit", feedback: "feedback.title",
};

function Shell() {
  const { t } = useI18n();
  const canUsers = useCan("RM-52");
  const canAudit = useCan("RM-13");
  const { pathname } = useLocation();
  const [feedbackArea, setFeedbackArea] = useState<string | null>(null);
  const [feedbackRevision, setFeedbackRevision] = useState(0);
  const openFeedback = () => setFeedbackArea(t(feedbackAreas[pathname.split("/")[1]] ?? "nav.studies"));

  return (
    <div className="shell">
      <AppHeader canUsers={canUsers} canAudit={canAudit} onFeedback={openFeedback} />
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
          <Route path="/feedback" element={
            <Suspense fallback={<p role="status">{t("common.loading")}</p>}>
              <FeedbackPage onNew={openFeedback} revision={feedbackRevision} />
            </Suspense>
          } />
          <Route path="/feedback/:id" element={
            <Suspense fallback={<p role="status">{t("common.loading")}</p>}><FeedbackEntryPage /></Suspense>
          } />
          <Route path="/users" element={canUsers ? <UsersPage /> : <StudiesPage />} />
          <Route path="/audit" element={canAudit ? <AuditPage /> : <StudiesPage />} />
          <Route path="*" element={<StudiesPage />} />
        </Routes>
      </main>
      {feedbackArea !== null && (
        <Suspense fallback={<p role="status" className="feedback-loading">{t("common.loading")}</p>}>
          <FeedbackComposer suggestedArea={feedbackArea} onClose={() => setFeedbackArea(null)}
            onCreated={() => setFeedbackRevision((value) => value + 1)} />
        </Suspense>
      )}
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
