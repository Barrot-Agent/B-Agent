from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / ".github" / "workflows" / "audio-render-integration.yml"


def test_expensive_audio_render_is_gated_by_latest_commit_audio_changes():
    content = WORKFLOW.read_text(encoding="utf-8")
    assert "detect-audio-change:" in content
    assert 'git diff --name-only "$BASE" "$HEAD"' in content
    assert "barrot_agent/creative/" in content
    assert "needs: detect-audio-change" in content
    assert "if: needs.detect-audio-change.outputs.audio_changed == 'true'" in content


def test_manual_audio_render_dispatch_is_never_skipped_by_change_gate():
    content = WORKFLOW.read_text(encoding="utf-8")
    trigger_section = content.split("permissions:", 1)[0]
    assert "  workflow_dispatch:" in trigger_section
    assert (
        'if [[ "$EVENT_NAME" == "workflow_dispatch" ]]; then\n'
        '            echo "audio_changed=true" >> "$GITHUB_OUTPUT"\n'
        "            exit 0"
    ) in content
