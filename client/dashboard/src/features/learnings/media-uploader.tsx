import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { Check, Clapperboard, Loader2, RefreshCw, Trash2, UploadCloud } from "lucide-react";
import { mediaUrl } from "@/api/config";
import * as learnApi from "@/api/endpoints/learnings";
import type { LearningInput, MediaItem } from "@/api/types";
import { useUploadLearningMedia } from "@/hooks/use-content";
import { isAudioMediaUrl, isImageMediaUrl, ticketImageUrls } from "@/lib/report-media";
import { SHIP_BUDGET_BYTES, canAddMedia, classifyFile, estimateDeliveryBytes } from "@/lib/rules";
import { bytes } from "@/lib/format";
import { cn } from "@/lib/utils";
import { Button } from "@/components/ui/button";
import { Progress } from "@/components/ui/progress";
import { toast } from "sonner";

function readVideoDuration(file: File): Promise<number> {
  return new Promise((resolve, reject) => {
    const v = document.createElement("video");
    v.preload = "metadata";
    v.onloadedmetadata = () => {
      URL.revokeObjectURL(v.src);
      resolve(v.duration);
    };
    v.onerror = () => reject(new Error("Could not read video"));
    v.src = URL.createObjectURL(file);
  });
}

const REGEN_LIMIT = 3;
const REGEN_STORAGE_KEY = "beacon.learningImageRegens";

function todayKey() {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}

function regenCountToday(): number {
  try {
    const raw = localStorage.getItem(REGEN_STORAGE_KEY);
    if (!raw) return 0;
    const parsed = JSON.parse(raw) as { date?: string; count?: number };
    if (parsed.date !== todayKey()) return 0;
    return Math.max(0, Number(parsed.count) || 0);
  } catch {
    return 0;
  }
}

function bumpRegenCount(): number {
  const next = regenCountToday() + 1;
  localStorage.setItem(REGEN_STORAGE_KEY, JSON.stringify({ date: todayKey(), count: next }));
  return next;
}

function PickTile({
  src,
  selected,
  onClick,
  disabled,
}: {
  src: string;
  selected: boolean;
  onClick: () => void;
  disabled?: boolean;
}) {
  return (
    <button
      type="button"
      disabled={disabled}
      onClick={onClick}
      className={cn(
        "group relative overflow-hidden rounded-xl bg-muted/40 text-left shadow-sm transition",
        selected ? "ring-2 ring-primary ring-offset-2 ring-offset-background" : "ring-1 ring-border/70 hover:ring-primary/40",
        disabled && "opacity-50",
      )}
    >
      <img src={src} alt="" className="aspect-video w-full object-cover transition duration-300 group-hover:scale-[1.03]" />
      {selected && (
        <span className="absolute right-1.5 top-1.5 grid size-6 place-items-center rounded-full bg-primary text-primary-foreground shadow-sm">
          <Check className="size-3.5" strokeWidth={2.5} />
        </span>
      )}
    </button>
  );
}

