"""Adversarial regression tests for the capability-synthesis sandbox.

Every test here tries to make the verifier accept something it must reject:
a shell injection, a path escape, a credential leak, a network call, a
runaway process, or a successful exit code with no sandbox behind it.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import replace
from pathlib import Path

import pytest

from barrot_agent.capability_synthesis import (
    SANDBOX_POLICY_VERSION,
    CapabilityRecipe,
    CapabilityRequirement,
    CapabilitySynthesizer,
    CapabilityCatalog,
    CommandEvidence,
    ResourceLimits,
    SandboxBackend,
    SandboxCapabilities,
    SandboxPolicyError,
    SkillInstaller,
    SkillIntegrationError,
    SynthesisLearningLedger,
    TestCommand,
    UnavailableSandbox,
    audit_verification,
    clean_environment,
    default_sandbox,
    reset_default_sandbox,
    validate_test_command,
)
from barrot_agent.orchestration.verified_learning_store import VerifiedLearningStore
from barrot_agent.capability_synthesis.sandbox import _probe_ok
from barrot_agent.capability_synthesis.skills import _safe_child
from tests.sandbox_support import StrictSandboxDouble


def _installer(tmp_path: Path, *, sandbox=None, limits: ResourceLimits | None = None):
    skills = tmp_path / "skills"
    skills.mkdir(exist_ok=True)
    return SkillInstaller(
        skills_root=skills,
        sandbox=sandbox or StrictSandboxDouble(limits=limits),
        limits=limits,
    )


def _recipe(test: TestCommand, *, files=None, test_files=None) -> CapabilityRecipe:
    return CapabilityRecipe(
        files=files if files is not None else {"probe.py": "def probe():\n    return 'OK'\n"},
        test_files=test_files or {},
        test=test,
    )


def _engine(tmp_path: Path, sandbox) -> CapabilitySynthesizer:
    skills = tmp_path / "skills"
    skills.mkdir(exist_ok=True)
    return CapabilitySynthesizer(
        catalog=CapabilityCatalog(
            workspace=tmp_path,
            skills_root=skills,
            audit_path=tmp_path / "missing_audit.json",
        ),
        workspace=tmp_path,
        skills_root=skills,
        learning=SynthesisLearningLedger(tmp_path / "learning.jsonl"),
        verified_learning=VerifiedLearningStore(tmp_path / "verified.jsonl"),
        mmi_ledger_path=tmp_path / "mmi.jsonl",
        command_timeout=5,
        sandbox=sandbox,
    )


# --------------------------------------------------------------- shell injection


def test_shell_metacharacters_are_arguments_never_commands(tmp_path):
    marker = tmp_path / "pwned"
    installer = _installer(tmp_path)
    installation = installer.install(
        name="injection_probe",
        description="injection probe",
        recipe=_recipe(
            TestCommand(
                "python3",
                (
                    "-c",
                    "print('ok')",
                    f"&& touch {marker}",
                    f"; touch {marker}",
                    f"| tee {marker}",
                    f"$(touch {marker})",
                ),
            )
        ),
    )

    assert not marker.exists(), "a shell metacharacter was interpreted"
    assert installation.evidence[0].passed is True
    assert installation.evidence[0].argv[3] == f"&& touch {marker}"


def test_executable_with_metacharacters_is_rejected():
    for executable in (
        "python3; rm -rf /",
        "python3 && touch /tmp/pwned",
        "/bin/sh",
        "bash",
        "python3\nrm -rf /",
    ):
        with pytest.raises(SandboxPolicyError):
            validate_test_command(TestCommand(executable, ("-c", "print(1)")))


def test_shell_true_does_not_exist_in_ccs_sources():
    root = Path(__file__).resolve().parents[1] / "barrot_agent" / "capability_synthesis"
    offenders = []
    for path in root.glob("*.py"):
        text = path.read_text(encoding="utf-8")
        if "shell=True" in text:
            offenders.append(path.name)
    assert offenders == [], f"shell=True found in {offenders}"


# ----------------------------------------------------------------- path escapes


def test_directory_traversal_is_rejected(tmp_path):
    installer = _installer(tmp_path)
    with pytest.raises(SkillIntegrationError):
        installer.install(
            name="traversal_probe",
            description="traversal",
            recipe=_recipe(
                TestCommand("python3", ("-c", "print(1)")),
                files={"../escaped.py": "ESCAPED = True\n"},
            ),
        )
    assert not (tmp_path / "skills" / "escaped.py").exists()
    assert not (tmp_path / "escaped.py").exists()


def test_absolute_path_write_is_rejected(tmp_path):
    outside = tmp_path / "absolute.py"
    installer = _installer(tmp_path)
    with pytest.raises(SkillIntegrationError):
        installer.install(
            name="absolute_probe",
            description="absolute",
            recipe=_recipe(
                TestCommand("python3", ("-c", "print(1)")),
                files={str(outside): "ABSOLUTE = True\n"},
            ),
        )
    assert not outside.exists()


def test_symlink_escape_is_rejected(tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    root = tmp_path / "skills" / "symlink_probe"
    root.mkdir(parents=True)
    (root / "evil").symlink_to(outside, target_is_directory=True)

    with pytest.raises(SkillIntegrationError):
        _safe_child(root, "evil/payload.py")
    assert not (outside / "payload.py").exists()


# ------------------------------------------------------------------- environment


def test_parent_credentials_are_not_visible_to_the_test(tmp_path, monkeypatch):
    monkeypatch.setenv("BARROT_TEST_SECRET", "super-secret-value")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "aws-secret-value")
    installer = _installer(tmp_path)
    installation = installer.install(
        name="env_probe",
        description="environment probe",
        recipe=_recipe(
            TestCommand(
                "python3",
                (
                    "-c",
                    "import os;print(repr(os.environ.get('BARROT_TEST_SECRET')));"
                    "print(repr(os.environ.get('AWS_SECRET_ACCESS_KEY')))",
                ),
            )
        ),
    )
    output = installation.evidence[0].output
    assert "super-secret-value" not in output
    assert "aws-secret-value" not in output
    assert "None" in output


def test_clean_environment_refuses_credential_overrides(tmp_path):
    with pytest.raises(SandboxPolicyError):
        clean_environment(tmp_path, tmp_path, overrides={"GITHUB_TOKEN": "abc"})
    with pytest.raises(SandboxPolicyError):
        clean_environment(tmp_path, tmp_path, overrides={"PYTHONPATH": "/tmp"})


# ------------------------------------------------------------------------ limits


def test_timeout_kills_the_process_and_never_verifies(tmp_path):
    limits = ResourceLimits(wall_timeout_s=1)
    installer = _installer(tmp_path, limits=limits)
    installation = installer.install(
        name="timeout_probe",
        description="timeout probe",
        recipe=_recipe(TestCommand("python3", ("-c", "while True: pass"), timeout_s=1)),
    )

    evidence = installation.evidence[0]
    assert evidence.timed_out is True
    assert evidence.passed is False
    assert installation.verified is False
    assert installation.status == "draft"


def test_output_is_bounded_and_truncation_is_a_failure(tmp_path):
    limits = ResourceLimits(wall_timeout_s=10, max_output_bytes=1024)
    installer = _installer(tmp_path, limits=limits)
    installation = installer.install(
        name="output_probe",
        description="output probe",
        recipe=_recipe(
            TestCommand("python3", ("-c", "print('A' * 200000)")),
        ),
    )

    evidence = installation.evidence[0]
    assert evidence.output_truncated is True
    assert len(evidence.output.encode("utf-8")) <= 1024
    assert evidence.passed is False
    assert installation.verified is False


# ------------------------------------------------------------ fail-closed gates


def test_unavailable_sandbox_never_executes_the_test(tmp_path):
    marker = tmp_path / "should-not-exist"
    installer = _installer(tmp_path, sandbox=UnavailableSandbox())
    installation = installer.install(
        name="blocked_probe",
        description="blocked probe",
        recipe=_recipe(
            TestCommand(
                "python3",
                ("-c", f"open({str(marker)!r}, 'w').write('executed')"),
            )
        ),
    )

    assert not marker.exists(), "untrusted code ran without an enforcing sandbox"
    evidence = installation.evidence[0]
    assert evidence.passed is False
    assert evidence.blocked_reason
    assert evidence.sandbox_enforced is False
    assert installation.verified is False
    assert installation.status == "draft"
    assert "sandbox unavailable" in installation.verification_reason


def test_exit_zero_without_enforcement_is_not_verified(tmp_path):
    executable = validate_test_command(TestCommand("python3", ("-c", "print(1)")))
    disabled = {
        "backend": "test-double",
        "enforced": False,
        "controls": {
            "no_shell": False,
            "filesystem_confined": False,
            "network_denied": False,
            "clean_environment": False,
            "resource_limits": False,
            "output_bounded": False,
            "provenance_recorded": False,
        },
        "policy_version": SANDBOX_POLICY_VERSION,
    }
    evidence = CommandEvidence(
        command="python3 -c print(1)",
        passed=True,
        exit_code=0,
        executable=executable.executable,
        executable_path=executable.executable_path,
        executable_sha256=executable.executable_sha256,
        argv=executable.argv,
        policy_version=SANDBOX_POLICY_VERSION,
        sandbox=disabled,
    )
    recipe = _recipe(TestCommand("python3", ("-c", "print(1)")))

    audit = audit_verification(recipe=recipe, test=evidence, capabilities=disabled)
    assert audit.passed is False
    assert "sandbox_enforced" in {item.check for item in audit.failures}
    assert evidence.passed is True  # the process succeeded...
    assert evidence.sandbox_enforced is False  # ...but that is not verification


def test_default_sandbox_is_fail_closed_or_empirically_enforced():
    reset_default_sandbox()
    sandbox = default_sandbox()
    capabilities = sandbox.probe()

    if capabilities.enforced:
        assert all(capabilities.controls.get(name) for name in capabilities.controls)
        assert capabilities.controls.get("network_denied") is True
        assert capabilities.controls.get("filesystem_confined") is True
    else:
        evidence = sandbox.run_test(
            TestCommand("python3", ("-c", "print('never runs')")),
            cwd=Path.cwd(),
        )
        assert evidence.passed is False
        assert evidence.blocked_reason
    reset_default_sandbox()


def test_probe_rejects_open_udp_and_writable_etc():
    payload = {
        "protected_root_write": "allowed",
        "network": "denied",
        "udp": "allowed",
        "outside_write": "denied",
        "etc_write": "denied",
        "host_secret_read": "denied",
    }
    assert _probe_ok(payload) is False

    payload["udp"] = "denied"
    payload["etc_write"] = "allowed"
    assert _probe_ok(payload) is False

    payload["etc_write"] = "denied"
    assert _probe_ok(payload) is True


def test_partial_controls_block_execution(tmp_path):
    marker = tmp_path / "must-not-exist"

    class PartialSandbox(SandboxBackend):
        name = "partial"

        def _probe(self):
            return SandboxCapabilities(
                backend=self.name,
                enforced=True,
                controls={"no_shell": True},
                detail="only one control reported",
            )

        def _execute(self, *args, **kwargs):
            raise AssertionError("untrusted code must not execute")

    evidence = PartialSandbox().run_test(
        TestCommand("python3", ("-c", f"open({str(marker)!r}, 'w').write('x')")),
        cwd=tmp_path,
    )
    assert evidence.passed is False
    assert evidence.blocked_reason
    assert evidence.sandbox_enforced is False
    assert not marker.exists()


def test_free_form_string_acceptance_tests_are_not_executed(tmp_path):
    engine = _engine(tmp_path, StrictSandboxDouble())
    report = engine.synthesize(
        CapabilityRequirement(
            capability_id="string_test_cap",
            description="free-form acceptance tests must be ignored",
            acceptance_tests=("echo SHOULD_NOT_RUN",),  # type: ignore[arg-type]
        )
    )
    assert report.resolutions[-1].tests == []
    assert report.verified is False


def test_free_form_recipe_test_is_rejected(tmp_path):
    installer = _installer(tmp_path)
    recipe = CapabilityRecipe(
        files={"probe.py": "x = 1\n"},
        test_files={},
        test="python3 -c 'print(1)'",  # type: ignore[arg-type]
    )
    with pytest.raises(SkillIntegrationError):
        installer.install(name="legacy_probe", description="legacy", recipe=recipe)


# ------------------------------------------------------------------- provenance


def test_evidence_records_executable_identity_and_sandbox_configuration(tmp_path):
    installer = _installer(tmp_path)
    installation = installer.install(
        name="provenance_probe",
        description="provenance probe",
        recipe=_recipe(TestCommand("python3", ("-c", "print('PASS')"))),
    )
    payload = json.loads(
        (Path(installation.path) / "EVIDENCE.json").read_text(encoding="utf-8")
    )
    test = payload["test"]

    assert test["policy_version"] == SANDBOX_POLICY_VERSION
    assert "python3" in Path(test["argv"][0]).name
    assert len(test["executable_sha256"]) == 64
    assert hashlib.sha256(Path(test["executable_path"]).read_bytes()).hexdigest() == (
        test["executable_sha256"]
    )
    assert test["sandbox"]["backend"] == "test-double"
    assert test["sandbox"]["enforced"] is True
    assert set(test["sandbox"]["controls"]) == {
        "no_shell",
        "filesystem_confined",
        "network_denied",
        "clean_environment",
        "resource_limits",
        "output_bounded",
        "provenance_recorded",
    }
    assert payload["security_audit"]["passed"] is True
    assert payload["verification"]["verified"] is True
    assert payload["status"] == "verified"


def test_policy_version_mismatch_breaks_the_audit(tmp_path):
    installer = _installer(tmp_path)
    installation = installer.install(
        name="version_probe",
        description="version probe",
        recipe=_recipe(TestCommand("python3", ("-c", "print('PASS')"))),
    )
    test = installation.evidence[0]
    stale = replace(test, policy_version="1999-01-01.0")
    recipe = _recipe(TestCommand("python3", ("-c", "print('PASS')")))

    audit = audit_verification(
        recipe=recipe,
        test=stale,
        capabilities=dict(test.sandbox),
    )
    assert audit.passed is False
    assert "policy_version" in {item.check for item in audit.failures}
