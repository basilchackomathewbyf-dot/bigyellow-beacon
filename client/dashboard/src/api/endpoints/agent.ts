// Agent sessions: the agent proposes, a shore reviewer decides.
import { USE_MOCK } from "../config";
import { request } from "../client";
import { mock } from "../mock/db";
import type { AgentChannelStatus, AgentChatReply, AgentSession, Learning } from "../types";

// GET /agent/status
export function getAgentStatus(): Promise<AgentChannelStatus> {
  return USE_MOCK ? mock.agentStatus() : request("GET", "/agent/status");
}

// GET /agent/sessions
export function listAgentSessions(): Promise<AgentSession[]> {
  return USE_MOCK ? mock.listAgentSessions() : request("GET", "/agent/sessions");
}

// GET /agent/sessions/{id}
export function getAgentSession(id: string): Promise<AgentSession> {
  return USE_MOCK ? mock.getAgentSession(id) : request("GET", `/agent/sessions/${id}`);
}

// POST /agent/sessions/{id}/agree
export function agreeAgentSession(id: string, keepLesson = true): Promise<AgentSession> {
  return USE_MOCK
    ? mock.agentAgree(id, keepLesson)
    : request("POST", `/agent/sessions/${id}/agree`, { body: { keep_lesson: keepLesson } });
}

// POST /agent/sessions/{id}/disagree
export function disagreeAgentSession(id: string, note = ""): Promise<AgentSession> {
  return USE_MOCK
    ? mock.agentDisagree(id, note)
    : request("POST", `/agent/sessions/${id}/disagree`, { body: { note } });
}

// POST /agent/sessions/{id}/suggest
export function suggestAgentSession(id: string, note: string): Promise<AgentSession> {
  return USE_MOCK
    ? mock.agentRedo(id, note)
    : request("POST", `/agent/sessions/${id}/suggest`, { body: { note } });
}

// POST /agent/sessions/{id}/regenerate
export function regenerateAgentSession(id: string): Promise<AgentSession> {
  return USE_MOCK ? mock.agentRedo(id) : request("POST", `/agent/sessions/${id}/regenerate`);
}

// POST /agent/sessions/{id}/publish
export function publishAgentSession(id: string): Promise<Learning | AgentSession> {
  return USE_MOCK ? mock.agentPublish(id) : request("POST", `/agent/sessions/${id}/publish`);
}

// POST /agent/chat
export function sendAgentChat(message: string, sessionId?: string): Promise<AgentChatReply> {
  return USE_MOCK
    ? mock.agentChat(message, sessionId)
    : request("POST", "/agent/chat", { body: { message, session_id: sessionId ?? null } });
}

// POST /agent/sessions/{id}/ask
export function askAgentSession(id: string, text: string): Promise<AgentSession> {
  return USE_MOCK
    ? mock.agentAsk(id, text)
    : request("POST", `/agent/sessions/${id}/ask`, { body: { text } });
}
