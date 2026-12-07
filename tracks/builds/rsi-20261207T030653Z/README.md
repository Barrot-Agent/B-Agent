# Darkchild FM 95

Generated from a brief. 95.0 BPM, F minor, 4/4, 32 bars (80.842105 s).
Reference family: darkchild-90s-rnb. Seed: 9501.

## Files

- `final.wav` - stereo 24-bit master, peak-limited to the brief target
- `instrumental.wav` - pre-master mix of all stems
- `stems/*.wav` - one stereo 24-bit stem per brief part
- `midi/*.mid` - one Standard MIDI File per brief part
- `arrangement.json` - resolved sections, parts, and master gain
- `qc_report.json` - technical measurements of `final.wav`
- `brief_resolved.json` - the validated brief, with sample paths resolved

## QC

- peak: -1.5 dBFS (target max -1.0)
- true peak (4x estimate): -1.5 dBTP
- RMS: -16.497 dBFS
- DC offset: -1.026e-05
- phase correlation: 0.833
- clipping samples: 0
- duration: 80.842109 s at 44100 Hz, 24-bit

Technical QC only. It is not an artistic-quality score.

## Reproduce

```bash
python3 -m barrot_agent.creative.production_pipeline \
  --brief /data/data/com.termux/files/home/barrot/B-Agent-repair-20261125-113820/examples/briefs/darkchild_fm_95.json \
  --output <new-directory>
```
