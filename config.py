"""
INTERVIEW NOTE:
- Dùng OpenAI SDK với base_url custom → tương thích mọi provider (DeepSeek, Azure, local LLM)
- Production: dùng env vars, không hardcode. Ở đây demo nên load từ .env file
- Tại sao DeepSeek? Rẻ, nhanh, OpenAI-compatible → swap sang GPT-4/Claude chỉ đổi base_url + key
"""

import os
from pathlib import Path
from openai import OpenAI

env_path = Path(__file__).parent / ".env"
if env_path.exists():
    for line in env_path.read_text().strip().splitlines():
        if "=" in line and not line.startswith("#"):
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip())

DEEPSEEK_API_KEY = os.getenv("DEEPSEEK_API_KEY", "your-deepseek-api-key-here")
DEEPSEEK_BASE_URL = "https://api.deepseek.com"
MODEL = "deepseek-chat"

client = OpenAI(api_key=DEEPSEEK_API_KEY, base_url=DEEPSEEK_BASE_URL)

DB_PATH = "teencare.db"
