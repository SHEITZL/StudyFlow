import { useEffect, useId, useState, type ReactNode } from "react";
import { Link, useLocation } from "react-router-dom";
import { useMe } from "../auth";
import { useI18n, type MessageKey } from "../i18n";

type Menu = "material" | "master" | "admin" | "profile" | "compact";
type NavigationLink = { path: string; label: MessageKey };
type NavigationGroup = { menu: Menu; label: MessageKey; links: NavigationLink[] };

const directLinks: NavigationLink[] = [
  { path: "/dashboard", label: "nav.dashboard" },
  { path: "/", label: "nav.studies" },
  { path: "/orders", label: "nav.orders" },
];

const workGroups: NavigationGroup[] = [
  { menu: "material", label: "nav.material", links: [
    { path: "/deliveries", label: "nav.deliveries" },
    { path: "/stock", label: "nav.stock" },
    { path: "/results", label: "nav.results" },
    { path: "/assignments", label: "nav.assignments" },
  ] },
  { menu: "master", label: "nav.masterData", links: [
    { path: "/templates", label: "nav.templates" },
    { path: "/articles", label: "nav.articles" },
    { path: "/assay-sets", label: "nav.sets" },
  ] },
];

function isCurrent(pathname: string, path: string): boolean {
  if (path === "/") return pathname === "/" || pathname.startsWith("/studies/");
  return pathname === path || pathname.startsWith(`${path}/`);
}

export default function AppHeader({ canUsers, canAudit, onFeedback }: {
  canUsers: boolean;
  canAudit: boolean;
  onFeedback: () => void;
}) {
  const { t, toggle } = useI18n();
  const { user } = useMe();
  const { pathname } = useLocation();
  const id = useId();
  const [open, setOpen] = useState<Menu | null>(null);
  const groups = [...workGroups];
  if (canUsers || canAudit) {
    const links: NavigationLink[] = [];
    if (canUsers) links.push({ path: "/users", label: "nav.users" });
    if (canAudit) links.push({ path: "/audit", label: "nav.audit" });
    groups.push({ menu: "admin", label: "nav.admin", links });
  }

  useEffect(() => setOpen(null), [pathname]);

  useEffect(() => {
    if (!open) return;
    const menuId = `${id}-${open}`;
    const close = () => setOpen(null);
    const outside = (event: Event) => {
      if (!document.getElementById(menuId)?.contains(event.target as Node)) close();
    };
    const escape = (event: KeyboardEvent) => {
      if (event.key !== "Escape") return;
      event.preventDefault();
      close();
      document.getElementById(`${menuId}-button`)?.focus();
    };
    document.addEventListener("pointerdown", outside);
    document.addEventListener("focusin", outside);
    document.addEventListener("keydown", escape);
    window.addEventListener("resize", close);
    return () => {
      document.removeEventListener("pointerdown", outside);
      document.removeEventListener("focusin", outside);
      document.removeEventListener("keydown", escape);
      window.removeEventListener("resize", close);
    };
  }, [open, id]);

  const navLink = ({ path, label }: NavigationLink) => (
    <Link key={path} to={path} aria-current={isCurrent(pathname, path) ? "page" : undefined} onClick={() => setOpen(null)}>
      {t(label)}
    </Link>
  );
  const dropdown = (menu: Menu, label: MessageKey, children: ReactNode, active = false) => {
    const menuId = `${id}-${menu}`;
    return (
      <div key={menu} className={`app-dropdown app-dropdown-${menu}`} id={menuId}>
        <button
          type="button" className="app-nav-trigger" id={`${menuId}-button`}
          aria-expanded={open === menu} aria-controls={`${menuId}-panel`}
          aria-current={active ? "location" : undefined}
          onClick={() => setOpen((current) => current === menu ? null : menu)}
        >
          {t(label)} <span className="app-nav-caret" aria-hidden="true">▾</span>
        </button>
        <div className="app-dropdown-panel" id={`${menuId}-panel`} hidden={open !== menu}>
          {children}
        </div>
      </div>
    );
  };

  const profile = (
    <div className="app-profile">
      <strong>{user.display_name || user.username}</strong>
      <span>{t(`role.${user.role}`)}</span>
      <button type="button" aria-label={`${t("nav.language")}: ${t("lang.switch")}`} onClick={toggle}>
        {t("lang.switch")}
      </button>
    </div>
  );

  return (
    <header className="app-header">
      <strong className="app-brand">StudyFlow</strong>
      <nav className="app-nav-wide" aria-label={t("nav.primary")}>
        {directLinks.map(navLink)}
        {groups.map((group) => dropdown(group.menu, group.label, group.links.map(navLink),
          group.links.some((link) => isCurrent(pathname, link.path))))}
      </nav>
      <div className="app-nav-compact">
        {dropdown("compact", "nav.menu", <>
          <nav aria-label={t("nav.primary")}>
            {directLinks.map(navLink)}
            {groups.map((group) => (
              <div className="app-compact-group" key={group.menu}>
                <h2>{t(group.label)}</h2>
                {group.links.map(navLink)}
              </div>
            ))}
          </nav>
          <div className="app-compact-group">
            <h2>{t("nav.profile")}</h2>
            {profile}
          </div>
        </>)}
      </div>
      <div className="app-header-actions">
        <button type="button" className="app-feedback-button" onClick={() => { setOpen(null); onFeedback(); }}>
          {t("feedback.title")}
        </button>
        <div className="app-profile-wide">{dropdown("profile", "nav.profile", profile)}</div>
      </div>
    </header>
  );
}
