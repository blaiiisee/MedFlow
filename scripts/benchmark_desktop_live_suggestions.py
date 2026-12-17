"""Replay synthetic calls through the built WPF recruiter workflow and configured Hermes."""

import argparse
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Thread
from time import perf_counter_ns
from xml.sax.saxutils import escape

import httpx2

from benchmark_staffing_frontend import BOOTSTRAP
from benchmark_whisper_audio import distance, mix, tokens
from recruiter_benchmark import ROOT, serve_medflow
from recruiter_live_resilience_capture import write_capture
from recruiter_live_resilience_score import check_reply
from recruiter_release_capture import document_payload, read_json, sha256


PROGRAM = """
using System.Collections.Specialized;
using System.Reflection;
using System.Text.Json;
using System.Windows;
using System.Windows.Controls;
using MedFlow.Desktop.Views;

internal static class Runner
{
    [STAThread]
    private static int Main(string[] args)
    {
        if (args[0] == "--source")
            return HeadsetBridge.RunHelper();
        var app = new Application();
        app.Resources.MergedDictionaries.Add(new ResourceDictionary
        {
            Source = new Uri("pack://application:,,,/MedFlow.Desktop;component/Resources/Theme.xaml"),
        });
        app.Startup += async (_, _) =>
        {
            try
            {
                var window = new MainWindow
                {
                    ShowActivated = false,
                    ShowInTaskbar = false,
                    Opacity = 0,
                };
                app.MainWindow = window;
                const BindingFlags member = BindingFlags.Instance | BindingFlags.NonPublic;
                var type = typeof(MainWindow);
                var latency = (TextBlock)window.FindName("LatencyText");
                var suggestion = (TextBlock)window.FindName("SuggestionText");
                var status = (TextBlock)window.FindName("CallStatus");
                var transcript = (ListBox)window.FindName("TranscriptList");
                ((INotifyCollectionChanged)transcript.ItemsSource).CollectionChanged += (_, update) =>
                {
                    if (update.NewItems is null)
                        return;
                    foreach (var row in update.NewItems)
                    {
                        var text = (string)row.GetType().GetProperty("Text")!.GetValue(row)!;
                        if (text.Contains("] Candidate: ", StringComparison.Ordinal))
                            Console.WriteLine(JsonSerializer.Serialize(new
                            {
                                candidate_started_ms = (long)row.GetType().GetProperty("StartedMs")!.GetValue(row)!,
                            }));
                    }
                };
                // Silent turns complete without changing either text block.
                var roundTrip = type.GetProperty("LastInferenceMs", member)!;
                Action<int, string> completed = (turn, text) =>
                {
                    Console.WriteLine(JsonSerializer.Serialize(new
                    {
                        turn,
                        timing = text.Length == 0 ? "" : latency.Text,
                        suggestion = text.Length == 0 ? "" : suggestion.Text,
                        desktop_rtt_ms = roundTrip.GetValue(window),
                    }));
                };
                type.GetEvent("LiveTurnDisplayed", member)!.GetAddMethod(true)!.Invoke(window, new object[] { completed });
                window.Show();
                var welcome = (WelcomeView)window.FindName("Welcome");
                var modes = (ModeSelectionView)window.FindName("Modes");
                ((Button)welcome.FindName("ContinueButton")).RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
                ((System.Windows.Controls.Primitives.ButtonBase)modes.FindName("RecruitButton")).RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
                type.GetField("_sessionId", member)!.SetValue(window, args[0]);
                type.GetMethod("OnStartCall", member)!.Invoke(window, new object[] { window, new RoutedEventArgs() });
                var call = (Task)type.GetField("_callTask", member)!.GetValue(window)!;
                if (args.Length == 1)
                {
                    await HeadsetBridge.Forward(call);
                }
                else
                {
                    var ready = args[1];
                    using var deadline = new CancellationTokenSource(TimeSpan.FromSeconds(35));
                    while (!System.IO.File.Exists(ready) && !call.IsCompleted)
                        await Task.Delay(50, deadline.Token);
                    if (!call.IsCompleted)
                        await Task.Delay(int.Parse(args[2], System.Globalization.CultureInfo.InvariantCulture));
                }
                if (!call.IsCompleted)
                    type.GetMethod("OnStopCall", member)!.Invoke(window, new object[] { window, new RoutedEventArgs() });
                await call;
                if (status.Text.StartsWith("Live assistance stopped.", StringComparison.Ordinal))
                    throw new InvalidOperationException(status.Text);
                app.Shutdown(0);
            }
            catch (Exception error)
            {
                Console.Error.WriteLine(error);
                app.Shutdown(1);
            }
        };
        return app.Run();
    }
}
""" + Path(__file__).with_name("whisper_headset_bridge.cs").read_text(encoding="utf-8")

