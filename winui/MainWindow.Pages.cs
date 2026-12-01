using System.Globalization;
using System.Text.Json;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Media;

namespace KltcgStudio;

public sealed partial class MainWindow
{

    private static string? AccessFor(string page) => page switch
    {
        "torque" => "operator",
        "connection" or "engineering" or "preferences" or "console" => "engineer",
        _ => null
    };

    private bool HasAccess(string need) => role == "engineer" || role == need;

    private async void OnNavigationChanged(NavigationView sender, NavigationViewSelectionChangedEventArgs e)
    {
        if (e.SelectedItem is not NavigationViewItem { Tag: string destination } item || destination == page)
            return;
        if (AccessFor(destination) is { } access && !HasAccess(access))
        {
            RestoreSelection();
            NavigateAfterSignIn = item;
            if (!await SignInAsync(access))
                NavigateAfterSignIn = null;
            return;
        }
        if (!ready && destination != "dashboard")
        {
            RestoreSelection();
            return;
        }
        page = destination;
        Dashboard.Visibility = page == "dashboard" ? Visibility.Visible : Visibility.Collapsed;
        OtherPage.Visibility = page == "dashboard" ? Visibility.Collapsed : Visibility.Visible;
        OtherPage.Children.Clear();
        if (page == "dashboard")
        {
            FocusScanner();
            return;
        }
        if (!pages.TryGetValue(page, out var view))
        {
            try
            {
                view = page switch
                {
                    "log" => MakeLog(),
                    "connection" => MakeConnection(),
                    "torque" => Scroll(MakeFormPage("torque", "Torque setup",
                        "Load the running program’s final step before changing torque, limits or RPM.")),
                    "engineering" => MakeEngineering(),
                    "console" => MakeConsole(),
                    _ => MakePreferences()
                };
            }
            catch (Exception error)
            {
                // async void: an escaping exception would end the process.
                ReportUiError(error);
                page = "dashboard";
                Dashboard.Visibility = Visibility.Visible;
                OtherPage.Visibility = Visibility.Collapsed;
                DispatcherQueue.TryEnqueue(() => Navigation.SelectedItem = DashboardItem);
                return;
            }
            pages[page] = view;
        }
        OtherPage.Children.Add(view);
        if (page == "console")
            RefreshConsole();
        if (page == "log" && logAutoScroll?.IsChecked == true && results.Count > 0)
            dataLog?.ScrollIntoView(results[^1]);
    }

    private NavigationViewItem? NavigateAfterSignIn;

    // NavigationView ignores a SelectedItem change made inside its own SelectionChanged handler:
    // the highlight moves back but the view keeps the refused item as selected, so a later
    // selection of that item (after sign-in) is a no-op. Restore the selection after the handler.
    private void RestoreSelection()
    {
        string current = page;
        DispatcherQueue.TryEnqueue(() => Navigation.SelectedItem = FindNavigationItem(current));
    }

    private NavigationViewItem FindNavigationItem(string tag) =>
        Navigation.MenuItems.Concat(Navigation.FooterMenuItems).OfType<NavigationViewItem>()
            .First(item => Equals(item.Tag, tag));

    private void OnToggleNavigation(object sender, RoutedEventArgs e) => Navigation.IsPaneOpen = !Navigation.IsPaneOpen;

    private void OnConnectionShortcut(object sender, RoutedEventArgs e) => Navigation.SelectedItem = ConnectionItem;

    private async void OnThemeMenu(object sender, RoutedEventArgs e)
    {
        if (sender is MenuFlyoutItem { Tag: string theme })
        {
            ApplyTheme(theme);
            await SendAsync(new { action = "appearance", theme });
        }
    }

    private async void OnSignIn(object sender, RoutedEventArgs e)
    {
        if (role.Length != 0)
            await SendAsync(new { action = "sign_out" });
        else
            await SignInAsync(null);
    }

    private async Task<bool> SignInAsync(string? required)
    {
        if (!ready)
            return false;
        var roleBox = Choice("Role", new[] { "Operator", "Engineer" }, required == "operator" ? "Operator" : "Engineer");
        if (required == "engineer")
            roleBox.IsEnabled = false;
        var password = new PasswordBox { Header = "Password", HorizontalAlignment = HorizontalAlignment.Stretch };
        var content = new StackPanel { Spacing = 12, Children = { roleBox, password } };
        bool accepted = await DialogAsync("Sign in", "Lock", content, "Sign in");
        if (accepted)
            await SendAsync(new { action = "sign_in", role = Read(roleBox).ToLowerInvariant(), password = password.Password });
        return accepted;
    }

