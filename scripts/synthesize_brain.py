import sys, json, urllib.request
from pathlib import Path

print("--- 1. Prompting Free LLM to synthesize Barrot's Brain ---")
prompt = """
Write a Python module named 'brain_adapter.py'. 
It must contain a class named 'FreeBrain' with a method `think(self, prompt: str) -> str`.
Inside the `think` method, use `urllib.request` to make a POST request to:
"https://text.pollinations.ai/openai"
With JSON body: {"model": "openai", "messages": [{"role": "user", "content": prompt}]}
And parse the response to return `data["choices"][0]["message"]["content"]`.
Add a 60-second timeout. Handle exceptions by returning an error string.
Return ONLY raw Python code. Do not use markdown formatting.
"""

url = "https://text.pollinations.ai/openai"
data = {
    "model": "openai",
    "messages": [{"role": "user", "content": prompt}],
    "temperature": 0.1
}
req = urllib.request.Request(url, data=json.dumps(data).encode(), headers={"Content-Type": "application/json"})

try:
    with urllib.request.urlopen(req, timeout=60) as resp:
        result = json.loads(resp.read())
        code = result["choices"][0]["message"]["content"]
except Exception as e:
    print(f"API Call failed: {e}")
    sys.exit(1)

if "```python" in code:
    code = code.split("```python")[1].split("```")[0]
elif "```" in code:
    code = code.split("```")[1].split("```")[0]

print("--- 2. Saving synthesized brain to .barrot/vendor/ ---")
vendor = Path(".barrot/vendor")
vendor.mkdir(parents=True, exist_ok=True)
file_path = vendor / "brain_adapter.py"
file_path.write_text(code.strip(), encoding="utf-8")
print(f"Saved {len(code)} bytes to {file_path}")

print("--- 3. Dynamically importing and testing the new brain ---")
sys.path.insert(0, str(vendor.resolve()))
import brain_adapter

brain = brain_adapter.FreeBrain()
response = brain.think("State your name in 5 words or less.")
print(f"\nBarrot's synthesized brain says: {response}\n")
print("SUCCESS: Barrot synthesized and initialized his own brain.")
