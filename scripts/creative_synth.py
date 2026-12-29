import os, sys, json, urllib.request
from pathlib import Path

# Using Llama 3.1 8B (usually enabled by default)
MODEL = "llama-3.1-8b-instant"

print(f"--- 1. Prompting Groq ({MODEL}) to invent 'ascii_artist' ---")
prompt = "Write a Python module with a class 'AsciiArtist' containing a method 'render(text)' that converts text into large ASCII block letters. Return ONLY raw Python code. Do not use markdown formatting."

api_key = os.environ.get("GROQ_API_KEY")
if not api_key:
    print("ERROR: GROQ_API_KEY not found.")
    sys.exit(1)

req = urllib.request.Request(
    "https://api.groq.com/openai/v1/chat/completions",
    data=json.dumps({
        "model": MODEL,
        "messages": [{"role": "user", "content": prompt}],
        "temperature": 0.2
    }).encode(),
    headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
)

try:
    with urllib.request.urlopen(req, timeout=60) as resp:
        data = json.loads(resp.read())
        code = data["choices"][0]["message"]["content"]
except Exception as e:
    print(f"API Call failed: {e}")
    sys.exit(1)

if "```python" in code:
    code = code.split("```python")[1].split("```")[0]
elif "```" in code:
    code = code.split("```")[1].split("```")[0]

print("--- 2. Saving synthesized capability ---")
vendor = Path(".barrot/vendor")
vendor.mkdir(parents=True, exist_ok=True)
file_path = vendor / "ascii_artist.py"
file_path.write_text(code.strip(), encoding="utf-8")
print(f"Saved {len(code)} bytes to {file_path}")

print("--- 3. Dynamically importing and executing ---")
sys.path.insert(0, str(vendor.resolve()))
import ascii_artist

artist = ascii_artist.AsciiArtist()
print("\n" + artist.render("BARROT") + "\n")
print("SUCCESS: Barrot synthesized and executed a brand new capability.")
