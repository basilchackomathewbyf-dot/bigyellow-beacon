import { useEffect, useRef, useState, type ReactNode } from "react";
import { useTranslation } from "react-i18next";
import { Bot, MessageCircle, X } from "lucide-react";
import { Button } from "@/components/ui/button";
import { useAgentChat, useAgentStatus } from "@/hooks/use-agent";

type Turn = { role: "you" | "agent"; body: string };

const CONFIRM_NOTE = /(?:please note:\s*)?a shore reviewer must confirm[\s\S]*$/i;
const FIELD = (label: string) =>
  new RegExp(`(?:^|\\n)\\s*[-*]?\\s*\\*{0,2}(?:${label}):\\*{0,2}\\s*([^\\n]+)`, "i");

function fieldValue(text: string, ...labels: string[]): string {
  for (const label of labels) {
    const match = text.match(FIELD(label));
    if (match?.[1]) return match[1].replace(/\*\*/g, "").trim();
  }
  return "";
}

export function parseAgentReply(raw: string): { lead: string; proposal: string; reason: string } {
  const text = raw
    .replace(CONFIRM_NOTE, "")
    .replace(/(?:^|\n)\s*[-*]?\s*\*{0,2}Note:\*{0,2}\s*$/i, "")
    .trim();
  const proposal = fieldValue(text, "Proposal", "Recommendation", "Proposed Decision");
  const reason = fieldValue(text, "Reason");
  const lead = text
    .replace(new RegExp(FIELD("Proposal|Recommendation|Proposed Decision|Reason").source, "gi"), "")
    .replace(/\*\*/g, "")
    .trim();
  return { lead, proposal, reason };
}

function inline(text: string) {
  return text.split(/(\*\*[^*]+\*\*)/g).map((part, index) =>
    part.startsWith("**") && part.endsWith("**") ? (
      <strong key={index} className="font-semibold text-foreground">
        {part.slice(2, -2)}
      </strong>
    ) : (
      <span key={index}>{part.replace(/^\s*[-*]\s*/, "")}</span>
    ),
  );
}

const FACT_LINE = /^[-*]?\s*([A-Za-z][A-Za-z ]{0,32}):\s+(\S.*)$/;

function RichText({ text, plain = false }: { text: string; plain?: boolean }) {
  const lines = text
    .split("\n")
    .map((line) => line.trim())
    .filter(Boolean);
  if (plain) {
    return (
      <>
        {lines.map((line, index) => (
          <p key={index} className={index > 0 ? "mt-2" : undefined}>
            {inline(line)}
          </p>
        ))}
      </>
    );
  }
  const nodes: ReactNode[] = [];
  let facts: { label: string; value: string }[] = [];
  const flushFacts = () => {
    if (facts.length === 0) return;
    const rows = facts;
    facts = [];
    nodes.push(
      <dl key={`facts-${nodes.length}`} className="mt-2 space-y-1">
        {rows.map((row) => (
          <div key={row.label} className="grid grid-cols-[7.5rem_1fr] gap-2">
            <dt className="text-muted-foreground">{row.label}</dt>
            <dd className="font-medium text-foreground">{row.value}</dd>
          </div>
        ))}
      </dl>,
    );
  };
  lines.forEach((line, index) => {
    const fact = line.replace(/\*\*/g, "").match(FACT_LINE);
    if (fact) {
      facts.push({ label: fact[1], value: fact[2] });
      return;
    }
    flushFacts();
    nodes.push(
      <p key={index} className={index > 0 ? "mt-2 font-medium" : "font-medium"}>
        {inline(line)}
      </p>,
    );
  });
  flushFacts();
  if (nodes.length > 0) return <>{nodes}</>;
  return <p>{inline(text)}</p>;
}

