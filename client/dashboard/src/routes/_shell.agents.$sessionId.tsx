import { createFileRoute, Link } from "@tanstack/react-router";
import { useState } from "react";
import { useTranslation } from "react-i18next";
import {
  ArrowLeft,
  Bot,
  Check,
  Loader2,
  MessageSquare,
  RefreshCw,
  Rocket,
  Send,
  ThumbsDown,
  ThumbsUp,
  Undo2,
  X,
} from "lucide-react";
import type { AgentMessage, AgentProposal, AgentSession } from "@/api/types";
import { PhotoFrame } from "@/components/beacon/photo-frame";
import {
  useAgentAgree,
  useAgentAsk,
  useAgentDisagree,
  useAgentPublish,
  useAgentRegenerate,
  useAgentSession,
  useAgentSuggest,
} from "@/hooks/use-agent";
import { mediaUrl } from "@/api/config";
import { dateTime, relTime } from "@/lib/format";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { Textarea } from "@/components/ui/textarea";
import { Input } from "@/components/ui/input";
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
  AlertDialogTrigger,
} from "@/components/ui/alert-dialog";
import { AiBadge, Pill } from "@/components/beacon/chips";

export const Route = createFileRoute("/_shell/agents/$sessionId")({
  head: () => ({
    meta: [
      { title: "Agent session — Beacon Dashboard" },
      {
        name: "description",
        content: "Review an AI proposal for a near-miss. Nothing happens until you confirm.",
      },
      { property: "og:title", content: "Agent session — Beacon Dashboard" },
      {
        property: "og:description",
        content: "Review an AI proposal for a near-miss. Nothing happens until you confirm.",
      },
    ],
  }),
  component: AgentSessionPage,
});

