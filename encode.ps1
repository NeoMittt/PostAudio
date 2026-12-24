param($SourcePath,$TargetPath,[int]$Rate,[int]$Kbps)
$ErrorActionPreference = "Stop"
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$fileType = [Windows.Storage.StorageFile,Windows.Storage,ContentType=WindowsRuntime]
$profileType = [Windows.Media.MediaProperties.MediaEncodingProfile,Windows.Media.MediaProperties,ContentType=WindowsRuntime]
$transcoder = [Windows.Media.Transcoding.MediaTranscoder,Windows.Media.Transcoding,ContentType=WindowsRuntime]::new()
$methods = [System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object { $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 }
function Get-AsyncResult($operation,$type,$kind='IAsyncOperation') {
    $method = $methods | Where-Object { $_.GetParameters()[0].ParameterType.Name -eq ($kind + '`1') }
    $task = $method.MakeGenericMethod($type).Invoke($null,@($operation))
    $task.GetAwaiter().GetResult()
}
$src = [System.IO.WindowsRuntimeStreamExtensions]::AsRandomAccessStream([IO.File]::OpenRead($SourcePath))
$dst = [System.IO.WindowsRuntimeStreamExtensions]::AsRandomAccessStream([IO.File]::OpenWrite($TargetPath))
if ($TargetPath.EndsWith('.mp3')) {
    $profile = $profileType::CreateMp3('High')
    $profile.Audio.Bitrate = $Kbps * 1000
} elseif ($TargetPath.EndsWith('.flac')) {
    $profile = $profileType::CreateFlac('High')
    $profile.Audio.BitsPerSample = 16
} else {
    $profile = $profileType::CreateWav('High')
    $profile.Audio.BitsPerSample = 16
}
$profile.Audio.ChannelCount = 2
$profile.Audio.SampleRate = $Rate
$prepared = Get-AsyncResult ($transcoder.PrepareStreamTranscodeAsync($src,$dst,$profile)) ([Windows.Media.Transcoding.PrepareTranscodeResult])
if (!$prepared.CanTranscode) { throw $prepared.FailureReason }
Get-AsyncResult ($prepared.TranscodeAsync()) ([double]) 'IAsyncActionWithProgress'
$dst.Dispose()
$src.Dispose()
