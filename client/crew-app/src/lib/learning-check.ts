import type { Learning } from "@/api/types";

export type CheckQuestion = { q: string; options: string[]; answer_index: number };

const EMPTY_CHECK: CheckQuestion = {
  q: "",
  options: ["", "", ""],
  answer_index: 0,
};

export function learningCheckQuestions(l: Pick<Learning, "check_question" | "check_questions">): CheckQuestion[] {
  const fromList = l.check_questions?.filter((q) => q.q?.trim()) ?? [];
  if (fromList.length > 0) return fromList.slice(0, 3);
  if (l.check_question?.q?.trim()) return [l.check_question];
  return [EMPTY_CHECK];
}

export function allChecksCorrect(questions: CheckQuestion[], picks: Record<number, number>): boolean {
  return questions.every((q, i) => picks[i] === q.answer_index);
}