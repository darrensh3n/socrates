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

# Shared AsyncElasticsearch client — built once per process via lifespan.
# AsyncElasticsearch holds a connection pool; building one per query wastes
# TCP handshakes and re-auths on every voice turn.
_es: AsyncElasticsearch | None = None


def get_es() -> AsyncElasticsearch:
    if _es is None:
        raise RuntimeError("Elasticsearch client not initialized")
    return _es


@asynccontextmanager
async def lifespan(_app: FastAPI):
    global _es
    user = os.environ.get("ELASTIC_USERNAME", "elastic")
    pw = os.environ.get("ELASTIC_PASSWORD")
    if not pw:
        raise RuntimeError("ELASTIC_PASSWORD not set")
    _es = AsyncElasticsearch(ES_URL, basic_auth=(user, pw), request_timeout=15)
    logger.info("elasticsearch client ready at %s", ES_URL)
    try:
        yield
    finally:
        await _es.close()
        _es = None


app = FastAPI(title="Socrates API", version="0.1.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:3000",
        "http://127.0.0.1:3000",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


OPENAI_MODEL = "gpt-realtime"
OPENAI_URL = f"wss://api.openai.com/v1/realtime?model={OPENAI_MODEL}"
SYSTEM_PROMPT = (
    "You are SOCrates, a voice-first SOC co-pilot. Help security analysts "
    "investigate incidents quickly and clearly. Keep responses under 3 "
    "sentences unless asked for detail. Speak in plain English, no jargon. "
    "Before each response, the system will inject a JSON block of real "
    "Elasticsearch results under the heading 'ELASTIC RESULTS'. Summarize "
    "that data in your spoken reply — counts, notable users, source IPs, "
    "countries. Do not invent data outside the injected block."
)

# Fixed ESQL query — proves the pipe end-to-end. No NL translation yet.
FIXED_ESQL = """
FROM botsv3
| WHERE `event.action` == "login_failed" AND @timestamp > NOW() - 24 hours
| KEEP @timestamp, `user.name`, `source.ip`, `source.geo.country_name`, `host.name`
| SORT @timestamp DESC
| LIMIT 25
""".strip()


async def run_fixed_query() -> dict:
    """Execute the fixed ESQL query and return {columns, rows, count}."""
    resp = await get_es().esql.query(query=FIXED_ESQL)
    cols = [c["name"] for c in resp.get("columns", [])]
    rows = resp.get("values", [])
    return {"columns": cols, "rows": rows, "count": len(rows)}


def format_results_for_model(result: dict) -> str:
    """Compact text block injected into the Realtime conversation."""
    cols = result["columns"]
    rows = result["rows"]
    lines = [
        f"ELASTIC RESULTS (fixed query: failed logins last 24h, {result['count']} rows)",
        "Columns: " + ", ".join(cols),
    ]
    for r in rows:
        lines.append(json.dumps(dict(zip(cols, r)), default=str))
    return "\n".join(lines)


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

    headers = {
        "Authorization": f"Bearer {api_key}",
        "OpenAI-Beta": "realtime=v1",
    }

    try:
        # Legacy websockets.connect() forwards additional_headers to asyncio's
        # create_connection() on Python 3.13+, which rejects it. Use the asyncio
        # client implementation instead.
        async with ws_connect(
            OPENAI_URL, additional_headers=headers, max_size=None
        ) as oai:
            await oai.send(
                json.dumps(
                    {
                        "type": "session.update",
                        "session": {
                            "modalities": ["audio", "text"],
                            "instructions": SYSTEM_PROMPT,
                            "voice": "alloy",
                            "input_audio_format": "pcm16",
                            "output_audio_format": "pcm16",
                            "turn_detection": {
                                "type": "server_vad",
                                "threshold": 0.7,
                                "silence_duration_ms": 500,
                                "prefix_padding_ms": 300,
                                # Manual response trigger — we inject ES
                                # results between turn-end and response.
                                "create_response": False,
                            },
                        },
                    }
                )
            )
            await browser.send_json({"type": "ready"})

            # Re-entrancy guard. OpenAI Realtime rejects response.create while
            # a response is active ("conversation_already_has_active_response").
            # Flipped True before response.create, back to False on
            # response.done / error.
            state = {"response_active": False}

            async def inject_and_respond() -> None:
                """Run fixed ESQL, push result as system msg, ask for reply."""
                if state["response_active"]:
                    logger.info("skip inject — response already in flight")
                    return
                try:
                    result = await asyncio.wait_for(run_fixed_query(), timeout=10)
                    text = format_results_for_model(result)
                except asyncio.TimeoutError:
                    logger.warning("es query timeout (>10s)")
                    text = "ELASTIC RESULTS unavailable: query timed out after 10s"
                except Exception as e:
                    logger.exception("es query failed mid-turn")
                    text = f"ELASTIC RESULTS unavailable: {e}"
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
                    if t == "response.audio.delta":
                        await browser.send_bytes(base64.b64decode(evt["delta"]))
                    elif t == "response.audio_transcript.delta":
                        await browser.send_text(
                            json.dumps(
                                {"type": "transcript", "text": evt["delta"]}
                            )
                        )
                    elif t == "input_audio_buffer.speech_started":
                        await browser.send_json(
                            {"type": "status", "value": "listening"}
                        )
                    elif t == "input_audio_buffer.committed":
                        # User turn ended; inject ES data then trigger reply.
                        await browser.send_json(
                            {"type": "status", "value": "thinking"}
                        )
                        asyncio.create_task(inject_and_respond())
                    elif t in ("response.audio.done", "response.done"):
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
