import Link from "next/link";
import { auth0 } from "@/lib/auth0";
import { DashboardShell } from "./components/DashboardShell";

export default async function Home() {
  const session = await auth0.getSession();

  if (!session) {
    return (
      <div className="flex h-full">
        <div className="flex w-1/2 flex-col justify-between border-r border-[var(--color-accent-edge)] bg-[var(--color-panel)] px-16 py-12">
          <div className="flex items-center gap-3">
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
            <span className="text-base font-semibold tracking-[0.2em] text-white">
              SOCRATES
            </span>
          </div>

          <div className="flex flex-col gap-4">
            <span className="flex items-center gap-2">
              <span className="relative flex h-2 w-2">
                <span className="absolute inline-flex h-full w-full animate-ping rounded-full bg-[var(--color-accent)] opacity-75" />
                <span className="relative inline-flex h-2 w-2 rounded-full bg-[var(--color-accent)]" />
              </span>
              <span className="text-[11px] font-semibold tracking-[0.22em] text-[var(--color-accent)]">
                LIVE
              </span>
              <span className="h-3 w-px bg-[var(--color-accent-edge)]" />
              <span className="text-[11px] uppercase tracking-[0.22em] text-[var(--color-text-secondary)]">
                Autonomous SOC
              </span>
            </span>

            <h1 className="text-4xl font-semibold leading-tight text-white">
              Voice-driven incident
              <br />
              response, always on watch.
            </h1>

            <p className="max-w-md text-sm leading-relaxed text-[var(--color-text-secondary)]">
              Triage alerts, freeze threats, and coordinate your team in real
              time. Sign in to resume your active session.
            </p>
          </div>

          <span className="mono text-[11px] text-[var(--color-text-secondary)]">
            v0.0.1
          </span>
        </div>

        <div className="flex w-1/2 flex-col items-center justify-center gap-8 px-16">
          <div className="flex w-full max-w-sm flex-col gap-2">
            <span className="text-[11px] uppercase tracking-[0.22em] text-[var(--color-accent)]">
              Secure access
            </span>
            <h2 className="text-2xl font-semibold text-white">
              Sign in to the console
            </h2>
            <p className="text-sm text-[var(--color-text-secondary)]">
              Authenticate to resume your incident session.
            </p>
          </div>

          <div className="flex w-full max-w-sm flex-col gap-3">
            <Link
              href="/auth/login"
              className="mono flex items-center justify-center rounded-md border border-[var(--color-accent)] bg-[var(--color-accent-soft)] px-4 py-3 text-sm font-semibold uppercase tracking-[0.18em] text-[var(--color-accent)] transition-colors hover:bg-[var(--color-accent-edge)]"
            >
              Sign in
            </Link>
            <Link
              href="/auth/login?screen_hint=signup"
              className="mono flex items-center justify-center rounded-md border border-[var(--color-accent-edge)] px-4 py-3 text-sm font-semibold uppercase tracking-[0.18em] text-[var(--color-text-secondary)] transition-colors hover:border-[var(--color-accent)] hover:text-white"
            >
              Sign up
            </Link>
          </div>

          <p className="max-w-sm text-center text-[11px] text-[var(--color-text-secondary)]">
            Protected by end-to-end encryption. All sessions are audit-logged.
          </p>
        </div>
      </div>
    );
  }

  return <DashboardShell />;
}
