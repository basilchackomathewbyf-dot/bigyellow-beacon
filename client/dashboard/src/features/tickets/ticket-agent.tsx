import { Link } from "@tanstack/react-router";
import { useTranslation } from "react-i18next";
import { Bot } from "lucide-react";
import type { Ticket } from "@/api/types";
import { useAgentSessions, useAgentStatus } from "@/hooks/use-agent";
import { Pill } from "@/components/beacon/chips";

export function TicketAgent({ ticket }: { ticket: Ticket }) {
  const { t } = useTranslation();
  const { data: status } = useAgentStatus();
  const agentOn = status?.agent === "on";
  const { data: sessions } = useAgentSessions(agentOn);
  const session = sessions?.find((item) => item.ticket_id === ticket.id);

  return (
    <section className="surface-card flex flex-wrap items-center justify-between gap-3 p-4">
      <div className="flex items-start gap-3">
        <span className="grid size-8 place-items-center rounded-full bg-ai text-ai-foreground">
          <Bot className="size-4" aria-hidden />
        </span>
        <div>
          <h2 className="text-sm font-semibold">{t("agents.title")}</h2>
          <p className="text-sm text-muted-foreground">
            {!agentOn
              ? t("agents.offOnTicket")
              : session
                ? session.error || t("agents.onTicket")
                : t("agents.noSession")}
          </p>
        </div>
      </div>
      <div className="flex items-center gap-3">
        {session && (
          <Pill
            tone={
              session.status === "WAITING"
                ? "NEW"
                : session.status === "FAILED"
                  ? "high"
                  : session.status === "AGREED"
                    ? "IN_REVIEW"
                    : "CLOSED"
            }
          >
            {t(`agents.status.${session.status}`)}
          </Pill>
        )}
        {session ? (
          <Link to="/agents/$sessionId" params={{ sessionId: session.id }} className="text-sm text-primary hover:underline">
            {t("agents.openSession")}
          </Link>
        ) : (
          <Link to="/settings/channels" className="text-sm text-primary hover:underline">
            {t("nav.settings")}
          </Link>
        )}
      </div>
    </section>
  );
}
