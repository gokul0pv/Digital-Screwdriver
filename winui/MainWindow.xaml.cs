using System.Collections.ObjectModel;
using System.Globalization;
using System.Runtime.InteropServices;
using System.Text.Json;
using Microsoft.UI;
using Microsoft.UI.Dispatching;
using Microsoft.UI.Windowing;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Input;
using Microsoft.UI.Xaml.Media;
using Windows.Foundation;
using VirtualKey = Windows.System.VirtualKey;

namespace KltcgStudio;

public sealed partial class MainWindow : Window
{
    private readonly ObservableCollection<ResultRow> recent = new();
    private readonly ObservableCollection<ResultRow> results = new();
    private readonly Dictionary<string, JsonElement> state = new();
    private readonly Dictionary<string, FrameworkElement> fieldControls = new();
    private readonly Dictionary<string, FrameworkElement> pages = new();
    private readonly List<string> consoleLines = new();
    private readonly DispatcherQueueTimer updates;
    private readonly DispatcherQueueTimer scanTimer;
    private readonly DispatcherQueueTimer globalScanTimer;
    private readonly TorquePlot plot = new();
    private readonly SolidColorBrush passBrush = new();
    private readonly SolidColorBrush failBrush = new();
    private readonly SolidColorBrush verdictSurface = new();
    private readonly SolidColorBrush verdictBadgeFill = new();
    private readonly SolidColorBrush verdictInk = new();
    private readonly SolidColorBrush verdictIconInk = new();
    private readonly Windows.UI.ViewManagement.AccessibilitySettings accessibility = new();
    private string verdictStyle = "";
    private int metricColumns = 3;
    private ControllerService? service;
    private JsonElement definitions, connection, preferences, unitDefinitions;
    private bool ready, closing, closed, dialogOpen;
    private string role = "", page = "dashboard", scanBuffer = "";
    private ListView? dataLog;
    private CheckBox? logAutoScroll, logAutoSave;
    private TextBlock? logSummary;
    private bool updatingAutoSave;
    private long previousScanKey;
    private TextBlock? consoleOutput, consoleHeaders;
    private ScrollViewer? consoleScroll;
    private JsonElement latestHeaders;
    private bool consoleDirty;

    public MainWindow()
    {
        InitializeComponent();
        SetIcon(LinkStatusIcon, "LinkWaiting");
        SetIcon(SignInIcon, "Lock");
        SetIcon(VerdictIcon, "TorqueSetup");
        string iconPath = Path.Combine(AppContext.BaseDirectory, "Assets", "StudioLogo.ico");
        if (File.Exists(iconPath))
            AppWindow.SetIcon(iconPath);
        PlotHost.Children.Add(plot);
        VerdictCard.Background = verdictSurface;
        VerdictBadge.Background = verdictBadgeFill;
        Verdict.Foreground = VerdictLabel.Foreground = VerdictDetail.Foreground = verdictInk;
        VerdictIcon.Foreground = verdictIconInk;
        var area = DisplayArea.GetFromWindowId(AppWindow.Id, DisplayAreaFallback.Primary).WorkArea;
        double scale = Math.Max(96u, GetDpiForWindow(WinRT.Interop.WindowNative.GetWindowHandle(this))) / 96.0;
        int designWidth = (int)(1380 * scale), designHeight = (int)(920 * scale);
        // Leave a margin: a normal window exactly the size of the work area puts its frame on the
        // screen edge, where small or overscanned panels (1360x768 HDMI) hide it.
        int width = Math.Min(area.Width - (int)(24 * scale), designWidth);
        int height = Math.Min(area.Height - (int)(24 * scale), designHeight);
        AppWindow.MoveAndResize(new Windows.Graphics.RectInt32(
            area.X + (area.Width - width) / 2, area.Y + (area.Height - height) / 2, width, height));
        // On a screen smaller than the design size, open maximized like the classic window:
        // the system then fits the frame to the work area.
        if ((area.Width < designWidth || area.Height < designHeight) &&
            AppWindow.Presenter is OverlappedPresenter presenter)
            presenter.Maximize();
        AppWindow.Closing += OnClosing;
        Root.ActualThemeChanged += (_, _) => UpdateColours();
        UpdateColours();
        Recent.ItemsSource = recent;

        updates = DispatcherQueue.CreateTimer();
        updates.Interval = TimeSpan.FromMilliseconds(33);
        updates.Tick += (_, _) => DrainEvents();
        scanTimer = DispatcherQueue.CreateTimer();
        scanTimer.IsRepeating = false;
        scanTimer.Interval = TimeSpan.FromMilliseconds(150);
        scanTimer.Tick += (_, _) => SubmitScan();
        globalScanTimer = DispatcherQueue.CreateTimer();
        globalScanTimer.IsRepeating = false;
        globalScanTimer.Interval = scanTimer.Interval;
        globalScanTimer.Tick += (_, _) => FinishGlobalScan();
        Root.CharacterReceived += OnCharacter;
        Root.PreviewKeyDown += OnGlobalScanSuffix;
        Navigation.SelectedItem = DashboardItem;
        Root.Loaded += (_, _) => FocusScanner();
        try
        {
            service = new ControllerService();
            updates.Start();
        }
        catch (Exception error) when (error is System.ComponentModel.Win32Exception or InvalidOperationException)
        {
            ShowNotice("Could not start the controller service",
                       $"Install Python 3.9+ and pyserial, then reopen Studio. {error.Message}", InfoBarSeverity.Error);
        }
    }