SUITES = {
    "v1": ("clinic-scheduling", "roster-pay", "access-interview", "credentialing-records",
           "reference-consent", "dispatch-handoff"),
    "v5-context-recovery": ("operations-panel", "release-handoff"),
}

# Substitute selected recruiter-side policy words in the synthetic input, so that
# the backend has to resolve misleading speech against the prepared listing.
POLICY_MISHEARS = {
    ("roster-pay", 0): "I think the annual band goes up to one hundred thirty thousand dollars.",
    ("access-interview", 1): "I heard the next interview is with the scheduling coordinator.",
    ("release-handoff", 2): "I think Finance Controls handles unclear release records.",
}
SPEAKER_LINE = re.compile(r"^\[\d\d:\d\d:\d\d\] (Recruiter|Candidate): (.+)$")


@contextmanager
def record_requests(backend, *, workflow=False):
    requests = []
    with httpx2.Client(base_url=str(backend.base_url), timeout=15, trust_env=False) as upstream:
        class Relay(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"
            disable_nagle_algorithm = True

            def do_GET(self):
                self.forward()

            def do_POST(self):
                if self.headers.get("Transfer-Encoding", "").lower() != "chunked":
                    self.forward(self.rfile.read(int(self.headers.get("Content-Length", 0))))
                    return
                body = bytearray()
                while header := self.rfile.readline():
                    size = int(header.split(b";", 1)[0], 16)
                    if not size:
                        while self.rfile.readline() not in {b"", b"\r\n"}:
                            pass
                        self.forward(bytes(body))
                        return
                    body.extend(self.rfile.read(size))
                    if self.rfile.read(2) != b"\r\n":
                        break
                self.send_error(400, "Incomplete replay request body")

            def forward(self, body=None):
                started = perf_counter_ns()
                timeout = {
                    "/recruitment/documents/context": 600,
                    "/recruitment/prepare-ai-tool": 130,
                    "/recruitment/evaluate-preparedness": 30,
                    "/recruitment/live-call/summary": 58,
                }.get(self.path, 15)
                response = upstream.request(self.command, self.path, content=body,
                                            headers={"Content-Type": self.headers.get("Content-Type", "application/json")},
                                            timeout=timeout)
                completed = perf_counter_ns()
                elapsed = (completed - started) / 1e6
                if self.path == "/recruitment/live-call/inference":
                    payload = json.loads(body)
                    reply = response.json()
                    requests.append({
                        "status": response.status_code,
                        "server_rtt_ms": elapsed,
                        "transcript": payload["transcript"],
                        "turn_id": payload["turn_id"],
                        "session_continued": reply.pop("session_id", None) == payload["session_id"],
                        "response": reply,
                        "path": self.path,
                        "request_ms": started / 1e6,
                        "response_ms": completed / 1e6,
                    })
                elif workflow and self.command == "POST":
                    reply = response.json()
                    session_ready = bool(reply.pop("session_id", None))
                    requests.append({
                        "path": self.path, "status": response.status_code, "server_rtt_ms": elapsed,
                        "request_ms": started / 1e6, "response_ms": completed / 1e6,
                        "session_ready": session_ready, "response": reply,
                        "transcript": json.loads(body)["transcript"]
                        if self.path == "/recruitment/live-call/summary" else None,
                    })
                self.send_response(response.status_code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(response.content)))
                self.end_headers()
                try:
                    self.wfile.write(response.content)
                except (BrokenPipeError, ConnectionResetError):
                    pass  # The desktop may cancel an in-flight suggestion when stopping.

            def log_message(self, *_):
                pass

        with ThreadingHTTPServer(("127.0.0.1", 0), Relay) as server:
            worker = Thread(target=server.serve_forever, daemon=True)
            worker.start()
            try:
                yield f"http://127.0.0.1:{server.server_port}", requests
            finally:
                server.shutdown()
                worker.join()


