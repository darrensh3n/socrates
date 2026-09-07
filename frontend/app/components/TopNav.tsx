"use client";

export function TopNav({
  micActive,
  micStatus,
  onMicToggle,
  activeAlertCount,
}: {
  micActive: boolean;
  micStatus: string;
  onMicToggle: () => void;
  activeAlertCount: number;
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
          Incident IR-2026-05-09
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
        <span className="h-3 w-px bg-[var(--color-accent-edge)]" />
        <button
          type="button"
          onClick={onMicToggle}
          aria-pressed={micActive}
          aria-label={micActive ? "Mute microphone" : "Unmute microphone"}
          className={`flex items-center gap-2 rounded-md border px-3 py-1.5 text-[11px] font-semibold uppercase tracking-[0.18em] transition-colors ${
            micActive
              ? "border-[#3ddc84] bg-[rgba(61,220,132,0.15)] text-[#3ddc84] shadow-[0_0_12px_rgba(61,220,132,0.35)]"
              : "border-[#ff5f56] bg-[rgba(255,95,86,0.15)] text-[#ff5f56]"
          }`}
        >
          <MicIcon muted={!micActive} />
          <span>{micActive ? micStatus : "Mic muted"}</span>
        </button>
      </div>

      <div className="flex items-center gap-2.5">
        <span className="text-[11px] uppercase tracking-[0.18em] text-[var(--color-text-secondary)]">
          Active alerts
        </span>
        <span className="mono inline-flex h-7 min-w-[2rem] items-center justify-center rounded-md border border-[var(--color-accent)] bg-[var(--color-accent-soft)] px-2 text-sm font-semibold text-[var(--color-accent)]">
          {activeAlertCount}
        </span>
        <span className="h-3 w-px bg-[var(--color-accent-edge)]" />
        {/* Plain anchor, not next/link Link: Link prefetches this href in
            the background just by being on screen, which silently fires
            the server-side /auth/logout route and kills the session. */}
        <a
          href="/auth/logout"
          className="text-[11px] uppercase tracking-[0.18em] text-[var(--color-text-secondary)] hover:text-white"
        >
          Logout
        </a>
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

function MicIcon({ muted }: { muted: boolean }) {
  return (
    <svg
      width="13"
      height="13"
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="2"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden
    >
      <rect x="9" y="3" width="6" height="12" rx="3" />
      <path d="M5 11a7 7 0 0 0 14 0" />
      <line x1="12" y1="18" x2="12" y2="22" />
      <line x1="8" y1="22" x2="16" y2="22" />
      {muted && <line x1="3" y1="3" x2="21" y2="21" />}
    </svg>
  );
}