    [DllImport("user32.dll")]
    private static extern uint GetDpiForWindow(nint window);

    private async void OnClosing(AppWindow sender, AppWindowClosingEventArgs args)
    {
        if (closed || service is null)
            return;
        args.Cancel = true;
        if (closing)
            return;
        closing = true;
        updates.Stop();
        await service.DisposeAsync();
        closed = true;
        Close();
    }

    private Task SendAsync<T>(T request) => service?.SendAsync(request) ?? Task.CompletedTask;

    private void DrainEvents()
    {
        if (service is null)
            return;
        JsonElement latestCurve = default;
        for (int i = 0; i < 350 && service.Events.TryDequeue(out var message); i++)
        {
            try
            {
                HandleEvent(message, ref latestCurve);
            }
            catch (Exception error)
            {
                ReportUiError(error);
            }
        }
        try
        {
            if (latestCurve.ValueKind == JsonValueKind.Array)
            {
                var samples = latestCurve.EnumerateArray()
                    .Select(p => new Point(p[0].GetDouble(), p[1].GetDouble())).ToArray();
                plot.SetPoints(samples);
                ClearCurve.IsEnabled = samples.Length > 0;
                CurveEmpty.Visibility = ClearCurve.IsEnabled ? Visibility.Collapsed : Visibility.Visible;
                CurveSummary.Text = ClearCurve.IsEnabled ? $"Peak {samples.Max(p => p.Y):0.000}" : "";
            }
            if (consoleDirty && page == "console" && consoleOutput is not null)
                RefreshConsole();
        }
        catch (Exception error)
        {
            ReportUiError(error);
        }
    }

    // An exception escaping a DispatcherQueue timer tick ends the process (stowed exception
    // 0xC000027B) without reaching Application.UnhandledException. Keep the station running,
    // log the failure and tell the user once.
    private bool uiErrorShown;

    private void ReportUiError(Exception error)
    {
        App.LogFailure(error);
        if (uiErrorShown)
            return;
        uiErrorShown = true;
        ShowNotice("Display error", $"{error.GetType().Name}: {error.Message} (details in winui-errors.log)",
                   InfoBarSeverity.Warning);
    }

