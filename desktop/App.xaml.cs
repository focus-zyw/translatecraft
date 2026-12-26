using System.Windows;
using System.Windows.Media;
using Microsoft.Win32;

namespace TranslateCraft;

public partial class App : Application
{
    internal readonly Service Api = new();
    internal Shell Desk = null!, Hud = null!;
    internal bool Dark;
    internal bool Quitting;

    protected override async void OnStartup(StartupEventArgs e)
    {
        base.OnStartup(e);
        LoadReadings();
        var mode = Registry.CurrentUser.OpenSubKey(@"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize");
        Theme(mode?.GetValue("AppsUseLightTheme") is 0);
        Desk = new Shell(this, false);
        Hud = new Shell(this, true);
        MainWindow = Desk;
#if DEBUG
        if (e.Args.Length >= 1 && e.Args[0] == "--unit-test")
        {
            try
            {
                Shutdown(LabUnitTests.RunAll(e.Args.Length >= 2 ? e.Args[1] : null));
            }
            catch (Exception ex)
            {
                Console.Error.WriteLine(ex);
                System.IO.File.WriteAllText("unit-test-error.log", ex.ToString());
                Shutdown(1);
            }
            return;
        }
        if (e.Args is ["--live"])
        {
            Live = true;
            await CheckDesktop();
            return;
        }
        if (e.Args is ["--smoke", var address])
        {
            try
            {
                Api.Connect(new Uri(address));
                await Desk.Smoke();
                Quit();
            }
            catch (Exception ex)
            {
                System.IO.File.WriteAllText("smoke-error.log", ex.ToString());
                Shutdown(1);
            }
            return;
        }
#endif
        Desk.Show();
        try { await Api.RunHost(Receive); }
        catch (Exception ex) { if (!Quitting) Desk.Report("服务不可用 · " + ex.Message); }
    }

    internal void Theme(bool dark)
    {
        Dark = dark;
        Resources["Pitch"] = new SolidColorBrush((Color)ColorConverter.ConvertFromString(dark ? "#79D8CD" : "#147A76"));
        string[] keys = ["Paper", "Ink", "Muted", "Side", "Accent", "Line", "Tint"];
        string[] colors = dark
            ? ["#1C2636", "#EDF2FC", "#ADBBD2", "#161F2E", "#91B8FF", "#334155", "#283F62"]
            : ["#FFFFFF", "#192941", "#637189", "#EFF3FA", "#255BCC", "#E2E6EE", "#E8EFFF"];
        for (var i = 0; i < keys.Length; i++)
            Resources[keys[i]] = new SolidColorBrush((Color)ColorConverter.ConvertFromString(colors[i]));
        Desk?.RefreshLab();
        Resources["Vista"] = new System.Windows.Media.Imaging.BitmapImage(
            new Uri("pack://application:,,,/Assets/" + (dark ? "night" : "day") + ".png"));
    }

    private void Receive(string kind, string text)
    {
        switch (kind)
        {
            case "settings": case "ready": case "status": Desk.Report(text); Hud.Report(text); break;
            case "handoff": Desk.OfferSelection(text); break;
            case "show": Desk.Reveal(); break;
            case "selection": case "input": Hud.Pop(text); break;
            case "error": MessageBox.Show(text, "TranslateCraft"); Quit(); break;
            case "exit": Quit(); break;
        }
    }

    internal void Quit() { Quitting = true; Shutdown(); }
    protected override void OnExit(ExitEventArgs e)
    {
        Quitting = true;
        Desk?.StopLab();
        Api.Dispose();
        base.OnExit(e);
    }
}
