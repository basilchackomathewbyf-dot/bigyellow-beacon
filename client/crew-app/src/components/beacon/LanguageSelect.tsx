import { useMemo, useState } from "react";
import { useTranslation } from "react-i18next";
import { Check, ChevronsUpDown, Languages } from "lucide-react";
import {
  languageLabel,
  normalizeCrewLanguage,
  PINNED_CREW_LANGUAGE_CODES,
  type CrewLanguageCode,
} from "@/lib/languages";
import { useCrewLanguages, useUpdatePrefs } from "@/hooks/queries";
import { useSession } from "@/lib/session";
import { cn } from "@/lib/utils";
import { Button } from "@/components/ui/button";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import {
  Command,
  CommandEmpty,
  CommandGroup,
  CommandInput,
  CommandItem,
  CommandList,
  CommandSeparator,
} from "@/components/ui/command";

type LangRow = { code: string; name: string; label: string; pinned?: boolean };

function languageShortCode(code: string): string {
  const base = code.split("-")[0];
  return base.length <= 3 ? base.toUpperCase() : base.slice(0, 3).toUpperCase();
}

/** Searchable dropdown of Google Translate NMT languages (fleet pins shown first). */
export function LanguageSelect({
  className,
  variant = "default",
}: {
  className?: string;
  variant?: "default" | "compact";
}) {
  const { t, i18n } = useTranslation();
  const { update } = useSession();
  const prefs = useUpdatePrefs();
  const langsQ = useCrewLanguages();
  const [open, setOpen] = useState(false);

  const active = normalizeCrewLanguage(i18n.language);
  const all = langsQ.data?.languages ?? [];

  const { pinned, rest } = useMemo(() => {
    const rows = all as LangRow[];
    const pinSet = new Set(langsQ.data?.pinned ?? PINNED_CREW_LANGUAGE_CODES);
    const pinnedRows = rows.filter((l) => pinSet.has(l.code));
    const restRows = rows.filter((l) => !pinSet.has(l.code));
    return { pinned: pinnedRows, rest: restRows };
  }, [all, langsQ.data?.pinned]);

  const setLang = async (code: CrewLanguageCode) => {
    if (code === active) {
      setOpen(false);
      return;
    }
    await i18n.changeLanguage(code);
    try {
      update(await prefs.mutateAsync({ language: code }));
    } catch {
      /* offline */
    }
    setOpen(false);
  };

  const compact = variant === "compact";

  return (
    <div
      className={cn(
        compact ? "inline-flex shrink-0" : "flex flex-col gap-2 sm:flex-row sm:items-center sm:gap-3",
        className,
      )}
    >
      {!compact && (
        <span className="inline-flex shrink-0 items-center gap-1.5 text-xs font-semibold uppercase tracking-wide text-muted-foreground">
          <Languages className="size-3.5" aria-hidden />
          {t("common.language")}
        </span>
      )}
      <Popover open={open} onOpenChange={setOpen}>
        <PopoverTrigger asChild>
          <Button
            type="button"
            variant={compact ? "ghost" : "outline"}
            role="combobox"
            aria-expanded={open}
            aria-label={compact ? `${t("common.language")}: ${languageLabel(active)}` : undefined}
            disabled={prefs.isPending || langsQ.isLoading}
            className={cn(
              "tap justify-between font-normal",
              compact
                ? "h-8 gap-1 rounded-full px-2.5 text-xs font-semibold text-muted-foreground hover:bg-muted hover:text-foreground"
                : "h-11 w-full rounded-xl sm:max-w-md",
            )}
          >
            {compact ? (
              <>
                <Languages className="size-3.5 shrink-0 opacity-70" aria-hidden />
                <span className="tabular-nums">{languageShortCode(active)}</span>
                <ChevronsUpDown className="size-3 shrink-0 opacity-40" />
              </>
            ) : (
              <>
                <span className="truncate">{languageLabel(active)}</span>
                <ChevronsUpDown className="ml-2 size-4 shrink-0 opacity-50" />
              </>
            )}
          </Button>
        </PopoverTrigger>
        <PopoverContent className="w-[min(100vw-2rem,22rem)] p-0" align={compact ? "end" : "start"}>
          <Command
            filter={(value, search) => (value.toLowerCase().includes(search.toLowerCase()) ? 1 : 0)}
          >
            <CommandInput placeholder={t("learn.searchLanguage", { defaultValue: "Search languages…" })} />
            <CommandList className="max-h-72">
              <CommandEmpty>{t("learn.noLanguageMatch", { defaultValue: "No language found." })}</CommandEmpty>
              {pinned.length > 0 && (
                <CommandGroup heading={t("learn.fleetLanguages", { defaultValue: "Fleet languages" })}>
                  {pinned.map((l) => (
                    <LangItem key={l.code} row={l} active={active} onPick={setLang} />
                  ))}
                </CommandGroup>
              )}
              {pinned.length > 0 && rest.length > 0 && <CommandSeparator />}
              {rest.length > 0 && (
                <CommandGroup heading={t("learn.allLanguages", { defaultValue: "All languages" })}>
                  {rest.map((l) => (
                    <LangItem key={l.code} row={l} active={active} onPick={setLang} />
                  ))}
                </CommandGroup>
              )}
            </CommandList>
          </Command>
        </PopoverContent>
      </Popover>
    </div>
  );
}

function LangItem({
  row,
  active,
  onPick,
}: {
  row: LangRow;
  active: string;
  onPick: (code: string) => void;
}) {
  const selected = active === row.code;
  return (
    <CommandItem
      value={`${row.name} ${row.code}`}
      onSelect={() => onPick(row.code)}
      className="gap-2"
    >
      <Check className={cn("size-4 shrink-0", selected ? "opacity-100" : "opacity-0")} />
      <span className="min-w-0 flex-1 truncate">{row.name}</span>
      <span className="text-xs text-muted-foreground">{row.code}</span>
    </CommandItem>
  );
}