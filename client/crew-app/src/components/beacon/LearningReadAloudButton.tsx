import type { MouseEvent } from "react";
import { useTranslation } from "react-i18next";
import { Square, Volume2 } from "lucide-react";
import { toast } from "sonner";
import type { Learning } from "@/api/types";
import { useLessonReadAloud } from "@/hooks/useLessonReadAloud";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";

type Props = {
  learning: Learning;
  mode?: "full" | "summary";
  variant?: "default" | "ghost" | "outline" | "secondary";
  size?: "default" | "sm" | "icon";
  className?: string;
  stopPropagation?: boolean;
};

export function LearningReadAloudButton({
  learning,
  mode = "full",
  variant = "outline",
  size = "default",
  className,
  stopPropagation,
}: Props) {
  const { t } = useTranslation();
  const { read, isReading, available } = useLessonReadAloud();
  const active = isReading(learning.id);

  const onClick = async (e: MouseEvent) => {
    if (stopPropagation) e.preventDefault(), e.stopPropagation();
    if (!available) {
      toast.error(t("learn.speechUnavailable"));
      return;
    }
    try {
      await read(learning, mode);
    } catch {
      toast.error(t("learn.speechFailed"));
    }
  };

  if (size === "icon") {
    return (
      <Button
        type="button"
        variant={active ? "secondary" : "ghost"}
        size="icon"
        className={cn("size-9 shrink-0 rounded-full", className)}
        aria-label={active ? t("learn.stopReading") : t("learn.readAloud")}
        onClick={onClick}
      >
        {active ? <Square className="size-4 fill-current" /> : <Volume2 className="size-4" />}
      </Button>
    );
  }

  return (
    <Button
      type="button"
      variant={active ? "secondary" : variant}
      size={size}
      className={cn("rounded-xl gap-2", className)}
      onClick={onClick}
    >
      {active ? <Square className="size-4 fill-current" /> : <Volume2 className="size-4" />}
      {active ? t("learn.stopReading") : t("learn.readAloud")}
    </Button>
  );
}