    private FrameworkElement MakeConnection()
    {
        var body = PageBody("Connection", "Choose how this station connects to the KL-TCG controller.");
        var mode = Choice("Default connection", new[] { "RS-232", "LAN" },
            Text(connection.GetProperty("conn_mode")) == "Ethernet (TCP)" ? "LAN" : "RS-232");
        var serial = Field("COM port (blank for automatic detection)", Text(connection.GetProperty("conn_port")));
        var baud = Field("Baud rate", Text(connection.GetProperty("conn_baud")));
        var host = Field("Controller address", Text(connection.GetProperty("conn_host")));
        var port = Field("TCP port", Text(connection.GetProperty("conn_tcpport")));
        var auto = new ToggleSwitch
        {
            Header = "Connect at startup and reconnect if the link drops",
            IsOn = connection.GetProperty("auto_connect").GetBoolean()
        };
        var status = LiveText("connection/status", LinkText.Text);
        var serialFields = new StackPanel { Spacing = 12, Children = { serial, baud } };
        var lanFields = new StackPanel { Spacing = 12, Children = { host, port,
            Caption("Use the TCP endpoint that carries the KL-TCG protocol. For a serial-to-LAN bridge, enter the bridge’s address and port.") } };

        void ToggleMode()
        {
            bool lan = Read(mode) == "LAN";
            serialFields.Visibility = lan ? Visibility.Collapsed : Visibility.Visible;
            lanFields.Visibility = lan ? Visibility.Visible : Visibility.Collapsed;
        }
        mode.SelectionChanged += (_, _) => ToggleMode();
        ToggleMode();

        var buttons = Buttons(
            MakeButton("Save and connect", "Connection", async () =>
            {
                await SendAsync(new
                {
                    action = "connect",
                    values = new
                    {
                        conn_mode = Read(mode) == "LAN" ? "Ethernet (TCP)" : "Serial (RS-232)",
                        conn_port = serial.Text, conn_baud = baud.Text, conn_host = host.Text,
                        conn_tcpport = port.Text, auto_connect = auto.IsOn
                    }
                });
            }, accent: true),
            MakeButton("Disconnect", "LinkOff", () => SendAsync(new { action = "disconnect" })));
        body.Children.Add(Card(new StackPanel
        {
            Spacing = 14,
            Children = { status, mode, serialFields, lanFields, auto, buttons }
        }));
        return Scroll(body);
    }

    private FrameworkElement MakeLog()
    {
        var view = new Grid { RowSpacing = 14 };
        view.RowDefinitions.Add(new RowDefinition { Height = GridLength.Auto });
        view.RowDefinitions.Add(new RowDefinition { Height = new GridLength(1, GridUnitType.Star) });
        view.RowDefinitions.Add(new RowDefinition { Height = GridLength.Auto });
        var header = PageBody("Data log", "Review tightening results and export the current session.");
        header.MaxWidth = double.PositiveInfinity;
        header.Children.Add(Buttons(
            MakeButton("Export CSV", "ExportCsv", () => Export("csv"), accent: true),
            MakeButton("Export XML", "ExportXml", () => Export("xml")),
            MakeButton("Clear view", "Clear", async () =>
            {
                if (await DialogAsync("Clear the data log?", "Clear", "Earlier auto-saved files stay on disk.", "Clear"))
                    await SendAsync(new { action = "clear_results" });
            })));
        dataLog = new ListView
        {
            ItemsSource = results,
            ItemTemplate = (DataTemplate)Root.Resources["ResultRow"],
            ItemContainerStyle = (Style)Root.Resources["ResultContainer"]
        };
        logAutoScroll = new CheckBox { Content = "Auto-scroll", IsChecked = true };
        logAutoSave = new CheckBox
        {
            Content = "Auto-save CSV",
            IsChecked = !state.TryGetValue("csv_autosave", out var autoSave) || autoSave.GetBoolean()
        };
        logAutoSave.Checked += OnLogAutoSave;
        logAutoSave.Unchecked += OnLogAutoSave;
        logSummary = Caption("");
        UpdateLogSummary();
        header.Children.Add(Buttons(logAutoScroll, logAutoSave));
        header.Children.Add(logSummary);
        var details = Caption("Select a result to see its details.");
        dataLog.SelectionChanged += (_, _) => details.Text = dataLog.SelectedItem is ResultRow result
            ? result.Details : "Select a result to see its details.";
        var logCard = Card(dataLog);
        Grid.SetRow(logCard, 1);
        Grid.SetRow(details, 2);
        view.Children.Add(header);
        view.Children.Add(logCard);
        view.Children.Add(details);
        return view;
    }