    private void HandleEvent(JsonElement message, ref JsonElement latestCurve)
    {
        {
            switch (message.GetProperty("event").GetString())
            {
                case "init":
                    definitions = message.GetProperty("forms");
                    unitDefinitions = message.GetProperty("units");
                    connection = message.GetProperty("connection");
                    preferences = message.GetProperty("preferences");
                    ApplyTheme(Text(preferences.GetProperty("theme")));
                    ApplyBlur(preferences.GetProperty("window_blur").GetBoolean());
                    ready = true;
                    break;
                case "state":
                    foreach (var property in message.GetProperty("values").EnumerateObject())
                    {
                        state[property.Name] = property.Value;
                        ApplyField(property.Name, property.Value);
                    }
                    UpdateDashboard();
                    break;
                case "curve":
                    latestCurve = message.GetProperty("points");
                    break;
                case "result":
                    AddResult(message.GetProperty("row"));
                    break;
                case "clear_results":
                    results.Clear();
                    recent.Clear();
                    RecentEmpty.Visibility = Visibility.Visible;
                    UpdateLogSummary();
                    break;
                case "frames":
                    foreach (var line in message.GetProperty("lines").EnumerateArray())
                        consoleLines.Add(Text(line));
                    if (consoleLines.Count > 400)
                        consoleLines.RemoveRange(0, consoleLines.Count - 400);
                    latestHeaders = message.GetProperty("headers");
                    consoleDirty = true;
                    break;
                case "confirm":
                    _ = ConfirmWriteAsync(message);
                    break;
                case "notice":
                    if (Text(message.GetProperty("text")) == "Invalid role or password.")
                        NavigateAfterSignIn = null;
                    ShowNotice(Text(message.GetProperty("title")), Text(message.GetProperty("text")),
                        Text(message.GetProperty("level")) switch
                        {
                            "error" => InfoBarSeverity.Error,
                            "success" => InfoBarSeverity.Success,
                            _ => InfoBarSeverity.Informational
                        });
                    break;
                case "fatal":
                    ShowNotice(Text(message.GetProperty("title")), Text(message.GetProperty("text")), InfoBarSeverity.Error);
                    LinkText.Text = "Service offline";
                    SetIcon(LinkStatusIcon, "LinkError");
                    LinkStatusIcon.Foreground = failBrush;
                    ready = false;
                    break;
            }
        }
    }

    private static string Text(JsonElement value) => value.ValueKind switch
    {
        JsonValueKind.String => value.GetString() ?? "",
        JsonValueKind.Undefined or JsonValueKind.Null => "",
        _ => value.ToString()
    };

    private string StateText(string key, string fallback = "")
    {
        string value = state.TryGetValue(key, out var item) ? Text(item) : "";
        return value.Length == 0 ? fallback : value;
    }

    private void UpdateDashboard()
    {
        string linkStatus = "searching";
        if (state.TryGetValue("link", out var link))
        {
            LinkText.Text = Text(link.GetProperty("text"));
            ToolTipService.SetToolTip(ConnectionButton, LinkText.Text);
            linkStatus = Text(link.GetProperty("status"));
            SetIcon(LinkStatusIcon, linkStatus switch
            {
                "online" => "Link",
                "error" => "LinkError",
                "searching" => "LinkWaiting",
                _ => "LinkOff"
            });
            LinkStatusIcon.Foreground = linkStatus switch
            {
                "online" => passBrush,
                "error" => failBrush,
                "searching" => ThemeBrush("AccentFillColorDefaultBrush"),
                _ => ThemeBrush("TextFillColorSecondaryBrush")
            };
        }
        if (state.TryGetValue("counts", out var counts))
        {
            GoodCount.Text = Text(counts.GetProperty("OK"));
            BadCount.Text = Text(counts.GetProperty("NG"));
            BatchCount.Text = Text(counts.GetProperty("OKALL"));
        }
        string result = StateText("verdict");
        Verdict.Text = result.Length > 0 ? result : linkStatus switch
        {
            "online" => "Ready",
            "searching" => "Connecting…",
            _ => "Controller offline"
        };
        VerdictDetail.Text = StateText("verdict_detail", linkStatus switch
        {
            "online" => "Waiting for the first tightening.",
            "searching" => "Waiting for the controller to respond.",
            _ => "Open Connection to check the controller link."
        });
        // A green OK from before a link drop must not look live.
        VerdictLabel.Text = result.Length > 0 && linkStatus != "online"
            ? "Last tightening · controller offline" : "Latest tightening";
        VerdictCard.Opacity = result.Length > 0 && linkStatus != "online" ? 0.55 : 1;
        SetVerdictStyle(result);
        ActivePart.Text = StateText("barcode", "No active part");
        PartFile.Text = StateText("part_file");
        PartFile.Visibility = PartFile.Text.Length > 0 ? Visibility.Visible : Visibility.Collapsed;
        string scanNote = StateText("scan_note", "Scan a barcode to start a part record.");
        ScanStatus.Text = scanNote.StartsWith("Logging →", StringComparison.Ordinal) ? "Scanner ready" : scanNote;
        ToolTipService.SetToolTip(PartFile, PartFile.Text);
        SetMetric("setpoint", SetpointValue, SetpointDetail);
        SetMetric("torque", TorqueValue, TorqueDetail);
        SetMetric("unit", UnitValue, UnitDetail);
        SetMetric("screw", ScrewsValue, ScrewsDetail);
        SetMetric("time", DurationValue, DurationDetail);
        SetMetric("thread", ThreadValue, ThreadDetail);
        JobMetrics.Text = $"Job / sequence {StateText("jobseq", "—")}    ·    Program {StateText("program", "—")}    ·    Device {StateText("device_id", "—")}";
        UpdateLogSummary();
        string nextRole = StateText("role");
        if (nextRole != role)
        {
            role = nextRole;
            SignInLabel.Text = role.Length == 0 ? "Sign in" : $"{TitleCase(role)} · Sign out";
            SetIcon(SignInIcon, role.Length == 0 ? "Lock" : "Unlock");
            Microsoft.UI.Xaml.Automation.AutomationProperties.SetName(SignInButton, SignInLabel.Text);
            if (NavigateAfterSignIn is { Tag: string destination } item && AccessFor(destination) is { } access && HasAccess(access))
                Navigation.SelectedItem = item;
            NavigateAfterSignIn = null;
            if (AccessFor(page) is { } required && !HasAccess(required))
                Navigation.SelectedItem = DashboardItem;
        }
    }

