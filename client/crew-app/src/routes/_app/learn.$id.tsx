import { createFileRoute, Link } from "@tanstack/react-router";
import { useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { ArrowLeft, Check, CheckCircle2, ChevronDown, ExternalLink, Loader2, X } from "lucide-react";
import { toast } from "sonner";
import { mediaUrl } from "@/api/config";
import { useLearningAck, useLearnings } from "@/hooks/queries";
import { ListSkeleton } from "@/components/beacon/bits";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";
import { getLearningImageUrl, getFallbackImageForLearning } from "@/lib/learning-media";
import { LearningReadAloudButton } from "@/components/beacon/LearningReadAloudButton";
import { LearningBulletList } from "@/components/beacon/LearningBulletList";
import { usePrefetchLessonSpeech } from "@/hooks/usePrefetchLessonSpeech";
import { allChecksCorrect, learningCheckQuestions } from "@/lib/learning-check";
import type { PrecedentIncident } from "@/api/types";

export const Route = createFileRoute("/_app/learn/$id")({
  head: () => ({ meta: [{ title: "Lesson — Beacon" }, { name: "description", content: "A short safety lesson." }, { property: "og:title", content: "Lesson — Beacon" }, { property: "og:description", content: "A short safety lesson." }] }),
  component: Lesson,
});

function Lesson() {
  const { t } = useTranslation();
  const { id } = Route.useParams();
  const q = useLearnings();
  const ack = useLearningAck();
  const l = q.data?.find((x) => x.id === id);
  const questions = l ? learningCheckQuestions(l) : [];
  const [picks, setPicks] = useState<Record<number, number>>({});
  usePrefetchLessonSpeech(l, "full");

  useEffect(() => {
    setPicks({});
  }, [l?.id]);

  useEffect(() => {
    if (l && !l.acked) {
      ack.mutate({ id: l.id, body: { opened: true } });
    }
  }, [l?.id]); // eslint-disable-line react-hooks/exhaustive-deps

  if (!l) return <ListSkeleton />;
  const checksComplete = allChecksCorrect(questions, picks);
  const isVideo = l.media?.kind === "video" && !!l.media?.url;
  const imgSrc = getLearningImageUrl(l.media, l.id);

  const handleUnderstood = async () => {
    if (l.acked) {
      toast.success(t("learn.alreadyAcked"));
      return;
    }
    if (!checksComplete) {
      toast.error(t("learn.needCorrect"));
      return;
    }
    try {
      await ack.mutateAsync({
        id: l.id,
        body: {
          acked: true,
          check_answers: questions.map((_, i) => picks[i]!),
        },
      });
      toast.success(t("learn.thanksAck"));
    } catch {
      toast.error(t("learn.ackFailed"));
    }
  };

  return (
    <article className="mx-auto max-w-2xl space-y-6">
      <Link to="/learn" className="tap -ml-2 inline-flex items-center gap-1 px-2 text-sm text-muted-foreground"><ArrowLeft className="size-4" />{t("learn.back")}</Link>
      <div className="overflow-hidden rounded-3xl bg-muted">
        {isVideo ? (
          <video src={mediaUrl(l.media?.url)} autoPlay muted loop playsInline className="aspect-video w-full object-cover" />
        ) : (
          <img
            src={imgSrc}
            alt={l.title}
            onError={(e) => {
              const target = e.currentTarget;
              const fallback = getFallbackImageForLearning(l.id);
              if (target.src !== fallback) {
                target.src = fallback;
              }
            }}
            className="aspect-video w-full object-cover"
          />
        )}
      </div>
      <div className="flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between">
        <h1 className="text-2xl font-semibold tracking-tight sm:text-3xl">{l.title}</h1>
        <LearningReadAloudButton learning={l} mode="full" className="shrink-0" />
      </div>
      <div className="space-y-4">
        {l.context && (
          <section>
            <h2 className="mb-2 text-xs font-semibold uppercase tracking-wide text-muted-foreground">{t("learn.contextHeading")}</h2>
            <LearningBulletList text={l.context} />
          </section>
        )}
        {l.situation && (
          <section>
            <h2 className="mb-2 text-xs font-semibold uppercase tracking-wide text-muted-foreground">{t("learn.situationHeading")}</h2>
            <LearningBulletList text={l.situation} />
          </section>
        )}
      </div>
      {(l.industry_news?.length ?? 0) > 0 && (
        <section className="surface space-y-3 p-5" aria-labelledby="industry-news-heading">
          <h2 id="industry-news-heading" className="text-sm font-semibold tracking-wide text-muted-foreground uppercase">
            {t("learn.industryNewsTitle")}
          </h2>
          <ul className="space-y-3">
            {l.industry_news!.slice(0, 2).map((item, i) => (
              <li key={`${item.url}-${i}`} className="rounded-2xl border border-border/80 bg-lavender-soft/40 p-4 text-sm">
                <p className="text-xs font-semibold text-muted-foreground">{item.source_name}</p>
                <p className="mt-1 font-semibold leading-snug">{item.title}</p>
                {item.summary && item.summary !== item.title && (
                  <p className="mt-1.5 line-clamp-2 text-sm text-foreground/80">{item.summary}</p>
                )}
                <a
                  href={item.url}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="mt-2 inline-flex items-center gap-1 text-xs font-semibold text-primary"
                >
                  {t("learn.industryNewsRead")}
                  <ExternalLink className="size-3.5" aria-hidden />
                </a>
              </li>
            ))}
          </ul>
        </section>
      )}
      <IncidentSlides incidents={l.precedent_incidents ?? []} />
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
        <div className="rounded-2xl bg-secondary-soft p-5"><p className="mb-3 text-sm font-semibold text-secondary">{t("learn.do")}</p><ul className="space-y-2">{l.do_points.map((d) => <li key={d} className="flex gap-2 text-sm"><Check className="mt-0.5 size-4 shrink-0 text-secondary" />{d}</li>)}</ul></div>
        <div className="rounded-2xl bg-accent p-5"><p className="mb-3 text-sm font-semibold text-accent-foreground">{t("learn.dont")}</p><ul className="space-y-2">{l.dont_points.map((d) => <li key={d} className="flex gap-2 text-sm"><X className="mt-0.5 size-4 shrink-0 text-accent-foreground" />{d}</li>)}</ul></div>
      </div>
      <div className="space-y-5">
        {questions.map((cq, qi) => {
          const pick = picks[qi];
          const right = pick === cq.answer_index;
          return (
            <div key={qi} className="surface space-y-3 p-5">
              <p className="font-semibold">
                {t("learn.quickCheck")} {questions.length > 1 ? `${qi + 1}` : ""}: {cq.q}
              </p>
              {cq.options.map((o, i) => (
                <button
                  key={`${qi}-${o}`}
                  type="button"
                  onClick={() => setPicks((prev) => ({ ...prev, [qi]: i }))}
                  className={cn(
                    "tap flex w-full items-center rounded-xl border px-4 py-2.5 text-left text-sm transition",
                    pick === i ? (right ? "border-secondary bg-secondary-soft font-medium" : "border-sev-mid bg-warn-soft") : "hover:bg-muted",
                  )}
                >
                  {o}
                </button>
              ))}
              {pick !== undefined && (
                <p className="text-sm text-muted-foreground">{right ? t("learn.answerRight") : t("learn.answerWrong")}</p>
              )}
            </div>
          );
        })}
      </div>
      <Button
        type="button"
        className={cn(
          "h-14 w-full rounded-2xl text-base font-semibold transition-all shadow-md active:scale-[0.99]",
          l.acked
            ? "bg-secondary text-secondary-foreground hover:bg-secondary/90 cursor-pointer"
            : checksComplete
              ? "bg-primary text-primary-foreground hover:bg-primary/90 cursor-pointer"
              : "bg-primary/80 text-primary-foreground hover:bg-primary/90 cursor-pointer",
        )}
        disabled={ack.isPending}
        onClick={handleUnderstood}
      >
        {ack.isPending ? (
          <span className="inline-flex items-center gap-2"><Loader2 className="size-5 animate-spin" />{t("learn.saving")}</span>
        ) : l.acked ? (
          <span className="inline-flex items-center gap-2"><CheckCircle2 className="size-5" />{t("learn.understood")}</span>
        ) : (
          t("learn.understood")
        )}
      </Button>
    </article>
  );
}

function IncidentSlides({ incidents }: { incidents: PrecedentIncident[] }) {
  const { t } = useTranslation();
  const scroller = useRef<HTMLDivElement>(null);
  const [slide, setSlide] = useState(0);
  const [open, setOpen] = useState<Record<number, boolean>>({});
  const items = incidents.slice(0, 3);
  if (items.length === 0) return null;

  const onScroll = () => {
    const el = scroller.current;
    if (!el || el.clientWidth === 0) return;
    setSlide(Math.round(el.scrollLeft / el.clientWidth));
  };

  const go = (index: number) => {
    const el = scroller.current;
    if (!el) return;
    el.scrollTo({ left: index * el.clientWidth, behavior: "smooth" });
    setSlide(index);
  };

  return (
    <section className="space-y-3" aria-labelledby="precedents-heading">
      <div className="flex items-center justify-between gap-3">
        <h2 id="precedents-heading" className="text-sm font-semibold tracking-wide text-muted-foreground uppercase">
          {t("learn.precedentsTitle")}
        </h2>
        <span className="text-xs tabular-nums text-muted-foreground">
          {slide + 1} / {items.length}
        </span>
      </div>
      <div
        ref={scroller}
        onScroll={onScroll}
        className="flex snap-x snap-mandatory overflow-x-auto scroll-smooth rounded-2xl [scrollbar-width:none] [&::-webkit-scrollbar]:hidden"
      >
        {items.map((inc, i) => {
          const expanded = !!open[i];
          return (
            <article key={`${inc.report_code}-${i}`} className="w-full shrink-0 snap-start border border-border/80 bg-muted/40">
              <button
                type="button"
                aria-expanded={expanded}
                onClick={() => setOpen((prev) => ({ ...prev, [i]: !prev[i] }))}
                className="flex w-full items-start gap-3 p-4 text-left"
              >
                <span className="min-w-0 flex-1">
                  <span className="font-mono text-[10px] text-muted-foreground">
                    {inc.source} {inc.report_code}
                    {inc.year ? ` · ${inc.year}` : ""}
                  </span>
                  <span className="mt-1 block font-semibold leading-snug">{inc.title}</span>
                </span>
                <ChevronDown className={cn("mt-1 size-4 shrink-0 text-muted-foreground transition-transform", expanded && "rotate-180")} />
              </button>
              {expanded && (
                <div className="space-y-2 px-4 pb-4 text-sm">
                  {inc.location && <p className="text-xs text-muted-foreground">{inc.location}</p>}
                  <p className="text-foreground/80">{inc.what_happened}</p>
                  <p>
                    <span className="text-xs font-semibold text-muted-foreground">{t("learn.precedentLesson")}: </span>
                    {inc.lesson}
                  </p>
                  {inc.url && (
                    <a
                      href={inc.url}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="inline-flex items-center gap-1 text-xs font-semibold text-primary"
                    >
                      {t("learn.precedentReadMore")}
                      <ExternalLink className="size-3.5" aria-hidden />
                    </a>
                  )}
                </div>
              )}
            </article>
          );
        })}
      </div>
      {items.length > 1 && (
        <div className="flex justify-center gap-1.5">
          {items.map((inc, i) => (
            <button
              key={`${inc.report_code}-dot-${i}`}
              type="button"
              aria-label={`${i + 1} / ${items.length}`}
              onClick={() => go(i)}
              className={cn("h-1.5 rounded-full transition-all", slide === i ? "w-4 bg-primary" : "w-1.5 bg-muted-foreground/30")}
            />
          ))}
        </div>
      )}
    </section>
  );
}