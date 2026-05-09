"use client";

import { useEffect } from "react";
import {
  actionsLog,
  suggestedActions,
  type ActionLogEntry,
  type ActionStatus,
  type SuggestedAction,
} from "../data/mock";

const STATUS_STYLES: Record<ActionStatus, string> = {
  done: "border-[var(--color-accent)] bg-[var(--color-accent-soft)] text-[var(--color-accent)]",
  pending:
    "border-[var(--color-accent-edge)] bg-transparent text-[var(--color-accent)]",
  failed:
    "border-[rgba(137,207,240,0.25)] bg-transparent text-[var(--color-text-secondary)]",
};

const STATUS_LABEL: Record<ActionStatus, string> = {
  done: "DONE",
  pending: "PENDING",
  failed: "FAILED",
};

export function ActionsDrawer({
  open,
  onClose,
}: {
  open: boolean;
  onClose: () => void;
}) {
  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, onClose]);

  return (
    <div
      aria-hidden={!open}
      className={`fixed inset-0 z-50 ${open ? "pointer-events-auto" : "pointer-events-none"}`}
    >
      <button
        type="button"
        aria-label="Close actions drawer"
        onClick={onClose}
        tabIndex={open ? 0 : -1}
        className={`absolute inset-0 bg-black/60 backdrop-blur-sm transition-opacity duration-200 ${
          open ? "opacity-100" : "opacity-0"
        }`}
      />

      <aside
        id="actions-drawer"
        role="dialog"
        aria-modal="true"
        aria-labelledby="actions-drawer-title"
        className={`absolute right-0 top-0 flex h-full w-[440px] min-w-[400px] flex-col border-l border-[var(--color-accent-edge)] bg-[var(--color-panel)] shadow-[0_0_60px_rgba(0,0,0,0.6)] transition-transform duration-300 ease-out ${
          open ? "translate-x-0" : "translate-x-full"
        }`}
      >
        <header className="flex items-center justify-between border-b border-[var(--color-accent-edge)] px-7 py-5">
          <div className="flex items-center gap-3">
            <span className="h-2 w-2 rounded-full bg-[var(--color-accent)] shadow-[0_0_8px_var(--color-accent)]" />
            <h2
              id="actions-drawer-title"
              className="text-sm font-semibold uppercase tracking-[0.22em] text-[var(--color-accent)]"
            >
              Actions
            </h2>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close"
            className="flex h-8 w-8 items-center justify-center rounded-md border border-[var(--color-accent-edge)] text-[var(--color-text-secondary)] transition-colors hover:border-[var(--color-accent)] hover:bg-[var(--color-panel-hover)] hover:text-[var(--color-accent)]"
          >
            <CloseIcon />
          </button>
        </header>

        <div className="scrollbox flex-1 overflow-y-auto">
          <Section
            label="Suggested"
            count={suggestedActions.length}
            description="Proactive recommendations from SOCrates"
          >
            <div className="space-y-3">
              {suggestedActions.map((s) => (
                <SuggestedRow key={s.id} action={s} />
              ))}
            </div>
          </Section>

          <Section
            label="Completed"
            count={actionsLog.length}
            description="Audit trail for this session"
          >
            <ol className="space-y-2">
              {actionsLog.map((entry) => (
                <ActionRow key={entry.id} entry={entry} />
              ))}
            </ol>
          </Section>
        </div>
      </aside>
    </div>
  );
}

function Section({
  label,
  count,
  description,
  children,
}: {
  label: string;
  count: number;
  description: string;
  children: React.ReactNode;
}) {
  return (
    <section className="border-b border-[rgba(137,207,240,0.1)] px-7 py-6 last:border-b-0">
      <div className="mb-4 flex items-baseline justify-between">
        <div className="flex items-center gap-2.5">
          <span className="text-[11px] font-semibold uppercase tracking-[0.22em] text-[var(--color-accent)]">
            {label}
          </span>
          <span className="mono text-[10px] text-[var(--color-text-secondary)]">
            {count}
          </span>
        </div>
        <span className="text-[11px] text-[var(--color-text-secondary)]">
          {description}
        </span>
      </div>
      {children}
    </section>
  );
}

