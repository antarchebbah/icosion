param(
  [ValidateSet(
    "full-explanation",
    "without-option-explanation",
    "without-question-explanation",
    "without-all-explanation"
  )]
  [string]$ExplanationProfile = "full-explanation",
  [switch]$RemoveLegacySeed,
  [switch]$VerifyDeterminism
)

$ErrorActionPreference = "Stop"
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$appRoot = Resolve-Path -LiteralPath (Join-Path $here "..\..\icosionapp")
$builder = Join-Path $here "build_university_packs.py"
$verifier = Join-Path $appRoot "tool\question_snapshot_rebuild_verify.ps1"

$builderArguments = @(
  $builder,
  "--explanation-profile",
  $ExplanationProfile
)
if ($RemoveLegacySeed) {
  $builderArguments += "--remove-legacy-seed"
}

& python @builderArguments
if ($LASTEXITCODE -ne 0) {
  exit $LASTEXITCODE
}

if ($VerifyDeterminism) {
  & $verifier -ExplanationProfile $ExplanationProfile
  if ($LASTEXITCODE -ne 0) {
    exit $LASTEXITCODE
  }
}

Write-Host "Built the configured non-empty university question packs."
