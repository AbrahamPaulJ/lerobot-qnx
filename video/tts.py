"""Speaks every scene of video/script.json into work/audio/<id>.wav and writes work/durations.json.
Local Kokoro voice (set up for the Tensile video, in %LOCALAPPDATA%/tensile-tts); nothing leaves the machine.
A scene whose words, voice and speed are unchanged keeps its clip, so editing one line re-speaks one line.

usage: %LOCALAPPDATA%\\tensile-tts\\venv\\Scripts\\python video/tts.py
"""
import json
import os
import pathlib

import soundfile
from kokoro_onnx import Kokoro

HERE = pathlib.Path(__file__).resolve().parent
CACHE = pathlib.Path(os.environ["LOCALAPPDATA"]) / "tensile-tts"
OUT = HERE / "work" / "audio"
OUT.mkdir(parents=True, exist_ok=True)
script = json.loads((HERE / "script.json").read_text(encoding="utf-8"))
kokoro = Kokoro(str(CACHE / "kokoro-v1.0.onnx"), str(CACHE / "voices-v1.0.bin"))
durations, rate = {}, 24000
for beat in script["beats"]:
    said = beat.get("say", beat["text"])
    key = json.dumps([said, script["voice"], script["speed"]])
    wav, stamp = OUT / (beat["id"] + ".wav"), OUT / (beat["id"] + ".key")
    if wav.exists() and stamp.exists() and stamp.read_text(encoding="utf-8") == key:
        info = soundfile.info(str(wav)); rate = info.samplerate; durations[beat["id"]] = info.frames / info.samplerate
        print("%-8s %5.1f s (kept)" % (beat["id"], durations[beat["id"]])); continue
    samples, rate = kokoro.create(said, voice=script["voice"], speed=script["speed"], lang="en-us")
    soundfile.write(str(wav), samples, rate); stamp.write_text(key, encoding="utf-8")
    durations[beat["id"]] = len(samples) / rate
    print("%-8s %5.1f s" % (beat["id"], durations[beat["id"]]))
(HERE / "work" / "durations.json").write_text(json.dumps({"rate": rate, "seconds": durations}, indent=1))
print("total %.1f s" % sum(durations.values()))