    private void UpdateLogSummary()
    {
        if (logSummary is not null)
            logSummary.Text = $"{results.Count:N0} results   ·   Active part {StateText("barcode", "—")}";
    }

    private async void OnLogAutoSave(object sender, RoutedEventArgs e)
    {
        if (!updatingAutoSave && logAutoSave is not null)
            await SendAsync(new { action = "csv_autosave", enabled = logAutoSave.IsChecked == true });
    }

    private async Task Export(string format)
    {
        var path = await PickFile(format, $"KL-TCG-{DateTime.Now:yyyyMMdd-HHmmss}", save: true);
        if (path is not null)
            await SendAsync(new { action = $"export_{format}", path });
    }

    private FrameworkElement MakeEngineering()
    {
        var view = new Grid { RowSpacing = 10 };
        view.RowDefinitions.Add(new RowDefinition { Height = GridLength.Auto });
        view.RowDefinitions.Add(new RowDefinition { Height = new GridLength(1, GridUnitType.Star) });
        var sections = Choice("Controller section",
            new[] { "Device info", "Controller settings", "Tightening step", "Program", "Job sequence" }, "Device info");
        var content = new Grid();
        Grid.SetRow(content, 1);
        view.Children.Add(sections);
        view.Children.Add(content);
        var sectionPages = new Dictionary<int, FrameworkElement>();

        void SelectSection()
        {
            int index = sections.SelectedIndex;
            if (!sectionPages.TryGetValue(index, out var current))
            {
                current = Scroll(index switch
                {
                    1 => MakeFormPage("controller", "Controller settings", "Read the current settings before writing. Output Select controls the controller’s output mode."),
                    2 => MakeFormPage("step", "Tightening step", "Read the step you want to edit. Torque values use the controller’s current unit."),
                    3 => MakeFormPage("program", "Program", "Read the program and its calibration formula before writing."),
                    4 => MakeFormPage("job", "Job sequence", "Read the job to load all 50 program and repeat pairs."),
                    _ => MakeDeviceInfo()
                });
                sectionPages[index] = current;
            }
            content.Children.Clear();
            content.Children.Add(current);
        }

        sections.SelectionChanged += (_, _) => SelectSection();
        SelectSection();
        return view;
    }

    private FrameworkElement MakeDeviceInfo()
    {
        var body = PageBody("Device info", "Values reported by the controller.");
        var grid = TwoColumns();
        foreach (var key in state.Keys.Where(key => key.StartsWith("device/", StringComparison.Ordinal)))
        {
            var item = new StackPanel { Spacing = 3 };
            item.Children.Add(Caption(key[7..]));
            item.Children.Add(LiveText(key, "—"));
            AddCell(grid, item);
        }
        body.Children.Add(Card(grid));
        body.Children.Add(Buttons(MakeButton("Read tool limits", "Limits", () => SendAsync(new { action = "limits" }))));
        body.Children.Add(LiveText("tool_limits", "Tool limits have not been read."));
        return body;
    }

// Controller forms and preferences