function ProposalCard({ session, proposal }: { session: AgentSession; proposal: AgentProposal }) {
  const { t } = useTranslation();
  const lesson = proposal.lesson;
  return (
    <div className="surface-card space-y-4 p-5">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 className="text-sm font-semibold">
          {t("agents.proposal", { n: session.proposal_version ?? 1 })}
        </h2>
        <AiBadge>{t("agents.aiNote", { model: session.model ?? "—" })}</AiBadge>
      </div>

      <div className="grid gap-3 sm:grid-cols-2">
        <div className="rounded-xl border bg-card p-3.5">
          <div className="mb-1 text-xs font-semibold text-muted-foreground">
            {t("agents.decision")}
          </div>
          <Pill tone={proposal.decision === "accept" ? "IN_REVIEW" : "high"}>
            {proposal.decision === "accept"
              ? t("agents.decisionAccept")
              : t("agents.decisionReject")}
          </Pill>
          <p className="mt-2 text-sm leading-relaxed text-muted-foreground">
            {proposal.decision_reason}
          </p>
        </div>
        <div className="rounded-xl border bg-card p-3.5">
          <div className="mb-1 text-xs font-semibold text-muted-foreground">
            {t("agents.audience")}
          </div>
          <div className="text-sm font-medium">
            {t(`agents.audienceMode.${proposal.audience_mode}`)}
            {proposal.audience_vessel_ids.length > 0 &&
              ` · ${proposal.audience_vessel_ids.join(", ")}`}
            {` · ${proposal.rank_filter}`}
          </div>
          <p className="mt-2 text-sm leading-relaxed text-muted-foreground">
            {proposal.audience_reason}
          </p>
        </div>
      </div>

      <div className="grid gap-3 sm:grid-cols-2">
        <div className="rounded-xl bg-muted/50 p-3.5 text-sm">
          <div className="mb-1 text-xs font-semibold text-muted-foreground">
            {t("agents.severityCheck")}
          </div>
          <span className="font-medium">{proposal.severity_suggestion.suggested}</span>
          <p className="mt-1 text-xs text-muted-foreground">
            {proposal.severity_suggestion.reason}
          </p>
        </div>
        <div className="rounded-xl bg-muted/50 p-3.5 text-sm">
          <div className="mb-1 text-xs font-semibold text-muted-foreground">
            {t("agents.ismCheck")}
          </div>
          <span className="font-medium">{proposal.ism_suggestion.suggested}</span>
          <p className="mt-1 text-xs text-muted-foreground">{proposal.ism_suggestion.reason}</p>
        </div>
      </div>

      <div className="rounded-xl border bg-card p-3.5">
        <div className="mb-1 text-xs font-semibold text-muted-foreground">{t("agents.reply")}</div>
        <p className="text-sm leading-relaxed">{proposal.reply}</p>
      </div>

      <div className="rounded-xl border border-ai-border bg-ai p-4">
        <div className="mb-2 flex items-center justify-between gap-2">
          <div className="text-xs font-semibold text-ai-foreground">{t("agents.lesson")}</div>
          {lesson.priority === "urgent" && <Pill tone="high">{t("learn.priority.urgent")}</Pill>}
        </div>
        <h3 className="text-base font-semibold">{lesson.title}</h3>
        <p className="mt-1 text-xs text-muted-foreground">{lesson.context}</p>
        <p className="mt-2 text-sm leading-relaxed">{lesson.situation}</p>
        <div className="mt-3 grid gap-2 sm:grid-cols-2">
          <div className="rounded-lg bg-card p-3">
            <div className="mb-1.5 text-xs font-semibold text-severity-low">
              {t("agents.doPoints")}
            </div>
            <ul className="space-y-1 text-sm">
              {lesson.do_points.map((d) => (
                <li key={d} className="flex gap-1.5">
                  <Check className="mt-0.5 size-3.5 shrink-0 text-severity-low" aria-hidden />
                  {d}
                </li>
              ))}
            </ul>
          </div>
          <div className="rounded-lg bg-card p-3">
            <div className="mb-1.5 text-xs font-semibold text-severity-high">
              {t("agents.dontPoints")}
            </div>
            <ul className="space-y-1 text-sm">
              {lesson.dont_points.map((d) => (
                <li key={d} className="flex gap-1.5">
                  <X className="mt-0.5 size-3.5 shrink-0 text-severity-high" aria-hidden />
                  {d}
                </li>
              ))}
            </ul>
          </div>
        </div>
        <div className="mt-3 rounded-lg bg-card p-3">
          <div className="mb-1 text-xs font-semibold text-muted-foreground">
            {t("agents.check")}
          </div>
          <p className="text-sm font-medium">{lesson.check_question}</p>
          <div className="mt-1.5 space-y-1">
            {lesson.check_options.map((o, i) => (
              <div
                key={o}
                className={
                  i === lesson.check_answer_index
                    ? "rounded border border-seaglass bg-seaglass-soft px-2.5 py-1.5 text-xs"
                    : "rounded border px-2.5 py-1.5 text-xs"
                }
              >
                {o}
              </div>
            ))}
          </div>
        </div>
      </div>
    </div>
  );
}

function messageSource(message: AgentMessage): string {
  const payload = message.payload;
  if (!payload || typeof payload !== "object" || !("source" in payload)) return "";
  const source = payload.source;
  return typeof source === "string" ? source : "";
}

function Thread({ messages }: { messages: AgentMessage[] }) {
  const { t } = useTranslation();
  const who = (m: AgentMessage) =>
    m.role === "agent"
      ? t("agents.agent")
      : m.role === "reviewer"
        ? t("agents.you")
        : t("agents.system");
  return (
    <div className="surface-card p-5">
      <h2 className="mb-3 text-sm font-semibold">{t("agents.thread")}</h2>
      <ol className="space-y-2.5">
        {messages.map((m) => (
          <li key={m.id} className="flex gap-2.5 text-sm">
            <span
              className={`mt-0.5 grid size-6 shrink-0 place-items-center rounded-full ${m.role === "agent" ? "bg-ai text-ai-foreground" : "bg-muted text-muted-foreground"}`}
            >
              {m.role === "agent" ? (
                <Bot className="size-3.5" aria-hidden />
              ) : (
                <MessageSquare className="size-3.5" aria-hidden />
              )}
            </span>
            <div className="min-w-0 flex-1">
              <div className="flex items-center gap-2 text-xs text-muted-foreground">
                <span className="font-semibold text-foreground">{who(m)}</span>
                {m.kind === "proposal" && <span>{t("agents.proposal", { n: m.version })}</span>}
                {m.role === "reviewer" && (
                  <span>{messageSource(m) === "teams" ? t("agents.viaTeams") : t("agents.viaDashboard")}</span>
                )}
                <span title={relTime(m.created_at)}>{dateTime(m.created_at)}</span>
                <span>{relTime(m.created_at)}</span>
              </div>
              <p className="leading-relaxed">{m.body}</p>
            </div>
          </li>
        ))}
      </ol>
    </div>
  );
}