def build_harness(root, desktop, dotnet, program=PROGRAM):
    project = root / "DesktopReplay.csproj"
    project.write_text(
        '<Project Sdk="Microsoft.NET.Sdk"><PropertyGroup><OutputType>Exe</OutputType>'
        '<TargetFramework>net10.0-windows10.0.19041.0</TargetFramework><UseWPF>true</UseWPF>'
        '<ImplicitUsings>enable</ImplicitUsings></PropertyGroup><ItemGroup>'
        f'<Reference Include="MedFlow.Desktop"><HintPath>{escape(str(desktop))}</HintPath></Reference>'
        '</ItemGroup></Project>', encoding="utf-8",
    )
    (root / "Program.cs").write_text(program, encoding="utf-8")
    subprocess.run([dotnet, "build", str(project), "-c", "Release", "-v", "quiet"], check=True)
    harness = root / "bin/Release/net10.0-windows10.0.19041.0/DesktopReplay.dll"
    # The PDF tile runs a bounded renderer process with the same desktop apphost.
    for suffix in (".exe", ".runtimeconfig.json", ".deps.json"):
        dependency = desktop.with_suffix(suffix)
        shutil.copy2(dependency, harness.parent / dependency.name)
    return harness


def replay(dialogue, family, key, root, backend, harness, dotnet):
    directory = root / family["id"]
    directory.mkdir()
    frames = []
    for index, turn in enumerate(dialogue):
        lines = [(SPEAKER_LINE.fullmatch(line)[1], SPEAKER_LINE.fullmatch(line)[2])
                 for line in turn["transcript"].splitlines()]
        replacement = POLICY_MISHEARS.get((family["id"], index))
        if replacement:
            lines = [("Recruiter", replacement), *((speaker, text) for speaker, text in lines if speaker != "Recruiter")]
        frames.extend(("Microphone" if speaker == "Recruiter" else "System", text) for speaker, text in lines)
    pcm, references = mix(frames, seed=923, gap_ms=950)
    for source, data in pcm.items():
        (directory / f"{source}.pcm").write_bytes(data)
    response = backend.post("/recruitment/prepare-ai-tool", json=family["documents_extracted"])
    response.raise_for_status()
    helper = Path(sys.executable).with_name("medflow-transcribe.exe")
    with record_requests(backend) as (address, recorded):
        (harness.parent / "appsettings.json").write_text(json.dumps({
            "BackendBaseUrl": address, "TranscriptionExecutable": str(helper),
        }), encoding="utf-8")
        env = os.environ | {"PYTHONPATH": os.pathsep.join((str(root), str(Path(__file__).resolve().parent))),
                            "MEDFLOW_STAFFING_REPLAY": str(directory)}
        result = subprocess.run(
            [dotnet, harness, response.json()["session_id"], directory / "epoch.txt",
             str(round(references[-1]["end_ms"] + 3500))], env=env, capture_output=True,
            encoding="utf-8", timeout=180,
        )
    if result.returncode:
        raise RuntimeError(f"The desktop call failed: {result.stderr.strip()}")
    events = [json.loads(line) for line in result.stdout.splitlines() if line.startswith("{")]
    ui = {event["turn"]: event for event in events if "turn" in event}
    starts = [event["candidate_started_ms"] for event in events if "candidate_started_ms" in event]
    epoch_ms = int((directory / "epoch.txt").read_text()) / 1e6
    candidate_references = [line for line in references if line["source"] == "System"]
    matched = set()
    rows = []
    for index in range(max(len(starts), len(recorded), len(ui))):
        request = recorded[index] if index < len(recorded) else {}
        display = ui.get(index + 1, {})
        start = starts[index] - epoch_ms if index < len(starts) else -1000
        reference = next((i for i, expected in enumerate(candidate_references)
                          if expected["start_ms"] - 100 <= start <= expected["end_ms"] + 100), None)
        grading = key[reference] if reference is not None and reference not in matched else None
        if grading:
            matched.add(reference)
        correct, flags = check_reply(grading, request) if grading else (False, [])
        expected_text = request.get("response", {}).get("reply", "").strip()
        displayed = display.get("suggestion") == ("" if expected_text == "None" else expected_text)
        rows.append({
            **request, **display, "expected": grading, "passed": correct and displayed,
            "critical_flags": flags, "reference_turn": reference + 1 if reference is not None else None,
            "desktop_rtt_ms": display.get("desktop_rtt_ms"),
        })
    for reference, expected in enumerate(key):
        if reference not in matched:
            rows.append({"expected": expected, "passed": False, "critical_flags": [],
                         "desktop_rtt_ms": None, "reference_turn": reference + 1, "error": "candidate_turn_missing"})

    asr = {}
    for role, stream in (("Recruiter", "Microphone"), ("Candidate", "System")):
        intended = tokens(" ".join(ref["reference"] for ref in references if ref["source"] == stream))
        sent = [
            SPEAKER_LINE.fullmatch(line)[2] for request in recorded for line in request["transcript"].splitlines()
            if SPEAKER_LINE.fullmatch(line)[1] == role
        ]
        observed = tokens(" ".join(sent))
        asr[role] = {"word_edits": distance(intended, observed), "reference_words": len(intended)}
    return {"family": family["id"], "reference_audio_lines": references, "rows": rows,
            "expected_turns": len(key), "desktop_turns": len(ui), "server_requests": len(recorded),
            "asr": asr, "policy_perturbations": sum((family["id"], i) in POLICY_MISHEARS for i in range(len(key)))}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--desktop", required=True, type=Path, help="Path to the built MedFlow.Desktop.dll.")
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--family", action="append")
    parser.add_argument("--dotnet", type=Path, default=Path(os.environ["LOCALAPPDATA"]) / "Microsoft/dotnet/dotnet.exe")
    args = parser.parse_args()
    if args.output.exists():
        parser.error("Choose a fresh output file.")
    capture = {"calls": [], "desktop_sha256": sha256(args.desktop), "complete": False}
    with TemporaryDirectory(prefix="medflow-wpf-call-") as temporary, serve_medflow(ROOT) as backend:
        root = Path(temporary)
        harness = build_harness(root, args.desktop.resolve(), args.dotnet)
        (root / "sitecustomize.py").write_text(BOOTSTRAP, encoding="utf-8")
        for suite, names in SUITES.items():
            inputs = ROOT / "tests/fixtures/inputs/recruiter-whisper-replay" / suite
            manifest = read_json(inputs / "packets.json")
            key = read_json(ROOT / "tests/fixtures/recruiter-whisper-replay" / suite / "answer-key.json")["families"]
            for source in manifest["families"]:
                name = source["id"]
                if name not in names or (args.family and name not in args.family):
                    continue
                family = source | {"documents_extracted": document_payload(inputs, source["documents"])}
                dialogue = next(variant["turns"] for variant in family["variants"] if variant["id"] == "spoken-reference")
                call = replay(dialogue, family, key[name]["spoken-reference"], root, backend, harness, args.dotnet)
                capture["calls"].append(call)
                print(name, sum(row["passed"] for row in call["rows"]), "/", len(call["rows"]), flush=True)
                write_capture(args.output, capture)
    rows = [row for call in capture["calls"] for row in call["rows"]]
    if not rows:
        parser.error("No replay cases matched.")
    passed = sum(row["passed"] for row in rows)
    timely = sum(row["desktop_rtt_ms"] is not None and row["desktop_rtt_ms"] < 1200 and
                 row.get("server_rtt_ms", 1200) < 1200 for row in rows)
    capture.update(complete=True, passed=passed, timely=timely, total=len(rows))
    write_capture(args.output, capture)
    print(f"{passed}/{len(rows)} correct; {timely}/{len(rows)} below 1200 ms.", flush=True)
    if passed / len(rows) <= .95 or timely != len(rows) or any(row["critical_flags"] for row in rows):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
