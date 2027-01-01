import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from barrot_agent.analysis.math_corpus_parser import load_math_nodes
from barrot_agent.analysis.math_pattern_miner import mine_patterns
from barrot_agent.analysis.math_hypothesis_formalizer import HypothesisFormalizer

def main():
    nodes = load_math_nodes('data/math_corpus_converged.json')
    links = mine_patterns(nodes)
    form = HypothesisFormalizer()
    
    if not links:
        print("No structural links found.")
        return
        
    for link in links:
        node_a = next(n for n in nodes if n.node_id == link['source_a'])
        node_b = next(n for n in nodes if n.node_id == link['source_b'])
        
        hyp = form.formalize(link, node_a, node_b)
        print(f"=== HYPOTHESIS {hyp['hypothesis_id']} ===")
        print(f"Lean Skeleton: {hyp['lean_skeleton']}")
        print(f"Python Test:   {hyp['python_assertion']}")
        print(f"Status:        {hyp['status']}\n")

if __name__ == "__main__":
    main()
