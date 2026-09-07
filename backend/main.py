"""FastAPI — voice agent + deepfake API gateway (expand here)."""

import asyncio
import base64
import json
import logging
import os
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

from dotenv import load_dotenv
from websockets.asyncio.client import connect as ws_connect
from elasticsearch import AsyncElasticsearch
from fastapi import FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware

# Load .env from repo root regardless of where uvicorn is launched.
load_dotenv(Path(__file__).resolve().parents[1] / ".env")

logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)


ES_URL = os.environ.get("ELASTIC_URL", "http://localhost:9200")
ES_INDEX = "botsv3"

# Shared AsyncElasticsearch client lives in es_client so agent nodes can
# reuse the same pool without a circular import on this module.
from es_client import get_es, set_es  # noqa: E402
from agent import (  # noqa: E402
    aborted_block,
    awaiting_block,
    parse_yes_no,
    route_intent,
)
from soar import ensure_index as ensure_soar_index, execute_action  # noqa: E402
from auth import Unauthenticated, verify_session  # noqa: E402
from alerts import fetch_alerts  # noqa: E402
from kafka_client import (  # noqa: E402
    TOPIC_VOICE_SESSIONS,
    publish,
    start_producer,
    stop_producer,
)
import kafka_consumer  # noqa: E402


@asynccontextmanager
async def lifespan(_app: FastAPI):
    user = os.environ.get("ELASTIC_USERNAME", "elastic")
    pw = os.environ.get("ELASTIC_PASSWORD")
    if not pw:
        raise RuntimeError("ELASTIC_PASSWORD not set")
    client = AsyncElasticsearch(ES_URL, basic_auth=(user, pw), request_timeout=15)
    set_es(client)
    logger.info("elasticsearch client ready at %s", ES_URL)
    try:
        await ensure_soar_index()
    except Exception:
        # Non-fatal: voice queries still work, but SOAR writes will fail
        # until the index can be created. Log and continue.
        logger.exception("failed to ensure soar_actions index")
    try:
        await start_producer()
    except Exception:
        # Non-fatal: events are best-effort. publish() no-ops until the
        # producer is up, so voice flow keeps working without Kafka.
        logger.exception("failed to start kafka producer")
    # Consumer loop handles broker loss internally, so start_consumer only
    # fails on programming errors — still guard so the API always boots.
    try:
        await kafka_consumer.start_consumer()
    except Exception:
        logger.exception("failed to start kafka consumer")
    try:
        yield
    finally:
        await kafka_consumer.stop_consumer()
        await stop_producer()
        await client.close()
        set_es(None)