    private StackPanel MakeFormPage(string form, string title, string description)
    {
        var body = PageBody(title, description);
        var grid = TwoColumns();
        var rawGrid = TwoColumns();
        var fields = new Dictionary<string, FrameworkElement>();
        if (form == "torque")
            body.Children.Add(LiveText("torque/target", "Active step is not loaded."));
        foreach (var descriptor in definitions.GetProperty(form).EnumerateArray())
        {
            string label = Text(descriptor.GetProperty("label"));
            string key = $"{form}/{label}";
            string current = StateText(key, Text(descriptor.GetProperty("value")));
            string[] choices = descriptor.GetProperty("choices").EnumerateArray().Select(Text).ToArray();
            FrameworkElement field = choices.Length == 0 ? Field(label, current) : Choice(label, choices, current);
            fields[label] = field;
            fieldControls[key] = field;
            AddCell(label.StartsWith("Slot ", StringComparison.Ordinal) ? rawGrid : grid, field);
        }
        if (form == "torque")
        {
            var units = (ComboBox)fields["Unit"];
            string lastUnit = Read(units);
            units.SelectionChanged += (_, _) =>
            {
                string unit = Read(units);
                if (applyingFields || unit == lastUnit)
                {
                    lastUnit = unit;
                    return;
                }
                foreach (string key in new[] { "Set Torque", "HI Torque", "LO Torque" })
                {
                    var field = (TextBox)fields[key];
                    if (double.TryParse(field.Text, CultureInfo.InvariantCulture, out double value))
                    {
                        var previous = unitDefinitions.GetProperty(lastUnit);
                        var next = unitDefinitions.GetProperty(unit);
                        double converted = value * previous.GetProperty("to_wire").GetDouble() * next.GetProperty("from_wire").GetDouble();
                        field.Text = converted.ToString($"F{next.GetProperty("decimals").GetInt32()}", CultureInfo.InvariantCulture);
                    }
                }
                lastUnit = unit;
            };
        }
        var commands = Buttons(
            MakeButton(form == "torque" ? "Load from controller" : "Read from controller", "Read",
                () => SendAsync(new { action = "read", form, values = ReadFields(fields) }), accent: true),
            MakeButton("Write to controller", "Write", () => SendAsync(new { action = "write", form, values = ReadFields(fields) })));
        if (form is "torque" or "step" or "program")
        {
            commands.Children.Add(MakeButton("Save profile", "Save", () => Profile(fields, title, save: true)));
            commands.Children.Add(MakeButton("Load profile", "Load", () => Profile(fields, title, save: false)));
        }
        body.Children.Add(commands);
        body.Children.Add(LiveText($"{form}/note", "Read from the controller before writing."));
        body.Children.Add(Card(grid));
        if (rawGrid.Children.Count > 0)
            body.Children.Add(new Expander { Header = "Raw controller fields", Content = rawGrid });
        return body;
    }

    private async Task Profile(Dictionary<string, FrameworkElement> fields, string title, bool save)
    {
        var path = await PickFile("json", title.Replace(' ', '-'), save);
        if (path is null)
            return;
        try
        {
            if (save)
            {
                var values = ReadFields(fields);
                if (values.Remove("Unit", out var unit))
                    values["Torque Unit"] = unit; // Classic profiles use this key.
                await File.WriteAllTextAsync(path, JsonSerializer.Serialize(values,
                    new JsonSerializerOptions { WriteIndented = true }));
                ShowNotice("Profile saved", path, InfoBarSeverity.Success);
                return;
            }
            using var json = JsonDocument.Parse(await File.ReadAllTextAsync(path));
            foreach (var property in json.RootElement.EnumerateObject().OrderBy(p => p.Name is "Unit" or "Torque Unit" ? 0 : 1))
            {
                string key = property.Name == "Torque Unit" && fields.ContainsKey("Unit") ? "Unit" : property.Name;
                if (fields.TryGetValue(key, out var control))
                    Put(control, Text(property.Value));
            }
            ShowNotice("Profile loaded", path, InfoBarSeverity.Success);
        }
        catch (Exception error) when (error is IOException or JsonException or InvalidOperationException or UnauthorizedAccessException)
        {
            ShowNotice("Profile could not be opened", error.Message, InfoBarSeverity.Error);
        }
    }

