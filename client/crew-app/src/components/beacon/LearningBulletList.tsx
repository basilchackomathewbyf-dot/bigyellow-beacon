import { learningPointLines } from "@/lib/learning-points";
import { cn } from "@/lib/utils";

export function LearningBulletList({
  text,
  className,
  itemClassName,
}: {
  text: string;
  className?: string;
  itemClassName?: string;
}) {
  const lines = learningPointLines(text);
  if (lines.length === 0) return null;
  if (lines.length === 1) {
    return <p className={cn("text-foreground/80", className)}>{lines[0]}</p>;
  }
  return (
    <ul className={cn("list-disc space-y-1.5 pl-5 text-foreground/80", className)}>
      {lines.map((line, i) => (
        <li key={i} className={cn("text-sm leading-snug sm:text-base", itemClassName)}>
          {line}
        </li>
      ))}
    </ul>
  );
}