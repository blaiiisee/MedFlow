"""Verify synthetic calls through the desktop launcher and transcript assembler."""

import argparse
import json
import os
from pathlib import Path
from statistics import median
import subprocess
import sys
from tempfile import TemporaryDirectory
from xml.sax.saxutils import escape

from benchmark_whisper_audio import HOLDOUT, PROFILES, SOURCES, UNSEEN, VALIDATION, mix, score
from recruiter_live_resilience_capture import write_capture


PROGRAM = """
using System.Diagnostics;
using System.Text.Json;
using MedFlow.Desktop.Services;

var transcription = new TranscriptionProcess(args[0]);
var assembler = new TranscriptAssembler();
using var stopping = new CancellationTokenSource(TimeSpan.FromSeconds(45));
try
{
    await foreach (var item in transcription.ListenAsync(stopping.Token))
    {
        if (item.Type == "ready")
        {
            stopping.CancelAfter(int.Parse(args[1], System.Globalization.CultureInfo.InvariantCulture));
            continue;
        }

        var (line, turn) = assembler.Accept(item);
        if (line is null)
            continue;
        if ((item.Source == "System") != (turn is not null))
            throw new InvalidOperationException("The desktop assigned the transcript to the wrong speaker.");

        Console.WriteLine(JsonSerializer.Serialize(new
        {
            source = item.Source,
            start_ms = line.StartedMs,
            commit_ms = item.PausedMs,
            finished_ms = Stopwatch.GetTimestamp() * 1000.0 / Stopwatch.Frequency,
            text = line.Text[(item.Source == "System" ? "[00:00:00] Candidate: " : "[00:00:00] Recruiter: ").Length..],
        }));
    }
}
catch (OperationCanceledException) when (stopping.IsCancellationRequested)
{
}
"""


# Install a fixture at the device boundary before the real console entry point runs.
# Exit on an injection error so a broken fixture can never fall through to live capture.
BOOTSTRAP = """
import json
import os
from pathlib import Path
from time import monotonic_ns
import traceback

try:
    import pyaudiowpatch as pa
    import medflow.live_transcription as live
    from benchmark_whisper_audio import DEVICE_RATE, ReplayInput

    root = Path(os.environ["MEDFLOW_STAFFING_REPLAY"])
    inputs = []
    original_input = live.WindowsAudioInput
    original_emit = live.emit_event
    devices = [
        dict(index=1, name="Synthetic system", defaultSampleRate=DEVICE_RATE, maxInputChannels=2, isLoopbackDevice=True),
        dict(index=2, name="Synthetic mic", defaultSampleRate=DEVICE_RATE, maxInputChannels=1, isLoopbackDevice=False),
    ]

    class FixtureAudio:
        def __enter__(self):
            return self

        def __exit__(self, *_):
            pass

        def get_host_api_info_by_type(self, _):
            return {"index": 0, "defaultInputDevice": 2, "defaultOutputDevice": 0}

        def get_device_info_generator_by_host_api(self, **_):
            return iter(devices)

        def get_default_wasapi_loopback(self):
            return devices[0]

    class FixtureStream:
        def __enter__(self):
            return self

        def __exit__(self, *_):
            pass

        def start_stream(self):
            pass

        def stop_stream(self):
            pass

        def is_active(self):
            return True

    def create_input(audio, device, source, options):
        replay = ReplayInput(original_input(audio, device, source, options), (root / f"{source}.pcm").read_bytes(), 0)
        replay.device = device
        replay.open = FixtureStream
        inputs.append(replay)
        (root / "profile.json").write_text(json.dumps({
            "profile": options.profile,
            "threads": options.threads,
            **{item.speech.source: item.speech.silence_frames * live.FRAME_MS for item in inputs},
        }))
        return replay

    def emit(kind, **data):
        if kind == "ready":
            epoch = monotonic_ns()
            for item in inputs:
                item.epoch = epoch
            (root / "epoch.txt").write_text(str(epoch))
        original_emit(kind, **data)

    pa.PyAudio = FixtureAudio
    live.WindowsAudioInput = create_input
    live.emit_event = emit
except Exception:
    traceback.print_exc()
    os._exit(1)
"""


