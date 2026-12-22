/** Owns one search ticket, including cancellation before the enqueue response arrives. */
export function createMatchmakingSearch(cancelTicket: (id: string) => Promise<unknown>) {
  let state: "searching" | "cancelled" | "finished" = "searching";
  let ticketId: string | null = null;

  function abandon(id: string) {
    void cancelTicket(id).catch(() => {
      // Best effort: the server also expires tickets once their heartbeat stops.
    });
  }

  return {
    get active() {
      return state === "searching";
    },
    get ticketId() {
      return ticketId;
    },
    attach(ticket: { id: string; match?: unknown }) {
      if (state === "cancelled" && !ticket.match) abandon(ticket.id);
      if (state !== "searching") return false;
      ticketId = ticket.id;
      return true;
    },
    finish() {
      if (state !== "searching") return false;
      state = "finished";
      return true;
    },
    cancel() {
      if (state !== "searching") return;
      state = "cancelled";
      if (ticketId) abandon(ticketId);
    },
  };
}
