"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { transcript, type TranscriptMessage } from "../data/mock";

const STATUS_CYCLE = ["Listening", "Thinking", "Speaking"] as const;
const TARGET_SAMPLE_RATE = 24000;
const WS_URL =
  process.env.NEXT_PUBLIC_VOICE_WS_URL ?? "ws://localhost:8000/ws/voice";

function floatToPCM16(input: Float32Array): ArrayBuffer {
  const out = new Int16Array(input.length);
  for (let i = 0; i < input.length; i++) {
    const s = Math.max(-1, Math.min(1, input[i]));
    out[i] = s < 0 ? s * 0x8000 : s * 0x7fff;
  }
  return out.buffer;
}

export function VoiceSession({ width }: { width: number }) {
  const [statusIdx, setStatusIdx] = useState(0);
  const [active, setActive] = useState(false);

  const wsRef = useRef<WebSocket | null>(null);
  const streamRef = useRef<MediaStream | null>(null);
  const ctxRef = useRef<AudioContext | null>(null);
  const sourceRef = useRef<MediaStreamAudioSourceNode | null>(null);
  const workletRef = useRef<AudioWorkletNode | null>(null);

  useEffect(() => {
    if (!active) return;
    const id = setInterval(() => {
      setStatusIdx((i) => (i + 1) % STATUS_CYCLE.length);
    }, 1800);
    return () => clearInterval(id);
  }, [active]);

  const stopCapture = useCallback(() => {
    workletRef.current?.port.close();
    workletRef.current?.disconnect();
    workletRef.current = null;

    sourceRef.current?.disconnect();
    sourceRef.current = null;

    if (ctxRef.current && ctxRef.current.state !== "closed") {
      ctxRef.current.close().catch(() => {});
    }
    ctxRef.current = null;

    streamRef.current?.getTracks().forEach((t) => t.stop());
    streamRef.current = null;

    const ws = wsRef.current;
    if (
      ws &&
      (ws.readyState === WebSocket.OPEN ||
        ws.readyState === WebSocket.CONNECTING)
    ) {
      ws.close();
    }
    wsRef.current = null;
  }, []);

  const startCapture = useCallback(async () => {
    try {
      const stream = await navigator.mediaDevices.getUserMedia({
        audio: {
          channelCount: 1,
          echoCancellation: true,
          noiseSuppression: true,
          autoGainControl: true,
        },
      });
      streamRef.current = stream;

      const AudioCtx =
        window.AudioContext ??
        (window as unknown as { webkitAudioContext: typeof AudioContext })
          .webkitAudioContext;
      const ctx = new AudioCtx({ sampleRate: TARGET_SAMPLE_RATE });
      ctxRef.current = ctx;

      await ctx.audioWorklet.addModule("/pcm-worklet.js");

      const source = ctx.createMediaStreamSource(stream);
      sourceRef.current = source;

      const worklet = new AudioWorkletNode(ctx, "pcm-worklet");
      workletRef.current = worklet;

      const ws = new WebSocket(WS_URL);
      ws.binaryType = "arraybuffer";
      wsRef.current = ws;

      worklet.port.onmessage = (e: MessageEvent<Float32Array>) => {
        if (ws.readyState !== WebSocket.OPEN) return;
        ws.send(floatToPCM16(e.data));
      };

      source.connect(worklet);

      ws.onclose = () => {
        stopCapture();
        setActive(false);
      };
      ws.onerror = () => {
        stopCapture();
        setActive(false);
      };
    } catch (err) {
      console.error("voice capture failed", err);
      stopCapture();
      setActive(false);
    }
  }, [stopCapture]);

  useEffect(() => {
    if (active) {
      startCapture();
    } else {
      stopCapture();
    }
    return () => stopCapture();
  }, [active, startCapture, stopCapture]);

  return (
    <section
      style={{ width: `${width}px` }}
      className="flex h-full min-h-0 shrink-0 flex-col bg-[var(--color-panel)]"
    >
      <header className="flex items-center justify-between px-8 pb-5 pt-7">
        <div className="flex items-center gap-3">
          <span className="h-2 w-2 rounded-full bg-[var(--color-accent)] shadow-[0_0_8px_var(--color-accent)]" />
          <h2 className="text-sm font-semibold uppercase tracking-[0.22em] text-[var(--color-accent)]">
            Voice IR Session
          </h2>
        </div>
        <span className="mono text-[11px] text-[var(--color-text-secondary)]">
          00:42 elapsed
        </span>
      </header>

      <div className="scrollbox flex-1 space-y-8 overflow-y-auto px-8 pb-8">
        {transcript.map((m) => (
          <TranscriptBubble key={m.id} message={m} />
        ))}
      </div>

      <MicDeck
        status={STATUS_CYCLE[statusIdx]}
        active={active}
        onToggle={() => setActive((v) => !v)}
      />
    </section>
  );
}

