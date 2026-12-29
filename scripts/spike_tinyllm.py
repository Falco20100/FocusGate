"""Dev spike: call tinyllm's LiteLLM Function against local Ollama (text + vision)."""
import asyncio
import base64
import io
import os
import sys
import tempfile
import time
from pathlib import Path

from PIL import Image, ImageDraw

tmp = Path(tempfile.mkdtemp(prefix="fg-spike-"))
cfg = tmp / "tinyllm.yaml"
cfg.write_text(
    """LOGS:
  LOGGING: false
  LOG_STATES: []
LLM_PROVIDERS:
  OPENAI_API_KEY: ''
  OLLAMA_API_BASE: 'http://127.0.0.1:11434'
LANGFUSE:
  PROJECT_ID: ''
  PUBLIC_KEY: ''
  SECRET_KEY: ''
  HOST: 'https://cloud.langfuse.com'
POSTGRES:
  USERNAME: ''
  PASSWORD: ''
  HOST: ''
  PORT: ''
  NAME: ''
""",
    encoding="utf-8",
)
os.environ["TINYLLM_CONFIG_PATH"] = str(cfg)
os.environ["OLLAMA_API_BASE"] = "http://127.0.0.1:11434"

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from smartpy.utility.py_util import stringify_values_recursively  # noqa: E402,F401

import tinyllm  # noqa: E402
from tinyllm.llms.lite_llm import LiteLLM  # noqa: E402
from tinyllm.util.message import Image as TImage  # noqa: E402
from tinyllm.util.message import Message, Text  # noqa: E402

print("tinyllm imported OK")


def make_image() -> str:
    img = Image.new("RGB", (640, 360), "white")
    d = ImageDraw.Draw(img)
    d.rectangle([40, 40, 600, 90], fill=(200, 30, 30))
    d.text((60, 140), "YouTube - funny cat videos", fill=(0, 0, 0))
    d.text((60, 200), "Recommended for you", fill=(0, 0, 0))
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=80)
    return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode()


async def main():
    llm = LiteLLM(name="spike")
    t = time.time()
    res = await llm(
        messages=[Message(role="user", content="Reply with JSON only: {\"answer\": \"pong\"}")],
        model="ollama_chat/llama3.2:1b",
        max_tokens=60,
        temperature=0,
    )
    print("TEXT status:", res.get("status"), "in %.1fs" % (time.time() - t))
    print("TEXT output:", str(res)[:400])

    t = time.time()
    img_url = make_image()
    msgs = [
        Message(
            role="user",
            content=[
                Text("What website or app is shown? Answer in one short sentence."),
                TImage(img_url),
            ],
        )
    ]
    res2 = await llm(messages=msgs, model="ollama_chat/qwen2.5vl:3b", max_tokens=80, temperature=0)
    print("VISION status:", res2.get("status"), "in %.1fs" % (time.time() - t))
    print("VISION output:", str(res2)[:500])


asyncio.run(main())
