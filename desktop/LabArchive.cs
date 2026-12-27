using System.IO;
using System.Text.Json;

namespace TranslateCraft;

internal static class LabArchive
{
    // Lock a stable sibling because replacing the log changes its file identity.
    internal static FileStream AcquireWriter(string path)
    {
        Directory.CreateDirectory(Path.GetDirectoryName(path)!);
        for (int attempt = 0; ; attempt++)
        {
            try { return new FileStream(path + ".lock", FileMode.OpenOrCreate, FileAccess.Write, FileShare.None); }
            catch (IOException) when (attempt < 20) { System.Threading.Thread.Sleep(10); }
        }
    }

    internal static void Write<T>(string path, T data, JsonSerializerOptions? options = null)
    {
        var bytes = JsonSerializer.SerializeToUtf8Bytes(data, options);
        using (var output = new FileStream(path + ".tmp", FileMode.Create, FileAccess.Write, FileShare.None))
        {
            output.Write(bytes);
            output.Flush(true);
        }
        File.Move(path + ".tmp", path, true);
    }
}
