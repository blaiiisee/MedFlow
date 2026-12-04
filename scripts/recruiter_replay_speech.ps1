[Console]::InputEncoding = [System.Text.UTF8Encoding]::new($false)
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Speech

$clips = ConvertFrom-Json -InputObject ([Console]::In.ReadToEnd())
$format = [System.Speech.AudioFormat.SpeechAudioFormatInfo]::new(
    16000, [System.Speech.AudioFormat.AudioBitsPerSample]::Sixteen,
    [System.Speech.AudioFormat.AudioChannel]::Mono
)
$synth = [System.Speech.Synthesis.SpeechSynthesizer]::new()
try {
    $voices = @($synth.GetInstalledVoices() | Where-Object { $_.Enabled -and $_.VoiceInfo.Culture.Name -like 'en-*' })
    if (!$voices.Count) { throw 'Install an English Windows speech voice before replay.' }
    foreach ($clip in $clips) {
        $voiceIndex = if ($clip.speaker -eq 'Recruiter' -and $voices.Count -gt 1) { 1 } else { 0 }
        $synth.SelectVoice($voices[$voiceIndex].VoiceInfo.Name)
        $buffer = [System.IO.MemoryStream]::new()
        try {
            $synth.SetOutputToAudioStream($buffer, $format)
            $synth.Speak([string]$clip.text)
            $synth.SetOutputToNull()
            [Console]::WriteLine([Convert]::ToBase64String($buffer.ToArray()))
        } finally {
            $buffer.Dispose()
        }
    }
} finally {
    $synth.Dispose()
}
