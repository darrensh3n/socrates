"use client";

import { useState } from "react";
import { alerts, type Alert, type Severity } from "../data/mock";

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

export function AlertsPanel() {
  return (
    <section className="flex h-full min-h-0 w-[60%] min-w-[720px] flex-col bg-[var(--color-panel)]">
      <header className="flex items-center justify-between px-8 pb-5 pt-7">
        <div className="flex items-center gap-3">
          <span className="h-2 w-2 rounded-full bg-[var(--color-accent)] shadow-[0_0_8px_var(--color-accent)]" />
          <h2 className="text-sm font-semibold uppercase tracking-[0.22em] text-[var(--color-accent)]">
            Live Alerts
          </h2>
        </div>
        <span className="mono text-[11px] text-[var(--color-text-secondary)]">
          Last 5 minutes · auto-refresh
        </span>
      </header>

      <div className="scrollbox flex-1 space-y-3 overflow-y-auto px-8 pb-8">
        {alerts.map((a) => (
          <AlertCard key={a.id} alert={a} />
        ))}
      </div>
    </section>
  );
}

function AlertCard({ alert }: { alert: Alert }) {
  const [open, setOpen] = useState(false);
  const styles = SEVERITY_STYLES[alert.severity];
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
    </article>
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
