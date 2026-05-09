"use client";

import { useCallback, useEffect, useRef } from "react";

type Props = {
  width: number;
  setWidth: (w: number) => void;
  min: number;
  max: number;
};

export function PanelSplitter({ width, setWidth, min, max }: Props) {
  const draggingRef = useRef(false);

  const onPointerDown = useCallback((e: React.PointerEvent<HTMLDivElement>) => {
    draggingRef.current = true;
    e.currentTarget.setPointerCapture(e.pointerId);
    document.body.style.cursor = "col-resize";
    document.body.style.userSelect = "none";
  }, []);

  const onPointerMove = useCallback(
    (e: React.PointerEvent<HTMLDivElement>) => {
      if (!draggingRef.current) return;
      const next = Math.min(max, Math.max(min, e.clientX));
      setWidth(next);
    },
    [setWidth, min, max],
  );

  const onPointerUp = useCallback(
    (e: React.PointerEvent<HTMLDivElement>) => {
      if (!draggingRef.current) return;
      draggingRef.current = false;
      e.currentTarget.releasePointerCapture(e.pointerId);
      document.body.style.cursor = "";
      document.body.style.userSelect = "";
    },
    [],
  );

  const onKeyDown = useCallback(
    (e: React.KeyboardEvent<HTMLDivElement>) => {
      const step = e.shiftKey ? 40 : 16;
      if (e.key === "ArrowLeft") {
        e.preventDefault();
        setWidth(Math.max(min, width - step));
      } else if (e.key === "ArrowRight") {
        e.preventDefault();
        setWidth(Math.min(max, width + step));
      }
    },
    [setWidth, width, min, max],
  );

  useEffect(() => {
    return () => {
      document.body.style.cursor = "";
      document.body.style.userSelect = "";
    };
  }, []);

  return (
    <div
      role="separator"
      aria-orientation="vertical"
      aria-valuenow={width}
      aria-valuemin={min}
      aria-valuemax={max}
      aria-label="Resize voice session panel"
      tabIndex={0}
      onPointerDown={onPointerDown}
      onPointerMove={onPointerMove}
      onPointerUp={onPointerUp}
      onKeyDown={onKeyDown}
      className="group relative h-full w-1.5 shrink-0 cursor-col-resize bg-[var(--color-accent-edge)] transition-colors hover:bg-[var(--color-accent)] focus:bg-[var(--color-accent)] focus:outline-none"
    >
      <span
        aria-hidden
        className="pointer-events-none absolute left-1/2 top-1/2 h-10 w-[2px] -translate-x-1/2 -translate-y-1/2 rounded-full bg-[var(--color-accent)] opacity-0 transition-opacity group-hover:opacity-100 group-focus:opacity-100"
      />
    </div>
  );
}
