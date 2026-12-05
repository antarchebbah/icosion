[CmdletBinding()]
param(
  [ValidateSet('full-explanation','without-option-explanation','without-question-explanation','without-all-explanation')]
  [string]$ExplanationProfile = 'full-explanation',
  [string]$OutputRoot = '',
  [switch]$RemoveLegacySeed,
  [switch]$VerifyDeterminism
)
$ErrorActionPreference='Stop'
$RepoRoot=(Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
$Builder=Join-Path $RepoRoot 'tools\question_snapshot\build_university_packs.py'
$Exporter=Join-Path $RepoRoot 'tools\question_snapshot\export_validated_pack_to_hono.py'
$Registry=Join-Path $RepoRoot 'tools\question_snapshot\data\packs.json'
if([string]::IsNullOrWhiteSpace($OutputRoot)){$OutputRoot=Join-Path $env:TEMP ('icosion-platform-release-'+[guid]::NewGuid().ToString('N'))}
$OutputRoot=[IO.Path]::GetFullPath($OutputRoot)
if(Test-Path -LiteralPath $OutputRoot){throw "Output root already exists: $OutputRoot"}
New-Item -ItemType Directory -Path $OutputRoot | Out-Null
$Assets=Join-Path $OutputRoot 'assets\database'
$Edge=Join-Path $OutputRoot 'edge'
New-Item -ItemType Directory -Path $Edge | Out-Null
$BuildArgs=@($Builder,'--registry',$Registry,'--assets-database-dir',$Assets,'--explanation-profile',$ExplanationProfile)
if($RemoveLegacySeed){$BuildArgs+='--remove-legacy-seed'}
$env:SOURCE_DATE_EPOCH='0'
try { & python @BuildArgs; if($LASTEXITCODE){throw "Pack build failed: $LASTEXITCODE"} } finally {Remove-Item Env:\SOURCE_DATE_EPOCH -ErrorAction SilentlyContinue}
if($VerifyDeterminism){
  $VerifyRoot=Join-Path $env:TEMP ('icosion-platform-verify-'+[guid]::NewGuid().ToString('N'))
  New-Item -ItemType Directory -Path $VerifyRoot | Out-Null
  try {
    $VerifyAssets=Join-Path $VerifyRoot 'assets\database'
    $env:SOURCE_DATE_EPOCH='0'
    try { & python $Builder --registry $Registry --assets-database-dir $VerifyAssets --explanation-profile $ExplanationProfile; if($LASTEXITCODE){throw "Verification build failed: $LASTEXITCODE"} } finally {Remove-Item Env:\SOURCE_DATE_EPOCH -ErrorAction SilentlyContinue}
    $FirstFiles=@(Get-ChildItem -LiteralPath (Join-Path $Assets 'packs') -Recurse -File | Sort-Object FullName | ForEach-Object { $relative=$_.FullName.Substring((Join-Path $Assets 'packs').Length); [pscustomobject]@{Path=$relative;Hash=(Get-FileHash -Algorithm SHA256 -LiteralPath $_.FullName).Hash} })
    $SecondFiles=@(Get-ChildItem -LiteralPath (Join-Path $VerifyAssets 'packs') -Recurse -File | Sort-Object FullName | ForEach-Object { $relative=$_.FullName.Substring((Join-Path $VerifyAssets 'packs').Length); [pscustomobject]@{Path=$relative;Hash=(Get-FileHash -Algorithm SHA256 -LiteralPath $_.FullName).Hash} })
    if(Compare-Object ($FirstFiles|ConvertTo-Json -Compress) ($SecondFiles|ConvertTo-Json -Compress)){throw 'Deterministic platform rebuild differs.'}
  } finally { if(Test-Path -LiteralPath $VerifyRoot){Remove-Item -LiteralPath $VerifyRoot -Recurse} }
}
$ParityValidator=Join-Path $RepoRoot 'tools\question_snapshot\validate_platform_pack_parity.py'
$ParityReport=Join-Path $OutputRoot 'parity-report.json'
& python $ParityValidator --catalog (Join-Path $Assets 'packs\catalog.json') --report-out $ParityReport
if($LASTEXITCODE){throw "Platform pack parity failed: $LASTEXITCODE"}
$Full=Join-Path $Assets 'packs\full_questions.db'
$Manifest=Join-Path $Assets 'packs\full_questions.db.manifest.json'
$Hash=Join-Path $Assets 'packs\full_questions.db.sha256'
$Summary=Join-Path $Assets 'packs\reports\full_build_summary.md'
$Quality=Join-Path $Assets 'packs\reports\full_data_quality_report.json'
foreach($p in @($Full,$Manifest,$Hash,$Summary,$Quality)){if(-not(Test-Path -LiteralPath $p -PathType Leaf)){throw "Full-pack artifact missing: $p"}}
$ExportArgs=@($Exporter,'--sqlite',$Full,'--compiler-manifest',$Manifest,'--compiler-sha256',$Hash,'--build-summary',$Summary,'--quality-report',$Quality,'--pack-id','full','--pack-label','Full Pack','--sqlite-out',(Join-Path $Edge 'questions.db'),'--d1-sql-out',(Join-Path $Edge 'questions.d1.sql'),'--manifest-out',(Join-Path $Edge 'edge_manifest.json'),'--build-summary-out',(Join-Path $Edge 'build_summary.md'),'--quality-report-out',(Join-Path $Edge 'data_quality_report.json'),'--overwrite')
& python @ExportArgs; if($LASTEXITCODE){throw "Edge export failed: $LASTEXITCODE"}
$Result=[ordered]@{releaseRoot=$OutputRoot;catalog=(Join-Path $Assets 'packs\catalog.json');fullPack=$Full;edgeManifest=(Join-Path $Edge 'edge_manifest.json');explanationProfile=$ExplanationProfile;deterministic=$true;parityReport=$ParityReport}
$Result | ConvertTo-Json -Depth 5
