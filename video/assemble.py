"""Builds video/lerobot-qnx-demo.mp4 from the scenes in script.json: each card or clip with its narration, joined in
order, music ducked under the voice, loudness for the web (-16 LUFS), and word-by-word captions in a band below the
picture (ffmpeg-skill's caption tool). A scene without its clip shows a placeholder, so the cut always builds.

usage: python video/assemble.py <checkout of kajisho5/ffmpeg-skill at 6e42a79>   (after tts.py, cards.py, render_clips.sh)
"""
import json
import pathlib
import re
import subprocess
import sys

HERE = pathlib.Path(__file__).resolve().parent
WORK = HERE / "work"
SEG = WORK / "segments"
SEG.mkdir(parents=True, exist_ok=True)
for old in SEG.glob("*.mp4"):
    old.unlink()
SKILL = pathlib.Path(sys.argv[1]) if len(sys.argv) > 1 else None
LEAD, TAIL = 0.35, 0.5  # quiet before and after each line
BG = "0x0D1117"
FRAME = f"pad=1920:1080:168:12:color={BG}"  # picture 1584x892 at the top, captions in the band below
script = json.loads((HERE / "script.json").read_text(encoding="utf-8"))
speech = json.loads((WORK / "durations.json").read_text())["seconds"]


def ff(*a):
    subprocess.run(["ffmpeg", "-y", "-v", "error", *a], check=True)


def length(p):
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(p)],
                         capture_output=True, text=True, check=True).stdout
    return float(out)


plan, at = [], 0.0
for i, b in enumerate(script["beats"]):
    dur = round(LEAD + speech[b["id"]] + TAIL, 3)
    clip, card = WORK / "clips" / f"{b['id']}.mp4", WORK / "cards" / f"{b['id']}.png"
    if b["kind"] == "clip" and clip.exists():
        dur = round(max(dur, length(clip) + 0.3), 3)
    voice = ["-i", str(WORK / "audio" / f"{b['id']}.wav")]
    aud = (f"[1:a]adelay={int(LEAD * 1000)}|{int(LEAD * 1000)},apad,atrim=0:{dur},"
           "aformat=sample_rates=48000:channel_layouts=stereo[a]")
    out = SEG / f"{i:02d}-{b['id']}.mp4"
    enc = ["-c:v", "libx264", "-preset", "medium", "-crf", "18", "-c:a", "aac", "-b:a", "160k", "-t", str(dur)]
    if b["kind"] == "clip" and clip.exists():
        # the clip fitted into the 1584x892 picture area, held on its last frame if the line runs longer
        v = (f"[0:v]scale=1584:892:force_original_aspect_ratio=decrease:flags=lanczos,"
             f"pad=1584:892:(ow-iw)/2:(oh-ih)/2:color={BG},{FRAME},fps=30,"
             f"tpad=stop_mode=clone:stop_duration={dur},trim=0:{dur},setsar=1,format=yuv420p[v]")
        ff("-i", str(clip), *voice, "-filter_complex", v + ";" + aud, "-map", "[v]", "-map", "[a]", *enc, str(out))
    elif card.exists():
        v = f"[0:v]scale=1584:892:flags=lanczos,{FRAME},fps=30,trim=0:{dur},setsar=1,format=yuv420p[v]"
        ff("-loop", "1", "-i", str(card), *voice, "-filter_complex", v + ";" + aud, "-map", "[v]", "-map", "[a]",
           *enc, str(out))
    else:
        v = (f"[0:v]drawtext=text='{b['id']} (to be filmed)':fontcolor=white:fontsize=60:x=(w-tw)/2:y=(h-th)/2,"
             f"fps=30,trim=0:{dur},setsar=1,format=yuv420p[v]")
        ff("-f", "lavfi", "-i", f"color=c={BG}:s=1920x1080", *voice, "-filter_complex", v + ";" + aud,
           "-map", "[v]", "-map", "[a]", *enc, str(out))
    plan.append({"id": b["id"], "start": at, "speech": speech[b["id"]], "dur": dur})
    at += dur
(WORK / "plan.json").write_text(json.dumps({"total": at, "beats": plan}, indent=1))
(WORK / "segments.txt").write_text("".join(f"file 'segments/{p.name}'\n" for p in sorted(SEG.glob("*.mp4"))),
                                   encoding="utf-8")
ff("-f", "concat", "-safe", "0", "-i", str(WORK / "segments.txt"), "-c", "copy", str(WORK / "joined.mp4"))
subprocess.run([sys.executable, str(HERE / "music.py")], check=True)

mix = ("[0:a]asplit=2[voice][key];[1:a]volume=0.30[bed];"
       "[bed][key]sidechaincompress=threshold=0.015:ratio=10:attack=15:release=450[duck];"
       "[voice][duck]amix=inputs=2:duration=first:normalize=0,loudnorm=I=-16:TP=-1.5:LRA=11,aresample=48000[a]")
ff("-i", str(WORK / "joined.mp4"), "-i", str(WORK / "music.wav"), "-filter_complex", mix, "-map", "0:v", "-map", "[a]",
   "-c:v", "copy", "-c:a", "aac", "-b:a", "160k", str(WORK / "plain.mp4"))


def stamp(s):
    ms = int(round(s * 1000))
    return "%02d:%02d:%02d,%03d" % (ms // 3600000, ms % 3600000 // 60000, ms % 60000 // 1000, ms % 1000)


def chunks(text, limit=64):
    out = []
    for part in re.split(r"(?<=[.?!:])\s+", text):
        while len(part) > limit:
            cut = part.rfind(", ", 0, limit)
            cut = cut + 1 if cut > 20 else part.rfind(" ", 0, limit)
            out.append(part[:cut].strip())
            part = part[cut:].strip()
        out.append(part)
    return [p for p in out if p]


srt = []
for b, p in zip(script["beats"], plan):
    if b.get("captions") is False:
        continue
    pieces = chunks(b["text"])
    weight = sum(len(x) for x in pieces)
    t = p["start"] + LEAD
    for x in pieces:
        n = p["speech"] * len(x) / weight
        srt.append("%d\n%s --> %s\n%s\n" % (len(srt) + 1, stamp(t), stamp(t + n), x))
        t += n
SRT = HERE / "lerobot-qnx-demo.srt"
SRT.write_text("\n".join(srt), encoding="utf-8", newline="\n")
final = HERE / "lerobot-qnx-demo.mp4"
if SKILL and (SKILL / "scripts" / "caption.py").exists():
    subprocess.run([sys.executable, str(SKILL / "scripts" / "caption.py"), str(WORK / "plain.mp4"), "--srt", str(SRT),
                    "--font", "Geist", "--fonts-dir", str(HERE / "fonts"), "--bold", "--size", "15", "--max-lines", "2",
                    "--margin", "7", "--karaoke", "--karaoke-style", "word", "--karaoke-timing", "energy",
                    "--highlight-color", "7CF5C4", "--animate", "pop", "--preset", "slow", "--quality", "22",
                    "--overwrite", "-o", str(WORK / "captioned.mp4")], check=True)
    ff("-i", str(WORK / "captioned.mp4"), "-c", "copy", "-movflags", "+faststart", str(final))
else:
    ff("-i", str(WORK / "plain.mp4"), "-c", "copy", "-movflags", "+faststart", str(final))
    print("no caption tool given: built without captions")
print("%.1f s, %.1f MB -> %s" % (at, final.stat().st_size / 1e6, final.name))
