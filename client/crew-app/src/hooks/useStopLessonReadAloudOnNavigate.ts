import { useEffect } from "react";
import { useRouterState } from "@tanstack/react-router";
import { stopLessonReadAloud } from "@/lib/learning-speech";

/** Ends lesson read-aloud when the crew leaves the page or uses back / tab navigation. */
export function useStopLessonReadAloudOnNavigate() {
  const pathname = useRouterState({ select: (s) => s.location.pathname });
  useEffect(() => () => stopLessonReadAloud(), [pathname]);
}