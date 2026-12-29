#!/usr/bin/env python3
"""
Simple loader for Barrot Math Discovery Engine
"""

import json
from pathlib import Path
from typing import Dict, Any, Optional

REGISTRY_PATH = Path(".barrot/hf_math_components/barrot_math_registry.json")

def load_registry() -> Dict[str, Any]:
    if not REGISTRY_PATH.exists():
        raise FileNotFoundError(f"Registry not found at {REGISTRY_PATH}")
    return json.loads(REGISTRY_PATH.read_text())

def get_model_info(model_id: str) -> Optional[Dict[str, Any]]:
    registry = load_registry()
    for model in registry.get("models", []):
        if model["id"] == model_id:
            return model
    return None

def list_available_models():
    registry = load_registry()
    return [m["id"] for m in registry.get("models", [])]

def get_component_path(model_id: str, filename: str) -> Optional[Path]:
    info = get_model_info(model_id)
    if not info:
        return None
    path = Path(info["local_path"]) / filename
    return path if path.exists() else None

def load_config(model_id: str) -> Optional[Dict]:
    path = get_component_path(model_id, "config.json")
    if path:
        return json.loads(path.read_text())
    return None

def load_generation_config(model_id: str) -> Optional[Dict]:
    path = get_component_path(model_id, "generation_config.json")
    if path:
        return json.loads(path.read_text())
    return None

def print_summary():
    registry = load_registry()
    print("Available Math Models for Barrot:\n")
    for m in sorted(registry["models"], key=lambda x: x.get("priority", 99)):
        print(f"{m['priority']}. {m['id']}")
        print(f"   Path: {m['local_path']}")
        print(f"   Strengths: {', '.join(m.get('strengths', []))}")
        print()

if __name__ == "__main__":
    print_summary()
