#!/usr/bin/env python3
"""
Barrot → Hugging Face Math Component Puller
"""

from __future__ import annotations
import json
import os
from dataclasses import dataclass, asdict
from pathlib import Path
from typing import List, Optional, Dict, Any

try:
    from huggingface_hub import HfApi, hf_hub_download, list_repo_files
except ImportError:
    print("Please run: pip install huggingface_hub")
    raise

CACHE_DIR = Path(os.environ.get("BARROT_HF_CACHE", ".barrot/hf_math_components"))
CACHE_DIR.mkdir(parents=True, exist_ok=True)

MATH_QUERIES = [
    "math reasoning",
    "mathematical reasoning",
    "theorem proving",
    "OpenMath",
    "DeepSeekMath",
    "Qwen math",
    "Phi reasoning",
]

@dataclass
class ModelCandidate:
    repo_id: str
    downloads: int
    likes: int
    tags: List[str]
    pipeline_tag: Optional[str]
    impact_score: float
    converge_score: float
    total_score: float
    components_available: List[str]
    notes: str = ""

    def to_dict(self):
        return asdict(self)

class BarrotHFMathPuller:
    def __init__(self, token: Optional[str] = None):
        self.api = HfApi(token=token)
        self.token = token

    def _compute_scores(self, model):
        downloads = getattr(model, "downloads", 0) or 0
        likes = getattr(model, "likes", 0) or 0
        tags = set(getattr(model, "tags", []) or [])

        impact = (downloads ** 0.5) * 0.01 + likes * 2.0

        converge = 0.0
        if any(t in tags for t in ["math", "reasoning", "theorem-proving"]):
            converge += 40
        if "text-generation" in tags or getattr(model, "pipeline_tag", None) == "text-generation":
            converge += 15
        if any(lic in tags for lic in ["license:apache-2.0", "license:mit"]):
            converge += 15
        if "safetensors" in tags:
            converge += 10
        if "peft" in tags or "lora" in tags:
            converge += 10

        return impact, converge

    def discover(self, max_results=40, min_likes=20, search_extra=None):
        candidates = {}
        queries = MATH_QUERIES[:]
        if search_extra:
            queries.insert(0, search_extra)

        for query in queries:
            try:
                models = self.api.list_models(
                    search=query,
                    sort="likes",
                    direction=-1,
                    limit=20,
                    full=True,
                )
                for m in models:
                    if (getattr(m, "likes", 0) or 0) < min_likes:
                        continue
                    if m.id in candidates:
                        continue

                    impact, converge = self._compute_scores(m)
                    total = impact * 0.4 + converge * 0.6
                    components = self._list_useful_components(m.id)

                    candidates[m.id] = ModelCandidate(
                        repo_id=m.id,
                        downloads=getattr(m, "downloads", 0) or 0,
                        likes=getattr(m, "likes", 0) or 0,
                        tags=list(getattr(m, "tags", []) or []),
                        pipeline_tag=getattr(m, "pipeline_tag", None),
                        impact_score=round(impact, 2),
                        converge_score=round(converge, 2),
                        total_score=round(total, 2),
                        components_available=components,
                    )
            except Exception as e:
                print(f"[warn] query '{query}' failed: {e}")

        ranked = sorted(candidates.values(), key=lambda c: c.total_score, reverse=True)
        return ranked[:max_results]

    def _list_useful_components(self, repo_id):
        useful = []
        try:
            files = list_repo_files(repo_id, repo_type="model", token=self.token)
            interesting = [
                "config.json", "generation_config.json", "tokenizer.json",
                "tokenizer_config.json", "special_tokens_map.json",
                "adapter_config.json", "adapter_model.safetensors", "README.md"
            ]
            for f in files:
                if any(name in f for name in interesting) or "adapter" in f.lower() or "lora" in f.lower():
                    useful.append(f)
        except Exception:
            pass
        return sorted(set(useful))

    def pull_components(self, repo_id, target_dir=None):
        target_dir = target_dir or (CACHE_DIR / repo_id.replace("/", "__"))
        target_dir.mkdir(parents=True, exist_ok=True)

        components = self._list_useful_components(repo_id)
        priority = [
            "config.json", "generation_config.json", "tokenizer_config.json",
            "tokenizer.json", "special_tokens_map.json", "adapter_config.json", "README.md"
        ]
        to_fetch = list(dict.fromkeys(priority + components))

        pulled = []
        for filename in to_fetch:
            try:
                hf_hub_download(
                    repo_id=repo_id,
                    filename=filename,
                    local_dir=str(target_dir),
                    token=self.token,
                )
                pulled.append(filename)
            except Exception:
                continue

        manifest = {
            "repo_id": repo_id,
            "pulled_components": sorted(set(pulled)),
            "local_path": str(target_dir),
        }
        (target_dir / "barrot_manifest.json").write_text(json.dumps(manifest, indent=2))
        return target_dir

    def save_catalog(self, candidates, path=None):
        path = path or (CACHE_DIR / "math_discovery_catalog.json")
        path.parent.mkdir(parents=True, exist_ok=True)
        data = [c.to_dict() for c in candidates]
        path.write_text(json.dumps(data, indent=2))
        return path

if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("--discover", action="store_true")
    parser.add_argument("--pull", type=str)
    parser.add_argument("--max", type=int, default=25)
    parser.add_argument("--min-likes", type=int, default=30)
    parser.add_argument("--query", type=str, default=None)
    parser.add_argument("--token", type=str, default=None)
    args = parser.parse_args()

    token = args.token or os.getenv("HF_TOKEN")
    puller = BarrotHFMathPuller(token=token)

    if args.discover:
        print("Discovering high-impact math-convergeable models...")
        candidates = puller.discover(
            max_results=args.max,
            min_likes=args.min_likes,
            search_extra=args.query,
        )
        catalog_path = puller.save_catalog(candidates)
        print(f"\nTop candidates (saved to {catalog_path}):\n")
        for i, c in enumerate(candidates[:15], 1):
            print(f"{i:2d}. {c.repo_id}")
            print(f"    Score: {c.total_score:.1f}  |  Likes: {c.likes}  |  Downloads: {c.downloads}")
            comps = ", ".join(c.components_available[:5])
            if len(c.components_available) > 5:
                comps += "..."
            print(f"    Components: {comps}")
            print()

    if args.pull:
        print(f"Pulling components for {args.pull}...")
        local_path = puller.pull_components(args.pull)
        print(f"Done → {local_path}")
