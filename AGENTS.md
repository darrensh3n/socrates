<!-- BEGIN:nextjs-agent-rules -->
# This is NOT the Next.js you know

The Next.js app lives in `frontend/`. This version has breaking changes — APIs, conventions, and file structure may all differ from your training data. Read the relevant guide in `frontend/node_modules/next/dist/docs/` before writing any code. Heed deprecation notices.
<!-- END:nextjs-agent-rules -->

# Known footguns (recurring bugs — check for these on every change)

- **Async start/stop with refs (audio capture, sockets, streams):** any function that `await`s across multiple steps (`getUserMedia`, `AudioContext` creation, worklet module loads, etc.) before writing to a ref must guard against being superseded by a later call. Use a monotonic id ref bumped on every start/stop (see `captureIdRef` in `frontend/app/components/VoiceSession.tsx`), and check it's still current after each `await` — bail out and clean up (stop tracks, close context) if not. Rapid toggling without this guard leaves stale refs/orphaned streams and looks like "mic randomly stops working."
- **`next/link` `<Link>` prefetches on render, not on click.** Never use it for hrefs with side effects (logout, mutations, one-time-use URLs) — it silently fires the request just by being scrolled into view. Use a plain `<a>` tag instead (see `frontend/app/components/TopNav.tsx`).
