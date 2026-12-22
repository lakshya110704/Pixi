# Adds one slide to the open PowerPoint presentation (starts PowerPoint / a new presentation if needed). The text arrives as parameters and is only ever set as slide text.
param([string]$Title, [string]$Body = "")
$app = New-Object -ComObject PowerPoint.Application
$app.Visible = -1
if ($app.Presentations.Count -eq 0) { $null = $app.Presentations.Add() }
$pres = $app.ActivePresentation
$first = ($pres.Slides.Count -eq 0)
$layout = if ($first -or -not $Body) { 1 } else { 2 }   # 1 = title slide, 2 = title and content
$slide = $pres.Slides.AddSlide($pres.Slides.Count + 1, $pres.SlideMaster.CustomLayouts.Item($layout))
$slide.Shapes.Item(1).TextFrame.TextRange.Text = $Title
if ($Body -and $slide.Shapes.Count -ge 2) { $slide.Shapes.Item(2).TextFrame.TextRange.Text = $Body }
$app.ActiveWindow.View.GotoSlide($slide.SlideIndex)
"Added slide $($slide.SlideIndex) '$Title'. It is not saved yet."
