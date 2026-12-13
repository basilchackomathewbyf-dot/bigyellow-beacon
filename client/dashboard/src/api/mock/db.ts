// In-memory mock backend. State persists in sessionStorage for the session.
import type {
  AgentChannelStatus,
  AgentChatReply,
  AgentProposal,
  AgentSession,
  Analysis,
  FleetOverview,
  HazardCluster,
  Learning,
  LearningDraft,
  LearningInput,
  LoginResponse,
  Message,
  RejectReason,
  Severity,
  Ticket,
  TicketFilters,
  User,
  Vessel,
} from "../types";
import {
  NEW_TICKET_TEMPLATES,
  dayStr,
  seedAnalysis,
  seedLearnings,
  seedMessages,
  seedTickets,
  seedVessels,
} from "./seed";
import { audienceCount, canShowWellbeing, canTransition, validateReject } from "@/lib/rules";
import { authStore } from "@/lib/auth-store";

const KEY = "beacon.mockdb.v1";

interface DB {
  vessels: Vessel[];
  tickets: Ticket[];
  analyses: Record<string, Analysis>;
  messages: Message[];
  learnings: Learning[];
  agentSessions: AgentSession[];
  seq: number;
}

function mockProposal(t: Ticket, note?: string): AgentProposal {
  return {
    decision: "accept",
    decision_reason: note
      ? `Updated after your note: ${note}`
      : `Severity ${t.severity} ${t.hazard_type.replace(/_/g, " ")} pattern is relevant to sister vessels.`,
    reject_reason_code: null,
    severity_suggestion: {
      suggested: String(t.severity),
      reason: "Reported severity matches the description.",
    },
    ism_suggestion: {
      suggested: t.ism_category,
      reason: "ISM category aligns with the reported factors.",
    },
    reply:
      "Shore safety team here — thank you for reporting. We are reviewing this and will share a fleet lesson.",
    audience_mode: "all",
    audience_vessel_ids: [],
    audience_reason: "The same equipment and routine is in use across the fleet.",
    rank_filter: "all",
    lesson: {
      title: `Lesson: ${t.title_en}`.slice(0, 60),
      context: `A sister vessel reported a similar ${t.hazard_type.replace(/_/g, " ")} near-miss this week.`,
      situation: t.description_en,
      do_points: [
        "Stop the job when something looks wrong",
        "Make the area safe and report",
        "Share what you saw at the toolbox talk",
      ],
      dont_points: [
        "Don't continue to 'just finish'",
        "Don't fix it alone without a permit",
        "Don't assume someone else reported it",
      ],
      check_question: "You notice the hazard mid-task. What comes first?",
      check_options: ["Finish the task", "Stop and make safe", "Tell someone after shift"],
      check_answer_index: 1,
      priority: t.severity >= 4 ? "urgent" : "normal",
    },
  };
}

function seedAgentSessions(tickets: Ticket[], now: number): AgentSession[] {
  return tickets
    .filter((t) => t.shore_status === "NEW")
    .slice(0, 2)
    .map((t, i) => {
      const proposal = mockProposal(t);
      const created = new Date(now - (i + 1) * 3600_000).toISOString();
      return {
        id: `as${i + 1}`,
        ticket_id: t.id,
        ticket_no: t.ticket_no,
        ticket_title: t.title_en,
        vessel_name: t.vessel.name,
        status: "WAITING" as const,
        learning_id: null,
        proposal_version: 1,
        model: "fake/mock-agent",
        proposal,
        created_at: created,
        updated_at: created,
        messages: [
          {
            id: `am${i + 1}`,
            role: "agent" as const,
            kind: "proposal" as const,
            body: proposal.decision_reason,
            payload: proposal,
            version: 1,
            model: "fake/mock-agent",
            created_at: created,
          },
        ],
      };
    });
}

function fresh(): DB {
  const now = Date.now();
  const vessels = seedVessels(now);
  const tickets = seedTickets(now, vessels);
  const analyses: Record<string, Analysis> = {};
  tickets.forEach((t) => (analyses[t.id] = seedAnalysis(t, tickets, now)));
  return {
    vessels,
    tickets,
    analyses,
    messages: seedMessages(tickets, now),
    learnings: seedLearnings(now),
    agentSessions: seedAgentSessions(tickets, now),
    seq: 100,
  };
}

