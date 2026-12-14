import { Link } from "@tanstack/react-router";
import { BookOpenCheck, Bot, Inbox, LayoutDashboard, Lock, Settings, Ship } from "lucide-react";
import logo from "@/assets/logo.png";
import { useTranslation } from "react-i18next";
import { useAgentSessions, useAgentStatus } from "@/hooks/use-agent";
import { useTickets } from "@/hooks/use-tickets";
import { useAuth } from "@/lib/auth-store";

const linkCls =
  "group flex items-center gap-3 rounded-lg px-3 py-2 text-sm font-medium text-sidebar-foreground transition-colors hover:bg-sidebar-accent hover:text-sidebar-accent-foreground";
const activeCls =
  "bg-sidebar-accent text-sidebar-accent-foreground shadow-[inset_3px_0_0_var(--color-sidebar-primary)]";

export function AppSidebar() {
  const { t } = useTranslation();
  const { user } = useAuth();
  const { data: newTickets } = useTickets({ status: "NEW" });
  const { data: agentStatus } = useAgentStatus();
  const agentOff = agentStatus?.agent === "off";
  const agentOn = agentStatus?.agent === "on";
  const { data: agentSessions } = useAgentSessions(agentOn);
  const waiting = agentSessions?.filter((s) => s.status === "WAITING").length ?? 0;

  return (
    <aside className="sticky top-0 flex h-screen w-60 shrink-0 flex-col bg-sidebar px-3 py-5 max-lg:w-16">
      <div className="mb-8 flex items-center gap-2.5 px-2">
        <img src={logo} alt="" width={36} height={36} className="size-9 shrink-0 drop-shadow-sm" />
        <div className="max-lg:hidden">
          <div className="font-semibold tracking-tight text-sidebar-accent-foreground">
            {t("app.name")}
          </div>
          <div className="text-[11px] text-sidebar-foreground/70">{t("app.tagline")}</div>
        </div>
      </div>
      <nav className="flex flex-1 flex-col gap-1" aria-label="Main">
        <Link to="/tickets" className={linkCls} activeProps={{ className: activeCls }}>
          <Inbox className="size-4 shrink-0" aria-hidden />
          <span className="flex-1 max-lg:hidden">{t("nav.tickets")}</span>
          {!!newTickets?.length && (
            <span className="rounded-full bg-sidebar-primary px-1.5 text-[11px] font-semibold tabular-nums text-sidebar-primary-foreground animate-pulse-ring max-lg:hidden">
              {newTickets.length}
            </span>
          )}
        </Link>
        <Link to="/fleet" className={linkCls} activeProps={{ className: activeCls }}>
          <LayoutDashboard className="size-4 shrink-0" aria-hidden />
          <span className="max-lg:hidden">{t("nav.fleet")}</span>
        </Link>
        <Link to="/learnings" className={linkCls} activeProps={{ className: activeCls }}>
          <BookOpenCheck className="size-4 shrink-0" aria-hidden />
          <span className="max-lg:hidden">{t("nav.learnings")}</span>
        </Link>
        {agentOff ? (
          <span
            className="flex cursor-not-allowed items-center gap-3 rounded-lg px-3 py-2 text-sm font-medium text-sidebar-foreground/45"
            aria-disabled="true"
            title={t("agents.navLocked")}
          >
            <Bot className="size-4 shrink-0" aria-hidden />
            <span className="flex-1 max-lg:hidden">{t("nav.agents")}</span>
            <Lock className="size-3.5 shrink-0 max-lg:hidden" aria-hidden />
          </span>
        ) : (
          <Link to="/agents" className={linkCls} activeProps={{ className: activeCls }}>
            <Bot className="size-4 shrink-0" aria-hidden />
            <span className="flex-1 max-lg:hidden">{t("nav.agents")}</span>
            {waiting > 0 && (
              <span className="rounded-full bg-sidebar-primary px-1.5 text-[11px] font-semibold tabular-nums text-sidebar-primary-foreground max-lg:hidden">
                {waiting}
              </span>
            )}
          </Link>
        )}
        {user?.role === "admin" && (
          <Link to="/settings/vessels" className={linkCls} activeProps={{ className: activeCls }}>
            <Ship className="size-4 shrink-0" aria-hidden />
            <span className="max-lg:hidden">{t("nav.vessels")}</span>
          </Link>
        )}
        <Link to="/settings/channels" className={`${linkCls} mt-auto`} activeProps={{ className: activeCls }}>
          <Settings className="size-4 shrink-0" aria-hidden />
          <span className="max-lg:hidden">{t("nav.settings")}</span>
        </Link>
      </nav>
    </aside>
  );
}
