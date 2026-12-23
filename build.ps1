#Requires -Version 7.4
param([Parameter(Mandatory)][string]$Game)
$ErrorActionPreference='Stop'
$Game=(Resolve-Path -LiteralPath $Game).Path
if ((Get-Content -Raw -LiteralPath (Join-Path $Game 'release_info.json')|ConvertFrom-Json).commit -ne 'cc1f9462'){throw 'Expected STS2 v0.111.1'}
$d=Join-Path $Game 'data_sts2_windows_x86_64'
$md=Join-Path $PSScriptRoot 'build/TogetherLink'
New-Item -ItemType Directory -Force $md|Out-Null
'{"id":"TogetherLink","name":"TogetherLink","author":"Local","description":"AiTeammate 2.5.1 local chat and decision channel","version":"1.3.0","min_game_version":"0.111.1","has_dll":true,"has_pck":false,"affects_gameplay":false,"dependencies":[{"id":"AiTeammate"}]}'|Set-Content "$md/TogetherLink.json" -Encoding utf8NoBOM
$metadata=foreach($lib in "System.Private.CoreLib","System.Runtime","System.Collections","System.Threading","System.Text.Json","netstandard","GodotSharp","sts2","0Harmony","System.Memory","System.Reflection.Emit","System.Reflection.Emit.ILGeneration","System.Reflection.Emit.Lightweight","System.Runtime.InteropServices"){
 [Microsoft.CodeAnalysis.MetadataReference]::CreateFromFile("$d/$lib.dll")
}
$src=[Microsoft.CodeAnalysis.CSharp.CSharpSyntaxTree]::ParseText([string](Get-Content -LiteralPath (Join-Path $PSScriptRoot src/Link.cs) -Raw))
$opt=[Microsoft.CodeAnalysis.CSharp.CSharpCompilationOptions]::new([Microsoft.CodeAnalysis.OutputKind]::DynamicallyLinkedLibrary)
$assembly=[Microsoft.CodeAnalysis.CSharp.CSharpCompilation]::Create("TogetherLink",[Microsoft.CodeAnalysis.SyntaxTree[]]@($src),[Microsoft.CodeAnalysis.MetadataReference[]]$metadata,$opt)
$ms=[IO.MemoryStream]::new()
$res=$assembly.Emit($ms)
if(!$res.Success){$res.Diagnostics|ForEach-Object {$_.ToString()};throw 'build failed'}
[IO.File]::WriteAllBytes("$((Resolve-Path $md).Path)/TogetherLink.dll",$ms.ToArray())
$ms.Dispose()





@{
    game=$Game
    dll=(Get-FileHash -LiteralPath "$md/TogetherLink.dll").Hash.ToLowerInvariant()
    manifest=(Get-FileHash -LiteralPath "$md/TogetherLink.json").Hash.ToLowerInvariant()
}|ConvertTo-Json|Set-Content -LiteralPath "$PSScriptRoot/build/local.json" -Encoding utf8NoBOM
Write-Host "Built $md. Copy the folder to the game mods directory with the game closed."
