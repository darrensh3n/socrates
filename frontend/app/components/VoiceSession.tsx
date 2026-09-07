"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import type { TranscriptMessage } from "../data/mock";

const TARGET_SAMPLE_RATE = 24000;

/** Same-origin in Docker (nginx :80); override with NEXT_PUBLIC_VOICE_WS_URL for local dev. */
function voiceWsUrl(): string {
  if (process.env.NEXT_PUBLIC_VOICE_WS_URL) {
    return process.env.NEXT_PUBLIC_VOICE_WS_URL;
  }
  if (typeof window !== "undefined") {
    const proto = window.location.protocol === "https:" ? "wss:" : "ws:";
    return `${proto}//${window.location.host}/ws/voice`;
  }
  return "ws://localhost:8000/ws/voice";
}

type Status = "muted" | "listening" | "speaking" | "idle";

const STATUS_LABEL: Record<Status, string> = {
  muted: "Muted",
  listening: "Listening",
  speaking: "Speaking",
  idle: "Idle",
};

function floatToPCM16(input: Float32Array): ArrayBuffer {
  const out = new Int16Array(input.length);
  for (let i = 0; i < input.length; i++) {
    const s = Math.max(-1, Math.min(1, input[i]));
    out[i] = s < 0 ? s * 0x8000 : s * 0x7fff;
  }
  return out.buffer;
}

function pcm16ToFloat32(buf: ArrayBuffer): Float32Array {
  const i16 = new Int16Array(buf);
  const f32 = new Float32Array(i16.length);
  for (let i = 0; i < i16.length; i++) f32[i] = i16[i] / 0x8000;
  return f32;
}

function nowStamp(): string {
  const d = new Date();
  const hh = String(d.getHours()).padStart(2, "0");
  const mm = String(d.getMinutes()).padStart(2, "0");
  const ss = String(d.getSeconds()).padStart(2, "0");
  return `${hh}:${mm}:${ss}`;
}

