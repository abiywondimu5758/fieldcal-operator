"""One call to Gemini: does the key work, and is there quota left?"""
import time
from .models import GeminiModel, ModelError, load_env
from .registry import ROOT

if __name__ == "__main__":
    load_env(ROOT / ".env")
    try:
        m = GeminiModel()
        m._post({"model": m.name, "messages": [{"role": "user", "content": "Say ok"}]}, time.monotonic() + 25)
        print("Gemini works:", m.name)
    except ModelError as e:
        print("Gemini does NOT work:", e)