export function MediaUploader({
  value,
  onChange,
  ticketPhotos,
  suggestContext,
}: {
  value: MediaItem[];
  onChange: (m: MediaItem[]) => void;
  ticketPhotos: string[];
  imageSearchQuery?: string;
  suggestContext?: Pick<LearningInput, "title" | "context" | "situation" | "tags">;
}) {
  const { t } = useTranslation();
  const input = useRef<HTMLInputElement>(null);
  const [drag, setDrag] = useState(false);
  const [suggestions, setSuggestions] = useState<MediaItem[]>([]);
  const [loadingSuggest, setLoadingSuggest] = useState(false);
  const [suggestError, setSuggestError] = useState<string | null>(null);
  const [regenCount, setRegenCount] = useState(regenCountToday);
  const [loadingVideo, setLoadingVideo] = useState(false);
  const reportSeeded = useRef(false);
  const didInitialSuggest = useRef(false);
  const measuredBytes = useRef<Record<string, number>>({});
  const upload = useUploadLearningMedia();
  const est = estimateDeliveryBytes(value);
  const over = est > SHIP_BUDGET_BYTES;

  const reportImageUrls = useMemo(() => ticketImageUrls(ticketPhotos), [ticketPhotos]);
  const reportUrl = reportImageUrls[0];
  const contextKey = useMemo(
    () =>
      JSON.stringify({
        title: suggestContext?.title ?? "",
        context: suggestContext?.context ?? "",
        situation: suggestContext?.situation ?? "",
        tags: suggestContext?.tags ?? {},
      }),
    [suggestContext],
  );

  useEffect(() => {
    if (reportSeeded.current || value.length > 0) return;
    if (!reportUrl || !isImageMediaUrl(reportUrl)) return;
    reportSeeded.current = true;
    onChange([
      {
        id: `report-${Date.now()}`,
        kind: "image",
        url: reportUrl,
        bytes: 0,
        primary: true,
        origin: "ticket-report",
      },
    ]);
  }, [reportUrl, value.length, onChange]);

  useEffect(() => {
    if (!value.some((m) => isAudioMediaUrl(m.url))) return;
    const rest = value.filter((m) => !isAudioMediaUrl(m.url));
    if (rest.length && !rest.some((m) => m.primary)) {
      onChange(rest.map((m, i) => ({ ...m, primary: i === 0 })));
      return;
    }
    onChange(rest);
  }, [value, onChange]);

  useEffect(() => {
    const hero = value.find((m) => m.primary) ?? value[0];
    if (!hero?.url) return;
    const known = measuredBytes.current[hero.url];
    if (known && hero.bytes === known) return;
    if (hero.origin !== "ticket-report" && hero.bytes > 0) return;
    let cancelled = false;
    const src = mediaUrl(hero.url) ?? hero.url;
    fetch(src)
      .then((res) => (res.ok ? res.blob() : null))
      .then((blob) => {
        if (cancelled || !blob || blob.size <= 0) return;
        measuredBytes.current[hero.url] = blob.size;
        if (hero.bytes === blob.size) return;
        onChange(value.map((m) => (m.url === hero.url ? { ...m, bytes: blob.size } : m)));
      })
      .catch(() => undefined);
    return () => {
      cancelled = true;
    };
  }, [value, onChange]);

  const fetchSuggestions = useCallback((countAsRegen = false) => {
    const title = suggestContext?.title?.trim() ?? "";
    const situation = suggestContext?.situation?.trim() ?? "";
    const context = suggestContext?.context?.trim() ?? "";
    if (title.length + situation.length + context.length < 3) {
      setSuggestions([]);
      return;
    }
    setLoadingSuggest(true);
    setSuggestError(null);
    learnApi
      .generateLearningMedia({
        title: suggestContext?.title,
        context: suggestContext?.context,
        situation: suggestContext?.situation,
        tags: suggestContext?.tags,
        count: 3,
      })
      .then((res) => {
        const items = res.items ?? [];
        setSuggestions(items);
        if (items.length > 0) {
          const hero = value.find((m) => m.primary && (m.url?.trim()?.length ?? 0) > 0);
          if (!hero) {
            onChange([{ ...items[0], primary: true }]);
          }
        }
        if (countAsRegen && items.length > 0) setRegenCount(bumpRegenCount());
        if (items.length === 0 && res.warning) {
          setSuggestError(t("learn.imageGenerateFailed"));
          toast.error(t("learn.imageGenerateFailed"));
        }
      })
      .catch((e: Error) => {
        setSuggestions([]);
        const msg = e.message || t("learn.imageGenerateFailed");
        setSuggestError(msg);
        toast.error(msg);
      })
      .finally(() => setLoadingSuggest(false));
  }, [suggestContext, t, value, onChange]);

  useEffect(() => {
    if (didInitialSuggest.current) return;
    const title = suggestContext?.title?.trim() ?? "";
    const situation = suggestContext?.situation?.trim() ?? "";
    const context = suggestContext?.context?.trim() ?? "";
    if (title.length + situation.length + context.length < 3) return;
    const timer = window.setTimeout(() => {
      didInitialSuggest.current = true;
      fetchSuggestions(false);
    }, 600);
    return () => window.clearTimeout(timer);
  }, [contextKey, fetchSuggestions, suggestContext]);

  const findInValue = (url: string) => value.find((m) => m.url === url);
  const regenExhausted = regenCount >= REGEN_LIMIT;

  const isSuggestedHero = (m: MediaItem) =>
    m.origin === "ticket-report" ||
    m.url === reportUrl ||
    m.origin === "stability-ai" ||
    m.origin === "gemini-image" ||
    suggestions.some((s) => s.url === m.url);

  /** One hero at a time. The clicked photo becomes primary and the previous hero is removed. */
  const selectHero = (item: MediaItem) => {
    const extras = value
      .filter((m) => m.url !== item.url && m.id !== item.id && !isSuggestedHero(m))
      .map((m) => ({ ...m, primary: false }));
    onChange([{ ...item, primary: true }, ...extras]);
  };

  const uploadedOnly = value.filter(
    (m) =>
      m.url !== reportUrl &&
      m.origin !== "ticket-report" &&
      m.origin !== "stability-ai" &&
      m.origin !== "gemini-image" &&
      !suggestions.some((s) => s.url === m.url),
  );

  async function handle(files: FileList | null) {
    if (!files) return;
    let list = [...value];
    for (const f of Array.from(files)) {
      const duration = f.type.startsWith("video/") ? await readVideoDuration(f).catch(() => undefined) : undefined;
      const res = classifyFile(f, duration);
      if (!res.ok) {
        toast.error(res.error);
        continue;
      }
      if (!canAddMedia(list, res.kind)) {
        toast.error(t("learn.tooMany"));
        continue;
      }
      if (res.note === "resize") toast.message(t("learn.resizeNote"));
      if (res.note === "gif_to_video") toast.message(t("learn.gifNote"));
      try {
        const item = await upload.mutateAsync({
          file: f,
          meta: { kind: res.kind, bytes: f.size, duration_s: duration, primary: list.length === 0 },
        });
        list = [...list, { ...item, preview_url: URL.createObjectURL(f) }];
      } catch {
        toast.error(t("common.error"));
      }
    }
    onChange(list);
  }

  const removeUploaded = (id: string) => {
    const preview = value.find((m) => m.id === id)?.preview_url;
    if (preview?.startsWith("blob:")) URL.revokeObjectURL(preview);
    const rest = value.filter((m) => m.id !== id);
    if (rest.length && !rest.some((m) => m.primary)) rest[0] = { ...rest[0], primary: true };
    onChange(rest);
  };

  return (
    <div className="space-y-3">
      <div className="flex items-center justify-end gap-1">
        <Button
          type="button"
          size="sm"
          variant="ghost"
          className="h-8 rounded-full px-2.5 text-xs"
          disabled={loadingVideo || loadingSuggest}
          onClick={async () => {
            setLoadingVideo(true);
            setSuggestError(null);
            try {
              const res = await learnApi.generateLearningVideo({
                title: suggestContext?.title,
                context: suggestContext?.context,
                situation: suggestContext?.situation,
              });
              const item = res.item;
              onChange([{ ...item, primary: true }]);
              toast.message(t("learn.videoReady", { model: res.model ?? "Gemini" }));
            } catch (err) {
              const message = err instanceof Error ? err.message : t("common.error");
              setSuggestError(message);
              toast.error(message);
            } finally {
              setLoadingVideo(false);
            }
          }}
        >
          {loadingVideo ? <Loader2 className="size-3.5 animate-spin" /> : <Clapperboard className="size-3.5" />}
          {t("learn.generateVideo")}
        </Button>
        <Button
          type="button"
          size="sm"
          variant="ghost"
          className="ml-auto h-8 rounded-full px-2.5 text-xs"
          disabled={loadingSuggest || regenExhausted}
          onClick={() => {
            if (regenExhausted) return;
            fetchSuggestions(true);
          }}
        >
          {loadingSuggest ? <Loader2 className="size-3.5 animate-spin" /> : <RefreshCw className="size-3.5" />}
          {t("learn.regenerateImages")}
        </Button>
      </div>
      {regenExhausted && (
        <p className="text-xs text-destructive">{t("learn.regenLimitReached")}</p>
      )}

      <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
        {reportUrl && (
          <PickTile
            src={mediaUrl(reportUrl) ?? reportUrl}
            selected={!!findInValue(reportUrl)?.primary}
            onClick={() =>
              selectHero({
                id: findInValue(reportUrl)?.id ?? `report-${reportUrl}`,
                kind: "image",
                url: reportUrl,
                bytes: findInValue(reportUrl)?.bytes ?? 0,
                origin: "ticket-report",
              })
            }
          />
        )}
        {loadingSuggest &&
          [0, 1, 2].map((i) => (
            <div key={`sk-${i}`} className="flex aspect-video items-center justify-center rounded-lg border border-dashed bg-muted/40">
              <Loader2 className="size-5 animate-spin text-muted-foreground" />
            </div>
          ))}
        {!loadingSuggest &&
          suggestions.map((item) => {
            const hit = findInValue(item.url);
            return (
              <PickTile
                key={item.id}
                src={mediaUrl(item.url) ?? item.url}
                selected={!!hit?.primary}
                onClick={() => selectHero(item)}
              />
            );
          })}
        {uploadedOnly.map((m) => (
          <UploadedTile key={m.id} item={m} onSelect={() => selectHero(m)} onRemove={removeUploaded} />
        ))}
      </div>

      {suggestError && !loadingSuggest && suggestions.length === 0 && (
        <p className="text-xs text-destructive">{suggestError}</p>
      )}

      <div
        role="button"
        tabIndex={0}
        aria-disabled={upload.isPending}
        onClick={() => {
          if (!upload.isPending) input.current?.click();
        }}
        onKeyDown={(e) => e.key === "Enter" && input.current?.click()}
        onDragOver={(e) => {
          e.preventDefault();
          setDrag(true);
        }}
        onDragLeave={() => setDrag(false)}
        onDrop={(e) => {
          e.preventDefault();
          setDrag(false);
          handle(e.dataTransfer.files);
        }}
        className={cn(
          "flex cursor-pointer items-center justify-center gap-2 rounded-lg border border-dashed px-3 py-2.5 text-center text-xs transition",
          drag ? "border-primary bg-primary-soft" : "text-muted-foreground hover:border-primary/40",
        )}
      >
        <UploadCloud className="size-4 shrink-0 text-primary" aria-hidden />
        <span>{t("learn.dropHere")}</span>
        <input
          ref={input}
          type="file"
          hidden
          multiple
          disabled={upload.isPending}
          accept="image/jpeg,image/png,image/webp,image/gif,video/*"
          onChange={(e) => {
            handle(e.target.files);
            e.target.value = "";
          }}
        />
      </div>

      {est > 0 && (
        <div className="space-y-1.5">
          <div className="flex items-baseline justify-between gap-3 text-xs">
            <span className="text-muted-foreground">{t("learn.budget")}</span>
            <span className={cn("font-medium tabular-nums", over ? "text-destructive" : "text-seaglass-strong")}>
              {t("learn.budgetOf", { size: bytes(est) })}
            </span>
          </div>
          <Progress
            value={Math.min(100, (est / SHIP_BUDGET_BYTES) * 100)}
            className={cn("h-1", over ? "[&>div]:bg-destructive" : "[&>div]:bg-seaglass")}
          />
          {over && <p className="text-xs text-destructive">{t("learn.overBudget")}</p>}
        </div>
      )}
    </div>
  );
}