function SuggestedRow({ action }: { action: SuggestedAction }) {
  return (
    <article className="rounded-md border border-[rgba(137,207,240,0.12)] bg-[rgba(255,255,255,0.015)] px-4 py-3 transition-colors hover:border-[var(--color-accent-edge)] hover:bg-[var(--color-panel-hover)]">
      <div className="flex items-start gap-3">
        <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-md border border-[var(--color-accent-edge)] bg-[var(--color-accent-soft)] text-[var(--color-accent)]">
          <ActionIcon name={action.icon} />
        </span>
        <div className="flex min-w-0 flex-1 flex-col gap-1">
          <p className="text-sm font-medium text-white">{action.title}</p>
          <p className="text-[12px] leading-relaxed text-[var(--color-text-secondary)]">
            {action.description}
          </p>
        </div>
      </div>
      <div className="mt-3 flex justify-end">
        <button
          type="button"
          className="rounded-md border border-[var(--color-accent)] bg-[var(--color-accent)] px-3.5 py-1.5 text-[11px] font-semibold uppercase tracking-[0.18em] text-black transition-opacity hover:opacity-90"
        >
          Approve
        </button>
      </div>
    </article>
  );
}

function ActionRow({ entry }: { entry: ActionLogEntry }) {
  return (
    <li className="flex items-start gap-3 rounded-md px-2 py-2 transition-colors hover:bg-[var(--color-panel-hover)]">
      <span className="flex h-7 w-7 shrink-0 items-center justify-center rounded-md text-[var(--color-accent)]">
        <ActionIcon name={entry.icon} />
      </span>
      <div className="min-w-0 flex-1">
        <div className="flex items-center justify-between gap-3">
          <p className="text-[13px] font-medium text-white">
            {entry.description}
          </p>
          <span className="mono shrink-0 text-[10px] text-[var(--color-text-secondary)]">
            {entry.timestamp}
          </span>
        </div>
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
      <span
        className={`mono shrink-0 self-start rounded-sm border px-1.5 py-0.5 text-[9px] font-semibold tracking-[0.16em] ${STATUS_STYLES[entry.status]}`}
      >
        {STATUS_LABEL[entry.status]}
      </span>
    </li>
  );
}

function ActionIcon({ name }: { name: ActionLogEntry["icon"] }) {
  const props = {
    width: 14,
    height: 14,
    viewBox: "0 0 24 24",
    fill: "none",
    stroke: "currentColor",
    strokeWidth: 2,
    strokeLinecap: "round" as const,
    strokeLinejoin: "round" as const,
    "aria-hidden": true,
  };

  switch (name) {
    case "lock":
      return (
        <svg {...props}>
          <rect x="4" y="11" width="16" height="10" rx="2" />
          <path d="M8 11V7a4 4 0 0 1 8 0v4" />
        </svg>
      );
    case "freeze":
      return (
        <svg {...props}>
          <line x1="12" y1="2" x2="12" y2="22" />
          <line x1="2" y1="12" x2="22" y2="12" />
          <line x1="5" y1="5" x2="19" y2="19" />
          <line x1="19" y1="5" x2="5" y2="19" />
        </svg>
      );
    case "slack":
      return (
        <svg {...props}>
          <rect x="3" y="10" width="6" height="4" rx="1" />
          <rect x="15" y="10" width="6" height="4" rx="1" />
          <rect x="10" y="3" width="4" height="6" rx="1" />
          <rect x="10" y="15" width="4" height="6" rx="1" />
        </svg>
      );
    case "mail":
      return (
        <svg {...props}>
          <rect x="3" y="5" width="18" height="14" rx="2" />
          <path d="M3 7l9 6 9-6" />
        </svg>
      );
    case "doc":
      return (
        <svg {...props}>
          <path d="M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8z" />
          <path d="M14 3v5h5" />
          <line x1="9" y1="13" x2="15" y2="13" />
          <line x1="9" y1="17" x2="15" y2="17" />
        </svg>
      );
  }
}

function CloseIcon() {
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
    >
      <line x1="6" y1="6" x2="18" y2="18" />
      <line x1="18" y1="6" x2="6" y2="18" />
    </svg>
  );
}
