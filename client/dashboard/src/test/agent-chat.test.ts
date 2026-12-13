import { describe, expect, it } from "vitest";
import { parseAgentReply } from "@/components/beacon/agent-chat";

const SAMPLE = `Based on ticket BCN-PACI-1796 ("Mooring winch hydraulic pressure drop"), the hazard type is **Hydraulics** with a severity of 4.

**Proposal:** I propose to **accept** this near-miss ticket.
**Reason:** The hazard was clearly identified and immediate action was taken.

Please note: A shore reviewer must confirm before anything is accepted, rejected, saved, or published.`;

describe("agent chat reply", () => {
  it("splits the proposal, the reason, and drops the confirm sentence", () => {
    const parsed = parseAgentReply(SAMPLE);
    expect(parsed.lead).toContain("BCN-PACI-1796");
    expect(parsed.lead).not.toContain("Proposal");
    expect(parsed.proposal).toContain("accept");
    expect(parsed.reason).toContain("clearly identified");
    expect(parsed.reason).not.toMatch(/shore reviewer must confirm/i);
  });

  it("reads a recommendation bullet as the proposal", () => {
    const parsed = parseAgentReply(
      "Proposal for Ticket BCN-PACI-1796\n\n* Recommendation: Accept\n* Reason: Immediate action was taken.\n* Note:",
    );
    expect(parsed.lead).toContain("BCN-PACI-1796");
    expect(parsed.proposal).toBe("Accept");
    expect(parsed.reason).toContain("Immediate action");
  });

  it("reads a proposed decision line as the proposal", () => {
    const parsed = parseAgentReply(
      "* Title: Mooring winch hydraulic pressure drop\n* Proposed Decision: ACCEPT\n\nReason: Immediate action was taken.",
    );
    expect(parsed.proposal).toBe("ACCEPT");
    expect(parsed.lead).toContain("Mooring winch");
    expect(parsed.lead).not.toContain("ACCEPT");
    expect(parsed.reason).toContain("Immediate action");
  });
});