    private FrameworkElement MakePreferences()
    {
        var body = PageBody("Preferences", "Configure barcode validation, result storage and appearance.");
        string Pref(string name) => Text(preferences.GetProperty(name));
        ToggleSwitch Toggle(string label, string key) =>
            new() { Header = label, IsOn = preferences.GetProperty(key).GetBoolean() };

        var length = Field("Barcode length (0 allows any length)", Pref("barcode_len"));
        var prefix = Field("Required barcode prefix", Pref("barcode_prefix"));
        var validate = Toggle("Validate barcodes", "barcode_enforce");
        var upper = Toggle("Convert barcodes to uppercase", "barcode_upper");
        var folder = Field("XML output folder", Pref("xml_dir"));
        var xml = Toggle("Save an XML log per part", "xml_enabled");
        var unassigned = Toggle("Include results without a barcode in XML", "xml_unassigned");
        var csv = Toggle("Auto-save CSV results", "csv_autosave");
        var theme = Choice("Theme", new[] { "System", "Light", "Dark" }, TitleCase(StateText("theme", Pref("theme"))));
        fieldControls["theme"] = theme;
        theme.SelectionChanged += (_, _) => ApplyTheme(Read(theme));
        var blur = Toggle("Native window blur", "window_blur");
        blur.Toggled += (_, _) => ApplyBlur(blur.IsOn);
        var barcodeGrid = TwoColumns();
        AddCell(barcodeGrid, length);
        AddCell(barcodeGrid, prefix);
        AddCell(barcodeGrid, validate);
        AddCell(barcodeGrid, upper);
        body.Children.Add(Section("Barcodes", barcodeGrid));
        body.Children.Add(Section("Result files", new StackPanel
        {
            Spacing = 10, Children = { folder, MakeButton("Browse for folder", "Browse", async () =>
            {
                var picker = new Windows.Storage.Pickers.FolderPicker();
                picker.FileTypeFilter.Add("*");
                WinRT.Interop.InitializeWithWindow.Initialize(picker, WinRT.Interop.WindowNative.GetWindowHandle(this));
                if (await picker.PickSingleFolderAsync() is { } selected)
                    folder.Text = selected.Path;
            }), xml, unassigned, csv }
        }));
        body.Children.Add(Section("Appearance", new StackPanel { Spacing = 10, Children = { theme, blur } }));
        body.Children.Add(Buttons(
            MakeButton("Save preferences", "Save", () => SendAsync(new
            {
                action = "preferences",
                values = new
                {
                    barcode_len = length.Text, barcode_prefix = prefix.Text, barcode_enforce = validate.IsOn,
                    barcode_upper = upper.IsOn, xml_dir = folder.Text, xml_enabled = xml.IsOn,
                    xml_unassigned = unassigned.IsOn, csv_autosave = csv.IsOn,
                    theme = Read(theme).ToLowerInvariant(), window_blur = blur.IsOn
                }
            }), accent: true),
            MakeButton("Change password", "Password", ChangePasswordAsync)));
        return Scroll(body);
    }

    private async Task ChangePasswordAsync()
    {
        var target = Choice("Account", new[] { "Operator", "Engineer" }, "Operator");
        var current = new PasswordBox
        {
            Header = "Current engineer password", HorizontalAlignment = HorizontalAlignment.Stretch,
            Visibility = Visibility.Collapsed
        };
        target.SelectionChanged += (_, _) => current.Visibility = Read(target) == "Engineer"
            ? Visibility.Visible : Visibility.Collapsed;
        var password = new PasswordBox { Header = "New password", HorizontalAlignment = HorizontalAlignment.Stretch };
        var confirm = new PasswordBox { Header = "Confirm new password", HorizontalAlignment = HorizontalAlignment.Stretch };
        if (!await DialogAsync("Change password", "Password", new StackPanel { Spacing = 12, Children = { target, current, password, confirm } }, "Save"))
            return;
        if (password.Password != confirm.Password)
        {
            ShowNotice("Passwords differ", "Enter the same new password in both fields.", InfoBarSeverity.Error);
            return;
        }
        await SendAsync(new { action = "password", role = Read(target).ToLowerInvariant(),
                              current = current.Password, password = password.Password });
    }

    private FrameworkElement MakeConsole()
    {
        var view = new Grid { RowSpacing = 12 };
        view.RowDefinitions.Add(new RowDefinition { Height = GridLength.Auto });
        view.RowDefinitions.Add(new RowDefinition { Height = new GridLength(1, GridUnitType.Star) });
        var header = PageBody("Frame console", "Inspect KL-TCG traffic and send a raw frame.");
        header.MaxWidth = double.PositiveInfinity;
        var command = Field("Command", "CMD151");
        var fields = Field("Comma-separated fields", "");
        var fieldsGrid = TwoColumns();
        AddCell(fieldsGrid, command);
        AddCell(fieldsGrid, fields);
        header.Children.Add(fieldsGrid);
        var hide = new CheckBox { Content = "Hide heartbeats", IsChecked = true };
        var pause = new CheckBox { Content = "Pause" };
        var passive = new CheckBox { Content = "Disable acknowledgements" };

        async void OptionsChanged(object sender, RoutedEventArgs e) =>
            await SendAsync(new { action = "console_options", pause = pause.IsChecked == true,
                                  hide = hide.IsChecked == true, passive = passive.IsChecked == true });

        foreach (var toggle in new[] { hide, pause, passive })
        {
            toggle.Checked += OptionsChanged;
            toggle.Unchecked += OptionsChanged;
        }
        header.Children.Add(Buttons(MakeButton("Send frame", "Send", () => SendAsync(
            new { action = "console", command = command.Text, fields = fields.Text }), accent: true),
            MakeButton("Clear", "Clear", () =>
            {
                consoleLines.Clear();
                RefreshConsole();
                return Task.CompletedTask;
            }), hide, pause, passive));
        consoleHeaders = Caption("");
        header.Children.Add(consoleHeaders);
        consoleOutput = new TextBlock { FontFamily = new FontFamily("Consolas"), IsTextSelectionEnabled = true,
                                        TextWrapping = TextWrapping.Wrap };
        consoleScroll = new ScrollViewer { Content = consoleOutput, VerticalScrollBarVisibility = ScrollBarVisibility.Auto };
        var log = Card(consoleScroll);
        Grid.SetRow(log, 1);
        view.Children.Add(header);
        view.Children.Add(log);
        return view;
    }

