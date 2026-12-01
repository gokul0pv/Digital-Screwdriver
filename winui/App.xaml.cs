using Microsoft.UI.Xaml;

namespace KltcgStudio;

public partial class App : Application
{
    private Window? window;

    public App()
    {
        UnhandledException += (_, failure) => LogFailure(failure.Exception);
        InitializeComponent();
    }

    protected override void OnLaunched(LaunchActivatedEventArgs args)
    {
        window = new MainWindow();
        window.Activate();
    }

    internal static void LogFailure(Exception failure)
    {
        try
        {
            string folder = Environment.GetEnvironmentVariable("KLTCG_DATA_DIR") ??
                Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "KltcgStudio");
            string logs = Path.Combine(folder, "logs");
            Directory.CreateDirectory(logs);
            File.AppendAllText(Path.Combine(logs, "winui-errors.log"), $"{DateTimeOffset.Now:O} {failure}\n");
        }
        catch (Exception error) when (error is IOException or UnauthorizedAccessException)
        {
            System.Diagnostics.Debug.WriteLine(error);
        }
    }
}
