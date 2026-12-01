[CmdletBinding()]
param()

$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName PresentationCore
$culture = [System.Globalization.CultureInfo]::InvariantCulture
[xml]$sprite = Get-Content (Join-Path $PSScriptRoot 'Assets\StudioIcons.svg') -Raw -Encoding UTF8

# WinUI PathIcon fills a path. Widen SVG strokes into filled outlines at
# authoring time, leaving the app with native XAML geometry and no SVG parser.
$xaml = [Collections.Generic.List[string]]::new()
$xaml.Add('<ResourceDictionary xmlns="http://schemas.microsoft.com/winfx/2006/xaml/presentation"')
$xaml.Add('                    xmlns:x="http://schemas.microsoft.com/winfx/2006/xaml">')
$xaml.Add('    <!-- Generated from Assets/StudioIcons.svg with compile_icons.ps1. -->')
$xaml.Add('    <Style x:Key="StudioIcon" TargetType="PathIcon">')
$xaml.Add('        <Setter Property="Width" Value="18" />')
$xaml.Add('        <Setter Property="Height" Value="18" />')
$xaml.Add('    </Style>')
foreach ($icon in $sprite.DocumentElement.ChildNodes | Where-Object LocalName -eq 'symbol') {
    $stroke = $icon.GetAttribute('stroke-width')
    if (!$stroke) { $stroke = $sprite.DocumentElement.GetAttribute('stroke-width') }
    $pen = [System.Windows.Media.Pen]::new(
        [System.Windows.Media.Brushes]::Black, [double]::Parse($stroke, $culture))
    $pen.StartLineCap = [System.Windows.Media.PenLineCap]::Round
    $pen.EndLineCap = [System.Windows.Media.PenLineCap]::Round
    $pen.LineJoin = [System.Windows.Media.PenLineJoin]::Round
    $data = foreach ($path in $icon.ChildNodes | Where-Object LocalName -eq 'path') {
        $outline = [System.Windows.Media.Geometry]::Parse($path.GetAttribute('d')).GetWidenedPathGeometry(
            $pen, 0.06, [System.Windows.Media.ToleranceType]::Absolute)
        $figures = $outline.ToString($culture) -replace '^F[01]\s*', ''
        [regex]::Replace($figures, '-?\d+\.\d+(?:[Ee][+-]?\d+)?', {
            param($match)
            [double]::Parse($match.Value, $culture).ToString('0.##', $culture)
        })
    }
    $key = $icon.GetAttribute('id')
    $separator = [Environment]::NewLine + '        '
    $xaml.Add("    <x:String x:Key=""StudioPath$key"">F1 $($data -join $separator)</x:String>")
}
$xaml.Add('</ResourceDictionary>')
[IO.File]::WriteAllLines((Join-Path $PSScriptRoot 'StudioIcons.xaml'), $xaml, [Text.UTF8Encoding]::new($false))