export function VoiceSession({
  active,
  onActiveChange,
  onStatusChange,
}: {
  active: boolean;
  onActiveChange: (active: boolean) => void;
  onStatusChange?: (label: string) => void;
}) {
  const [status, setStatus] = useState<Status>("muted");
  const [liveMessages, setLiveMessages] = useState<TranscriptMessage[]>([]);
  const [currentText, setCurrentText] = useState("");

  const wsRef = useRef<WebSocket | null>(null);
  const streamRef = useRef<MediaStream | null>(null);
  const ctxRef = useRef<AudioContext | null>(null);
  const sourceRef = useRef<MediaStreamAudioSourceNode | null>(null);
  const workletRef = useRef<AudioWorkletNode | null>(null);
  const playerRef = useRef<AudioWorkletNode | null>(null);
  const currentTextRef = useRef("");
  const captureIdRef = useRef(0);

  const stopCapture = useCallback(() => {
    captureIdRef.current += 1;
    workletRef.current?.port.close();
    workletRef.current?.disconnect();
    workletRef.current = null;

    playerRef.current?.disconnect();
    playerRef.current = null;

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

  const finalizeCurrent = useCallback(() => {
    const text = currentTextRef.current.trim();
    if (!text) return;
    setLiveMessages((prev) => [
      ...prev,
      {
        id: `live-${Date.now()}-${Math.random().toString(36).slice(2, 7)}`,
        speaker: "socrates",
        text,
        timestamp: nowStamp(),
      },
    ]);
    currentTextRef.current = "";
    setCurrentText("");
  }, []);

  const startCapture = useCallback(async () => {
    const captureId = ++captureIdRef.current;
    const stillCurrent = () => captureIdRef.current === captureId;

    try {
      const stream = await navigator.mediaDevices.getUserMedia({
        audio: {
          channelCount: 1,
          echoCancellation: true,
          noiseSuppression: true,
          autoGainControl: true,
        },
      });
      if (!stillCurrent()) {
        stream.getTracks().forEach((t) => t.stop());
        return;
      }
      streamRef.current = stream;

      const AudioCtx =
        window.AudioContext ??
        (window as unknown as { webkitAudioContext: typeof AudioContext })
          .webkitAudioContext;
      const ctx = new AudioCtx({ sampleRate: TARGET_SAMPLE_RATE });
      if (!stillCurrent()) {
        ctx.close().catch(() => {});
        stream.getTracks().forEach((t) => t.stop());
        return;
      }
      ctxRef.current = ctx;

      await ctx.audioWorklet.addModule("/pcm-worklet.js");
      await ctx.audioWorklet.addModule("/pcm-player-worklet.js");
      if (!stillCurrent()) return;

      const source = ctx.createMediaStreamSource(stream);
      sourceRef.current = source;

      const worklet = new AudioWorkletNode(ctx, "pcm-worklet");
      workletRef.current = worklet;

      const player = new AudioWorkletNode(ctx, "pcm-player");
      player.connect(ctx.destination);
      playerRef.current = player;

      const ws = new WebSocket(voiceWsUrl());
      ws.binaryType = "arraybuffer";
      wsRef.current = ws;

      ws.onopen = () => setStatus("listening");

      worklet.port.onmessage = (e: MessageEvent<Float32Array>) => {
        if (ws.readyState !== WebSocket.OPEN) return;
        ws.send(floatToPCM16(e.data));
      };

      source.connect(worklet);

      ws.onmessage = (e: MessageEvent) => {
        if (e.data instanceof ArrayBuffer) {
          const f32 = pcm16ToFloat32(e.data);
          playerRef.current?.port.postMessage(f32, [f32.buffer]);
          setStatus("speaking");
          return;
        }
        if (typeof e.data !== "string") return;
        try {
          const msg = JSON.parse(e.data) as
            | { type: "transcript"; text: string }
            | { type: "user_transcript"; text: string }
            | { type: "status"; value: Status }
            | { type: "ready" }
            | { type: string; [k: string]: unknown };
          if (msg.type === "transcript" && typeof (msg as { text?: unknown }).text === "string") {
            const delta = (msg as { text: string }).text;
            currentTextRef.current += delta;
            setCurrentText(currentTextRef.current);
          } else if (msg.type === "user_transcript" && typeof (msg as { text?: unknown }).text === "string") {
            const text = (msg as { text: string }).text.trim();
            if (text) {
              setLiveMessages((prev) => [
                ...prev,
                {
                  id: `live-you-${Date.now()}-${Math.random().toString(36).slice(2, 7)}`,
                  speaker: "you",
                  text,
                  timestamp: nowStamp(),
                },
              ]);
            }
          } else if (msg.type === "status") {
            const v = (msg as { value: Status }).value;
            setStatus(v);
            if (v === "idle") finalizeCurrent();
          }
        } catch {
          // ignore non-JSON text frames
        }
      };

      ws.onclose = () => {
        finalizeCurrent();
        stopCapture();
        setStatus("muted");
        onActiveChange(false);
      };
      ws.onerror = () => {
        stopCapture();
        setStatus("muted");
        onActiveChange(false);
      };
    } catch (err) {
      console.error("voice capture failed", err);
      stopCapture();
      onActiveChange(false);
    }
  }, [finalizeCurrent, stopCapture, onActiveChange]);

  useEffect(() => {
    if (active) {
      startCapture();
    } else {
      stopCapture();
    }
    return () => stopCapture();
  }, [active, startCapture, stopCapture]);

  useEffect(() => {
    onStatusChange?.(STATUS_LABEL[active ? status : "muted"]);
  }, [active, status, onStatusChange]);

  return (
    <section className="flex h-full w-full min-h-0 flex-col bg-[var(--color-panel)]">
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
        {liveMessages.map((m) => (
          <TranscriptBubble key={m.id} message={m} />
        ))}
        {currentText.trim() !== "" && (
          <TranscriptBubble
            message={{
              id: "live-current",
              speaker: "socrates",
              text: currentText,
              timestamp: nowStamp(),
            }}
          />
        )}
      </div>

      <MicDeck
        status={STATUS_LABEL[active ? status : "muted"]}
        active={active}
        onToggle={() => onActiveChange(!active)}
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