    private void RefreshConsole()
    {
        if (consoleOutput is null || consoleHeaders is null)
            return;
        consoleDirty = false;
        // Follow new frames while the view is at the bottom; leave it alone while someone reads older lines.
        bool follow = consoleScroll is null || consoleScroll.VerticalOffset >= consoleScroll.ScrollableHeight - 24;
        consoleOutput.Text = string.Join("\n", consoleLines.TakeLast(250));
        if (follow && consoleScroll is not null)
        {
            consoleScroll.UpdateLayout();
            consoleScroll.ChangeView(null, consoleScroll.ScrollableHeight, null, disableAnimation: true);
        }
        consoleHeaders.Text = latestHeaders.ValueKind == JsonValueKind.Object
            ? string.Join("   ·   ", latestHeaders.EnumerateObject().Select(p => $"{p.Name}  {Text(p.Value)}"))
            : "";
    }

// Shared native controls

    private bool applyingFields;

    private void ApplyField(string key, JsonElement value)
    {
        applyingFields = true;
        try
        {
            if (fieldControls.TryGetValue(key, out var control))
                Put(control, key == "theme" ? TitleCase(Text(value)) : Text(value));
            if (key == "csv_autosave" && logAutoSave is not null)
            {
                updatingAutoSave = true;
                logAutoSave.IsChecked = value.GetBoolean();
                updatingAutoSave = false;
            }
            if (key == "link" && fieldControls.TryGetValue("connection/status", out var status))
                Put(status, Text(value.GetProperty("text")));
        }
        finally
        {
            applyingFields = false;
        }
    }

    private TextBlock LiveText(string key, string fallback)
    {
        var text = Caption(StateText(key, fallback));
        fieldControls[key] = text;
        return text;
    }

    private void ApplyBlur(bool enabled)
    {
        BackgroundPlate.Opacity = enabled ? 0.86 : 1;
        SystemBackdrop = enabled ? SystemBackdrop ?? new DesktopAcrylicBackdrop() : null;
    }

    private void ApplyTheme(string theme) => Root.RequestedTheme = theme.ToLowerInvariant() switch
    {
        "dark" => ElementTheme.Dark,
        "light" => ElementTheme.Light,
        _ => ElementTheme.Default
    };

    private StackPanel PageBody(string title, string description) => new()
    {
        Spacing = 14,
        Children =
        {
            new StackPanel
            {
                Spacing = 4,
                Children =
                {
                    new TextBlock { Text = title, FontSize = 28, FontWeight = Microsoft.UI.Text.FontWeights.SemiBold },
                    Caption(description)
                }
            }
        }
    };

    private TextBlock Caption(string text) => new() { Text = text, Style = (Style)Root.Resources["Secondary"] };
    private Border Card(UIElement child) => new() { Style = (Style)Root.Resources["Card"], Child = child };
    private Border Section(string title, UIElement content) => Card(new StackPanel
    {
        Spacing = 12,
        Children =
        {
            new TextBlock { Text = title, Style = (Style)Root.Resources["SectionTitle"] }, content
        }
    });
    private static ScrollViewer Scroll(UIElement child) =>
        new()
        {
            Content = child, VerticalScrollBarVisibility = ScrollBarVisibility.Auto,
            HorizontalScrollMode = ScrollMode.Disabled, HorizontalScrollBarVisibility = ScrollBarVisibility.Disabled,
            HorizontalContentAlignment = HorizontalAlignment.Stretch
        };
    private static TextBox Field(string header, string value) =>
        new() { Header = header, Text = value, HorizontalAlignment = HorizontalAlignment.Stretch };
    private static ComboBox Choice(string header, IEnumerable<string> values, string current)
    {
        var choices = values.ToArray();
        return new ComboBox
        {
            Header = header, ItemsSource = choices, SelectedIndex = Math.Max(0, Array.IndexOf(choices, current)),
            HorizontalAlignment = HorizontalAlignment.Stretch
        };
    }

