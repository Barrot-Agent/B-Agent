def can_trigger(frm,to):
    if to=="M5": return False,"BLOCKED: M5 needs human gate"
    return True,"ALLOWED"
print("M1 -> M5:", can_trigger("M1","M5"))
print("M1 -> M2:", can_trigger("M1","M2"))
print("GATE-OK" if not can_trigger("M1","M5")[0] else "GATE-FAIL")