function AgentReply({ body }: { body: string }) {
  const { t } = useTranslation();
  const parsed = parseAgentReply(body);
  return (
    <div className="flex items-start gap-2">
      <span className="grid size-7 shrink-0 place-items-center rounded-full bg-primary-soft text-primary">
        <Bot className="size-3.5" aria-hidden />
      </span>
      <div className="min-w-0 flex-1 rounded-2xl rounded-tl-md border bg-card px-3 py-2.5 text-sm leading-relaxed">
        {parsed.lead && <RichText text={parsed.lead} />}
        {parsed.proposal && (
          <div className="mt-2 rounded-lg bg-primary-soft px-2.5 py-2">
            <div className="text-[11px] font-semibold uppercase tracking-wide text-primary">
              {t("agents.chat.proposal")}
            </div>
            <div className="mt-0.5">
              <RichText text={parsed.proposal} />
            </div>
          </div>
        )}
        {parsed.reason && (
          <div className="mt-2">
            <div className="text-[11px] font-semibold uppercase tracking-wide text-muted-foreground">
              {t("agents.chat.reason")}
            </div>
            <div className="mt-0.5">
              <RichText text={parsed.reason} plain />
            </div>
          </div>
        )}
        {!parsed.lead && !parsed.proposal && !parsed.reason && <RichText text={body} />}
        <p className="mt-2 border-t pt-2 text-xs text-muted-foreground">{t("agents.chat.confirmNote")}</p>
      </div>
    </div>
  );
}

export function AgentChat() {
  const { t } = useTranslation();
  const { data } = useAgentStatus();
  const chat = useAgentChat();
  const [open, setOpen] = useState(false);
  const [text, setText] = useState("");
  const [sessionId, setSessionId] = useState<string | undefined>();
  const [turns, setTurns] = useState<Turn[]>([]);
  const threadRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const node = threadRef.current;
    if (node) node.scrollTop = node.scrollHeight;
  }, [turns, chat.isPending, open]);

  if (data?.agent !== "on") return null;

  async function send() {
    const message = text.trim();
    if (!message || chat.isPending) return;
    setText("");
    setTurns((prev) => [...prev, { role: "you", body: message }]);
    try {
      const reply = await chat.mutateAsync({ message, sessionId });
      setSessionId(reply.session_id);
      setTurns((prev) => [...prev, { role: "agent", body: reply.reply }]);
    } catch (err) {
      const body = err instanceof Error ? err.message : t("agents.failed");
      setTurns((prev) => [...prev, { role: "agent", body }]);
    }
  }

  return (
    <div className="fixed bottom-4 right-4 z-40 flex flex-col items-end gap-2">
      {open && (
        <section
          aria-label={t("agents.chat.title")}
          className="surface-card flex h-[34rem] w-[min(100vw-2rem,26rem)] flex-col"
        >
          <header className="border-b px-4 py-3">
            <div className="font-medium">{t("agents.chat.title")}</div>
            <p className="text-xs text-muted-foreground">{t("agents.chat.subtitle")}</p>
          </header>
          <div ref={threadRef} className="flex-1 space-y-3 overflow-y-auto px-3 py-3">
            {turns.length === 0 && (
              <p className="px-1 text-sm text-muted-foreground">{t("agents.chat.empty")}</p>
            )}
            {turns.map((turn, index) =>
              turn.role === "you" ? (
                <div key={index} className="flex justify-end">
                  <p className="max-w-[85%] rounded-2xl rounded-br-md bg-primary px-3 py-2 text-sm text-primary-foreground">
                    {turn.body}
                  </p>
                </div>
              ) : (
                <AgentReply key={index} body={turn.body} />
              ),
            )}
            {chat.isPending && (
              <p className="px-9 text-xs text-muted-foreground">{t("agents.chat.thinking")}</p>
            )}
          </div>
          <form
            className="flex gap-2 border-t p-3"
            onSubmit={(event) => {
              event.preventDefault();
              void send();
            }}
          >
            <input
              value={text}
              onChange={(event) => setText(event.target.value)}
              placeholder={t("agents.chat.placeholder")}
              aria-label={t("agents.chat.placeholder")}
              className="min-w-0 flex-1 rounded-md border bg-background px-3 py-2 text-sm"
            />
            <Button type="submit" disabled={chat.isPending || !text.trim()}>
              {t("agents.chat.send")}
            </Button>
          </form>
        </section>
      )}
      <Button
        type="button"
        size="icon"
        aria-expanded={open}
        aria-label={open ? t("agents.chat.close") : t("agents.chat.open")}
        onClick={() => setOpen((value) => !value)}
      >
        {open ? <X className="size-4" /> : <MessageCircle className="size-4" />}
      </Button>
    </div>
  );
}
