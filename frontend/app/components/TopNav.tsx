"use client";

import { alerts, actionsLog } from "../data/mock";

export function TopNav({
  onActionsClick,
  drawerOpen,
}: {
  onActionsClick: () => void;
  drawerOpen: boolean;
}) {
  return (
    <header className="flex h-14 shrink-0 items-center justify-between border-b border-[var(--color-accent-edge)] bg-[var(--color-panel)] px-6">
      <div className="flex items-center gap-3">
        <Logo />
        <span className="text-base font-semibold tracking-[0.2em] text-white">
          SOCRATES
        </span>
      </div>

      <div className="flex items-center gap-3">
        <span className="mono text-[12px] text-[var(--color-text-secondary)]">
          IR-2026-05-09
        </span>
        <span className="h-3 w-px bg-[var(--color-accent-edge)]" />
        <span className="flex items-center gap-2">
          <span className="relative flex h-2 w-2">
            <span className="absolute inline-flex h-full w-full animate-ping rounded-full bg-[var(--color-accent)] opacity-75" />
            <span className="relative inline-flex h-2 w-2 rounded-full bg-[var(--color-accent)]" />
          </span>
          <span className="text-[11px] font-semibold tracking-[0.22em] text-[var(--color-accent)]">
            LIVE
          </span>
        </span>
      </div>

      <div className="flex items-center gap-3">
        <div className="flex items-center gap-2.5">
          <span className="text-[11px] uppercase tracking-[0.18em] text-[var(--color-text-secondary)]">
            Active alerts
          </span>
          <span className="mono inline-flex h-7 min-w-[2rem] items-center justify-center rounded-md border border-[var(--color-accent)] bg-[var(--color-accent-soft)] px-2 text-sm font-semibold text-[var(--color-accent)]">
            {alerts.length}
          </span>
        </div>
        <span className="h-5 w-px bg-[var(--color-accent-edge)]" />
        <button
          type="button"
          onClick={onActionsClick}
          aria-expanded={drawerOpen}
          aria-controls="actions-drawer"
          className="group flex items-center gap-2 rounded-md border border-[var(--color-accent-edge)] bg-[var(--color-accent-soft)] px-3 py-1.5 text-[12px] font-medium uppercase tracking-[0.18em] text-[var(--color-accent)] transition-colors hover:border-[var(--color-accent)] hover:bg-[rgba(137,207,240,0.22)]"
        >
          <ListIcon />
          <span>Actions</span>
          <span className="mono inline-flex h-5 min-w-[1.4rem] items-center justify-center rounded-sm border border-[var(--color-accent-edge)] bg-black/40 px-1 text-[10px] font-semibold tracking-normal text-[var(--color-accent)]">
            {actionsLog.length}
          </span>
        </button>
      </div>
    </header>
  );
}

function Logo() {
  return (
    <span className="flex h-8 w-8 items-center justify-center rounded-md border border-[var(--color-accent)] bg-[var(--color-accent-soft)] text-[var(--color-accent)]">
      <svg
        width="16"
        height="16"
        viewBox="0 0 24 24"
        fill="none"
        stroke="currentColor"
        strokeWidth="2.2"
        strokeLinecap="round"
        strokeLinejoin="round"
        aria-hidden
      >
        <path d="M12 3l8 4v5c0 5-3.5 8-8 9-4.5-1-8-4-8-9V7z" />
        <path d="M9 12l2 2 4-4" />
      </svg>
    </span>
  );
}

function ListIcon() {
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
      <line x1="8" y1="6" x2="20" y2="6" />
      <line x1="8" y1="12" x2="20" y2="12" />
      <line x1="8" y1="18" x2="20" y2="18" />
      <circle cx="4" cy="6" r="1" />
      <circle cx="4" cy="12" r="1" />
      <circle cx="4" cy="18" r="1" />
    </svg>
  );
}