    private void UpdateColours()
    {
        bool dark = Root.ActualTheme == ElementTheme.Dark;
        passBrush.Color = dark ? Colors.LightGreen : Microsoft.UI.ColorHelper.FromArgb(255, 14, 104, 61);
        failBrush.Color = dark ? Colors.LightCoral : Microsoft.UI.ColorHelper.FromArgb(255, 178, 35, 55);
        verdictStyle = "";
        if (AppWindowTitleBar.IsCustomizationSupported() && !accessibility.HighContrast)
        {
            var bar = AppWindow.TitleBar;
            bar.BackgroundColor = bar.ButtonBackgroundColor = Rgb(dark ? 0x0B1424u : 0xEEF3FAu);
            bar.InactiveBackgroundColor = bar.ButtonInactiveBackgroundColor = bar.BackgroundColor;
            bar.ForegroundColor = bar.ButtonForegroundColor = Rgb(dark ? 0xF1F6FFu : 0x17273Du);
            bar.InactiveForegroundColor = bar.ButtonInactiveForegroundColor = Rgb(dark ? 0xACC0DAu : 0x4D617Au);
            bar.ButtonHoverBackgroundColor = Rgb(dark ? 0x192841u : 0xDCE6F3u);
            bar.ButtonHoverForegroundColor = bar.ButtonForegroundColor;
        }
        UpdateDashboard();
    }

    private void SetMetric(string key, TextBlock value, TextBlock detail)
    {
        string metric = StateText(key);
        const string delimiter = "  ·  ";
        int split = metric.IndexOf(delimiter, StringComparison.Ordinal);
        value.Text = split >= 0 ? metric[..split] : StateText(key, "—");
        detail.Text = split >= 0 ? metric[(split + delimiter.Length)..] : " ";
    }

    private void SetVerdictStyle(string result)
    {
        string style = result switch
        {
            "OK" => "pass",
            "OKALL" => "batch",
            var status when status.StartsWith("NG", StringComparison.Ordinal) => "fail",
            var status when status.StartsWith("REV", StringComparison.Ordinal) => "reverse",
            _ => "waiting"
        };
        if (verdictStyle == style)
            return;
        verdictStyle = style;
        bool dark = Root.ActualTheme == ElementTheme.Dark;
        var (surface, badge, glyph) = style switch
        {
            "pass" => (0x12623Eu, 0x157D50u, "Pass"),
            "batch" => (0x0B625Fu, 0x117A76u, "Batch"),
            "fail" => (0xA62D45u, 0xC14458u, "Fail"),
            "reverse" => (0x844718u, 0xA15B25u, "Reverse"),
            _ => (dark ? 0x1A3053u : 0xE6EFFFu, dark ? 0x295CA6u : 0x2563EBu, "TorqueSetup")
        };
        SetIcon(VerdictIcon, glyph);
        if (accessibility.HighContrast)
        {
            var colors = new Windows.UI.ViewManagement.UISettings();
            verdictSurface.Color = colors.UIElementColor(Windows.UI.ViewManagement.UIElementType.Window);
            verdictInk.Color = colors.UIElementColor(Windows.UI.ViewManagement.UIElementType.WindowText);
            verdictBadgeFill.Color = colors.UIElementColor(Windows.UI.ViewManagement.UIElementType.Highlight);
            verdictIconInk.Color = colors.UIElementColor(Windows.UI.ViewManagement.UIElementType.HighlightText);
            return;
        }
        verdictSurface.Color = Rgb(surface);
        verdictBadgeFill.Color = Rgb(badge);
        verdictInk.Color = style == "waiting" && !dark ? Rgb(0x152D52) : Colors.White;
        verdictIconInk.Color = Colors.White;
    }

