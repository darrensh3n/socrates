"""FastAPI — voice agent + deepfake API gateway (expand here)."""

import asyncio
import base64
import json
import logging
import os
from pathlib import Path

import websockets
from dotenv import load_dotenv
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware

# Load .env from repo root regardless of where uvicorn is launched.
load_dotenv(Path(__file__).resolve().parents[1] / ".env")

logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)

app = FastAPI(title="Socrates API", version="0.1.0")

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
    "sentences unless asked for detail. Speak in plain English, no jargon."
)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/")
def root() -> dict[str, str]:
    return {"message": "Socrates API"}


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
        async with websockets.connect(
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
                                # Higher threshold = stricter speech detection.
                                # Background noise won't keep the turn open.
                                "threshold": 0.7,
                                # Default 500ms of silence before turn ends.
                                "silence_duration_ms": 500,
                                "prefix_padding_ms": 300,
                            },
                        },
                    }
                )
            )
            await browser.send_json({"type": "ready"})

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
                    elif t == "response.audio.done":
                        await browser.send_json(
                            {"type": "status", "value": "idle"}
                        )
                    elif t == "error":
                        logger.error("openai error: %s", evt)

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
