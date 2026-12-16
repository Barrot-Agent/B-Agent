# BARROT-V3-5M-INIT-001 Rev 0.5 - Three Missions + Two Gated Layers
# HEAD: 550a647 - IMPLEMENTED, TESTED, COMMITTED, PUSHED
REGISTRY = [
  {"id":"M1","kind":"mission","objective":"XRP/XRPL intelligence + calibrated forecasting","status":"ACTIVE"},
  {"id":"M2","kind":"mission","objective":"Audio production + audio-tech engineering","status":"ACTIVE"},
  {"id":"M3","kind":"mission","objective":"Continuity, memory, provenance, B-ACES, MMI","status":"ACTIVE"},
  {"id":"M4","kind":"gated_layer","objective":"Multi-model routing, handoffs, disagreement, synthesis - manual user control","status":"GATED","gate":"G4"},
  {"id":"M5","kind":"gated_layer","objective":"Lawful, rights-clear value capture, only when authorized","status":"GATED","gate":"G5"},
]
def m1_can_trigger_m5(): return False
MMI_STAGES = ["RECEIVED","PROVENANCE_CAPTURED","DECOMPOSED","REPRESENTATIONS_ASSESSED","EVIDENCE_NORMALIZED","CORROBORATION","GAP_ANALYSIS","RECONCILIATION","LEARNING_EXTRACTED","CAPABILITY_ANALYZED","ACQUISITION_TARGETS_GENERATED","VERIFICATION","MMI_COMPLETE"]