    private Geometry IconGeometry(string name, double size)
    {
        // Each PathIcon owns its geometry. Share only the SVG path data.
        var path = (string)Application.Current.Resources[$"StudioPath{name}"];
        var geometry = (Geometry)Microsoft.UI.Xaml.Markup.XamlBindingHelper.ConvertValue(typeof(Geometry), path);
        // PathIcon draws in device-independent units without fitting its data to the slot.
        double scale = size / 24;
        geometry.Transform = new ScaleTransform { ScaleX = scale, ScaleY = scale };
        return geometry;
    }

    private void SetIcon(PathIcon icon, string name)
    {
        if (Equals(icon.Tag, name))
            return;
        icon.Data = IconGeometry(name, icon.Width);
        icon.Tag = name;
    }

    private static Windows.UI.Color Rgb(uint color) =>
        Microsoft.UI.ColorHelper.FromArgb(255, (byte)(color >> 16), (byte)(color >> 8), (byte)color);

    private Brush ThemeBrush(string key)
    {
        if (Application.Current.Resources.TryGetValue(key, out var resource) && resource is Brush brush)
            return brush;
        return new SolidColorBrush(Root.ActualTheme == ElementTheme.Dark ? Colors.White : Colors.Black);
    }

    private void AddResult(JsonElement entry)
    {
        string[] row = entry.EnumerateArray().Select(Text).ToArray();
        string time = row[1].Split(' ').Last();
        string torque = double.TryParse(row[5], CultureInfo.InvariantCulture, out double amount)
            ? amount.ToString("0.0000", CultureInfo.InvariantCulture) : row[5];
        var result = new ResultRow(time, row[8], $"{torque} {row[6]}", row[11].Length > 0 ? row[11] : "—",
            $"Result #{row[0]}  •  {row[1]}  •  Device count {row[2]}  •  Tool {row[3]}\n" +
            $"Torque {row[5]} {row[6]}  •  Time {row[4]} s  •  Thread {row[7]} turns\n" +
            $"Job {row[12]}  •  Sequence {row[13]}  •  Program {row[14]}  •  Screws {row[9]} {row[10]}");
        results.Add(result);
        if (page == "log" && logAutoScroll?.IsChecked == true)
            dataLog?.ScrollIntoView(result);
        UpdateLogSummary();
        recent.Insert(0, result);
        if (recent.Count > 8)
            recent.RemoveAt(8);
        RecentEmpty.Visibility = Visibility.Collapsed;
    }

    private void OnShellSize(object sender, SizeChangedEventArgs e)
    {
        // The status chip, theme and sign-in buttons need ~560 px beside the logo and title.
        BrandName.Visibility = e.NewSize.Width >= 760 ? Visibility.Visible : Visibility.Collapsed;
        LinkText.MaxWidth = e.NewSize.Width >= 650 ? 224 : 120;
    }

    private void OnDashboardSize(object sender, SizeChangedEventArgs e)
    {
        double width = e.NewSize.Width;
        bool compact = width < 640;
        ArrangePair(ScanInput, PartCard, compact);
        ArrangePair(VerdictCard, CounterCard, compact);
        ArrangePair(PlotCard, RecentCard, width < 940);
        Verdict.FontSize = compact ? 30 : 38;

        int columns = width >= 1450 ? 6 : width >= 720 ? 3 : 2;
        if (columns == metricColumns)
            return;
        while (Metrics.ColumnDefinitions.Count > columns)
            Metrics.ColumnDefinitions.RemoveAt(Metrics.ColumnDefinitions.Count - 1);
        while (Metrics.ColumnDefinitions.Count < columns)
            Metrics.ColumnDefinitions.Add(new ColumnDefinition());
        for (int i = 0; i < Metrics.Children.Count; i++)
        {
            var tile = (FrameworkElement)Metrics.Children[i];
            Grid.SetRow(tile, i / columns);
            Grid.SetColumn(tile, i % columns);
        }
        metricColumns = columns;
    }

