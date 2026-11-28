using System;
using System.Collections;
using System.Collections.Generic;
using System.Diagnostics;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Text;
using System.Threading.Tasks;
using System.Web.Script.Serialization;

namespace DrHouseDesktop
{
    internal static class Backend
    {
        internal static readonly string Root = AppDomain.CurrentDomain.BaseDirectory;

        private static JavaScriptSerializer Serializer()
        {
            return new JavaScriptSerializer { MaxJsonLength = 32 * 1024 * 1024 };
        }

        internal static Dictionary<string, object> Load(string name)
        {
            return Serializer().Deserialize<Dictionary<string, object>>(
                File.ReadAllText(Path.Combine(Root, "demo", name), Encoding.UTF8));
        }

        internal static string Serialize(object value)
        {
            return Serializer().Serialize(value);
        }

        internal static async Task<Dictionary<string, object>> Call(string action, Dictionary<string, object> payload)
        {
            var request = new Dictionary<string, object>(payload) { { "action", action } };
            string bundled = Path.Combine(Root, "runtime", "python.exe");
            string overridePython = Environment.GetEnvironmentVariable("DR_HOUSE_PYTHON");
            string python = File.Exists(bundled) ? bundled : overridePython ?? "python.exe";
            var start = new ProcessStartInfo(python, "-B -s -m dr_house.desktop_bridge") {
                WorkingDirectory = Root, UseShellExecute = false, CreateNoWindow = true,
                RedirectStandardInput = true, RedirectStandardOutput = true, RedirectStandardError = true,
                StandardOutputEncoding = Encoding.UTF8, StandardErrorEncoding = Encoding.UTF8
            };
            foreach (string key in new[] {"PYTHONPATH", "PYTHONHOME", "PYTHONSTARTUP"})
                start.EnvironmentVariables.Remove(key);
            start.EnvironmentVariables["PYTHONIOENCODING"] = "utf-8";
            using (var process = Process.Start(start))
            {
                try
                {
                    var output = process.StandardOutput.ReadToEndAsync();
                    var error = process.StandardError.ReadToEndAsync();
                    var bytes = new UTF8Encoding(false).GetBytes(Serialize(request));
                    var completion = Send(process.StandardInput.BaseStream, bytes, output, error);
                    if (await Task.WhenAny(completion, Task.Delay(45000)) != completion)
                        throw new TimeoutException("The analysis exceeded 45 seconds.");
                    var streams = await completion;
                    if (!process.WaitForExit(2000)) throw new TimeoutException("The backend did not exit.");
                    if (process.ExitCode != 0 || String.IsNullOrWhiteSpace(streams[0]))
                        throw new InvalidOperationException(String.IsNullOrWhiteSpace(streams[1])
                            ? "The backend returned no data." : streams[1].Trim());
                    var result = Serializer().Deserialize<Dictionary<string, object>>(streams[0]);
                    if (result.ContainsKey("error")) throw new InvalidOperationException(Text(result, "error"));
                    return result;
                }
                finally
                {
                    if (!process.HasExited) process.Kill();
                }
            }
        }

        private static async Task<string[]> Send(Stream input, byte[] bytes, Task<string> output, Task<string> error)
        {
            using (input) await input.WriteAsync(bytes, 0, bytes.Length);
            return await Task.WhenAll(output, error);
        }

        internal static Dictionary<string, object> Object(object value)
        {
            return value as Dictionary<string, object> ?? new Dictionary<string, object>();
        }

        internal static object Value(Dictionary<string, object> item, string key)
        {
            object value;
            return item.TryGetValue(key, out value) ? value : null;
        }

        internal static string Text(Dictionary<string, object> item, string key)
        {
            return Convert.ToString(Value(item, key), CultureInfo.InvariantCulture) ?? "";
        }

        internal static IEnumerable<object> Items(Dictionary<string, object> item, string key)
        {
            var collection = Value(item, key) as IEnumerable;
            return collection == null || collection is string ? Enumerable.Empty<object>() : collection.Cast<object>();
        }

        internal static async Task<List<Dictionary<string, object>>> Import(IEnumerable<string> paths)
        {
            var result = await Call("import_csv", new Dictionary<string, object> { { "paths", paths.ToArray() } });
            return Items(result, "events").Select(Object).ToList();
        }
    }
}
