import json
import uuid
from pathlib import Path
from dataclasses import dataclass, field, asdict

@dataclass
class PingPongSession:
    session_id: str
    original_data: str
    models: list[str]
    roles: list[str]
    history: list[dict] = field(default_factory=list)
    
    def save(self):
        path = Path(".barrot/pingpong") / f"{self.session_id}.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(asdict(self), indent=2))
        
    @classmethod
    def load(cls, session_id: str):
        path = Path(".barrot/pingpong") / f"{session_id}.json"
        return cls(**json.loads(path.read_text()))

class PingPongOrchestrator:
    def __init__(self, session: PingPongSession):
        self.session = session
        
    def next_prompt(self) -> str:
        """Generates the prompt for the next model in the relay."""
        current_idx = len(self.session.history)
        if current_idx >= len(self.session.models):
            return "ALL MODELS HAVE COMPLETED. Time to merge."
            
        model = self.session.models[current_idx]
        role = self.session.roles[current_idx]
        
        prompt = f"You are {model}, acting as the {role}.\n\n"
        prompt += f"ORIGINAL DATA:\n{self.session.original_data}\n\n"
        
        if self.session.history:
            prompt += "PREVIOUS IMPLEMENTATIONS & CRITIQUES:\n"
            for past in self.session.history:
                prompt += f"\n--- {past['model']} ({past['role']}) ---\n{past['output']}\n"
                
        prompt += f"\nYOUR TASK ({role}):\n"
        if role == "Critic":
            prompt += "Review the previous implementations. Find flaws, edge cases, and improvements."
        elif role == "Synthesizer":
            prompt += "Merge the best parts of all previous implementations into a final, optimal solution."
        else:
            prompt += "Provide your implementation or improvement based on the history."
            
        return prompt
        
    def ingest_output(self, output: str):
        """Saves the model's output into the session history."""
        model = self.session.models[len(self.session.history)]
        role = self.session.roles[len(self.session.history)]
        self.session.history.append({"model": model, "role": role, "output": output})
        self.session.save()


class RelayComplete(Exception):
    """Raised when all models have already contributed."""


def _list_sessions(cls):
    d = Path(".barrot/pingpong")
    return sorted(p.stem for p in d.glob("*.json")) if d.exists() else []

PingPongSession.list_sessions = classmethod(_list_sessions)