    private static void ArrangePair(FrameworkElement first, FrameworkElement second, bool stacked)
    {
        Grid.SetColumnSpan(first, stacked ? 2 : 1);
        Grid.SetColumnSpan(second, stacked ? 2 : 1);
        Grid.SetRow(second, stacked ? 1 : 0);
        Grid.SetColumn(second, stacked ? 0 : 1);
    }

    private static string TitleCase(string text) => CultureInfo.InvariantCulture.TextInfo.ToTitleCase(text);
    private void FocusScanner()
    {
        if (page == "dashboard" && !dialogOpen)
            ScanBox.Focus(FocusState.Programmatic);
    }

    private void OnScanChanged(object sender, TextChangedEventArgs e)
    {
        if (scanTimer is null)
            return;
        scanTimer.Stop();
        int expected = state.TryGetValue("barcode_length", out var length) ? length.GetInt32() : 0;
        scanTimer.Interval = TimeSpan.FromMilliseconds(ScanBox.Text.Length < expected ? 1800 : 150);
        if (ScanBox.Text.Length > 0)
            scanTimer.Start();
    }

    private void OnScanKey(object sender, KeyRoutedEventArgs e)
    {
        if (e.Key is VirtualKey.Enter or VirtualKey.Tab && ScanBox.Text.Length > 0)
        {
            e.Handled = true;
            SubmitScan();
        }
    }

    private void SubmitScan()
    {
        scanTimer.Stop();
        string code = ScanBox.Text.Trim();
        ScanBox.Text = "";
        if (code.Length > 0)
            _ = SendAsync(new { action = "scan", code });
    }

    private void OnCharacter(UIElement sender, CharacterReceivedRoutedEventArgs e)
    {
        if (dialogOpen || FocusManager.GetFocusedElement(Root.XamlRoot) is TextBox or PasswordBox or ComboBox)
            return;
        char key = e.Character;
        if (char.IsControl(key))
            return;
        long now = Environment.TickCount64;
        scanBuffer = now - previousScanKey < 1000 ? scanBuffer + key : key.ToString();
        previousScanKey = now;
        globalScanTimer.Stop();
        globalScanTimer.Start();
    }

    private void OnGlobalScanSuffix(object sender, KeyRoutedEventArgs e)
    {
        if (dialogOpen || scanBuffer.Length == 0 || e.Key is not (VirtualKey.Enter or VirtualKey.Tab))
            return;
        globalScanTimer.Stop();
        FinishGlobalScan();
        e.Handled = true;
    }

    private void FinishGlobalScan()
    {
        string code = scanBuffer;
        scanBuffer = "";
        if (code.Length > 0)
            _ = SendAsync(new { action = "scan", code });
    }

    private void ShowNotice(string title, string text, InfoBarSeverity severity)
    {
        Notice.Title = title;
        Notice.Message = text;
        Notice.Severity = severity;
        Notice.IsOpen = true;
    }

    private async Task<bool> DialogAsync(string title, string icon, object content, string primary)
    {
        if (dialogOpen || closing)
            return false;
        dialogOpen = true;
        try
        {
            var dialog = new ContentDialog
            {
                XamlRoot = Root.XamlRoot, RequestedTheme = Root.RequestedTheme, Title = IconLabel(title, icon, 22),
                Content = content, PrimaryButtonText = primary, CloseButtonText = "Cancel",
                DefaultButton = ContentDialogButton.Close
            };
            Microsoft.UI.Xaml.Automation.AutomationProperties.SetName(dialog, title);
            return await dialog.ShowAsync() == ContentDialogResult.Primary;
        }
        finally
        {
            dialogOpen = false;
        }
    }

    private async Task ConfirmWriteAsync(JsonElement message)
    {
        var content = new ScrollViewer
        {
            MaxHeight = 320,
            Content = new TextBlock { Text = Text(message.GetProperty("text")), TextWrapping = TextWrapping.Wrap }
        };
        bool accept = await DialogAsync(Text(message.GetProperty("title")), "Write", content, "Send");
        await SendAsync(new { action = "confirm", id = message.GetProperty("id").GetInt64(), accept });
    }

    private async void OnClearCurve(object sender, RoutedEventArgs e) =>
        await SendAsync(new { action = "clear_curve" });

    private async void OnResetCounts(object sender, RoutedEventArgs e)
    {
        if (await DialogAsync("Reset counters?", "Reset", "The saved results stay in the data log.", "Reset"))
            await SendAsync(new { action = "reset" });
    }
}
