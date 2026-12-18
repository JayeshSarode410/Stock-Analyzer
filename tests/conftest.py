import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "ai-engine"))
os.environ.setdefault("DATA_DIR", os.path.join(ROOT, "tests", ".data"))
os.environ.setdefault("MONGODB_URI", "mongodb://127.0.0.1:1")  # force file store in tests
os.environ.setdefault("LLM_ENABLED", "off")
