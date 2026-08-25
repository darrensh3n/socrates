"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import {
  suggestedActions,
  type Alert,
  type Severity,
  type SuggestedAction,
} from "../data/mock";
import type { LiveAlertFrame } from "../hooks/useLiveLogs";
import { ActionIcon } from "./icons";

const SEVERITY_ORDER: Record<Severity, number> = {
  critical: 0,
  high: 1,
  medium: 2,
  low: 3,
};

const VALID_SEVERITIES = new Set<Severity>(["critical", "high", "medium", "low"]);

const MAX_ALERTS = 200;

/** security.alerts frames arrive pre-classified — scripts/replay_alerts.py
 * stamps severity/confidence/event_type using the same rules as
 * backend/alerts.py (single source of truth, no logic duplicated here). */
function alertFromFrame(id: string, event: Record<string, unknown>): Alert {
  const severity =
    typeof event.severity === "string" && VALID_SEVERITIES.has(event.severity as Severity)
      ? (event.severity as Severity)
      : "low";
  return {
    id,
    severity,
    username: typeof event.user === "string" ? event.user : "unknown",
    eventType: typeof event.event_type === "string" ? event.event_type : "Security event",
    sourceIp: typeof event.source_ip === "string" ? event.source_ip : "",
    country: typeof event.source_country === "string" ? event.source_country : "",
    timestamp:
      typeof event["@timestamp"] === "string" ? (event["@timestamp"] as string) : "",
    confidence: typeof event.confidence === "number" ? event.confidence : 50,
  };
}

function sortAlerts(list: Alert[]): Alert[] {
  return [...list].sort((a, b) => {
    const bySeverity = SEVERITY_ORDER[a.severity] - SEVERITY_ORDER[b.severity];
    if (bySeverity !== 0) return bySeverity;
    return b.timestamp.localeCompare(a.timestamp);
  });
}

/** Same-origin in Docker (nginx :80); override with NEXT_PUBLIC_API_URL for local dev. */
function apiUrl(path: string): string {
  const base = process.env.NEXT_PUBLIC_API_URL ?? "";
  return `${base}${path}`;
}

