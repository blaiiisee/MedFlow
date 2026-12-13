#nullable enable

using System.Collections.Specialized;
using System.Diagnostics;
using System.IO;
using System.Reflection;
using System.Text.Json;
using System.Text.RegularExpressions;
using System.Windows;
using System.Windows.Controls;

using MedFlow.Desktop.Views;

internal static class Runner
{
    private const BindingFlags Private = BindingFlags.Instance | BindingFlags.NonPublic;

    [STAThread]
    private static int Main(string[] args)
    {
        using var settings = JsonDocument.Parse(File.ReadAllText(args[0]));
        var inputs = settings.RootElement;
        var app = new Application { ShutdownMode = ShutdownMode.OnExplicitShutdown };
        app.Resources.MergedDictionaries.Add(new ResourceDictionary
        {
            Source = new Uri("pack://application:,,,/MedFlow.Desktop;component/Resources/Theme.xaml"),
        });
        app.Startup += async (_, _) =>
        {
            try
            {
                await RunAsync(app, inputs);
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

    private static async Task RunAsync(Application app, JsonElement inputs)
    {
        var window = new MainWindow { ShowActivated = false, ShowInTaskbar = false, Opacity = 0 };
        var type = typeof(MainWindow);
        object? Field(string name) => type.GetField(name, Private)!.GetValue(window);
        T Find<T>(string name) where T : FrameworkElement => (T)window.FindName(name);
        string Text(string name) => Find<TextBlock>(name).Text;
        void Click(string name) => ((Button)window.FindName(name)).RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
        static double Now() => Stopwatch.GetTimestamp() * 1000.0 / Stopwatch.Frequency;
        static void Emit(object item) => Console.WriteLine(JsonSerializer.Serialize(item));

        var transcript = Find<ListBox>("TranscriptList");
        ((INotifyCollectionChanged)transcript.ItemsSource).CollectionChanged += (_, change) =>
        {
            if (change.NewItems is null)
                return;
            foreach (var row in change.NewItems)
            {
                var rowType = row!.GetType();
                Emit(new { kind = "line", ms = Now(), start_ms = rowType.GetProperty("StartedMs")!.GetValue(row),
                           text = rowType.GetProperty("Text")!.GetValue(row) });
            }
        };
        var adaptive = inputs.TryGetProperty("branch_path", out var branch);
        var accepted = false;
        double? epoch = null;
        Action<int, string> observed = (turn, text) =>
        {
            var ms = Now();
            Emit(new { kind = "completion", ms, turn, text,
                       visible = Text("SuggestionText"), timing = Text("LatencyText") });
            if (adaptive && !accepted && turn == 1 && epoch is { } start
                && ms < start + inputs.GetProperty("branch_deadline_ms").GetDouble()
                && Regex.IsMatch(text, inputs.GetProperty("branch_pattern").GetString()!, RegexOptions.IgnoreCase))
            {
                File.WriteAllText(branch.GetString()!, "");
                accepted = true;
                Emit(new { kind = "used_suggestion", ms, text });
            }
        };
        type.GetEvent("LiveTurnDisplayed", Private)!.GetAddMethod(true)!.Invoke(window, new object[] { observed });
        Action<string, long> speech = (source, start) => Emit(new {
            kind = "speech_started", ms = Now(), source, start_ms = start,
            visible = Text("SuggestionText"), timing = Text("LatencyText"),
        });
        type.GetEvent("LiveSpeechStarted", Private)!.GetAddMethod(true)!.Invoke(window, new object[] { speech });

        app.MainWindow = window;
        window.Show();
        var welcome = Find<WelcomeView>("Welcome");
        var modes = Find<ModeSelectionView>("Modes");
        ((Button)welcome.FindName("ContinueButton")).RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
        ((Button)modes.FindName("RecruitButton")).RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
        if (((Button)modes.FindName("BillButton")).IsEnabled || ((Button)modes.FindName("BusinessButton")).IsEnabled)
            throw new InvalidOperationException("Unimplemented modes must be disabled.");
        // Enter just after the native picker, including file validation and local thumbnail rendering.
        foreach (var file in inputs.GetProperty("files").EnumerateObject())
        {
            var tile = Find<PdfTile>(file.Name switch
            {
                "resume" => "ResumeFile", "job_listing" => "JobListingFile",
                "recruitment_flow" => "PlaybookFile", _ => throw new InvalidDataException(file.Name)
            });
            await (Task)type.GetMethod("SelectPdfAsync", Private)!.Invoke(window, [tile, file.Value.GetString()])!;
            if (((Image)tile.FindName("Thumbnail")).Source is null)
                throw new InvalidOperationException($"Missing first page preview for {file.Name}.");
        }
        using var deadline = new CancellationTokenSource(TimeSpan.FromSeconds(700));
        Emit(new { kind = "prepare", ms = Now() });
        Click("PrepareButton");
        while ((bool)Field("_preparing")!)
            await Task.Delay(15, deadline.Token);
        var ready = Find<Button>("StartButton").IsEnabled;
        Emit(new { kind = "prepared", ms = Now(), ready, rating = Text("RatingText"),
                   summary = Text("SummaryText"), notes = Text("NotesText"), documents = Text("DocumentStatus"),
                   review = Text("ReviewStatus"), session = Text("SessionStatus") });
        if (!ready)
            return;

        Click("StartButton");
        var call = (Task)Field("_callTask")!;
        var epochPath = inputs.GetProperty("epoch_path").GetString()!;
        while (!File.Exists(epochPath) && !call.IsCompleted)
            await Task.Delay(10, deadline.Token);
        if (!call.IsCompleted)
        {
            while (epoch is null && !call.IsCompleted)
            {
                try
                {
                    if (long.TryParse(File.ReadAllText(epochPath), out var clock))
                        epoch = clock / 1e6;
                }
                catch (IOException) { }
                if (epoch is null)
                    await Task.Delay(10, deadline.Token);
            }
            if (epoch is { } started)
            {
                var target = started + inputs.GetProperty("stop_offset_ms").GetDouble();
                while (Now() < target && !call.IsCompleted)
                    await Task.Delay(5, deadline.Token);
                if (!call.IsCompleted)
                {
                    Emit(new { kind = "stop", ms = Now(), target_ms = target, epoch_ms = started });
                    Click("StopButton");
                }
            }
        }
        var editor = Find<TextBox>("HandoffEditor");
        double? draftReady = null;
        editor.IsVisibleChanged += (_, _) => { if (editor.IsVisible) draftReady = Now(); };
        await call.WaitAsync(deadline.Token);
        Emit(new { kind = "handoff", ms = draftReady ?? Now(), draft = editor.Text,
                   status = Text("HandoffStatus"), capture_status = Text("CallStatus"), branch_used = accepted });
        if (inputs.GetProperty("verify_copy").GetBoolean() && editor.IsVisible)
        {
            IDataObject? previous = null;
            var haveClipboard = false;
            var copied = false;
            string? clipboardError = null;
            try
            {
                previous = Clipboard.GetDataObject();
                haveClipboard = true;
                editor.AppendText("\nReviewed by the replay recruiter.");
                Click("CopySummaryButton");
                copied = Clipboard.GetText() == editor.Text;
            }
            catch (System.Runtime.InteropServices.ExternalException error)
            {
                clipboardError = error.GetType().Name;
            }
            finally
            {
                if (haveClipboard)
                {
                    if (previous is null)
                        Clipboard.Clear();
                    else
                        Clipboard.SetDataObject(previous, true);
                }
            }
            Emit(new { kind = "clipboard", passed = copied, error = clipboardError, status = Text("CopyStatus") });
        }
        Emit(new { kind = "memory", desktop_peak_bytes = Process.GetCurrentProcess().PeakWorkingSet64 });
    }
}
