"use client";

import { useCallback, useState } from "react";
import { useLiveLogs } from "../hooks/useLiveLogs";
import { AlertsPanel } from "./AlertsPanel";
import { EventStream } from "./EventStream";
import { TopNav } from "./TopNav";
import { VoiceSession } from "./VoiceSession";

export function DashboardShell() {
  const { entries: actionsLog, alertFrames, connected: logsConnected } =
    useLiveLogs();
  const [micActive, setMicActive] = useState(false);
  const [micStatus, setMicStatus] = useState("Muted");

  const handleMicStatus = useCallback((label: string) => {
    setMicStatus(label);
  }, []);

  return (
    <div className="flex h-screen min-w-[1280px] flex-col overflow-hidden bg-[var(--color-shell)]">
      <TopNav
        micActive={micActive}
        micStatus={micStatus}
        onMicToggle={() => setMicActive((v) => !v)}
      />
      <main className="flex flex-1 min-h-0 overflow-hidden">
        <div className="min-w-[360px] basis-[35%]">
          <VoiceSession
            active={micActive}
            onActiveChange={setMicActive}
            onStatusChange={handleMicStatus}
          />
        </div>
        <div className="min-w-0 basis-[45%] border-l border-[var(--color-accent-edge)]">
          <AlertsPanel liveFrames={alertFrames} />
        </div>
        <div className="min-w-[250px] basis-[20%]">
          <EventStream log={actionsLog} connected={logsConnected} />
        </div>
      </main>
    </div>
  );
}
