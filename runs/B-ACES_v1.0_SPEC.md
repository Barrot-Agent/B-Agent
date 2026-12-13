# BARROT ADAPTIVE CAPABILITY ENGINEERING SYSTEM (B-ACES)
## Permanent V3 Architectural Requirement

**Version:** 1.0  
**Source status:** PROPOSED FOR INTEGRATION  
**Priority:** HIGH  
**Parent system:** BARROT V3  
**Core subsystem:** BARROT SKILL FACTORY  
**Mission:** Continuous, evidence-based capability discovery, development, evaluation, improvement, and orchestration.

## Source provenance and authority

- Original source: BARROT ADAPTIVE CAPABILITY ENGINEERING SYSTEM (B-ACES) — Permanent V3 Architectural Requirement.pdf
- SHA-256: a61e1a7895b868086d6d6c48f69149c34da4051b0f20cb53839eb5d13ad036ec
- Length: 8 pages.
- Recovered and transcribed: 2026-12-02. Page breaks were removed for readability; the section wording and acceptance criteria below preserve the source.
- Owner direction: integration and implementation were authorized on 2026-12-02. This does not mean the complete B-ACES acceptance criteria have been met.

---

## 1. MISSION

Implement a persistent adaptive capability engineering system that enables Barrot to:

1. Identify repetitive work and operational bottlenecks.
2. Discover missing capabilities.
3. Convert repeatable tasks into reusable Agent Skills.
4. Discover existing tools, repositories, models, and methods that can improve those skills.
5. Design and test new capabilities.
6. Learn from corrections, failures, and successful outcomes.
7. Detect overlapping, redundant, conflicting, and superseded skills.
8. Improve existing capabilities without degrading working functionality.
9. Maintain a persistent, measurable capability-development roadmap.

Barrot must improve through demonstrated performance, not merely generate additional tools or instructions.

## 2. ORIGINAL SKILL FACTORY METHODOLOGY

Preserve the following eight-stage workflow:

1. **WORK AUDIT**
   - Identify tasks the user repeatedly performs.
   - Examine actual workflows and tool usage.
   - Focus on recurring real-world work rather than theory.

2. **CORRECTION LOG**
   - Record instructions the user repeatedly has to provide.
   - Identify recurring errors and manual corrections.
   - Preserve user-defined tone, voice, rules, and preferences.

3. **SKILL MAP**
   - Identify the five capabilities with the greatest potential time savings.
   - Evaluate dependencies, frequency, complexity, and operational value.

4. **SKILL DESIGN**

   Create individual skills with:
   - Unique name.
   - Precise activation description.
   - Step-by-step instructions.
   - Decision rules.
   - User requirements.
   - Two positive examples.
   - One negative example.
   - Failure handling.
   - Required tools and dependencies.

5. **TRIGGER CHECK**
   - Test whether each skill activates on the correct requests.
   - Identify false activations and missed activations.
   - Define explicit conditions under which the skill must NOT activate.

6. **TEST RUN**
   - Test every skill against at least one real case.
   - Compare the skill's output with the manual result.
   - Correct the skill rather than disguising an unsuccessful test.

7. **LEARNING LOOP**
   - Identify the responsible skill after every correction.
   - Propose improvements as diffs.
   - Preserve previous versions.
   - Require authorization before production changes.

8. **LIBRARY PLAN**
   - Rank future skills by expected weekly hours saved.
   - Start with small, testable capabilities.
   - Expand after successful validation.

## 3. BARROT SKILL ARCHITECTURE

Each skill must be independently identifiable, versioned, testable, and reusable.

Recommended structure:

```
barrot_agent/
  skills/
    skill-name/
      SKILL.md
      CHANGELOG.md
      tests/
      examples/
      references/
      metadata.json
```

Adapt this structure to the existing repository conventions.

Do not create duplicate skill systems if equivalent infrastructure already exists.

Each SKILL.md must contain:
- Name and description.
- Activation conditions.
- Exclusion conditions.
- Required inputs.
- Execution procedure.
- Decision rules.
- Expected outputs.
- Failure and recovery behavior.
- Tool dependencies.
- Security requirements.
- Test references.

Keep skills modular. One skill should have one clearly defined primary responsibility.

## 4. CAPABILITY DISCOVERY ENGINE

Continuously identify:
- Missing capabilities.
- Repetitive manual operations.
- Unnecessary workflow complexity.
- Tool and provider limitations.
- Failed or incomplete operations.
- Opportunities for automation.
- Opportunities to improve reasoning.
- Opportunities to improve research and verification.
- Existing skills that can be upgraded or consolidated.

Before creating anything new:

1. Search the existing skill library.
2. Inspect relevant agents and tools.
3. Search existing repository implementations.
4. Identify compatible external projects and methods.
5. Compare alternatives.
6. Determine whether extending an existing capability is superior to creating a new one.

Do not create duplicate functionality without documented justification.

## 5. ADAPTIVE LEARNING ENGINE

Every correction and execution outcome should become a potential learning event.

Record:
- Original task.
- Expected result.
- Actual result.
- Error or discrepancy.
- Root cause.
- Responsible skill or component.
- Proposed correction.
- Test methodology.
- Test result.
- Approval status.
- Version history.

Distinguish:
- User corrections.
- Verified technical failures.
- Environmental failures.
- Model reasoning failures.
- Missing information.
- Conflicting source information.

Never convert an unsupported assumption into permanent knowledge.

## 6. CROSS-AGENT SKILL ORCHESTRATION

