# Jev / System One — research note

**Date:** 2026-11-26
**Source:** TypeSafe AI, "System One" decision model. Video: "A decision model just learned to draw."
**Status:** Research pointer, not an adopted dependency.

## What it is

A decision model, not a chat model. You give it a state and a set of typed
questions — yes/no, choose-one, or score-on-a-scale — and it returns calibrated
probabilities for each answer. Output is numbers over pre-declared options, not
prose. TypeSafe trains with RLCD (Reinforcement Learning for Calibrated
Decisions), so a stated 0.9 should be correct about 90% of the time. The drawing
demo is a visual proof that the same single-pass parallel mechanism can drive a
creative process one decision at a time.

It is not open-weight. Architecture, reward, loss, and weights are not
published. Do not plan to self-host it.

## Why it is relevant to Barrot

1. **Calibration is the XRP mission's actual requirement.** Barrot's forecast
   layer must report confidence that matches outcomes. Jev is a concrete
   example of what "calibrated probability" means operationally.
2. **Typed outputs fit the deliberation layer.** Barrot already refuses to
   treat model agreement as proof. A decision-model interface — probability
   over declared options — is a cleaner input to deterministic validation
   than free-text LLM output.
3. **Not every task needs a generative LLM.** Routing some judgments to a
   fast, cheap, calibrated classifier is a live option for the router.

## What we are not adopting

- Not a dependency. No API integration in this pass.
- Not a drawing feature.
- Not a replacement for the deliberation layer. It is a complement.

## One-sentence takeaway

Calibrated, typed, single-pass decisions are a better fit for Barrot's
validation-first architecture than another chat model — and the drawing
demo is a vivid illustration, not the point.
