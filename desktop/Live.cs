#if DEBUG
using System.IO;
using System.Windows;
namespace TranslateCraft;

public partial class App
{
    internal static bool Live;
    async Task CheckDesktop()
    {
        const string sentence = "The river flows quietly through the valley.";
        var done = new TaskCompletionSource();
        void Event(string kind, string text)
        {
            if (kind == "ready") File.WriteAllText("ready.txt", text);
            if (kind == "error") done.TrySetException(new Exception(text));
            if (kind == "selection" && text != sentence)
            {
                done.TrySetException(new Exception("Unexpected selection; no text submitted"));
                return;
            }
            Receive(kind, text);
            if (kind == "input" && Hud.IsVisible && Hud.Source.Text.Length == 0)
                File.WriteAllText("input.txt", "OK");
        }
        async Task Verify()
        {
            while (!Hud.HasAnswer) await Task.Delay(100);
            if (!Hud.IsVisible || Hud.Source.Text != sentence || !Hud.Target.Text.Contains('河'))
                throw new Exception("HUD translation mismatch");
            File.WriteAllText("result.txt", Hud.Status.Text + "\n" + Hud.Target.Text);
            Hud.Hide();
            while (!File.Exists("input.txt")) await Task.Delay(100);
        }
        try
        {
            var first = await Task.WhenAny(Api.RunHost(Event), Verify(), done.Task).WaitAsync(TimeSpan.FromSeconds(100));
            await first;
            Quit();
        }
        catch (Exception ex) { File.WriteAllText("failure.txt", ex.Message + " " + Hud.Status.Text); Shutdown(1); }
    }
}
public partial class Shell { internal bool HasAnswer => result != null; }
#endif