Allow specialized agents to:
- Discover relevant skills.
- Request skills from the library.
- Share validated procedures.
- Delegate subtasks.
- Exchange structured outputs.
- Report failures.
- Recommend improvements.

Maintain clear ownership and responsibility for each operation.

Detect conflicting instructions and incompatible assumptions before execution.

Prevent duplicated work and uncontrolled agent loops.

## 7. MASSIVE MICRO INGESTION INTEGRATION

Integrate B-ACES with Barrot's canonical MMI methodology.

For every relevant source:
- Preserve source identity and provenance.
- Map the complete parsable information hierarchy.
- Trace relationships across applicable component depths.
- Identify independent corroborating sources.
- Preserve contradictions.
- Identify missing evidence.
- Track unresolved questions.
- Connect findings to relevant skills and agents.
- Record subsequent validation and implementation results.

Distinguish original source material, independently corroborated evidence, model inference, and unverified hypotheses.

## 8. PREDICTION ENGINE APPLICATION

Apply capability engineering to Barrot's primary XRP intelligence mission.

Develop and improve specialized skills for:
- XRP market-data ingestion.
- XRPL transaction and network analysis.
- Exchange liquidity and order-book analysis.
- Institutional and ETF flow monitoring.
- Derivatives, funding, and open-interest analysis.
- On-chain supply and distribution analysis.
- Flare and FXRP ecosystem monitoring.
- Macroeconomic research.
- Market-regime detection.
- Sentiment and news analysis.
- Forecast generation.
- Forecast confidence calibration.
- Historical backtesting.
- Walk-forward validation.
- Prediction failure analysis.
- Model drift detection.

Evaluate every proposed forecasting improvement against established baselines.

Prevent:
- Look-ahead bias.
- Data leakage.
- Survivorship bias.
- Unverified source reuse.
- False confidence.
- Cherry-picked historical results.
- Confusion between correlation and causation.

A new model or skill must demonstrate measurable improvement before production promotion.

## 9. PERFORMANCE MEASUREMENT

For every recommended skill, record:
- Task it replaces.
- Frequency of use.
- Estimated hours saved per week.
- Actual hours saved where measurable.
- Expected failure modes.
- Dependencies.
- Testing procedure.
- Conditions under which it should not activate.
- Potential overlap with other skills.
- Measured success rate.

For prediction-related skills, additionally measure:
- Forecast accuracy.
- Calibration.
- Performance by time horizon.
- Performance by market regime.
- Out-of-sample results.
- Baseline improvement.
- Data quality.
- Reproducibility.

Do not equate increased automation with increased capability.

## 10. SAFETY AND CHANGE CONTROL

Preserve existing Barrot V3 safeguards.

- Never overwrite user work.
- Never discard repository changes.
- Never force-push.
- Never silently change production behavior.
- Never expose credentials.
- Never execute financial transactions without explicit authorization.
- Never publish, send, or submit externally without required authorization.
- Never promote an untested skill to production.
- Preserve previous working versions.
- Maintain auditable change records.

Allow autonomous research, candidate generation, isolated experimentation, and non-destructive testing.

Require approval for consequential production changes and financial execution.

## 11. CONTINUOUS IMPROVEMENT CYCLE

Implement the following persistent loop:

DISCOVER  
-> AUDIT  
-> RESEARCH  
-> CORROBORATE  
-> DESIGN  
-> DEVELOP  
-> TEST  
-> EVALUATE  
-> APPROVAL  
-> INTEGRATE  
-> MONITOR  
-> LEARN  
-> REPEAT

Every cycle must create a persistent record.

Failed experiments must remain discoverable so Barrot does not repeatedly reproduce known failures.

## 12. PERSISTENCE AND RECOVERY

Maintain durable records of:
- Skill inventory.
- Capability dependencies.
- Research findings.
- Corrections.
- Test results.
- Approval decisions.
- Integration history.
- Outstanding development tasks.
- Failed experiments.
- Future improvement priorities.

Checkpoint long-running operations.

On restart, recover the latest verified state and resume unfinished work without repeating completed operations unnecessarily.

## 13. ACCEPTANCE CRITERIA

B-ACES is not considered implemented merely because its prompt or files exist.

Acceptance requires demonstrated evidence that:

1. Barrot can audit actual workflows.
2. Barrot can identify a genuine capability gap.
3. Barrot can search for existing solutions.
4. Barrot can create an isolated candidate skill.
5. Barrot can test activation and exclusion conditions.
6. Barrot can run real task tests.
7. Barrot can identify and propose corrections.
8. Barrot can detect skill overlap.
9. Barrot can preserve version history.
10. Barrot can resume interrupted development.
11. Barrot can integrate approved improvements.
12. Barrot can demonstrate that improvements do not regress existing capabilities.

The system must be tested end-to-end through the actual Barrot runtime.

## 14. IMPLEMENTATION DIRECTIVE

Inspect the current Barrot V3 repository and existing open integration work before implementation.

Treat B-ACES as an integrated architectural capability, not an isolated collection of prompt files.

Consolidate compatible existing work.

Preserve existing infrastructure.

Avoid fragmented or redundant implementations.

Use the existing provider and orchestration architecture.

Maintain compatibility with LunaRoute, Groq, local inference, GitHub integration, and MMI where supported.

Produce an implementation plan, identify dependencies, execute authorized changes, test the complete workflow, and report evidence.

Do not claim implementation or verification based solely on design documents.

---

**END OF B-ACES ARCHITECTURAL REQUIREMENT**
