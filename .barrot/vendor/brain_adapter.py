import json
import os
import urllib.request

class FreeBrain:
    def __init__(self):
        self.api_key = os.environ.get("GROQ_API_KEY")
        self.url = "https://api.groq.com/openai/v1/chat/completions"
        self.model = "openai/gpt-oss-120b"

    def think(self, prompt: str) -> str:
        if not self.api_key:
            return "Error: GROQ_API_KEY not set in environment."
        req = urllib.request.Request(
            self.url,
            data=json.dumps({"model": self.model, "messages": [{"role": "user", "content": prompt}]}).encode(),
            headers={
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
            }
        )
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                data = json.loads(resp.read())
                return data["choices"][0]["message"]["content"]
        except Exception as e:
            return f"Error: {e}"
