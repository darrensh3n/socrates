"use client";

import { useState } from "react";
import { ActionsDrawer } from "./ActionsDrawer";
import { AlertsPanel } from "./AlertsPanel";
import { TopNav } from "./TopNav";
import { VoiceSession } from "./VoiceSession";

export function DashboardShell() {
  const [drawerOpen, setDrawerOpen] = useState(false);

  return (
    <div className="flex h-screen min-w-[1280px] flex-col overflow-hidden bg-[var(--color-shell)]">
      <TopNav
        drawerOpen={drawerOpen}
        onActionsClick={() => setDrawerOpen((v) => !v)}
      />
      <main className="flex flex-1 min-h-0 overflow-hidden">
        <VoiceSession />
        <AlertsPanel />
      </main>
      <ActionsDrawer open={drawerOpen} onClose={() => setDrawerOpen(false)} />
    </div>
  );
}