let db: DB | null = null;
function get(): DB {
  if (db) return db;
  if (typeof window !== "undefined") {
    const raw = sessionStorage.getItem(KEY);
    if (raw) {
      try {
        db = JSON.parse(raw) as DB;
        return db;
      } catch {
        /* fall through */
      }
    }
  }
  db = fresh();
  save();
  return db;
}
function save() {
  if (typeof window !== "undefined" && db) sessionStorage.setItem(KEY, JSON.stringify(db));
}

const latency = () => new Promise((r) => setTimeout(r, 30));
const clone = <T>(v: T): T => structuredClone(v);
async function respond<T>(fn: () => T): Promise<T> {
  await latency();
  const out = fn();
  save();
  return clone(out);
}
const notFound = (what: string) => new Error(`${what} not found`);
const me = (): User =>
  authStore.getUser() ?? { id: "u0", name: "Shore team", email: "", role: "reviewer" };
const nowIso = () => new Date().toISOString();
const uid = (p: string) => `${p}${++get().seq}`;

export const mock = {
  // ---- auth ----
  login: (email: string, _password: string) =>
    respond<LoginResponse>(() => {
      const admin = email.toLowerCase().startsWith("admin");
      return {
        token: `mock.${btoa(email)}.${Date.now()}`,
        user: {
          id: admin ? "u2" : "u1",
          name: admin ? "Marcus Lee" : "Anita Rao",
          email,
          role: admin ? "admin" : "reviewer",
        },
      };
    }),

  // ---- tickets ----
  listTickets: (f: TicketFilters) =>
    respond(() => {
      const q = f.q?.toLowerCase();
      return get()
        .tickets.filter((t) => {
          if (f.status && t.shore_status !== f.status) return false;
          if (f.vessel_id?.length && !f.vessel_id.includes(t.vessel.id)) return false;
          if (f.severity?.length && !f.severity.includes(t.severity)) return false;
          if (f.hazard_type?.length && !f.hazard_type.includes(t.hazard_type)) return false;
          if (f.ism_category?.length && !f.ism_category.includes(t.ism_category)) return false;
          if (f.from && t.received_at < f.from) return false;
          if (f.to && t.received_at > f.to) return false;
          if (f.updated_since && t.updated_at <= f.updated_since) return false;
          if (q && !`${t.ticket_no} ${t.title_en}`.toLowerCase().includes(q)) return false;
          return true;
        })
        .sort((a, b) => b.severity - a.severity || a.received_at.localeCompare(b.received_at));
    }),
  getTicket: (id: string) =>
    respond(() => {
      const t = get().tickets.find((x) => x.id === id);
      if (!t) throw notFound("Ticket");
      return t;
    }),
  patchTicket(id: string, fn: (t: Ticket) => void) {
    return respond(() => {
      const t = get().tickets.find((x) => x.id === id);
      if (!t) throw notFound("Ticket");
      fn(t);
      t.updated_at = nowIso();
      return t;
    });
  },
  accept: (id: string) =>
    mock.patchTicket(id, (t) => {
      if (!canTransition("accept", t.shore_status))
        throw new Error("Only NEW tickets can be accepted");
      t.shore_status = "IN_REVIEW";
      t.assigned_to = me().name;
    }),
  reject: (id: string, reason: RejectReason, note: string) =>
    mock.patchTicket(id, (t) => {
      if (!canTransition("reject", t.shore_status))
        throw new Error("Only NEW tickets can be rejected");
      if (!validateReject(reason, note)) throw new Error("Reason and note are required");
      t.shore_status = "REJECTED";
      t.reject_reason = reason;
      t.reject_note = note;
    }),
  close: (id: string, resolution_note: string) =>
    mock.patchTicket(id, (t) => {
      if (!canTransition("close", t.shore_status))
        throw new Error("Only IN_REVIEW tickets can be closed");
      t.shore_status = "CLOSED";
      t.resolution_note = resolution_note;
    }),
  updateFields: (id: string, patch: Partial<Pick<Ticket, "severity" | "ism_category">>) =>
    mock.patchTicket(id, (t) => Object.assign(t, patch)),
  similar: (id: string) =>
    respond(() => {
      const t = get().tickets.find((x) => x.id === id);
      if (!t) throw notFound("Ticket");
      return get()
        .tickets.filter((o) => o.id !== id && o.hazard_type === t.hazard_type)
        .slice(0, 5);
    }),

  // ---- messages ----
  listMessages: (ticketId: string) =>
    respond(() => {
      // Simulated ship sync: queued shore messages older than 45s get delivered.
      const cutoff = Date.now() - 45_000;
      get().messages.forEach((m) => {
        if (!m.delivered_at && new Date(m.created_at).getTime() < cutoff) m.delivered_at = nowIso();
      });
      return get()
        .messages.filter((m) => m.ticket_id === ticketId)
        .sort((a, b) => a.created_at.localeCompare(b.created_at));
    }),
  sendMessage: (ticketId: string, body: string) =>
    respond(() => {
      const m: Message = {
        id: uid("m"),
        ticket_id: ticketId,
        sender: "shore",
        shore_user_name: me().name,
        body,
        created_at: nowIso(),
      };
      get().messages.push(m);
      return m;
    }),

  // ---- analysis ----
  getAnalysis: (ticketId: string) =>
    respond(() => {
      const a = get().analyses[ticketId];
      if (!a) throw notFound("Analysis");
      return a;
    }),
  rerunAnalysis: async (ticketId: string) => {
    await latency();
    return respond(() => {
      const d = get();
      const t = d.tickets.find((x) => x.id === ticketId);
      if (!t) throw notFound("Ticket");
      d.analyses[ticketId] = { ...seedAnalysis(t, d.tickets, Date.now()), created_at: nowIso() };
      return d.analyses[ticketId];
    });
  },

  // ---- learnings ----
  listLearnings: () =>
    respond(() => [...get().learnings].sort((a, b) => b.updated_at.localeCompare(a.updated_at))),
  getLearning: (id: string) =>
    respond(() => {
      const l = get().learnings.find((x) => x.id === id);
      if (!l) throw notFound("Learning");
      return l;
    }),
  draftLearning: async (ticketId?: string) => {
    await latency();
    return respond<LearningDraft>(() => {
      const t = ticketId ? get().tickets.find((x) => x.id === ticketId) : undefined;
      const topic = t?.title_en ?? "Stop, think, report";
      return {
        title: t ? `Lesson: ${topic}`.slice(0, 60) : "Stop, think, report",
        context: t
          ? `Reported on ${t.vessel.name}.\nSimilar reports on ${t.similar_count} other vessels.\nTreat repeats as a fleet pattern, not bad luck.`
          : "Fleet-wide safety reminder.\nSmall hazards left unchecked often grow.\nSpeaking up protects the whole crew.",
        situation: t
          ? [
              t.description_en ?? "A hazard noticed during routine work.",
              "The job continued briefly before the area was made safe.",
              "Conditions matched a known precursor — not a one-off.",
            ].join("\n")
          : "Routine task underway.\nSomething looked wrong but work continued.\nStopping early prevents injury.",
        do_points: [
          "Stop the job when something looks wrong",
          "Make the area safe and report",
          "Share what you saw at the toolbox talk",
        ],
        dont_points: [
          "Don't continue to 'just finish'",
          "Don't fix it alone without a permit",
          "Don't assume someone else reported it",
        ],
        check_question: {
          q: "You notice the hazard mid-task. What comes first?",
          options: ["Finish the task", "Stop and make safe", "Tell someone after shift"],
          answer_index: 1,
        },
        tags: {
          tool: t?.hazard_type.replace(/_/g, " "),
          area: t?.location_on_board,
          situation: "Routine work",
        },
        precedent_incidents: [
          {
            source: "MAIB",
            report_code: "MAIB-09/2021",
            title: "Hydraulic hose failure on deck crane during cargo operations",
            year: 2021,
            location: "Bulk carrier · Crane machinery",
            what_happened: "Weeping fitting progressed to burst hose under load; crew continued ops before isolating.",
            lesson: "Stop work and isolate pressurised systems at the first sign of leakage.",
            url: "https://www.gov.uk/maib-reports",
          },
        ],
        industry_news: [],
        ai_drafted_fields: [
          "title",
          "context",
          "situation",
          "do_points",
          "dont_points",
          "check_question",
          "tags",
          "precedent_incidents",
        ],
      };
    });
  },
  createLearning: (input: LearningInput) =>
    respond(() => {
      const l: Learning = {
        ...input,
        id: uid("l"),
        status: "draft",
        stats: {
          vessels_delivered: 0,
          vessels_total: audienceCount(
            input.audience.mode,
            input.audience.vessel_ids,
            get().vessels.length,
          ),
          opened: 0,
          acknowledged: 0,
          check_correct: 0,
        },
        updated_at: nowIso(),
      };
      get().learnings.push(l);
      return l;
    }),
  patchLearning: (id: string, patch: Partial<Learning>) =>
    respond(() => {
      const l = get().learnings.find((x) => x.id === id);
      if (!l) throw notFound("Learning");
      Object.assign(l, patch, { updated_at: nowIso() });
      l.stats.vessels_total = audienceCount(
        l.audience.mode,
        l.audience.vessel_ids,
        get().vessels.length,
      );
      return l;
    }),
  publishLearning: (id: string) =>
    mock.patchLearning(id, { status: "published", published_at: nowIso() }),
  retractLearning: (id: string) => mock.patchLearning(id, { status: "retracted" }),

  // ---- fleet ----
  listVessels: () => respond(() => get().vessels),
  fleetOverview: () =>
    respond<FleetOverview>(() => {
      const d = get();
      const now = Date.now();
      const open = d.tickets.filter(
        (t) => t.shore_status === "NEW" || t.shore_status === "IN_REVIEW",
      );
      const bySev = { 1: 0, 2: 0, 3: 0, 4: 0, 5: 0 } as Record<Severity, number>;
      open.forEach((t) => bySev[t.severity]++);
      const pub = d.learnings.filter((l) => l.status === "published");
      const opened = pub.reduce((s, l) => s + l.stats.opened, 0);
      const ack = pub.reduce((s, l) => s + l.stats.acknowledged, 0);
      const hazards = new Map<string, number>();
      d.tickets.forEach((t) => hazards.set(t.hazard_type, (hazards.get(t.hazard_type) ?? 0) + 1));
      const trend = Array.from({ length: 30 }, (_, i) => {
        const day = new Date(now - (29 - i) * 86400_000);
        const ds = dayStr(day);
        return {
          date: ds,
          reports: d.tickets.filter((t) => t.received_at.slice(0, 10) === ds).length,
          checkins: 30 + ((i * 13) % 17),
        };
      });
      const lastSync = d.vessels.reduce((m, v) => (v.last_sync_at > m ? v.last_sync_at : m), "");
      return {
        open_by_severity: bySev,
        new_last_24h: d.tickets.filter((t) => now - new Date(t.received_at).getTime() < 86400_000)
          .length,
        median_accept_hours: 5.4,
        learning_ack_rate: opened ? ack / opened : 0,
        per_vessel: d.vessels.map((v) => {
          const ts = d.tickets.filter((t) => t.vessel.id === v.id);
          const c = (s: number) => ts.filter((t) => t.severity === s).length;
          return {
            vessel: v.name.replace(/^(MV|MT) /, ""),
            s1: c(1),
            s2: c(2),
            s3: c(3),
            s4: c(4),
            s5: c(5),
          };
        }),
        top_hazards: [...hazards.entries()]
          .map(([hazard_type, count]) => ({
            hazard_type: hazard_type as Ticket["hazard_type"],
            count,
          }))
          .sort((a, b) => b.count - a.count)
          .slice(0, 6),
        trend,
        wellbeing: d.vessels.map((v, i) => {
          const n = v.crew_count > 5 ? 8 + i * 2 : 3;
          const show = canShowWellbeing(n);
          return {
            vessel_id: v.id,
            vessel: v.name,
            n,
            mood: show ? +(3.2 + ((i * 0.37) % 1.4)).toFixed(1) : null,
            fatigue: show ? +(2.1 + ((i * 0.53) % 1.6)).toFixed(1) : null,
            mood_trend: (["up", "flat", "down"] as const)[i % 3],
            fatigue_trend: (["down", "up", "flat"] as const)[i % 3],
          };
        }),
        last_ship_sync_at: lastSync,
      };
    }),
  clusters: () =>
    respond<HazardCluster[]>(() => {
      const d = get();
      const crane = d.tickets.filter(
        (t) =>
          t.hazard_type === "crane_lifting" &&
          /hydraul|तेल/i.test(t.title_en + t.description_original),
      );
      const slips = d.tickets.filter((t) => t.hazard_type === "slip_trip_fall");
      const enclosed = d.tickets.filter((t) => t.hazard_type === "enclosed_space");
      const mk = (id: string, label: string, ts: Ticket[], q: string): HazardCluster => ({
        id,
        label,
        hazard_type: ts[0]?.hazard_type ?? "other",
        vessel_count: new Set(ts.map((t) => t.vessel.id)).size,
        ticket_count: ts.length,
        ticket_ids: ts.map((t) => t.id),
        q,
      });
      return [
        mk("c1", "Crane hydraulic leaks", crane, "hydraulic"),
        mk("c2", "Oil and wet surfaces underfoot", slips, ""),
        mk("c3", "Gas testing before entry", enclosed, ""),
      ].filter((c) => c.ticket_count > 0);
    }),

  // ---- agent sessions ----
  agentStatus: () =>
    respond<AgentChannelStatus>(() => ({ agent: "on", teams: "off", whatsapp: "off" })),
  listAgentSessions: () =>
    respond(() => {
      const d = get();
      d.agentSessions ??= seedAgentSessions(d.tickets, Date.now());
      return d.agentSessions
        .map(({ messages: _messages, ...s }) => s)
        .sort((a, b) => (b.created_at ?? "").localeCompare(a.created_at ?? ""));
    }),
  getAgentSession: (id: string) =>
    respond(() => {
      const d = get();
      d.agentSessions ??= seedAgentSessions(d.tickets, Date.now());
      const s = d.agentSessions.find((x) => x.id === id);
      if (!s) throw notFound("Agent session");
      return s;
    }),
  agentSessionAction(id: string, fn: (s: AgentSession, d: DB) => void) {
    return respond(() => {
      const d = get();
      d.agentSessions ??= seedAgentSessions(d.tickets, Date.now());
      const s = d.agentSessions.find((x) => x.id === id);
      if (!s) throw notFound("Agent session");
      fn(s, d);
      s.updated_at = nowIso();
      return s;
    });
  },
  agentAgree: (id: string, keepLesson = true) =>
    mock.agentSessionAction(id, (s, d) => {
      if (s.status !== "WAITING") throw new Error(`Session is ${s.status}, not WAITING`);
      const p = s.proposal;
      if (!p) throw new Error("No proposal to agree with");
      const t = d.tickets.find((x) => x.id === s.ticket_id);
      if (!t) throw new Error("Ticket not found");
      if (p.decision === "reject") {
        if (!canTransition("reject", t.shore_status))
          throw new Error("Only NEW tickets can be rejected");
        t.shore_status = "REJECTED";
        t.reject_reason = (p.reject_reason_code as RejectReason) || "out_of_scope";
        t.reject_note = p.decision_reason;
      } else {
        if (!canTransition("accept", t.shore_status))
          throw new Error("Only NEW tickets can be accepted");
        t.shore_status = "IN_REVIEW";
        t.assigned_to = me().name;
      }
      t.updated_at = nowIso();
      if (keepLesson && p.decision !== "reject") {
        const lesson = p.lesson;
        const l: Learning = {
          id: uid("l"),
          source_ticket_id: s.ticket_id,
          title: lesson.title,
          context: lesson.context,
          situation: lesson.situation,
          do_points: lesson.do_points,
          dont_points: lesson.dont_points,
          check_question: {
            q: lesson.check_question,
            options: lesson.check_options,
            answer_index: lesson.check_answer_index,
          },
          tags: {
            tool: t.hazard_type.replace(/_/g, " "),
            area: t.location_on_board,
            situation: "Routine work",
          },
          media: [],
          audience: {
            mode: p.audience_mode === "vessels" ? "selected" : "all",
            vessel_ids: p.audience_vessel_ids,
          },
          rank_filter: p.rank_filter === "ratings" ? "ratings" : "all",
          priority: lesson.priority,
          status: "draft",
          ai_drafted_fields: [
            "title",
            "context",
            "situation",
            "do_points",
            "dont_points",
            "check_question",
          ],
          stats: {
            vessels_delivered: 0,
            vessels_total: audienceCount(
              p.audience_mode === "vessels" ? "selected" : "all",
              p.audience_vessel_ids,
              d.vessels.length,
            ),
            opened: 0,
            acknowledged: 0,
            check_correct: 0,
          },
          updated_at: nowIso(),
        };
        d.learnings.push(l);
        s.learning_id = l.id;
      }
      s.status = "AGREED";
      s.messages?.push({
        id: uid("am"),
        role: "reviewer",
        kind: "agree",
        body: `Agreed with proposal v${s.proposal_version ?? 1}`,
        version: s.proposal_version ?? 1,
        created_at: nowIso(),
      });
    }),
  agentDisagree: (id: string, note = "") =>
    mock.agentSessionAction(id, (s) => {
      s.status = "DISMISSED";
      s.messages?.push({
        id: uid("am"),
        role: "reviewer",
        kind: "disagree",
        body: note || "Reviewer will decide without the agent.",
        version: s.proposal_version ?? 1,
        created_at: nowIso(),
      });
    }),
  agentRedo: (id: string, note?: string) =>
    mock.agentSessionAction(id, (s, d) => {
      if (s.status === "AGREED" || s.status === "DISMISSED")
        throw new Error(`Session is ${s.status}`);
      const t = d.tickets.find((x) => x.id === s.ticket_id);
      if (!t) throw new Error("Ticket not found");
      const version = (s.proposal_version ?? 1) + 1;
      if (version > 3) throw new Error("Stopping after 3 versions. Decide this one in the studio.");
      s.messages?.push({
        id: uid("am"),
        role: "reviewer",
        kind: note ? "suggest" : "regenerate",
        body: note || "Generate a fresh draft.",
        version: version - 1,
        created_at: nowIso(),
      });
      const proposal = mockProposal(t, note);
      s.proposal = proposal;
      s.proposal_version = version;
      s.status = "WAITING";
      s.messages?.push({
        id: uid("am"),
        role: "agent",
        kind: "proposal",
        body: proposal.decision_reason,
        payload: proposal,
        version,
        model: "fake/mock-agent",
        created_at: nowIso(),
      });
    }),
  agentPublish: async (id: string) => {
    const d = get();
    const s = d.agentSessions?.find((x) => x.id === id);
    if (!s) throw notFound("Agent session");
    if (s.status !== "AGREED" || !s.learning_id)
      throw new Error("Publish needs an agreed session with a saved lesson draft");
    return mock.publishLearning(s.learning_id);
  },
  agentChat: (message: string, sessionId?: string) =>
    respond<AgentChatReply>(() => ({
      session_id: sessionId || "mock-agents-chat",
      reply: `Noted: ${message}. I can look up a ticket, draft a lesson, or count the queue. Nothing is applied until you confirm.`,
      model: "fake/mock-agent",
    })),
  agentAsk: (id: string, text: string) =>
    mock.agentSessionAction(id, (s, d) => {
      const t = d.tickets.find((x) => x.id === s.ticket_id);
      s.messages?.push({
        id: uid("am"),
        role: "reviewer",
        kind: "status",
        body: text,
        version: s.proposal_version ?? 1,
        created_at: nowIso(),
      });
      const lowered = text.toLowerCase();
      if (/lesson|learning|content|draft/.test(lowered) && t) {
        const version = (s.proposal_version ?? 1) + 1;
        const proposal = mockProposal(t, text);
        s.proposal = proposal;
        s.proposal_version = version;
        s.status = "WAITING";
        s.messages?.push({
          id: uid("am"),
          role: "agent",
          kind: "proposal",
          body: proposal.decision_reason,
          payload: proposal,
          version,
          model: "fake/mock-agent",
          created_at: nowIso(),
        });
        return;
      }
      const openNew = d.tickets.filter((x) => x.shore_status === "NEW").length;
      const inReview = d.tickets.filter((x) => x.shore_status === "IN_REVIEW").length;
      const body = /assess|analys|analyz/.test(lowered)
        ? `Assessment: ${t?.title_en ?? "ticket"} — severity ${t?.severity ?? "?"}/5, ${t?.hazard_type.replace(/_/g, " ") ?? ""}. Recommend a fleet lesson and a toolbox talk.`
        : `This ticket is ${t?.shore_status ?? "?"} on shore. Fleet queue: ${openNew} new, ${inReview} in review. I can also run a new assessment or draft a new lesson.`;
      s.messages?.push({
        id: uid("am"),
        role: "agent",
        kind: /assess|analys|analyz/.test(lowered) ? "assessment" : "status",
        body,
        version: s.proposal_version ?? 1,
        created_at: nowIso(),
      });
    }),

  // ---- dev panel ----
  simulateNewTickets: (count = 2) =>
    respond(() => {
      const d = get();
      const now = Date.now();
      const created: Ticket[] = [];
      for (let i = 0; i < count; i++) {
        const tpl = NEW_TICKET_TEMPLATES[i % NEW_TICKET_TEMPLATES.length];
        const [t] = seedTickets(now, d.vessels).slice(0, 1);
        const n = ++d.seq;
        const nt: Ticket = {
          ...t,
          id: `t${n}`,
          ticket_no: `BCN-000${tpl[0]}-${n}`,
          vessel: {
            id: d.vessels[tpl[0] - 1].id,
            name: d.vessels[tpl[0] - 1].name,
            type: d.vessels[tpl[0] - 1].type,
          },
          title_en: tpl[1],
          description_en: tpl[2],
          description_original: tpl[2],
          original_language: "English",
          hazard_type: tpl[3],
          ism_category: tpl[4],
          severity: tpl[5],
          shore_status: "NEW",
          onboard_status: "SUBMITTED",
          rank_band: tpl[9],
          location_on_board: tpl[10],
          immediate_action: tpl[11],
          photos: [],
          onboard_actions: [],
          assigned_to: undefined,
          received_at: new Date(now).toISOString(),
          occurred_at: new Date(now - 30 * 60_000).toISOString(),
          updated_at: new Date(now + 1).toISOString(),
        };
        d.tickets.push(nt);
        d.analyses[nt.id] = seedAnalysis(nt, d.tickets, now);
        created.push(nt);
      }
      d.vessels[0].last_sync_at = nowIso();
      return created;
    }),
  simulateReporterReply: () =>
    respond(() => {
      const d = get();
      const lastShore = [...d.messages].reverse().find((m) => m.sender === "shore");
      const ticketId = lastShore?.ticket_id ?? d.tickets[0].id;
      const m: Message = {
        id: uid("m"),
        ticket_id: ticketId,
        sender: "reporter",
        body: "Thank you for the reply. The crew has been briefed today.",
        created_at: nowIso(),
        delivered_at: nowIso(),
      };
      d.messages.push(m);
      const t = d.tickets.find((x) => x.id === ticketId);
      if (t) t.updated_at = nowIso();
      return m;
    }),
  simulateShipSync: () =>
    respond(() => {
      const d = get();
      d.vessels.forEach((v) => (v.last_sync_at = nowIso()));
      d.messages.forEach((m) => (m.delivered_at ??= nowIso()));
      return true;
    }),
  reset: () => {
    db = fresh();
    save();
  },
};
