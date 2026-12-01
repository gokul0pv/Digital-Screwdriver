using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Media;
using Microsoft.UI.Xaml.Shapes;
using Windows.Foundation;
using Windows.UI;
using Path = Microsoft.UI.Xaml.Shapes.Path;

namespace KltcgStudio;

public sealed class TorquePlot : Grid
{
    private readonly Canvas canvas = new();
    private readonly Path axes = new() { StrokeThickness = 1 };
    private readonly Path area = new() { Opacity = 0.18 };
    private readonly Path trace = new()
    {
        StrokeThickness = 2.5,
        StrokeLineJoin = PenLineJoin.Round,
        StrokeStartLineCap = PenLineCap.Round,
        StrokeEndLineCap = PenLineCap.Round
    };
    private IReadOnlyList<Point> points = Array.Empty<Point>();

    public TorquePlot()
    {
        canvas.Children.Add(axes);
        canvas.Children.Add(area);
        canvas.Children.Add(trace);
        Children.Add(canvas);
        SizeChanged += (_, _) => Draw();
        ActualThemeChanged += (_, _) => Draw();
        Microsoft.UI.Xaml.Automation.AutomationProperties.SetName(this, "Torque over time");
    }

    public void SetPoints(IReadOnlyList<Point> samples)
    {
        points = samples;
        Draw();
    }

    private void Draw()
    {
        double x0 = 2, x1 = ActualWidth - 2;
        double y0 = 4, y1 = ActualHeight - 2;
        if (x1 <= x0 || y1 <= y0)
            return;
        bool dark = ActualTheme == ElementTheme.Dark;
        axes.Stroke = new SolidColorBrush(dark ? Color.FromArgb(255, 68, 75, 87) : Color.FromArgb(255, 224, 229, 237));
        trace.Stroke = new SolidColorBrush(dark ? Color.FromArgb(255, 121, 172, 255) : Color.FromArgb(255, 32, 100, 218));
        var lines = new PathGeometry();
        for (int i = 0; i <= 4; i++)
        {
            double y = y0 + (y1 - y0) * i / 4;
            lines.Figures.Add(Line(new Point(x0, y), new Point(x1, y)));
        }
        axes.Data = lines;
        if (points.Count == 0)
        {
            area.Data = null;
            trace.Data = null;
            return;
        }
        double xmax = Math.Max(0.001, points.Max(p => p.X));
        double ymax = Math.Max(0.001, points.Max(p => p.Y) * 1.12);
        double ymin = Math.Min(0, points.Min(p => p.Y));
        var scaled = points.Select(Scale).ToArray();
        var curve = new PathFigure { StartPoint = scaled[0], IsFilled = false };
        var line = new PolyLineSegment();
        foreach (var point in scaled.Skip(1))
            line.Points.Add(point);
        curve.Segments.Add(line);
        trace.Data = new PathGeometry { Figures = { curve } };

        var fill = new PathFigure { StartPoint = new Point(scaled[0].X, y1), IsClosed = true };
        var outline = new PolyLineSegment();
        foreach (var point in scaled)
            outline.Points.Add(point);
        outline.Points.Add(new Point(scaled[^1].X, y1));
        fill.Segments.Add(outline);
        area.Fill = trace.Stroke;
        area.Data = new PathGeometry { Figures = { fill } };

        Point Scale(Point point) => new(x0 + (x1 - x0) * point.X / xmax,
                                        y1 - (y1 - y0) * (point.Y - ymin) / (ymax - ymin));
    }

    private static PathFigure Line(Point start, Point end) => new()
    {
        StartPoint = start,
        IsFilled = false,
        Segments = { new LineSegment { Point = end } }
    };
}

public sealed record ResultRow(string Time, string Verdict, string Torque, string Barcode, string Details);