app = FastAPI(title="Socrates API", version="0.1.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:3000",
        "http://127.0.0.1:3000",
        "http://localhost:3001",
        "http://127.0.0.1:3001",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


OPENAI_MODEL = os.environ.get("OPENAI_REALTIME_MODEL", "gpt-realtime")
OPENAI_URL = f"wss://api.openai.com/v1/realtime?model={OPENAI_MODEL}"
# Separate ASR for analyst mic → text. whisper-1 often fails with
# authentication_error on restricted keys; gpt-4o-transcribe usually works.
OPENAI_TRANSCRIPTION_MODEL = os.environ.get(
    "OPENAI_TRANSCRIPTION_MODEL", "gpt-4o-transcribe"
)
SYSTEM_PROMPT = (
    "You are SOCrates, a voice-first SOC co-pilot for security analysts. "
    "Keep replies under 3 sentences unless asked for detail. Speak plain "
    "English, no jargon.\n\n"
    "Before each of your responses the system injects one or more structured "
    "blocks. Speak only from those blocks, addressing each in order. Never "
    "invent users, IPs, timestamps, amounts, or data not present in the "
    "blocks. There are two kinds of blocks:\n\n"
    "1. 'SOC DATA' — result of an ES|QL investigation. Surface counts, "
    "notable users, source IPs, countries, or whatever the rows show. If "
    "it says intent=unknown or reports an error, tell the analyst that and "
    "ask them to rephrase.\n\n"
    "2. 'SOC ACTION' — a response action (lock account, freeze transaction, "
    "block IP, etc). The block has a 'state=' field:\n"
    "   - state=confirm: speak the 'prompt:' line verbatim, then stop. Wait "
    "for the analyst's explicit yes or no. Nothing has executed yet.\n"
    "   - state=executed: the action was dispatched. Briefly report it.\n"
    "   - state=failed: the action could not be recorded. Tell the analyst "
    "the error and suggest they retry.\n"
    "   - state=aborted: the analyst declined. Briefly confirm cancellation.\n"
    "   - state=awaiting: the analyst's reply did not parse as yes or no. "
    "Re-ask the 'prompt:' line.\n"
    "   - state=missing: a required field is missing. Tell the analyst "
    "which field to provide."
)


def _session_update() -> dict:
    """GA Realtime session.update (no OpenAI-Beta header)."""
    return {
        "type": "session.update",
        "session": {
            "type": "realtime",
            "model": OPENAI_MODEL,
            "instructions": SYSTEM_PROMPT,
            "output_modalities": ["audio"],
            "audio": {
                "input": {
                    "format": {"type": "audio/pcm", "rate": 24000},
                    # Analyst speech → text for LangGraph routing. Pin
                    # language so noise/silence doesn't get auto-detected as
                    # another language and hallucinated into a transcript.
                    "transcription": {
                        "model": OPENAI_TRANSCRIPTION_MODEL,
                        "language": "en",
                    },
                    "turn_detection": {
                        "type": "server_vad",
                        "threshold": 0.7,
                        "silence_duration_ms": 500,
                        "prefix_padding_ms": 300,
                        "create_response": False,
                    },
                },
                "output": {
                    "format": {"type": "audio/pcm", "rate": 24000},
                    "voice": "alloy",
                },
            },
        },
    }


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/")
def root() -> dict[str, str]:
    return {"message": "Socrates API"}


@app.get("/api/alerts")
async def api_alerts(request: Request, limit: int = 20, offset: int = 0) -> dict:
    try:
        await verify_session(request.headers.get("cookie"))
    except Unauthenticated:
        raise HTTPException(status_code=401, detail="unauthenticated")

    limit = max(1, min(limit, 100))
    offset = max(0, offset)
    alerts, total = await fetch_alerts(limit, offset)
    return {"alerts": alerts, "total": total}


@app.websocket("/ws/logs")
async def logs_ws(ws: WebSocket) -> None:
    """Live log stream: buffered events first, then events as they arrive.

    Each frame is one JSON object: {"topic": ..., "event": ...}.
    """
    try:
        await verify_session(ws.headers.get("cookie"))
    except Unauthenticated:
        await ws.close(code=4401)
        return

    await ws.accept()
    queue = kafka_consumer.subscribe()

    async def forward() -> None:
        for entry in kafka_consumer.snapshot():
            await ws.send_json(entry)
        while True:
            await ws.send_json(await queue.get())

    async def drain() -> None:
        # We never expect client frames; this exists to notice disconnects
        # promptly instead of waiting for the next send to fail.
        while True:
            msg = await ws.receive()
            if msg["type"] == "websocket.disconnect":
                return

    tasks = [asyncio.create_task(forward()), asyncio.create_task(drain())]
    try:
        _, pending = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        for p in pending:
            p.cancel()
            try:
                await p
            except (asyncio.CancelledError, Exception):
                pass
    except WebSocketDisconnect:
        pass
    finally:
        kafka_consumer.unsubscribe(queue)
        for t in tasks:
            if not t.done():
                t.cancel()


@app.websocket("/ws/voice")
async def voice_ws(browser: WebSocket) -> None:
    try:
        await verify_session(browser.headers.get("cookie"))
    except Unauthenticated:
        await browser.close(code=4401)
        return

    await browser.accept()

    session_id = uuid4().hex
    session_started = datetime.now(timezone.utc)
    await publish(
        TOPIC_VOICE_SESSIONS,
        {
            "event": "session_started",
            "session_id": session_id,
            "@timestamp": session_started.isoformat(),
        },
        key=session_id,
    )

    async def publish_session_ended(reason: str) -> None:
        ended = datetime.now(timezone.utc)
        await publish(
            TOPIC_VOICE_SESSIONS,
            {
                "event": "session_ended",
                "session_id": session_id,
                "reason": reason,
                "duration_seconds": (ended - session_started).total_seconds(),
                "@timestamp": ended.isoformat(),
            },
            key=session_id,
        )

    api_key = os.environ.get("OPENAI_API_KEY")
    if not api_key:
        logger.error("OPENAI_API_KEY not set; closing voice ws")
        await publish_session_ended("no_api_key")
        await browser.close(code=1011)
        return

    headers = {"Authorization": f"Bearer {api_key}"}

    end_reason = "closed"
    try:
        # Legacy websockets.connect() forwards additional_headers to asyncio's
        # create_connection() on Python 3.13+, which rejects it. Use the asyncio
        # client implementation instead.
        async with ws_connect(
            OPENAI_URL, additional_headers=headers, max_size=None
        ) as oai:
            await oai.send(json.dumps(_session_update()))
            await browser.send_json({"type": "ready"})

            # Re-entrancy guard. OpenAI Realtime rejects response.create while
            # a response is active ("conversation_already_has_active_response").
            # Flipped True before response.create, back to False on
            # response.done / error.
            state = {"response_active": False}

            # Pending action awaiting analyst yes/no confirmation. Set when
            # classifier returns kind=action; cleared on yes (after dispatch)
            # or no (abort). Survives across turns within one WS session.
            pending: dict[str, Any] = {"action": None}

            # Per-input-item transcript accumulation. committed fires when
            # VAD closes the buffer; transcription completes shortly after.
            # We key by item_id so concurrent items don't collide.
            transcripts: dict[str, str] = {}
            transcript_ready: dict[str, asyncio.Event] = {}
            transcription_failed: dict[str, dict] = {}

            def _ensure_event(item_id: str) -> asyncio.Event:
                ev = transcript_ready.get(item_id)
                if ev is None:
                    ev = asyncio.Event()
                    transcript_ready[item_id] = ev
                return ev

            async def inject_and_respond(item_id: str) -> None:
                """Wait for analyst transcript, route via agent, inject, reply."""
                if state["response_active"]:
                    logger.info("skip inject — response already in flight")
                    return
                ev = _ensure_event(item_id)
                try:
                    # Input transcription usually lands within ~1s of the
                    # commit; cap so a stuck transcription can't wedge the turn.
                    await asyncio.wait_for(ev.wait(), timeout=8)
                    transcript = transcripts.get(item_id, "").strip()
                except asyncio.TimeoutError:
                    logger.warning("transcript wait timeout for %s", item_id)
                    transcript = transcripts.get(item_id, "").strip()

                texts: list[str] = []
                turn_intent = "unknown"
                if not transcript:
                    err = transcription_failed.pop(item_id, None)
                    if err:
                        texts.append(
                            "SOC DATA intent=unknown\n"
                            "Input transcription failed ("
                            f"{err.get('type', 'error')}: "
                            f"{err.get('message', 'unknown')}). "
                            "Voice routing did not run. Check OPENAI_API_KEY "
                            "has audio transcription access, or set "
                            "OPENAI_TRANSCRIPTION_MODEL in .env."
                        )
                    else:
                        texts.append(
                            "SOC DATA intent=unknown\n"
                            "No analyst transcript captured. Ask them to repeat."
                        )
                elif pending["action"] is not None:
                    # An action is awaiting confirmation. Treat this turn's
                    # transcript as a yes/no decision first; if it's neither,
                    # try to interpret it as a new request so the analyst can
                    # bail out by issuing a different command.
                    pa = pending["action"]
                    decision = parse_yes_no(transcript)
                    if decision == "yes":
                        pending["action"] = None
                        turn_intent = pa["intent"]
                        texts.append(await execute_action(pa["intent"], pa["params"]))
                    elif decision == "no":
                        pending["action"] = None
                        turn_intent = pa["intent"]
                        texts.append(aborted_block(pa["intent"]))
                    else:
                        # Re-classify as a possible new request (escape hatch).
                        try:
                            result = await asyncio.wait_for(
                                route_intent(transcript), timeout=15
                            )
                        except asyncio.TimeoutError:
                            logger.warning(
                                "route_intent timeout mid-confirm for %s", item_id
                            )
                            result = None
                        except Exception:
                            logger.exception("route_intent failed mid-confirm")
                            result = None

                        if result is None or result["kind"] == "unknown":
                            # Ambiguous reply; keep pending and re-ask.
                            texts.append(awaiting_block(pa["intent"], pa["params"]))
                        else:
                            # Supersede the pending action with the new request.
                            prev_intent = pa["intent"]
                            turn_intent = result["intent"]
                            pending["action"] = None
                            if result["kind"] == "action":
                                pending["action"] = {
                                    "intent": result["intent"],
                                    "params": result["params"],
                                }
                            texts.append(aborted_block(prev_intent))
                            texts.append(result["text"])
                else:
                    try:
                        result = await asyncio.wait_for(
                            route_intent(transcript), timeout=15
                        )
                    except asyncio.TimeoutError:
                        logger.warning("route_intent timeout for %s", item_id)
                        result = None
                        texts.append("SOC DATA: agent timed out after 15s.")
                    except Exception as e:
                        logger.exception("route_intent failed mid-turn")
                        result = None
                        texts.append(f"SOC DATA: agent error: {e}")

                    if result is not None:
                        turn_intent = result["intent"]
                        texts.append(result["text"])
                        if result["kind"] == "action":
                            pending["action"] = {
                                "intent": result["intent"],
                                "params": result["params"],
                            }

                # Clean up per-turn state so long sessions don't leak.
                transcripts.pop(item_id, None)
                transcript_ready.pop(item_id, None)
                transcription_failed.pop(item_id, None)

                await publish(
                    TOPIC_VOICE_SESSIONS,
                    {
                        "event": "turn",
                        "session_id": session_id,
                        "analyst": os.environ.get("SOAR_OPERATOR", "voice-analyst"),
                        "transcript": transcript,
                        "intent": turn_intent,
                        "results": texts,
                        "@timestamp": datetime.now(timezone.utc).isoformat(),
                    },
                    key=session_id,
                )

                for text in texts:
                    await oai.send(
                        json.dumps(
                            {
                                "type": "conversation.item.create",
                                "item": {
                                    "type": "message",
                                    "role": "system",
                                    "content": [
                                        {"type": "input_text", "text": text}
                                    ],
                                },
                            }
                        )
                    )
                state["response_active"] = True
                await oai.send(json.dumps({"type": "response.create"}))

            async def browser_to_oai() -> None:
                while True:
                    msg = await browser.receive()
                    if msg["type"] == "websocket.disconnect":
                        return
                    data = msg.get("bytes")
                    if data is None:
                        continue
                    await oai.send(
                        json.dumps(
                            {
                                "type": "input_audio_buffer.append",
                                "audio": base64.b64encode(data).decode(),
                            }
                        )
                    )

            async def oai_to_browser() -> None:
                async for raw in oai:
                    evt = json.loads(raw)
                    t = evt.get("type")
                    if t == "response.output_audio.delta":
                        await browser.send_bytes(base64.b64decode(evt["delta"]))
                    elif t == "response.output_audio_transcript.delta":
                        await browser.send_text(
                            json.dumps(
                                {"type": "transcript", "text": evt["delta"]}
                            )
                        )
                    elif t == "input_audio_buffer.speech_started":
                        await browser.send_json(
                            {"type": "status", "value": "listening"}
                        )
                    elif t == "conversation.item.input_audio_transcription.delta":
                        item_id = evt.get("item_id", "")
                        if item_id:
                            transcripts[item_id] = (
                                transcripts.get(item_id, "") + evt.get("delta", "")
                            )
                    elif t == "conversation.item.input_audio_transcription.completed":
                        item_id = evt.get("item_id", "")
                        if item_id:
                            # Prefer the full transcript over accumulated deltas.
                            text = evt.get("transcript", "") or transcripts.get(
                                item_id, ""
                            )
                            transcripts[item_id] = text
                            _ensure_event(item_id).set()
                            if text.strip():
                                await browser.send_json(
                                    {"type": "user_transcript", "text": text}
                                )
                    elif t == "conversation.item.input_audio_transcription.failed":
                        item_id = evt.get("item_id", "")
                        err = evt.get("error") or {}
                        logger.warning(
                            "input transcription failed item=%s: %s",
                            item_id,
                            err,
                        )
                        if item_id:
                            transcription_failed[item_id] = err
                            _ensure_event(item_id).set()
                    elif t == "input_audio_buffer.committed":
                        # User turn ended; agent routes the transcript, then
                        # injects SOC DATA and triggers a reply.
                        item_id = evt.get("item_id", "")
                        await browser.send_json(
                            {"type": "status", "value": "thinking"}
                        )
                        if item_id:
                            _ensure_event(item_id)
                            asyncio.create_task(inject_and_respond(item_id))
                    elif t in ("response.output_audio.done", "response.done"):
                        # response.done fires for every turn (audio or not),
                        # so text-only / empty / failed responses also reset.
                        if t == "response.done":
                            state["response_active"] = False
                        await browser.send_json(
                            {"type": "status", "value": "idle"}
                        )
                    elif t == "error":
                        logger.error("openai error: %s", evt)
                        state["response_active"] = False
                        await browser.send_json(
                            {"type": "status", "value": "idle"}
                        )

            tasks = [
                asyncio.create_task(browser_to_oai()),
                asyncio.create_task(oai_to_browser()),
            ]
            try:
                _, pending = await asyncio.wait(
                    tasks, return_when=asyncio.FIRST_COMPLETED
                )
                for p in pending:
                    p.cancel()
                    try:
                        await p
                    except (asyncio.CancelledError, Exception):
                        pass
            finally:
                for t in tasks:
                    if not t.done():
                        t.cancel()
    except WebSocketDisconnect:
        logger.info("browser disconnected")
        end_reason = "disconnect"
    except Exception:
        logger.exception("voice bridge error")
        end_reason = "error"
        try:
            await browser.close(code=1011)
        except Exception:
            pass
    finally:
        await publish_session_ended(end_reason)
