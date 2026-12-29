"""Brief-driven production pipeline: brief -> track, stems, MIDI, QC.

Deterministic and offline. Synthesis reuses `scripts/make_beats.py`; the
arrangement is generated from the brief, not from a model. WAV output is
24-bit stereo PCM written with the standard library `wave` module, so
`soundfile` is not required. No audio leaves this machine.
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import math
import os
import sys
import wave
from pathlib import Path

import numpy as np

from .midi_export import export_midi
from .musical_dna import MusicalEvent, MusicalManifest, MusicalSection
from .production_brief import BriefError, load_brief
from .production_qc import analyze_wav, read_wav
from .production_qc import vocalist_ready_check
from .mix_master import mix_and_master

SR = 44100
BEATS_PER_BAR = 4
BIT_DEPTH = 24
STEM_GAIN = {"drums": 1.00, "bass": 0.90, "keys": 0.60, "lead": 0.60, "fx": 0.40}
STEM_PEAK = 0.5  # each stem is peak-normalised to -6 dBFS before its static gain
SYNTH_KIND = {"bass": "bass", "keys": "pad", "lead": "pluck", "fx": "log"}
DEFAULT_PAN = {"drums": 0.0, "bass": 0.0, "keys": -0.2, "lead": 0.2, "fx": 0.3}
# `synth_mel("bass")` halves the frequency, so the bass root is written an
# octave above the pad root and rendered back down into the F1-F3 region.
OCTAVE = {"bass": 3, "keys": 3, "lead": 4, "fx": 4}
CHORDS = {"minor": (0, 5, 2, 6), "major": (0, 4, 5, 3)}


def _engine():
    """Load the shared synth engine without importing `scripts` as a package."""
    path = Path(__file__).resolve().parents[2] / "scripts" / "make_beats.py"
    spec = importlib.util.spec_from_file_location("barrot_make_beats", path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load synth engine: {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _import_soundfile():
    """Import soundfile, adding the interpreter's lib dir on Termux if needed.

    Termux ships libsndfile in ``$PREFIX/lib`` but a non-Termux login shell does
    not put that directory on the loader path, so ``ctypes.util.find_library``
    returns None even though the library is installed.
    """
    try:
        import soundfile as sf
        return sf
    except OSError:
        libdir = Path(sys.prefix) / "lib"
        if not libdir.is_dir():
            raise
        current = os.environ.get("LD_LIBRARY_PATH", "")
        entries = [entry for entry in current.split(os.pathsep) if entry]
        if str(libdir) not in entries:
            os.environ["LD_LIBRARY_PATH"] = os.pathsep.join(
                [str(libdir), *entries])
        import soundfile as sf
        return sf


def _energy(name: str) -> float:
    key = name.strip().lower()
    if key.startswith(("intro", "outro")):
        return 0.30
    if key.startswith(("hook", "chorus")):
        return 0.85
    if key.startswith(("bridge", "break", "drop")):
        return 0.60
    if key.startswith("verse"):
        return 0.55
    return 0.50


def _sections(brief: dict) -> list[dict]:
    out, start = [], 1
    for section in brief["sections"]:
        out.append({
            "name": section["name"],
            "start_bar": start,
            "bars": section["bars"],
            "energy": _energy(section["name"]),
        })
        start += section["bars"]
    return out


def _ev(instrument: str, role: str, beat: float, duration: float,
        velocity: int, pitch: int) -> dict:
    return {"instrument": instrument, "role": role, "beat": beat,
            "duration": duration, "velocity": velocity, "pitch": pitch}


def _drum_events(sections: list[dict]) -> list[dict]:
    events = []
    for section in sections:
        first = section["start_bar"] - 1
        for bar in range(first, first + section["bars"]):
            base, energy = bar * BEATS_PER_BAR, section["energy"]
            events.append(_ev("kick", "kick", base, 0.5, 112, 36))
            events.append(_ev("snare", "snare", base + 1, 0.5, 104, 38))
            events.append(_ev("snare", "snare", base + 3, 0.5, 104, 38))
            if energy >= 0.5:
                events.append(_ev("kick", "kick", base + 2.5, 0.4, 96, 36))
            if energy >= 0.8 and bar % 2 == 1:
                events.append(_ev("kick", "kick", base + 3.75, 0.25, 86, 36))
            step = 1 if energy >= 0.75 else 2
            for index in range(0, 16, step):
                events.append(_ev("hihat", "hihat", base + index / 4.0, 0.2,
                                  66 if index % 4 else 88, 42))
    return events


def _pitched_events(brief: dict, engine, sections: list[dict], kind: str,
                    rng) -> list[dict]:
    root_name, mode = brief["key"].split()
    scale = engine.MAJOR if mode == "major" else engine.MINOR
    root = engine.midi_of(root_name, OCTAVE[kind])
    progression = CHORDS[mode]
    events = []
    for section in sections:
        first = section["start_bar"] - 1
        for bar in range(first, first + section["bars"]):
            base, energy = bar * BEATS_PER_BAR, section["energy"]
            degree = progression[bar % len(progression)]
            chord = [engine.deg(root, scale, degree + step) for step in (0, 2, 4)]
            if kind == "keys":
                for index, pitch in enumerate(chord):
                    events.append(_ev("keys", "pad", base, 3.9, 66 + index * 3, pitch))
            elif kind == "bass":
                events.append(_ev("bass", "bass", base, 1.6, 104, chord[0]))
                events.append(_ev("bass", "bass", base + 2, 0.9, 96, chord[0]))
                if energy >= 0.8:
                    events.append(_ev("bass", "bass", base + 3.5, 0.4, 88, chord[2]))
            elif kind == "lead" and energy >= 0.5:
                steps = 4 if energy >= 0.8 else 2
                for index in range(steps):
                    pitch = int(rng.choice(chord + [engine.deg(root, scale, degree + 7)]))
                    events.append(_ev("lead", "melody", base + index * (4.0 / steps),
                                      0.45, int(rng.integers(78, 104)), pitch))
            elif kind == "fx" and bar == first:
                events.append(_ev("fx", "texture", base, 1.5, 70,
                                  engine.deg(root, scale, degree + 9)))
    return events


def _pan(kind: str, pitch: int, engine) -> float:
    if kind == "drums":
        return float(engine.PAN.get(pitch, 0.0))
    return DEFAULT_PAN[kind]


# GM percussion note -> kit.json role. Anything absent falls back to the synth,
# so one missing sample degrades one hit instead of the whole drum stem.
_GM_ROLE = {
    35: "kick", 36: "kick", 37: "rim", 38: "snare", 40: "snare",
    39: "clap", 42: "hat_closed", 44: "hat_closed", 46: "hat_open",
    45: "tom", 47: "tom", 48: "tom", 50: "tom", 56: "cowbell",
    54: "maraca", 70: "maraca", 62: "conga_low", 63: "conga_mid",
    64: "conga_hi",
}

_KIT_CACHE: dict[str, np.ndarray] | None = None
_KIT_LOADED = False
_KIT_SOURCE: dict[str, object] = {"status": "not_loaded"}


def _load_drum_kit() -> dict[str, np.ndarray] | None:
    """Load `tracks/kits/pd/kit.json` once; return None when unavailable."""
    global _KIT_CACHE, _KIT_LOADED, _KIT_SOURCE
    if _KIT_LOADED:
        return _KIT_CACHE
    _KIT_LOADED = True
    index_path = Path(__file__).resolve().parents[2] / "tracks" / "kits" / "pd" / "kit.json"
    try:
        sf = _import_soundfile()
        index = json.loads(index_path.read_text(encoding="utf-8"))
        kit: dict[str, np.ndarray] = {}
        sources: dict[str, str] = {}
        rates: dict[str, int] = {}
        for role, name in index.items():
            sample_path = (index_path.parent / name).resolve()
            data, rate = sf.read(str(sample_path), dtype="float32",
                                 always_2d=True)
            mono = data.mean(axis=1)
            if rate != SR:
                import librosa

                mono = librosa.resample(mono, orig_sr=rate, target_sr=SR)
            peak = float(np.max(np.abs(mono))) if mono.size else 0.0
            if peak <= 0.0:
                raise ValueError(f"silent sample: {name}")
            kit[role] = (mono / peak * 0.9).astype(np.float64)
            sources[role] = str(sample_path)
            rates[role] = int(rate)
    except Exception as exc:  # the kit is optional; synth remains the fallback
        print(f"production_pipeline: drum kit unavailable ({exc}); using synth",
              file=sys.stderr)
        _KIT_CACHE = None
        _KIT_SOURCE = {
            "status": "synth_fallback",
            "index": str(index_path),
            "reason": str(exc),
        }
        return None
    _KIT_CACHE = kit
    _KIT_SOURCE = {
        "status": "loaded",
        "index": str(index_path),
        "roles": sorted(kit),
        "sample_count": len(kit),
        "sample_rates": rates,
        "sources": sources,
        "libsndfile_version": getattr(sf, "__libsndfile_version__", "unknown"),
    }
    return kit


def _drum_kit_source() -> dict:
    """Return a copy of the last drum-kit load report."""
    return dict(_KIT_SOURCE)


def _gm_to_role(gm: int) -> str | None:
    """Map a GM percussion note to a kit.json role, or None if unmapped."""
    return _GM_ROLE.get(int(gm))


def _render(kind: str, events: list[dict], frames: int, bpm: float, engine) -> np.ndarray:
    buffer = np.zeros((frames, 2), dtype=np.float64)
    seconds_per_beat = 60.0 / bpm
    rng = np.random.default_rng(0)
    kit = _load_drum_kit() if kind == "drums" else None
    for event in events:
        seconds = event["duration"] * seconds_per_beat
        if kind == "drums":
            role = _gm_to_role(event["pitch"])
            sample = kit.get(role) if kit else None
            if sample is not None:
                # Kit one-shots are already peak-normalised; full decay is kept.
                signal = sample * (event["velocity"] / 127.0)
            else:
                signal = engine.synth_drum(event["pitch"], event["velocity"], seconds, rng=rng)
                # The raw synth can peak above full scale; normalise each hit and
                # re-apply velocity so the kit has consistent gain staging.
                signal = signal / max(1e-9, float(np.max(np.abs(signal))))
                signal = signal * (event["velocity"] / 127.0)
        else:
            signal = engine.synth_mel(event["pitch"], event["velocity"], seconds, SYNTH_KIND[kind])
        start = int(round(event["beat"] * seconds_per_beat * SR))
        if start >= frames or start < 0:
            continue
        end = min(frames, start + len(signal))
        if end <= start:
            continue
        angle = (_pan(kind, event["pitch"], engine) + 1.0) * math.pi / 4.0
        buffer[start:end, 0] += signal[: end - start] * math.cos(angle)
        buffer[start:end, 1] += signal[: end - start] * math.sin(angle)
    return buffer


def _render_sampled(
    kind: str,
    events: list[dict],
    frames: int,
    bpm: float,
    engine,
    sample: str | dict[str, str],
    sample_root_note: int | None = None,
) -> np.ndarray:
    """Render one-shot WAV samples on the generated event grid.

    Drum maps select kick/snare/hihat files by event role. A single path is a
    backward-compatible default sample. Pitched samples can be transposed from
    an explicitly declared MIDI root note using deterministic linear resampling;
    this is a lightweight preview method, not a phase-vocoder or studio-grade
    time-stretcher.
    """
    buffer = np.zeros((frames, 2), dtype=np.float64)
    seconds_per_beat = 60.0 / bpm
    raw_cache: dict[str, tuple[np.ndarray, int]] = {}
    prepared_cache: dict[tuple[str, int | None, int], np.ndarray] = {}

    for event in events:
        path = sample.get(event["instrument"]) if isinstance(sample, dict) else sample
        if path is None:
            buffer += _render(kind, [event], frames, bpm, engine)
            continue

        path_key = str(Path(path).resolve())
        if path_key not in raw_cache:
            audio, sample_rate, _ = read_wav(path_key)
            if sample_rate < 1:
                raise ValueError(f"sample has an invalid sample rate: {path_key}")
            if audio.shape[0] == 0:
                raise ValueError(f"sample contains no audio: {path_key}")
            if audio.shape[1] == 1:
                audio = np.repeat(audio, 2, axis=1)
            elif audio.shape[1] != 2:
                raise ValueError(f"sample must be mono or stereo PCM WAV: {path_key}")
            raw_cache[path_key] = (audio, sample_rate)

        pitch_key = event["pitch"] if sample_root_note is not None else 0
        cache_key = (path_key, sample_root_note, pitch_key)
        if cache_key not in prepared_cache:
            source, source_rate = raw_cache[path_key]
            ratio = (
                2.0 ** ((event["pitch"] - sample_root_note) / 12.0)
                if sample_root_note is not None
                else 1.0
            )
            source_length = source.shape[0]
            new_length = max(
                1,
                int(round((source_length - 1) * SR / (source_rate * ratio))) + 1,
            )
            positions = np.minimum(
                np.arange(new_length, dtype=np.float64) * source_rate * ratio / SR,
                source_length - 1,
            )
            source_positions = np.arange(source_length, dtype=np.float64)
            prepared_cache[cache_key] = np.column_stack([
                np.interp(positions, source_positions, source[:, channel])
                for channel in range(2)
            ])

        signal = prepared_cache[cache_key] * (event["velocity"] / 127.0)
        start = int(round(event["beat"] * seconds_per_beat * SR))
        if start >= frames or start < 0:
            continue
        end = min(frames, start + len(signal))
        if end <= start:
            continue
        angle = (_pan(kind, event["pitch"], engine) + 1.0) * math.pi / 4.0
        buffer[start:end, 0] += signal[: end - start, 0] * math.cos(angle)
        buffer[start:end, 1] += signal[: end - start, 1] * math.sin(angle)
    return buffer


def _sample_receipts(brief: dict) -> list[dict]:
    """Hash and describe every referenced sample without asserting its license."""
    repo_root = Path(__file__).resolve().parents[2]
    bundled_sample_root = (repo_root / "tracks" / "kits" / "pd").resolve()
    receipts = []
    for part in brief["parts"]:
        sample = part.get("sample")
        if sample is None:
            continue
        entries = sample.items() if isinstance(sample, dict) else (("default", sample),)
        for role, raw_path in entries:
            path = Path(raw_path).resolve()
            audio, sample_rate, bit_depth = read_wav(path)
            try:
                path.relative_to(bundled_sample_root)
                rights_status = "UNVERIFIED_INTERNAL_EVALUATION_ONLY"
            except ValueError:
                rights_status = "CALLER_SUPPLIED_UNVERIFIED"
            receipts.append({
                "part": part["name"],
                "role": role,
                "path": str(path),
                "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                "size_bytes": path.stat().st_size,
                "sample_rate": sample_rate,
                "channels": int(audio.shape[1]),
                "bit_depth": bit_depth,
                "duration_seconds": round(audio.shape[0] / sample_rate, 6),
                "sample_root_note": part.get("sample_root_note"),
                "rights_status": rights_status,
                "rights_note": "The renderer does not establish ownership or license. Obtain documented rights before redistribution or commercial use.",
            })
    return receipts


def _compress(audio: np.ndarray, threshold: float = 0.08, ratio: float = 3.0,
              release_blocks: int = 8) -> np.ndarray:
    """Block-based bus compressor; keeps transient stems from sitting far below the pads."""
    block = 512
    frames = audio.shape[0]
    padded = np.pad(np.max(np.abs(audio), axis=1), (0, (-frames) % block))
    peaks = padded.reshape(-1, block).max(axis=1)
    decay = math.exp(-1.0 / release_blocks)
    gains = np.ones(peaks.size, dtype=np.float64)
    envelope = 0.0
    for index, peak in enumerate(peaks):
        envelope = max(float(peak), envelope * decay)
        if envelope > threshold:
            gains[index] = (threshold / envelope) ** (1.0 - 1.0 / ratio)
    return audio * np.repeat(gains, block)[:frames, None]


def _write_wav(path: Path, audio: np.ndarray) -> None:
    ints = np.round(np.clip(audio, -1.0, 1.0) * 8388607.0).astype("<i4")
    packed = np.frombuffer(ints.tobytes(), dtype=np.uint8).reshape(-1, 4)[:, :3]
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(2)
        handle.setsampwidth(BIT_DEPTH // 8)
        handle.setframerate(SR)
        handle.writeframes(packed.tobytes())


def _manifest(brief: dict, part: dict, events: list[dict], sections: list[dict]) -> MusicalManifest:
    ordered = sorted(events, key=lambda item: (item["beat"], item["instrument"]))
    return MusicalManifest(
        bpm=brief["bpm"],
        beats_per_bar=BEATS_PER_BAR,
        scale=brief["key"],
        instruments=tuple(sorted({item["instrument"] for item in ordered})),
        events=tuple(MusicalEvent(**item) for item in ordered),
        sections=tuple(
            MusicalSection(name=s["name"], start_bar=s["start_bar"],
                           bars=s["bars"], energy=s["energy"])
            for s in sections
        ),
        provenance="brief_driven_production_pipeline",
    )


def produce(brief_path: str | Path, output_dir: str | Path, *,
            gain_offset_db: float = 0.0) -> dict:
    """Render one brief into a new output directory; refuse a non-empty target."""
    brief = load_brief(brief_path)
    out = Path(output_dir)
    if out.exists() and any(out.iterdir()):
        raise FileExistsError(f"output directory is not empty: {out}")
    out.mkdir(parents=True, exist_ok=True)
    engine = _engine()
    sections = _sections(brief)
    bpm = brief["bpm"]
    frames = int(round(brief["duration_bars"] * BEATS_PER_BAR * 60.0 / bpm * SR))
    rng = np.random.default_rng(brief["seed"])

    sample_receipts = _sample_receipts(brief)
    stems: dict[str, np.ndarray] = {}
    for part in brief["parts"]:
        kind = part["kind"]
        if kind == "drums":
            events = _drum_events(sections)
        else:
            events = _pitched_events(brief, engine, sections, kind, rng)
        if not events:
            events = [_ev(part["name"], kind, 0.0, 1.0, 64, 60)]
        sample = part.get("sample")
        if sample is None:
            stem = _render(kind, events, frames, bpm, engine)
        else:
            stem = _render_sampled(
                kind, events, frames, bpm, engine, sample,
                part.get("sample_root_note"),
            )
        if kind == "drums":
            stem = _compress(stem)
        level = float(np.max(np.abs(stem))) if stem.size else 0.0
        if level > 0.0:
            stem *= STEM_PEAK / level
        stem *= STEM_GAIN[kind]
        stems[part["name"]] = stem
        _write_wav(out / "stems" / f"{part['name']}.wav", stem)
        export_midi(_manifest(brief, part, events, sections), out / "midi" / f"{part['name']}.mid")

    _stem_capture = []

    mix = np.zeros((frames, 2), dtype=np.float64)
    for stem in stems.values():
        mix += stem
        _stem_capture.append(stem)
    peak = float(np.max(np.abs(mix))) if mix.size else 0.0
    if peak > 0.98:
        mix *= 0.98 / peak
    try:
        _mixed, _mix_rep = mix_and_master({f"s{i}": s for i, s in enumerate(_stem_capture)}, sr=44100,
                                          gain_offset_db=gain_offset_db)
        (out / "mix_report.json").write_text(__import__("json").dumps(_mix_rep, indent=2), encoding="utf-8")
        mix = _mixed
        print(f"production_pipeline: mix chain applied")
    except Exception as _e:
        print(f"production_pipeline: mix chain skipped ({_e})")
    _write_wav(out / "instrumental.wav", mix)

    ceiling = 10.0 ** (brief["targets"]["peak_dbfs_max"] / 20.0)
    peak = float(np.max(np.abs(mix))) if mix.size else 0.0
    gain = min(1.0, ceiling / peak) if peak > 0.0 else 1.0
    _write_wav(out / "final.wav", mix * gain)

    qc = analyze_wav(out / "final.wav")
    _ready, _blockers = vocalist_ready_check(qc)
    qc["vocalist_ready"] = _ready
    qc["blockers"] = _blockers
    qc["drum_kit"] = _drum_kit_source()
    expected = round(brief["duration_bars"] * BEATS_PER_BAR * 60.0 / bpm, 6)
    qc.update(
        expected_duration_seconds=expected,
        duration_error_seconds=round(abs(qc["duration_seconds"] - expected), 6),
        peak_target_dbfs_max=brief["targets"]["peak_dbfs_max"],
        within_peak_target=qc["peak_dbfs"] <= brief["targets"]["peak_dbfs_max"],
    )
    (out / "qc_report.json").write_text(json.dumps(qc, indent=2) + "\n", encoding="utf-8")
    (out / "sample_receipts.json").write_text(
        json.dumps({
            "rights_status": "UNVERIFIED",
            "commercial_use": "NOT_CLEARED",
            "samples": sample_receipts,
        }, indent=2) + "\n",
        encoding="utf-8",
    )

    arrangement = {
        "title": brief["title"],
        "bpm": bpm,
        "key": brief["key"],
        "time_signature": brief["time_signature"],
        "duration_bars": brief["duration_bars"],
        "duration_seconds": expected,
        "reference_family": brief["reference_family"],
        "seed": brief["seed"],
        "sections": sections,
        "parts": brief["parts"],
        "drum_kit": _drum_kit_source(),
        "sample_receipts": "sample_receipts.json",
        "sample_rights_status": "UNVERIFIED; not cleared for redistribution or commercial use",
        "master_gain": round(gain, 6),
    }
    (out / "arrangement.json").write_text(
        json.dumps(arrangement, indent=2) + "\n", encoding="utf-8")
    (out / "brief_resolved.json").write_text(json.dumps(brief, indent=2) + "\n", encoding="utf-8")
    (out / "README.md").write_text(_readme(brief, arrangement, qc), encoding="utf-8")
    return {"output": str(out), "qc": qc, "arrangement": arrangement}


def _readme(brief: dict, arrangement: dict, qc: dict) -> str:
    lines = [
        f"# {brief['title']}",
        "",
        f"Generated from a brief. {brief['bpm']} BPM, {brief['key']}, {brief['time_signature']}, "
        f"{brief['duration_bars']} bars ({arrangement['duration_seconds']} s).",
        f"Reference family: {brief['reference_family']}. Seed: {brief['seed']}.",
        "",
        "## Files",
        "",
        "- `final.wav` - stereo 24-bit master, peak-limited to the brief target",
        "- `instrumental.wav` - pre-master mix of all stems",
        "- `stems/*.wav` - one stereo 24-bit stem per brief part",
        "- `midi/*.mid` - one Standard MIDI File per brief part",
        "- `arrangement.json` - resolved sections, parts, and master gain",
        "- `qc_report.json` - technical measurements of `final.wav`",
        "- `sample_receipts.json` - sample hashes, format metadata, and unresolved rights status",
        "- `brief_resolved.json` - the validated brief, with sample paths resolved",
        "",
        "## QC",
        "",
        f"- peak: {qc['peak_dbfs']} dBFS (target max {qc['peak_target_dbfs_max']})",
        f"- true peak (4x estimate): {qc['true_peak_dbtp']} dBTP",
        f"- RMS: {qc['rms_dbfs']} dBFS",
        f"- DC offset: {qc['dc_offset']}",
        f"- phase correlation: {qc['phase_correlation']}",
        f"- clipping samples: {qc['clipping_count']}",
        f"- duration: {qc['duration_seconds']} s at {qc['sr']} Hz, {qc['bit_depth']}-bit",
        "",
        "Sample playback uses one-shot WAV files; pitched samples use deterministic linear resampling when sample_root_note is supplied.",
        "Sample rights are not established by the renderer. Do not redistribute or commercialize sample-derived output until rights are documented.",
        "",
        "Technical QC only. It is not an artistic-quality score.",
        "",
        "## Reproduce",
        "",
        "```bash",
        "python3 -m barrot_agent.creative.production_pipeline \\",
        f"  --brief {brief['brief_path']} \\",
        "  --output <new-directory>",
        "```",
        "",
    ]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Render a brief to a track, stems, MIDI, and QC.")
    parser.add_argument("--brief", required=True, help="path to a brief JSON file")
    parser.add_argument("--output", required=True, help="new output directory")
    args = parser.parse_args(argv)
    try:
        result = produce(args.brief, args.output)
    except (BriefError, FileExistsError, ValueError, OSError) as exc:
        print(f"production_pipeline: {exc}", file=sys.stderr)
        return 2
    qc = result["qc"]
    print(f"production_pipeline: {result['output']}")
    print(f"  peak={qc['peak_dbfs']} dBFS true_peak={qc['true_peak_dbtp']} dBTP "
          f"rms={qc['rms_dbfs']} dBFS")
    print(f"  duration={qc['duration_seconds']} s sr={qc['sr']} "
          f"bit_depth={qc['bit_depth']} clipping={qc['clipping_count']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())


def produce_variant(brief_path, output_dir, *, mutations=None, gain_offset_db=0.0):
    """Render a brief into output_dir with optional composition mutations."""
    import json as _json, os as _os, tempfile as _tmp
    raw = _json.loads(Path(brief_path).read_text())
    for junk in ("brief_path", "resolved_samples"):
        raw.pop(junk, None)
    if mutations:
        allowed = {"bpm", "key", "seed", "duration_bars", "parts", "sections"}
        for k, v in mutations.items():
            if k not in allowed:
                raise ValueError(f"unsupported mutation key: {k}")
            raw[k] = v
    with _tmp.NamedTemporaryFile("w", suffix=".json", delete=False) as f:
        _json.dump(raw, f)
        tmp_brief = f.name
    try:
        return produce(tmp_brief, output_dir, gain_offset_db=gain_offset_db)
    finally:
        try:
            _os.unlink(tmp_brief)
        except OSError:
            pass
