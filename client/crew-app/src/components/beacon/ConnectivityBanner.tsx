import { useEffect, useState } from "react";
import { CloudOff, RadioTower, Satellite, Server, Sparkles, WifiOff } from "lucide-react";
import { API_BASE_URL } from "@/api/config";
import { useQueryClient } from "@tanstack/react-query";
import { useSyncStatus, qk } from "@/hooks/queries";
import { events } from "@/api/events";
import { flushOutbox, onOutboxChange } from "@/lib/outbox";
import { formatUnreachableSince } from "@/lib/connectivity";
import { cn } from "@/lib/utils";

export function useOutboxCount() {
  const [n, setN] = useState(0);
  useEffect(() => onOutboxChange(setN), []);
  return n;
}

export function ConnectivityBanner() {
  const qc = useQueryClient();
  const sync = useSyncStatus();
  const pending = useOutboxCount();
  const [online, setOnline] = useState(true);
  const [aiLabel, setAiLabel] = useState<string | null>(null);
  const [aiPlacement, setAiPlacement] = useState<"edge" | "online" | null>(null);
  const [unreachableSince, setUnreachableSince] = useState<number | null>(null);
  const [now, setNow] = useState(() => Date.now());

  useEffect(() => {
    setOnline(navigator.onLine);
    const on = () => setOnline(true), off = () => setOnline(false);
    window.addEventListener("online", on);
    window.addEventListener("offline", off);
    const un = events.on("sync.status", () => qc.invalidateQueries({ queryKey: qk.sync }));
    let stop = false;
    const loadAi = async () => {
      try {
        const res = await fetch(`${API_BASE_URL.replace(/\/+$/, "")}/healthz`);
        if (!res.ok) return;
        const body = await res.json();
        if (stop || !body?.ai?.label) return;
        setAiLabel(body.ai.label);
        setAiPlacement(body.ai.placement === "online" ? "online" : "edge");
      } catch {
        if (!stop) {
          setAiLabel(null);
          setAiPlacement(null);
        }
      }
    };
    void loadAi();
    const timer = window.setInterval(loadAi, 15000);
    return () => { stop = true; window.clearInterval(timer); window.removeEventListener("online", on); window.removeEventListener("offline", off); un(); };
  }, [qc]);

  const reachable = online && !sync.isError;

  useEffect(() => {
    if (!reachable) {
      setUnreachableSince((prev) => prev ?? Date.now());
    } else {
      setUnreachableSince(null);
    }
  }, [reachable]);

  useEffect(() => {
    if (!unreachableSince) return;
    const id = window.setInterval(() => setNow(Date.now()), 30_000);
    return () => window.clearInterval(id);
  }, [unreachableSince]);

  useEffect(() => {
    if (reachable && pending > 0) void flushOutbox().then((n) => { if (n) void qc.invalidateQueries(); });
  }, [reachable, pending, qc]);

  const state = !reachable ? "edge" : sync.data?.link === "DOWN" ? "shore" : "ok";
  const last = sync.data ? new Date(sync.data.last_pull_at).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }) : "";
  const timeFrame =
    unreachableSince != null ? ` · ${formatUnreachableSince(unreachableSince, now)}` : "";

  const edgeText = !online
    ? `No internet on this phone, saving locally${timeFrame}`
    : `Ship server unreachable, saving on this phone${timeFrame}`;

  const cfg = {
    ok: { icon: RadioTower, text: "Connected to ship server", cls: "bg-secondary-soft text-secondary" },
    edge: {
      icon: !online ? WifiOff : CloudOff,
      text: edgeText,
      cls: "bg-warn-soft text-warn",
    },
    shore: { icon: Satellite, text: `Ship offline from shore, last sync ${last}`, cls: "bg-primary-soft text-primary" },
  }[state];
  const Icon = cfg.icon;

  return (
    <div role="status" aria-live="polite" className={cn("flex items-center justify-center gap-2 px-4 py-1.5 text-xs font-medium", cfg.cls)}>
      <Icon className="size-3.5 shrink-0" aria-hidden />
      <span className="truncate">{cfg.text}</span>
      {aiLabel && (
        <span className="ml-1 inline-flex items-center gap-1 rounded-full bg-card px-2 py-0.5 text-[11px] text-foreground shadow-soft">
          {aiPlacement === "online" ? <Sparkles className="size-3" aria-hidden /> : <Server className="size-3" aria-hidden />}
          {aiPlacement === "online" ? "Online" : "Edge server"}
          {aiLabel !== "Online" && aiLabel !== "Edge server" ? ` · ${aiLabel}` : ""}
        </span>
      )}
      {pending > 0 && <span className="ml-1 rounded-full bg-card px-2 py-0.5 text-[11px] text-foreground shadow-soft">{pending} waiting to send</span>}
    </div>
  );
}