"use client";

import { useMemo, useState } from "react";
import type { ActionStatus } from "../data/mock";
import type { LiveLogEntry, LogSource } from "../hooks/useLiveLogs";
import { ActionIcon } from "./icons";

const STATUS_STYLES: Record<ActionStatus, string> = {
  done: "border-[var(--color-accent)] bg-[var(--color-accent-soft)] text-[var(--color-accent)]",
  pending:
    "border-[var(--color-accent-edge)] bg-transparent text-[var(--color-accent)]",
  failed:
    "border-[rgba(255,120,120,0.4)] bg-[rgba(255,120,120,0.08)] text-[#ff9d9d]",
};

const STATUS_LABEL: Record<ActionStatus, string> = {
  done: "DONE",
  pending: "PENDING",
  failed: "FAILED",
};

const SOURCE_STYLES: Record<
  LogSource,
  { label: string; badge: string; rail: string }
> = {
  soar: {
    label: "ACTION",
    badge:
      "border-[var(--color-accent)] bg-[var(--color-accent-soft)] text-[var(--color-accent)]",
    rail: "bg-[var(--color-accent)]",
  },
  voice: {
    label: "VOICE",
    badge:
      "border-[rgba(190,160,255,0.45)] bg-[rgba(190,160,255,0.1)] text-[#c9b3ff]",
    rail: "bg-[#c9b3ff]",
  },
  alert: {
    label: "ALERT",
    badge:
      "border-[rgba(255,178,94,0.45)] bg-[rgba(255,178,94,0.1)] text-[#ffb45e]",
    rail: "bg-[#ffb45e]",
  },
};

type Filter = "all" | LogSource;

const FILTERS: { id: Filter; label: string }[] = [
  { id: "all", label: "All" },
  { id: "soar", label: "Actions" },
  { id: "voice", label: "Voice" },
  { id: "alert", label: "Alerts" },
];

export function EventStream({
  log,
  connected,
}: {
  log: LiveLogEntry[];
  connected: boolean;
}) {
  const [filter, setFilter] = useState<Filter>("all");

  // Newest first: the stream arrives oldest-first, analysts scan for the
  // latest event.
  const visible = useMemo(() => {
    const filtered =
      filter === "all" ? log : log.filter((e) => e.source === filter);
    return [...filtered].reverse();
  }, [log, filter]);

  return (
    <section className="flex h-full min-h-0 flex-col border-l border-[var(--color-accent-edge)] bg-[var(--color-panel)]">
      <header className="flex items-center justify-between px-4 pb-4 pt-7">
        <div className="flex min-w-0 items-center gap-2.5">
          <span
            className={`h-2 w-2 shrink-0 rounded-full ${
              connected
                ? "bg-[var(--color-accent)] shadow-[0_0_8px_var(--color-accent)]"
                : "bg-[#ffb45e]"
            }`}
          />
          <h2 className="truncate text-sm font-semibold uppercase tracking-[0.18em] text-[var(--color-accent)]">
            Event Stream
          </h2>
        </div>
        <span className="mono shrink-0 text-[10px] uppercase tracking-[0.14em] text-[var(--color-text-secondary)]">
          {connected ? `${visible.length}` : "offline"}
        </span>
      </header>

      <div className="px-4 pb-3">
        <div
          role="tablist"
          aria-label="Filter events"
          className="flex gap-1 rounded-md border border-[rgba(137,207,240,0.12)] bg-black/20 p-1"
        >
          {FILTERS.map((f) => (
            <button
              key={f.id}
              type="button"
              role="tab"
              aria-selected={filter === f.id}
              onClick={() => setFilter(f.id)}
              className={`flex-1 rounded px-1.5 py-1 text-[10px] font-semibold uppercase tracking-[0.12em] transition-all ${
                filter === f.id
                  ? "bg-[var(--color-accent)] text-black shadow-[0_0_10px_rgba(137,207,240,0.45)]"
                  : "text-[var(--color-text-secondary)] hover:bg-[var(--color-accent-soft)] hover:text-[var(--color-accent)]"
              }`}
            >
              {f.label}
            </button>
          ))}
        </div>
      </div>

      <div className="scrollbox flex-1 overflow-y-auto px-4 pb-6">
        {visible.length === 0 ? (
          <p className="rounded-md border border-dashed border-[rgba(137,207,240,0.18)] px-3 py-6 text-center text-[11px] leading-relaxed text-[var(--color-text-secondary)]">
            {connected
              ? "No events yet — actions and voice activity stream in here live."
              : "Waiting for the log stream to reconnect…"}
          </p>
        ) : (
          <ol className="space-y-2">
            {visible.map((entry) => (
              <LogRow key={entry.id} entry={entry} />
            ))}
          </ol>
        )}
      </div>
    </section>
  );
}

function LogRow({ entry }: { entry: LiveLogEntry }) {
  const source = SOURCE_STYLES[entry.source];
  return (
    <li className="relative overflow-hidden rounded-md border border-[rgba(137,207,240,0.1)] bg-[rgba(255,255,255,0.015)] py-2.5 pl-3.5 pr-2.5 transition-colors hover:border-[var(--color-accent-edge)] hover:bg-[var(--color-panel-hover)]">
      <span
        aria-hidden
        className={`absolute left-0 top-0 h-full w-[3px] ${source.rail}`}
      />
      <div className="mb-1 flex items-center justify-between gap-2">
        <span
          className={`mono shrink-0 rounded-sm border px-1.5 py-px text-[9px] font-semibold tracking-[0.12em] ${source.badge}`}
        >
          {source.label}
        </span>
        <span className="mono shrink-0 text-[10px] text-[var(--color-text-secondary)]">
          {entry.timestamp}
        </span>
      </div>
      <div className="flex items-start gap-2">
        <span className="mt-px shrink-0 text-[var(--color-accent)]">
          <ActionIcon name={entry.icon} />
        </span>
        <div className="min-w-0 flex-1">
          <p className="text-[12px] font-medium leading-snug text-white">
            {entry.description}
          </p>
          {entry.detail && (
            <p className="mt-0.5 text-[11px] leading-relaxed text-[var(--color-text-secondary)]">
              {entry.detail}
            </p>
          )}
          {entry.link && (
            <a
              href={entry.link.href}
              target="_blank"
              rel="noopener noreferrer"
              className="mono mt-1 inline-block text-[11px] text-[var(--color-accent)] hover:underline"
            >
              {entry.link.label} ↗
            </a>
          )}
        </div>
        {entry.source === "soar" && (
          <span
            className={`mono shrink-0 rounded-sm border px-1 py-0.5 text-[8px] font-semibold tracking-[0.14em] ${STATUS_STYLES[entry.status]}`}
          >
            {STATUS_LABEL[entry.status]}
          </span>
        )}
      </div>
    </li>
  );
}
