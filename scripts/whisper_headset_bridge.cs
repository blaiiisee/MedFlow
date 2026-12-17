
// The live benchmark runs WindowsAudioInput and whisper.cpp in the Python
// controller. Feed their normal JSON events into the WPF transcription process.
internal static class HeadsetBridge
{
    private static string Name => Environment.GetEnvironmentVariable("MEDFLOW_BENCH_PIPE")
        ?? throw new InvalidOperationException("Missing benchmark pipe.");

    public static int RunHelper()
    {
        using var pipe = new System.IO.Pipes.NamedPipeClientStream(".", Name, System.IO.Pipes.PipeDirection.In);
        pipe.Connect(15000);
        using var reader = new System.IO.StreamReader(pipe);
        Console.WriteLine("{\"type\":\"ready\"}");
        while (reader.ReadLine() is string line)
            Console.WriteLine(line);
        if (Console.Read() != 'S')
            return 1;
        Console.WriteLine("{\"type\":\"stopped\"}");
        return 0;
    }

    public static async Task Forward(Task call)
    {
        using var pipe = new System.IO.Pipes.NamedPipeServerStream(Name, System.IO.Pipes.PipeDirection.Out,
            1, System.IO.Pipes.PipeTransmissionMode.Byte,
            System.IO.Pipes.PipeOptions.Asynchronous | System.IO.Pipes.PipeOptions.CurrentUserOnly);
        using var deadline = new CancellationTokenSource(TimeSpan.FromSeconds(20));
        var connected = pipe.WaitForConnectionAsync(deadline.Token);
        if (await Task.WhenAny(connected, call) == call)
            throw new InvalidOperationException("Desktop closed during startup.");
        await connected;
        await Task.Run(() =>
        {
            using var writer = new System.IO.StreamWriter(pipe) { AutoFlush = true };
            Console.WriteLine("{\"bridge_ready\":true}");
            while (Console.ReadLine() is string line)
                writer.WriteLine(line);
        });
    }
}
