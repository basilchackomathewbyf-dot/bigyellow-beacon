import { createFileRoute, useNavigate } from "@tanstack/react-router";
import { useTranslation } from "react-i18next";
import { Bot } from "lucide-react";
import { useAgentSessions, useAgentStatus } from "@/hooks/use-agent";
import { dateTime, relTime } from "@/lib/format";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { PageHeader, Pill } from "@/components/beacon/chips";
import type { AgentSessionStatus } from "@/api/types";

export const Route = createFileRoute("/_shell/agents/")({
  head: () => ({
    meta: [
      { property: "og:type", content: "website" },
      { name: "twitter:card", content: "summary_large_image" },
      { title: "Agent sessions — Beacon Dashboard" },
      {
        name: "description",
        content: "AI proposals for near-miss decisions. A person confirms every action.",
      },
      { property: "og:title", content: "Agent sessions — Beacon Dashboard" },
      {
        property: "og:description",
        content: "AI proposals for near-miss decisions. A person confirms every action.",
      },
    ],
  }),
  component: AgentsPage,
});

const statusTone: Record<AgentSessionStatus, "NEW" | "mid" | "IN_REVIEW" | "CLOSED" | "high"> = {
  WAITING: "NEW",
  CHANGES_REQUESTED: "mid",
  AGREED: "IN_REVIEW",
  DISMISSED: "CLOSED",
  FAILED: "high",
};

function AgentsPage() {
  const { t } = useTranslation();
  const navigate = useNavigate();
  const { data: status } = useAgentStatus();
  const agentOn = status?.agent === "on";
  const { data, isLoading, isError, refetch } = useAgentSessions(agentOn);

  if (status && !agentOn) {
    return (
      <div>
        <PageHeader title={t("agents.title")} subtitle={t("agents.subtitle")} />
        <div className="surface-card p-10 text-center text-muted-foreground">
          {t("agents.disabled")}
        </div>
      </div>
    );
  }

  return (
    <div>
      <PageHeader title={t("agents.title")} subtitle={t("agents.subtitle")} />
      <div className="surface-card overflow-hidden">
        <table className="w-full text-sm">
          <thead className="border-b bg-muted/50">
            <tr>
              {(["ticket", "vessel", "title", "status", "version", "updated"] as const).map((k) => (
                <th
                  key={k}
                  className="h-10 px-3 text-left text-xs font-semibold uppercase tracking-wide text-muted-foreground"
                >
                  {t(`agents.col.${k}`)}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {isLoading && (
              <tr>
                <td colSpan={6} className="p-3">
                  <Skeleton className="h-24 w-full" />
                </td>
              </tr>
            )}
            {isError && (
              <tr>
                <td colSpan={6} className="p-8 text-center" role="alert">
                  <p className="mb-3 text-muted-foreground">{t("common.error")}</p>
                  <Button variant="outline" onClick={() => refetch()}>
                    {t("common.retry")}
                  </Button>
                </td>
              </tr>
            )}
            {data?.length === 0 && (
              <tr>
                <td colSpan={6} className="p-10 text-center text-muted-foreground">
                  <Bot className="mx-auto mb-2 size-6 opacity-40" aria-hidden />
                  {t("agents.empty")}
                </td>
              </tr>
            )}
            {data?.map((s) => (
              <tr
                key={s.id}
                onClick={() => navigate({ to: "/agents/$sessionId", params: { sessionId: s.id } })}
                className="h-12 cursor-pointer border-b last:border-0 hover:bg-primary-soft/60"
              >
                <td className="px-3 font-mono text-xs text-primary">
                  {s.ticket_no ?? s.ticket_id}
                </td>
                <td className="px-3 text-muted-foreground">{s.vessel_name ?? "—"}</td>
                <td className="max-w-80 truncate px-3 font-medium">{s.ticket_title ?? "—"}</td>
                <td className="px-3">
                  <Pill tone={statusTone[s.status]}>{t(`agents.status.${s.status}`)}</Pill>
                </td>
                <td className="px-3 tabular-nums text-muted-foreground">
                  {s.proposal_version ? t("agents.proposal", { n: s.proposal_version }) : "—"}
                </td>
                <td className="px-3 text-muted-foreground">
                  {s.updated_at ? (
                    <span title={relTime(s.updated_at)}>
                      {dateTime(s.updated_at)}
                      <span className="ml-1 text-xs">({relTime(s.updated_at)})</span>
                    </span>
                  ) : (
                    "—"
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
