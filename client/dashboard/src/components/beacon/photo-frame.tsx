import { useState } from "react";
import { useTranslation } from "react-i18next";
import { cn } from "@/lib/utils";

/** Shows the photo, or a short note when the ship server no longer has the file. */
export function PhotoFrame({ src, className }: { src: string; className?: string }) {
  const { t } = useTranslation();
  const [missing, setMissing] = useState(false);
  if (missing) {
    return (
      <div className={cn("flex items-center justify-center rounded-lg bg-muted px-2 text-center text-xs text-muted-foreground", className)}>
        {t("detail.photoMissing")}
      </div>
    );
  }
  return <img src={src} alt="" className={className} onError={() => setMissing(true)} />;
}
