import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { useTranslation } from "react-i18next";
import * as api from "@/api/endpoints/agent";
import { POLL_INTERVAL_MS } from "@/api/config";
import type { AgentSession } from "@/api/types";
import { qk } from "./query-keys";

/** On/off flags. The Agents screen hides itself when the agent is off. */
export function useAgentStatus() {
  return useQuery({
    queryKey: qk.agent.status,
    queryFn: api.getAgentStatus,
    staleTime: 60_000,
    retry: false,
  });
}

export function useAgentSessions(enabled = true) {
  return useQuery({
    queryKey: qk.agent.sessions,
    queryFn: api.listAgentSessions,
    refetchInterval: POLL_INTERVAL_MS,
    enabled,
  });
}

export function useAgentSession(id: string) {
  return useQuery({
    queryKey: qk.agent.session(id),
    queryFn: () => api.getAgentSession(id),
    enabled: !!id,
  });
}

function useAgentMutation<V>(fn: (v: V) => Promise<AgentSession>, successKey: string) {
  const qc = useQueryClient();
  const { t } = useTranslation();
  return useMutation({
    mutationFn: fn,
    onSuccess: (session) => {
      qc.setQueryData(qk.agent.session(session.id), session);
      qc.invalidateQueries({ queryKey: qk.agent.sessions });
      qc.invalidateQueries({ queryKey: qk.tickets.all });
      qc.invalidateQueries({ queryKey: qk.learnings.all });
      toast.success(t(successKey));
    },
    onError: (e: Error) => toast.error(e.message),
  });
}

export const useAgentAgree = () =>
  useAgentMutation(
    (v: { id: string; keepLesson?: boolean }) => api.agreeAgentSession(v.id, v.keepLesson ?? true),
    "agents.toast.agreed",
  );
export const useAgentDisagree = () =>
  useAgentMutation(
    (v: { id: string; note?: string }) => api.disagreeAgentSession(v.id, v.note ?? ""),
    "agents.toast.disagreed",
  );
export const useAgentSuggest = () =>
  useAgentMutation(
    (v: { id: string; note: string }) => api.suggestAgentSession(v.id, v.note),
    "agents.toast.redone",
  );
export const useAgentRegenerate = () =>
  useAgentMutation((v: { id: string }) => api.regenerateAgentSession(v.id), "agents.toast.redone");
export const useAgentAsk = () =>
  useAgentMutation(
    (v: { id: string; text: string }) => api.askAgentSession(v.id, v.text),
    "agents.toast.asked",
  );

export function useAgentChat() {
  return useMutation({
    mutationFn: (v: { message: string; sessionId?: string }) =>
      api.sendAgentChat(v.message, v.sessionId),
  });
}

export function useAgentPublish() {
  const qc = useQueryClient();
  const { t } = useTranslation();
  return useMutation({
    mutationFn: (id: string) => api.publishAgentSession(id),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: qk.agent.sessions });
      qc.invalidateQueries({ queryKey: qk.learnings.all });
      toast.success(t("agents.toast.published"));
    },
    onError: (e: Error) => toast.error(e.message),
  });
}
