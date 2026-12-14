# How the demo video is made

`lerobot-qnx-demo.mp4` (2:44) is built scene by scene, so any part can be redone without the rest.
Nothing in it is staged: the terminal scenes are real sessions on the QNX target, and the robot scenes are replays
of the same runs, drawn from the per-tick log that the robot simulator wrote while QNX was driving it.

| Step | Script | What it makes | Redo when |
|---|---|---|---|
| Words | `script.json` | One beat per scene: `kind` card or clip, `text` (caption), `say` (what the voice reads) | Any line changes |
| Film | `capture_all.sh` → `term_capture.py` | `captures/<session>.json`: each command run on QNX over ssh, its exact output and when it ran; plus the episode log of that run | The QNX side changed |
| Render | `render_clips.sh` → `term_render.py`, `../sim/render_episode.py` | `work/clips/*.mp4`: the terminal sessions drawn from the captures, and the robot replayed from the logs (MuJoCo, real time, 50 fps) | After filming |
| Cards | `cards.py` | `work/cards/*.png`. Every figure is recomputed from `../results/` by `../tools/claims.py` (the code CI runs); each scene lists the values its words were written for (`uses`), and the script stops if a raw file no longer gives them | A card changes |
| Voice | `tts.py` | `work/audio/*.wav`, a local Kokoro voice (`af_heart`); unchanged lines are kept | Words change |
| Cut | `assemble.py <ffmpeg-skill>` | `lerobot-qnx-demo.mp4` + `.srt`: scenes in order, music ducked under the voice, -16 LUFS, word-by-word captions below the picture | Always last |

```
bash video/capture_all.sh            # in WSL, with the system running (scripts/up-slm.sh)
bash video/render_clips.sh           # in WSL
~/lerobot-env/bin/python video/cards.py
%LOCALAPPDATA%\tensile-tts\venv\Scripts\python video\tts.py
python video\assemble.py <checkout of github.com/kajisho5/ffmpeg-skill at 6e42a79>
```

Notes
- Re-filmed Dec 10 with the current armd (servo speed limits, takeover ramp), servo buses and hot standby. The
  failover take is the first of one (it succeeded); a take filmed while armd was in FAULT was thrown away. The
  status session (the `run` replay) is the fourth take: three on seed 1006 failed, and 1006 fails in 3 of the 4
  50-episode QNX runs, so the Dec 8 video's success on it was a lucky take. It now uses seed 1045, which succeeds
  in all four runs. How often the task survives a kill (14 of 20) is on the proof card, from `results/fault_servo/`.
- Dec 14, the re-cut on the final image (security policy enforced). The arm is on screen from the first frame; the
  order is late, dead, hostile, planned; no wall-clock figures, only counts and control ticks. The sessions were
  filmed by `scripts/night-captures.py` during the measurement block, one take each, all kept
  (`results/night/captures.json` records every take). Scenes: `run` is the replay of the status session's episode
  (seed 1045); `term_failover` and `term_rogue` are the captured terminal sessions; `killloop` is the replay of
  seed 1004 of the 20-episode kill loop (`results/kill_loop/`, two kills before the task is done), not of the
  captured kill-loop take, which had one kill. The Dec 10 notes below describe the earlier cut.
- `term_capture.py` waits for the new episode after `reset` (it used to read the previous episode's tick and
  film a stale page) and polls the target every 0.5 s.
- `scripts/target/kill-active-at` polls the status page every 250 ms. An earlier version polled every 20 ms and
  slowed the policy enough to fail the task, so don't poll the target tightly while measuring.
- The terminal clips show the captured output as it was, with one field cut, in the committed captures and again by
  `term_render.py`: the status page's "last inference NNN ms" (the QNX licence does not let us publish timings of QNX's ONNX Runtime package).
- `sim/render_episode.py --kills kills.json` captions an episode with several kills: the kill count comes from the
  kill script's own record, the takeover count from the producer pid in the per-tick log.
- The voice is synthetic (Kokoro, run locally). The music is made from sine waves by `music.py` (no licence of its
  own). The font is Geist (SIL OFL, `fonts/`). Captions are burned with ffmpeg-skill's caption tool (MIT).