function SessionMedia({ session }: { session: AgentSession }) {
  const { t } = useTranslation();
  const photos = session.photos ?? [];
  const lesson = (session.lesson_media ?? []).filter((item) => item.url);
  if (photos.length === 0 && lesson.length === 0) {
    return (
      <div className="surface-card p-4 text-sm text-muted-foreground">
        {t("agents.noMedia")}
      </div>
    );
  }
  return (
    <div className="surface-card space-y-3 p-4">
      <h2 className="text-sm font-semibold">{t("agents.media")}</h2>
      {photos.length > 0 && (
        <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
          {photos.map((url) => (
            <PhotoFrame key={url} src={mediaUrl(url) ?? url} className="aspect-video w-full rounded-lg object-cover" />
          ))}
        </div>
      )}
      {lesson.length > 0 && (
        <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
          {lesson.map((item) =>
            item.kind === "video" ? (
              <video key={item.id} src={mediaUrl(item.url) ?? item.url} className="aspect-video w-full rounded-lg object-cover" controls muted />
            ) : (
              <img key={item.id} src={mediaUrl(item.url) ?? item.url} alt="" className="aspect-video w-full rounded-lg object-cover" />
            ),
          )}
        </div>
      )}
    </div>
  );
}

function AgentSessionPage() {
  const { sessionId } = Route.useParams();
  const { t } = useTranslation();
  const { data: s, isLoading } = useAgentSession(sessionId);
  const agree = useAgentAgree();
  const disagree = useAgentDisagree();
  const suggest = useAgentSuggest();
  const regenerate = useAgentRegenerate();
  const publish = useAgentPublish();
  const ask = useAgentAsk();
  const [note, setNote] = useState("");
  const [question, setQuestion] = useState("");
  const [suggestOpen, setSuggestOpen] = useState(false);

  if (isLoading || !s) {
    return <Skeleton className="h-64 w-full rounded-2xl" />;
  }

  const waiting = s.status === "WAITING";
  const pending =
    agree.isPending || disagree.isPending || suggest.isPending || regenerate.isPending;

  return (
    <div className="space-y-5">
      <Link
        to="/agents"
        className="inline-flex items-center gap-1.5 text-sm text-muted-foreground hover:text-foreground"
      >
        <ArrowLeft className="size-4" aria-hidden /> {t("agents.title")}
      </Link>

      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-lg font-semibold">
            <span className="font-mono text-primary">{s.ticket_no ?? s.ticket_id}</span>
            {s.ticket_title && <span className="ml-2">{s.ticket_title}</span>}
          </h1>
          <p className="text-sm text-muted-foreground">{s.vessel_name ?? "—"}</p>
        </div>
        <div className="flex items-center gap-2">
          <Pill
            tone={
              s.status === "WAITING"
                ? "NEW"
                : s.status === "AGREED"
                  ? "IN_REVIEW"
                  : s.status === "FAILED"
                    ? "high"
                    : "CLOSED"
            }
          >
            {t(`agents.status.${s.status}`)}
          </Pill>
          <Link
            to="/tickets/$ticketId"
            params={{ ticketId: s.ticket_id }}
            className="text-sm text-primary hover:underline"
          >
            {t("agents.openTicket")}
          </Link>
          {s.learning_id && (
            <Link
              to="/learnings/$learningId"
              params={{ learningId: s.learning_id }}
              className="text-sm text-primary hover:underline"
            >
              {t("agents.openLearning")}
            </Link>
          )}
        </div>
      </div>

      {s.status === "FAILED" && (
        <div className="surface-card space-y-3 p-6 text-sm" role="alert">
          <p className="text-muted-foreground">{s.error || t("agents.failed")}</p>
          <Button
            variant="outline"
            disabled={regenerate.isPending}
            onClick={() => regenerate.mutate({ id: s.id })}
          >
            {regenerate.isPending ? <Loader2 className="animate-spin" /> : <RefreshCw />}{" "}
            {t("agents.regenerate")}
          </Button>
        </div>
      )}

      <SessionMedia session={s} />

      {s.proposal && <ProposalCard session={s} proposal={s.proposal} />}

      {waiting && (
        <div className="surface-card flex flex-wrap items-center gap-2 p-4">
          <Button
            onClick={() => agree.mutate({ id: s.id })}
            disabled={pending}
            title={t("agents.agreeDesc")}
          >
            {agree.isPending ? <Loader2 className="animate-spin" /> : <ThumbsUp />}{" "}
            {t("agents.agree")}
          </Button>
          <Button
            variant="outline"
            onClick={() => disagree.mutate({ id: s.id })}
            disabled={pending}
            title={t("agents.disagreeDesc")}
          >
            <ThumbsDown /> {t("agents.disagree")}
          </Button>
          <Button variant="outline" onClick={() => setSuggestOpen((v) => !v)} disabled={pending}>
            <Undo2 /> {t("agents.suggest")}
          </Button>
          <Button
            variant="outline"
            onClick={() => regenerate.mutate({ id: s.id })}
            disabled={pending}
          >
            {regenerate.isPending ? <Loader2 className="animate-spin" /> : <RefreshCw />}{" "}
            {t("agents.regenerate")}
          </Button>
        </div>
      )}

      {waiting && suggestOpen && (
        <div className="surface-card space-y-2 p-4">
          <Textarea
            value={note}
            onChange={(e) => setNote(e.target.value)}
            placeholder={t("agents.suggestPlaceholder")}
            aria-label={t("agents.suggest")}
          />
          <div className="flex justify-end">
            <Button
              disabled={!note.trim() || suggest.isPending}
              onClick={() =>
                suggest.mutate(
                  { id: s.id, note: note.trim() },
                  {
                    onSuccess: () => {
                      setNote("");
                      setSuggestOpen(false);
                    },
                  },
                )
              }
            >
              {suggest.isPending ? <Loader2 className="animate-spin" /> : <Send />}{" "}
              {t("agents.suggestSend")}
            </Button>
          </div>
        </div>
      )}

      {s.status === "AGREED" && s.learning_id && (
        <div className="surface-card flex flex-wrap items-center justify-between gap-3 p-4">
          <p className="text-sm text-muted-foreground">{t("agents.publishDesc")}</p>
          <AlertDialog>
            <AlertDialogTrigger asChild>
              <Button disabled={publish.isPending}>
                {publish.isPending ? <Loader2 className="animate-spin" /> : <Rocket />}{" "}
                {t("agents.publish")}
              </Button>
            </AlertDialogTrigger>
            <AlertDialogContent>
              <AlertDialogHeader>
                <AlertDialogTitle>{t("agents.publish")}</AlertDialogTitle>
                <AlertDialogDescription>{t("learn.publishDesc")}</AlertDialogDescription>
              </AlertDialogHeader>
              <AlertDialogFooter>
                <AlertDialogCancel>{t("common.cancel")}</AlertDialogCancel>
                <AlertDialogAction onClick={() => publish.mutate(s.id)}>
                  {t("agents.publish")}
                </AlertDialogAction>
              </AlertDialogFooter>
            </AlertDialogContent>
          </AlertDialog>
        </div>
      )}

      {s.messages && s.messages.length > 0 && <Thread messages={s.messages} />}

      <form
        className="surface-card flex items-center gap-2 p-3"
        onSubmit={(e) => {
          e.preventDefault();
          if (!question.trim()) return;
          ask.mutate({ id: s.id, text: question.trim() }, { onSuccess: () => setQuestion("") });
        }}
      >
        <Input
          value={question}
          onChange={(e) => setQuestion(e.target.value)}
          placeholder={t("agents.askPlaceholder")}
          aria-label={t("agents.ask")}
        />
        <Button type="submit" disabled={!question.trim() || ask.isPending}>
          {ask.isPending ? <Loader2 className="animate-spin" /> : <Send />} {t("agents.ask")}
        </Button>
      </form>
    </div>
  );
}