    private static string Read(FrameworkElement field) => field switch
    {
        ComboBox box => box.SelectedItem as string ?? "",
        TextBox text => text.Text,
        _ => ""
    };

    private static void Put(FrameworkElement field, string value)
    {
        switch (field)
        {
            case TextBlock label:
                label.Text = value;
                break;
            case TextBox text:
                text.Text = value;
                break;
            case ComboBox box when box.Items.Cast<string>().Contains(value):
                box.SelectedItem = value;
                break;
        }
    }

    private static Dictionary<string, string> ReadFields(Dictionary<string, FrameworkElement> fields) =>
        fields.ToDictionary(entry => entry.Key, entry => Read(entry.Value));

    private static Grid TwoColumns()
    {
        var grid = new Grid { ColumnSpacing = 14, RowSpacing = 12 };
        grid.ColumnDefinitions.Add(new ColumnDefinition());
        grid.ColumnDefinitions.Add(new ColumnDefinition());
        return grid;
    }

    private static void AddCell(Grid grid, FrameworkElement element)
    {
        int index = grid.Children.Count, row = index / 2;
        if (row == grid.RowDefinitions.Count)
            grid.RowDefinitions.Add(new RowDefinition { Height = GridLength.Auto });
        Grid.SetRow(element, row);
        Grid.SetColumn(element, index % 2);
        grid.Children.Add(element);
    }

    private static StackPanel Buttons(params UIElement[] buttons)
    {
        var row = new StackPanel { Orientation = Orientation.Horizontal, Spacing = 8 };
        foreach (var button in buttons)
            row.Children.Add(button);
        return row;
    }

    private StackPanel IconLabel(string text, string icon, double iconSize = 16) =>
        new()
        {
            Orientation = Orientation.Horizontal,
            Spacing = 8,
            Children =
            {
                new PathIcon
                {
                    Style = (Style)Application.Current.Resources["StudioIcon"],
                    Data = IconGeometry(icon, iconSize),
                    Width = iconSize,
                    Height = iconSize,
                    VerticalAlignment = VerticalAlignment.Center
                },
                new TextBlock { Text = text, TextWrapping = TextWrapping.Wrap, VerticalAlignment = VerticalAlignment.Center }
            }
        };

    private Button MakeButton(string text, string icon, Func<Task> action, bool accent = false)
    {
        var button = new Button { Content = IconLabel(text, icon) };
        AutomationProperties.SetName(button, text);
        if (accent && Application.Current.Resources.TryGetValue("AccentButtonStyle", out var style))
            button.Style = (Style)style;
        button.Click += async (_, _) =>
        {
            button.IsEnabled = false;
            try
            {
                await action();
            }
            catch (Exception error) when (error is IOException or UnauthorizedAccessException or System.Runtime.InteropServices.COMException)
            {
                ShowNotice("Action failed", error.Message, InfoBarSeverity.Error);
            }
            finally
            {
                button.IsEnabled = true;
            }
        };
        return button;
    }

    private async Task<string?> PickFile(string extension, string name, bool save)
    {
        var hwnd = WinRT.Interop.WindowNative.GetWindowHandle(this);
        if (save)
        {
            var picker = new Windows.Storage.Pickers.FileSavePicker { SuggestedFileName = name };
            picker.FileTypeChoices.Add($"{extension.ToUpperInvariant()} file", new List<string> { "." + extension });
            WinRT.Interop.InitializeWithWindow.Initialize(picker, hwnd);
            return (await picker.PickSaveFileAsync())?.Path;
        }
        var open = new Windows.Storage.Pickers.FileOpenPicker();
        open.FileTypeFilter.Add("." + extension);
        WinRT.Interop.InitializeWithWindow.Initialize(open, hwnd);
        return (await open.PickSingleFileAsync())?.Path;
    }
}