function TranscriptBubble({ message }: { message: TranscriptMessage }) {
  const isYou = message.speaker === "you";
  const speakerLabel = isYou ? "You" : "SOCrates";
  return (
    <div className="flex flex-col gap-2">
      <div className="flex items-baseline justify-between">
        <span
          className={`text-xs font-semibold uppercase tracking-[0.18em] ${
            isYou
              ? "text-[var(--color-text-secondary)]"
              : "text-[var(--color-accent)]"
          }`}
        >
          {speakerLabel}
        </span>
        <span className="mono text-[11px] text-[var(--color-text-secondary)]">
          {message.timestamp}
        </span>
      </div>
      <p
        className={`rounded-md border px-4 py-3 text-sm leading-[1.7] ${
          isYou
            ? "border-[rgba(255,255,255,0.06)] bg-[rgba(255,255,255,0.02)] text-white"
            : "border-[var(--color-accent-edge)] bg-[var(--color-accent-soft)] text-white"
        }`}
      >
        {message.text}
      </p>
    </div>
  );
}

function MicDeck({
  status,
  active,
  onToggle,
}: {
  status: string;
  active: boolean;
  onToggle: () => void;
}) {
  return (
    <div className="border-t border-[var(--color-accent-edge)] px-8 py-6">
      <div className="flex items-center gap-6">
        <button
          type="button"
          onClick={onToggle}
          aria-label={active ? "Mute" : "Unmute"}
          className={`relative flex h-14 w-14 shrink-0 items-center justify-center rounded-full border-2 border-[var(--color-accent)] bg-black text-[var(--color-accent)] transition-colors hover:bg-[var(--color-panel-hover)] ${
            active ? "mic-pulse" : ""
          }`}
        >
          <MicIcon />
        </button>

        <div className="flex flex-1 flex-col gap-3">
          <div className="flex items-baseline justify-between">
            <span className="text-[10px] uppercase tracking-[0.22em] text-[var(--color-text-secondary)]">
              Status
            </span>
            <span className="text-sm font-medium text-[var(--color-accent)]">
              {active ? status : "Muted"}
            </span>
          </div>
          <Waveform active={active} />
        </div>
      </div>
    </div>
  );
}

function Waveform({ active }: { active: boolean }) {
  const bars = [0, 1, 2, 3, 4, 5, 6];
  const delays = ["0s", "0.12s", "0.24s", "0.36s", "0.48s", "0.6s", "0.72s"];
  return (
    <div className="flex h-8 items-center gap-1.5">
      {bars.map((b) => (
        <span
          key={b}
          className={`w-1.5 rounded-full bg-[var(--color-accent)] ${
            active ? "wave-bar" : ""
          }`}
          style={{
            height: "100%",
            animationDelay: delays[b],
            opacity: active ? 1 : 0.25,
            transform: active ? undefined : "scaleY(0.2)",
          }}
        />
      ))}
    </div>
  );
}

function MicIcon() {
  return (
    <svg
      width="22"
      height="22"
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="2"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      <rect x="9" y="3" width="6" height="12" rx="3" />
      <path d="M5 11a7 7 0 0 0 14 0" />
      <line x1="12" y1="18" x2="12" y2="22" />
      <line x1="8" y1="22" x2="16" y2="22" />
    </svg>
  );
}