def build_harness(root, frontend, dotnet):
    project = root / "FrontendReplay.csproj"
    files = "".join(f'<Compile Include="{escape(str(frontend / "Services" / name))}" />'
                    for name in ("TranscriptionProcess.cs", "TranscriptAssembler.cs"))
    project.write_text(
        '<Project Sdk="Microsoft.NET.Sdk"><PropertyGroup><OutputType>Exe</OutputType>'
        '<TargetFramework>net10.0</TargetFramework><ImplicitUsings>enable</ImplicitUsings>'
        f'<Nullable>enable</Nullable></PropertyGroup><ItemGroup>{files}</ItemGroup></Project>', encoding="utf-8",
    )
    (root / "Program.cs").write_text(PROGRAM, encoding="utf-8")
    subprocess.run([dotnet, "build", str(project), "-c", "Release", "-v", "quiet"], check=True)
    return root / "bin/Release/net10.0/FrontendReplay.dll"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--frontend", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--dotnet", type=Path, default=Path(os.environ["LOCALAPPDATA"]) / "Microsoft/dotnet/dotnet.exe")
    args = parser.parse_args()
    if args.output.exists():
        parser.error("Choose a fresh output file.")
    helper = Path(sys.executable).with_name("medflow-transcribe.exe")
    profile = PROFILES["staffing-balanced"]
    capture = {"suites": {}, "profile": "staffing-balanced"}
    with TemporaryDirectory(prefix="medflow-frontend-replay-") as temporary:
        root = Path(temporary)
        harness = build_harness(root, args.frontend.resolve(), args.dotnet)
        (root / "sitecustomize.py").write_text(BOOTSTRAP, encoding="utf-8")
        env = os.environ | {"PYTHONPATH": os.pathsep.join([str(root), str(Path(__file__).resolve().parent)])}
        for name, dialogue, seed in (("holdout", HOLDOUT, 621), ("validation", VALIDATION, 919), ("unseen", UNSEEN, 341)):
            case = root / name
            case.mkdir()
            pcm, references = mix(dialogue, seed=seed)
            for source in SOURCES:
                (case / f"{source}.pcm").write_bytes(pcm[source])
            limit = str(round(references[-1]["end_ms"] + 2600))
            result = subprocess.run(
                [args.dotnet, harness, helper, limit],
                env=env | {"MEDFLOW_STAFFING_REPLAY": str(case)}, capture_output=True, text=True, encoding="utf-8",
            )
            if result.returncode:
                raise RuntimeError(f"The desktop replay failed: {result.stderr.strip()}")
            settings = json.loads((case / "profile.json").read_text())
            if settings != {"profile": "staffing-balanced", "threads": profile.threads,
                            "Microphone": profile.mic_ms, "System": profile.system_ms}:
                raise RuntimeError(f"The desktop launched an unexpected profile: {settings}")
            epoch_ms = int((case / "epoch.txt").read_text()) / 1e6
            events = [json.loads(line) for line in result.stdout.splitlines()]
            for event in events:
                for key in ("start_ms", "commit_ms", "finished_ms"):
                    event[key] -= epoch_ms
            metrics = score(references, events, profile)
            capture["suites"][name] = {"metrics": metrics, "settings": settings, "events": events}
            write_capture(args.output, capture)
            for source, result in metrics.items():
                print(f"{name} {source}: {result['word_errors']}/{result['reference_words']} word errors", flush=True)
    for source in SOURCES:
        rows = [suite["metrics"][source] for suite in capture["suites"].values()]
        times = [line["latency_ms"] for row in rows for line in row["details"] if line["latency_ms"] is not None]
        errors = sum(row["word_errors"] for row in rows)
        words = sum(row["reference_words"] for row in rows)
        print(f"{source}: {100 * errors / words:.2f}% WER, {median(times):.1f} ms median, {max(times):.1f} ms max")


if __name__ == "__main__":
    main()
