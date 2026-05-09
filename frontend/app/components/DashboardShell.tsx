"use client";

import { useState } from "react";
import { ActionsDrawer } from "./ActionsDrawer";
import { AlertsPanel } from "./AlertsPanel";
import { PanelSplitter } from "./PanelSplitter";
import { TopNav } from "./TopNav";
import { VoiceSession } from "./VoiceSession";

const VOICE_MIN = 360;
const VOICE_MAX = 760;
const VOICE_DEFAULT = 520;

export function DashboardShell() {
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [voiceWidth, setVoiceWidth] = useState(VOICE_DEFAULT);

  return (
    <div className="flex h-screen min-w-[1280px] flex-col overflow-hidden bg-[var(--color-shell)]">
      <TopNav
        drawerOpen={drawerOpen}
        onActionsClick={() => setDrawerOpen((v) => !v)}
      />
      <main className="flex flex-1 min-h-0 overflow-hidden">
        <VoiceSession width={voiceWidth} />
        <PanelSplitter
          width={voiceWidth}
          setWidth={setVoiceWidth}
          min={VOICE_MIN}
          max={VOICE_MAX}
        />
        <AlertsPanel />
      </main>
      <ActionsDrawer open={drawerOpen} onClose={() => setDrawerOpen(false)} />
    </div>
  );
}
