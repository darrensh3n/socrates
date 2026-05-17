"""FastAPI — voice agent + deepfake API gateway (expand here)."""

import asyncio
import base64
import json
import logging
import os
from contextlib import asynccontextmanager
from pathlib import Path

from dotenv import load_dotenv
from websockets.asyncio.client import connect as ws_connect
from elasticsearch import AsyncElasticsearch
from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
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
from agent import route_intent  # noqa: E402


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
        yield
    finally:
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
    "English, no jargon. Before each of your responses the system injects "
    "one block prefixed 'SOC DATA:' containing the result of an ES|QL "
    "investigation the agent ran on the analyst's request. Speak only "
    "from that block — surface counts, notable users, source IPs, "
    "countries, or whatever the rows show. If the block says intent=unknown "
    "or reports an error, tell the analyst that and ask them to rephrase. "
    "Never invent users, IPs, timestamps, or data not present in the block."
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
                    # Analyst speech → text for LangGraph routing.
                    "transcription": {"model": OPENAI_TRANSCRIPTION_MODEL},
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


# Fixed ESQL used by /query for sanity checks against the cluster.
FIXED_ESQL = """
FROM botsv3
| WHERE `event.action` == "login_failed" AND @timestamp > NOW() - 24 hours
| KEEP @timestamp, `user.name`, `source.ip`, `source.geo.country_name`, `host.name`
| SORT @timestamp DESC
| LIMIT 25
""".strip()


async def run_fixed_query() -> dict:
    resp = await get_es().esql.query(query=FIXED_ESQL)
    cols = [c["name"] for c in resp.get("columns", [])]
    rows = resp.get("values", [])
    return {"columns": cols, "rows": rows, "count": len(rows)}


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/")
def root() -> dict[str, str]:
    return {"message": "Socrates API"}


@app.get("/query")
async def query() -> dict:
    """Run the fixed ESQL query — for sanity-checking the ES pipe."""
    try:
        return await run_fixed_query()
    except Exception as e:
        logger.exception("esql query failed")
        raise HTTPException(status_code=500, detail=str(e))


@app.websocket("/ws/voice")
async def voice_ws(browser: WebSocket) -> None:
    await browser.accept()

    api_key = os.environ.get("OPENAI_API_KEY")
    if not api_key:
        logger.error("OPENAI_API_KEY not set; closing voice ws")
        await browser.close(code=1011)
        return

    headers = {"Authorization": f"Bearer {api_key}"}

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

                if not transcript:
                    err = transcription_failed.pop(item_id, None)
                    if err:
                        text = (
                            "SOC DATA intent=unknown\n"
                            "Input transcription failed ("
                            f"{err.get('type', 'error')}: "
                            f"{err.get('message', 'unknown')}). "
                            "Voice routing did not run. Check OPENAI_API_KEY "
                            "has audio transcription access, or set "
                            "OPENAI_TRANSCRIPTION_MODEL in .env."
                        )
                    else:
                        text = (
                            "SOC DATA intent=unknown\n"
                            "No analyst transcript captured. Ask them to repeat."
                        )
                else:
                    try:
                        text = await asyncio.wait_for(
                            route_intent(transcript), timeout=15
                        )
                    except asyncio.TimeoutError:
                        logger.warning("route_intent timeout for %s", item_id)
                        text = "SOC DATA: agent timed out after 15s."
                    except Exception as e:
                        logger.exception("route_intent failed mid-turn")
                        text = f"SOC DATA: agent error: {e}"

                # Clean up per-turn state so long sessions don't leak.
                transcripts.pop(item_id, None)
                transcript_ready.pop(item_id, None)
                transcription_failed.pop(item_id, None)

                await oai.send(
                    json.dumps(
                        {
                            "type": "conversation.item.create",
                            "item": {
                                "type": "message",
                                "role": "system",
                                "content": [{"type": "input_text", "text": text}],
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
                            transcripts[item_id] = evt.get("transcript", "") or transcripts.get(
                                item_id, ""
                            )
                            _ensure_event(item_id).set()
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
    except Exception:
        logger.exception("voice bridge error")
        try:
            await browser.close(code=1011)
        except Exception:
            pass