function useAlerts(liveFrames: LiveAlertFrame[]): {
  alerts: Alert[];
  loading: boolean;
} {
  const [seeded, setSeeded] = useState<Alert[]>([]);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    let cancelled = false;
    fetch(apiUrl("/api/alerts?limit=50"), { credentials: "include" })
      .then((res) => (res.ok ? res.json() : Promise.reject(res.status)))
      .then((data: { alerts: Alert[] }) => {
        if (!cancelled) setSeeded(data.alerts);
      })
      .catch(() => {
        if (!cancelled) setSeeded([]);
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, []);

  const merged = useMemo(() => {
    const live = liveFrames.map((f) => alertFromFrame(f.id, f.event));
    const seenIds = new Set(live.map((a) => a.id));
    const rest = seeded.filter((a) => !seenIds.has(a.id));
    return sortAlerts([...live, ...rest]).slice(0, MAX_ALERTS);
  }, [seeded, liveFrames]);

  return { alerts: merged, loading };
}

const SEVERITY_STYLES: Record<
  Severity,
  { border: string; badge: string; label: string }
> = {
  critical: {
    border: "border-l-[var(--color-accent)]",
    badge: "border-[var(--color-accent)] bg-[var(--color-accent)] text-black",
    label: "CRITICAL",
  },
  high: {
    border: "border-l-[var(--color-accent-dim)]",
    badge:
      "border-[var(--color-accent)] bg-[var(--color-accent-soft)] text-[var(--color-accent)]",
    label: "HIGH",
  },
  medium: {
    border: "border-l-[var(--color-accent-edge)]",
    badge:
      "border-[var(--color-accent-edge)] bg-transparent text-[var(--color-accent)]",
    label: "MEDIUM",
  },
  low: {
    border: "border-l-[rgba(137,207,240,0.15)]",
    badge:
      "border-[rgba(137,207,240,0.2)] bg-transparent text-[var(--color-text-secondary)]",
    label: "LOW",
  },
};

export function AlertsPanel({ liveFrames }: { liveFrames: LiveAlertFrame[] }) {
  const [query, setQuery] = useState("");
  const { alerts, loading } = useAlerts(liveFrames);

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (!q) return alerts;
    return alerts.filter((a) =>
      [a.username, a.eventType, a.sourceIp, a.country]
        .some((field) => field.toLowerCase().includes(q)),
    );
  }, [query, alerts]);

  return (
    <section className="flex h-full min-h-0 flex-1 min-w-0 flex-col bg-[var(--color-panel)]">
      <header className="flex items-center justify-between px-8 pb-5 pt-7">
        <div className="flex items-center gap-3">
          <span className="h-2 w-2 rounded-full bg-[var(--color-accent)] shadow-[0_0_8px_var(--color-accent)]" />
          <h2 className="text-sm font-semibold uppercase tracking-[0.22em] text-[var(--color-accent)]">
            Live Alerts
          </h2>
        </div>
        <span className="mono text-[11px] text-[var(--color-text-secondary)]">
          {loading
            ? "Loading…"
            : query
              ? `${filtered.length} of ${alerts.length} match`
              : `${alerts.length} alerts`}
        </span>
      </header>

      <div className="px-8 pb-4">
        <FilterInput value={query} onChange={setQuery} />
      </div>

      <div className="scrollbox flex-1 space-y-3 overflow-y-auto px-8 pb-8">
        {filtered.length === 0 ? (
          <p className="px-2 py-6 text-center text-[12px] text-[var(--color-text-secondary)]">
            {loading ? (
              "Loading alerts…"
            ) : query ? (
              <>
                No alerts match{" "}
                <span className="mono text-white">&ldquo;{query}&rdquo;</span>
              </>
            ) : (
              "No alerts yet."
            )}
          </p>
        ) : (
          filtered.map((a) => <AlertCard key={a.id} alert={a} />)
        )}
      </div>
    </section>
  );
}

function FilterInput({
  value,
  onChange,
}: {
  value: string;
  onChange: (v: string) => void;
}) {
  const inputRef = useRef<HTMLInputElement>(null);
  const hasValue = value.length > 0;

  return (
    <div className="group flex items-center gap-2 rounded-md border border-[rgba(137,207,240,0.15)] bg-[rgba(255,255,255,0.015)] px-3 py-2 transition-colors focus-within:border-[var(--color-accent)] focus-within:shadow-[0_0_0_3px_rgba(137,207,240,0.18)] hover:border-[var(--color-accent-edge)]">
      <SearchIcon />
      <input
        ref={inputRef}
        type="text"
        value={value}
        onChange={(e) => onChange(e.target.value)}
        placeholder="Filter alerts…"
        aria-label="Filter alerts"
        spellCheck={false}
        className="flex-1 bg-transparent text-sm text-white placeholder:text-[var(--color-text-secondary)] focus:outline-none"
      />
      {hasValue && (
        <button
          type="button"
          onClick={() => {
            onChange("");
            inputRef.current?.focus();
          }}
          aria-label="Clear filter"
          className="flex h-5 w-5 shrink-0 items-center justify-center rounded-sm text-[var(--color-text-secondary)] transition-colors hover:bg-[var(--color-panel-hover)] hover:text-[var(--color-accent)]"
        >
          <ClearIcon />
        </button>
      )}
    </div>
  );
}

function SearchIcon() {
  return (
    <svg
      width="14"
      height="14"
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="2"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden
      className="shrink-0 text-[var(--color-text-secondary)] transition-colors group-focus-within:text-[var(--color-accent)]"
    >
      <circle cx="11" cy="11" r="7" />
      <line x1="21" y1="21" x2="16.65" y2="16.65" />
    </svg>
  );
}

function ClearIcon() {
  return (
    <svg
      width="12"
      height="12"
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="2.4"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden
    >
      <line x1="6" y1="6" x2="18" y2="18" />
      <line x1="18" y1="6" x2="6" y2="18" />
    </svg>
  );
}