function UploadedTile({
  item,
  onSelect,
  onRemove,
}: {
  item: MediaItem;
  onSelect: () => void;
  onRemove: (id: string) => void;
}) {
  const src = item.preview_url ?? mediaUrl(item.url) ?? item.url;
  const selected = !!item.primary;
  return (
    <div
      className={cn(
        "relative overflow-hidden rounded-xl shadow-sm",
        selected ? "ring-2 ring-primary ring-offset-2 ring-offset-background" : "ring-1 ring-border/70",
      )}
    >
      <button type="button" onClick={onSelect} className="block w-full text-left">
        {item.kind === "video" ? (
          <video src={src} className="aspect-video w-full object-cover" muted />
        ) : (
          <img src={src} alt="" className="aspect-video w-full object-cover" />
        )}
      </button>
      {selected && (
        <span className="pointer-events-none absolute right-1 top-1 grid size-6 place-items-center rounded-full bg-primary text-primary-foreground shadow-sm">
          <Check className="size-3.5" />
        </span>
      )}
      <button
        type="button"
        aria-label="Remove upload"
        onClick={(e) => {
          e.stopPropagation();
          onRemove(item.id);
        }}
        className="absolute bottom-1 right-1 grid size-6 place-items-center rounded-full bg-card/90 text-destructive"
      >
        <Trash2 className="size-3" />
      </button>
    </div>
  );
}