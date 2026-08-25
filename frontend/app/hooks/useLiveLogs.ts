"use client";

import { useEffect, useState } from "react";
import type { ActionLogEntry, ActionStatus } from "../data/mock";

/** One frame from GET /ws/logs: {topic, event}. */
type LogFrame = {
  topic: string;
  event: Record<string, unknown>;
};

/** Where a log entry came from, for badges and filtering in the UI. */
export type LogSource = "soar" | "voice" | "alert";

export type LiveLogEntry = ActionLogEntry & { source: LogSource };

/** Raw security.alerts frame, kept alongside the transformed EventStream
 * entry so AlertsPanel can classify it into the Alert shape independently. */
export type LiveAlertFrame = { id: string; event: Record<string, unknown> };

export type LiveLogs = {
  entries: LiveLogEntry[];
  alertFrames: LiveAlertFrame[];
  /** True while the /ws/logs socket is open; false during reconnects. */
  connected: boolean;
};

const MAX_ENTRIES = 200;
const RECONNECT_DELAY_MS = 3000;

/** Same-origin in Docker (nginx :80); override with NEXT_PUBLIC_LOGS_WS_URL for local dev. */
function logsWsUrl(): string {
  if (process.env.NEXT_PUBLIC_LOGS_WS_URL) {
    return process.env.NEXT_PUBLIC_LOGS_WS_URL;
  }
  if (typeof window !== "undefined") {
    const proto = window.location.protocol === "https:" ? "wss:" : "ws:";
    return `${proto}//${window.location.host}/ws/logs`;
  }
  return "ws://localhost:8000/ws/logs";
}

function timeOf(event: Record<string, unknown>): string {
  const raw = event["@timestamp"];
  const date = typeof raw === "string" ? new Date(raw) : new Date();
  if (Number.isNaN(date.getTime())) return "";
  return date.toLocaleTimeString("en-GB", { hour12: false });
}

function humanize(value: string): string {
  const text = value.replace(/[_.-]+/g, " ").trim();
  return text ? text.charAt(0).toUpperCase() + text.slice(1) : value;
}

function soarIcon(action: string): ActionLogEntry["icon"] {
  if (action.includes("lock") || action.includes("revoke")) return "lock";
  if (action.includes("freeze") || action.includes("block")) return "freeze";
  if (action.includes("slack") || action.includes("notify")) return "slack";
  if (action.includes("mail") || action.includes("email")) return "mail";
  return "doc";
}

function soarEntry(id: string, event: Record<string, unknown>): ActionLogEntry {
  const action = typeof event.action === "string" ? event.action : "action";
  const status: ActionStatus =
    event.status === "executed"
      ? "done"
      : event.status === "failed"
        ? "failed"
        : "pending";
  const parts: string[] = [];
  if (typeof event.user === "string" && event.user) parts.push(event.user);
  if (typeof event.executed_by === "string") {
    parts.push(`by ${event.executed_by}`);
  }
  if (typeof event.error === "string") parts.push(event.error);
  return {
    id,
    icon: soarIcon(action),
    description: humanize(action),
    detail: parts.join(" — ") || undefined,
    timestamp: timeOf(event),
    status,
  };
}

function voiceEntry(id: string, event: Record<string, unknown>): ActionLogEntry {
  const kind = typeof event.event === "string" ? event.event : "event";
  let description = humanize(kind);
  let detail: string | undefined;
  if (kind === "turn") {
    const intent = typeof event.intent === "string" ? event.intent : "unknown";
    description =
      intent === "unknown" ? "Voice command" : humanize(intent);
    detail =
      typeof event.transcript === "string" && event.transcript
        ? `“${event.transcript}”`
        : undefined;
  } else if (kind === "session_started") {
    description = "Voice session started";
    detail =
      typeof event.session_id === "string"
        ? `session ${event.session_id.slice(0, 8)}`
        : undefined;
  } else if (kind === "session_ended") {
    description = "Voice session ended";
    const bits: string[] = [];
    if (typeof event.reason === "string") bits.push(event.reason);
    if (typeof event.duration_seconds === "number") {
      bits.push(`${Math.round(event.duration_seconds)}s`);
    }
    detail = bits.join(" — ") || undefined;
  }
  return {
    id,
    icon: "doc",
    description,
    detail,
    timestamp: timeOf(event),
    status: "done",
  };
}

function alertEntry(id: string, event: Record<string, unknown>): ActionLogEntry {
  // Shape published by scripts/replay_alerts.py: nested `event` object plus
  // flattened user/host/scenario/etc. convenience fields.
  const ecs =
    typeof event.event === "object" && event.event !== null
      ? (event.event as Record<string, unknown>)
      : {};
  const action =
    typeof ecs.action === "string"
      ? ecs.action
      : typeof ecs.dataset === "string"
        ? ecs.dataset
        : "security event";
  const parts: string[] = [];
  if (typeof event.user === "string" && event.user) parts.push(event.user);
  if (typeof event.host === "string" && event.host) parts.push(event.host);
  if (typeof event.source_country === "string" && event.source_country) {
    parts.push(event.source_country);
  }
  if (typeof event.scenario === "string" && event.scenario) {
    parts.push(humanize(event.scenario));
  }
  return {
    id,
    icon: soarIcon(action),
    description: humanize(action),
    detail: parts.join(" — ") || undefined,
    timestamp: timeOf(event),
    status: ecs.outcome === "failure" ? "failed" : "done",
  };
}

function toEntry(frame: LogFrame, id: string): LiveLogEntry {
  if (frame.topic === "soar.actions") {
    return { ...soarEntry(id, frame.event), source: "soar" };
  }
  if (frame.topic === "security.alerts") {
    return { ...alertEntry(id, frame.event), source: "alert" };
  }
  return { ...voiceEntry(id, frame.event), source: "voice" };
}

/**
 * Live log entries from the backend /ws/logs stream: the buffered history
 * on connect, then events as they arrive. Reconnects on drop; the list is
 * reset on each (re)connect because the server replays its buffer.
 */
export function useLiveLogs(): LiveLogs {
  const [entries, setEntries] = useState<LiveLogEntry[]>([]);
  const [alertFrames, setAlertFrames] = useState<LiveAlertFrame[]>([]);
  const [connected, setConnected] = useState(false);

  useEffect(() => {
    let ws: WebSocket | null = null;
    let reconnectTimer: ReturnType<typeof setTimeout> | null = null;
    let closed = false;
    let seq = 0;

    const connect = () => {
      if (closed) return;
      ws = new WebSocket(logsWsUrl());
      ws.onopen = () => {
        setConnected(true);
        setEntries([]);
        setAlertFrames([]);
      };
      ws.onmessage = (msg) => {
        let frame: LogFrame;
        try {
          frame = JSON.parse(msg.data);
        } catch {
          return;
        }
        if (!frame || typeof frame.topic !== "string" || !frame.event) return;
        const id = `log-${seq++}`;
        const entry = toEntry(frame, id);
        setEntries((prev) => [...prev, entry].slice(-MAX_ENTRIES));
        if (frame.topic === "security.alerts") {
          setAlertFrames((prev) =>
            [...prev, { id, event: frame.event }].slice(-MAX_ENTRIES),
          );
        }
      };
      ws.onclose = () => {
        setConnected(false);
        if (closed) return;
        reconnectTimer = setTimeout(connect, RECONNECT_DELAY_MS);
      };
    };

    connect();
    return () => {
      closed = true;
      if (reconnectTimer) clearTimeout(reconnectTimer);
      ws?.close();
    };
  }, []);

  return { entries, alertFrames, connected };
}