function AlertCard({ alert }: { alert: Alert }) {
  const [open, setOpen] = useState(false);
  const styles = SEVERITY_STYLES[alert.severity];
  const suggestion = suggestedActions.find((s) => s.alertId === alert.id);
  return (
    <article
      className={`group rounded-md border border-[rgba(137,207,240,0.1)] border-l-4 ${styles.border} bg-[rgba(255,255,255,0.01)] transition-colors hover:border-[var(--color-accent-edge)] hover:bg-[var(--color-panel-hover)]`}
    >
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        aria-expanded={open}
        className="flex w-full items-center gap-4 px-5 py-4 text-left"
      >
        <span
          className={`inline-flex shrink-0 items-center rounded-sm border px-1.5 py-0.5 text-[10px] font-semibold tracking-[0.16em] ${styles.badge}`}
        >
          {styles.label}
        </span>
        <span className="min-w-0 flex-1 truncate text-sm font-medium text-white">
          {alert.username}
        </span>
        <span className="hidden min-w-0 flex-[2] truncate text-sm text-white/85 md:block">
          {alert.eventType}
        </span>
        <span className="mono shrink-0 text-sm font-semibold text-[var(--color-accent)]">
          {alert.confidence}%
        </span>
        <Chevron open={open} />
      </button>

      {open && (
        <div className="grid grid-cols-3 gap-4 border-t border-[rgba(137,207,240,0.1)] px-5 py-4">
          <Detail label="Source IP" value={alert.sourceIp} mono />
          <Detail label="Country" value={alert.country} />
          <Detail label="Timestamp" value={alert.timestamp} mono />
        </div>
      )}

      {suggestion && <InlineSuggestion suggestion={suggestion} />}
    </article>
  );
}

function InlineSuggestion({ suggestion }: { suggestion: SuggestedAction }) {
  return (
    <div className="flex items-start gap-3 border-t border-[rgba(137,207,240,0.1)] bg-[rgba(137,207,240,0.04)] px-5 py-3">
      <span className="flex h-7 w-7 shrink-0 items-center justify-center rounded-md border border-[var(--color-accent-edge)] bg-[var(--color-accent-soft)] text-[var(--color-accent)]">
        <ActionIcon name={suggestion.icon} />
      </span>
      <div className="min-w-0 flex-1">
        <div className="flex items-center gap-2">
          <span className="mono shrink-0 rounded-sm border border-[var(--color-accent-edge)] px-1.5 py-px text-[9px] font-semibold tracking-[0.14em] text-[var(--color-accent)]">
            SUGGESTED
          </span>
          <p className="truncate text-[13px] font-medium text-white">
            {suggestion.title}
          </p>
        </div>
        <p className="mt-1 text-[11px] leading-relaxed text-[var(--color-text-secondary)]">
          {suggestion.description}
        </p>
      </div>
      <button
        type="button"
        className="shrink-0 self-center rounded-md border border-[var(--color-accent)] bg-[var(--color-accent)] px-3 py-1.5 text-[10px] font-semibold uppercase tracking-[0.16em] text-black transition-opacity hover:opacity-90"
      >
        Approve
      </button>
    </div>
  );
}

function Detail({
  label,
  value,
  mono,
}: {
  label: string;
  value: string;
  mono?: boolean;
}) {
  return (
    <div className="flex flex-col gap-1">
      <span className="text-[10px] uppercase tracking-[0.16em] text-[var(--color-text-secondary)]">
        {label}
      </span>
      <span className={`text-sm text-white ${mono ? "mono" : ""}`}>
        {value}
      </span>
    </div>
  );
}

function Chevron({ open }: { open: boolean }) {
  return (
    <svg
      width="14"
      height="14"
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="2"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden
      className={`shrink-0 text-[var(--color-accent)] transition-transform ${open ? "rotate-180" : ""}`}
    >
      <polyline points="6 9 12 15 18 9" />
    </svg>
  );
}
