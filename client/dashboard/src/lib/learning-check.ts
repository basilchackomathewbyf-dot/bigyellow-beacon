import type { Learning, LearningInput } from "@/api/types";

export type CheckQuestion = { q: string; options: string[]; answer_index: number };

export const EMPTY_CHECK_QUESTION: CheckQuestion = {
  q: "",
  options: ["", "", ""],
  answer_index: 0,
};

export function defaultCheckQuestions(): CheckQuestion[] {
  return [EMPTY_CHECK_QUESTION, EMPTY_CHECK_QUESTION, EMPTY_CHECK_QUESTION];
}

export function learningCheckQuestionsFromInput(
  input: Pick<LearningInput, "check_question" | "check_questions">,
): CheckQuestion[] {
  const fromList = input.check_questions?.filter((q) => q.q !== undefined) ?? [];
  if (fromList.length >= 3) return fromList.slice(0, 3);
  if (fromList.length > 0) {
    while (fromList.length < 3) fromList.push({ ...EMPTY_CHECK_QUESTION });
    return fromList;
  }
  return [input.check_question, ...defaultCheckQuestions().slice(1)];
}

export function syncCheckQuestionsToInput(questions: CheckQuestion[]): Pick<LearningInput, "check_question" | "check_questions"> {
  const trimmed = questions.slice(0, 3);
  return {
    check_questions: trimmed,
    check_question: trimmed[0] ?? EMPTY_CHECK_QUESTION,
  };
}

export function learningCheckQuestions(l: Pick<Learning, "check_question" | "check_questions">): CheckQuestion[] {
  return learningCheckQuestionsFromInput(l);
}