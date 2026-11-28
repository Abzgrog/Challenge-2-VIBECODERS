using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Threading.Tasks;
using System.Windows.Forms;
using D = System.Collections.Generic.Dictionary<string, object>;

[assembly: System.Runtime.Versioning.TargetFramework(".NETFramework,Version=v4.8")]

namespace DrHouseDesktop
{
    internal static class Program
    {
        [STAThread]
        private static int Main(string[] args)
        {
            if (args.Length == 2 && args[0] == "--smoke-test")
            {
                try { File.WriteAllText(args[1], SmokeTest().GetAwaiter().GetResult()); return 0; }
                catch (Exception ex) { File.WriteAllText(args[1], ex.ToString()); return 1; }
            }
            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);
            if (args.Length == 2 && args[0] == "--render-preview")
            {
                int status = 0;
                using (var window = new Workspace(false))
                {
                    window.Shown += async (sender, e) => {
                        try { await window.RenderPreview(args[1]); }
                        catch (Exception ex) { File.WriteAllText(Path.Combine(args[1], "error.txt"), ex.ToString()); status = 1; }
                        finally { window.Close(); }
                    };
                    Application.Run(window);
                }
                return status;
            }
            Application.Run(new Workspace(true));
            return 0;
        }

        private static async Task<string> SmokeTest()
        {
            string demo = Path.Combine(Backend.Root, "demo");
            var events = await Backend.Import(new[] {"operations.csv", "materials.csv", "drive-history.csv"}
                .Select(name => Path.Combine(demo, name)));
            var payload = new D { { "events", events }, { "incident", Backend.Load("incident.json") },
                                  { "top", 4 }, { "request", Backend.Load("forecast.json") } };
            var diagnosis = await Backend.Call("diagnose", payload);
            var lead = Backend.Object(Backend.Items(diagnosis, "top_causes").First());
            if (Backend.Text(lead, "id") != "lot_change:B17" || Backend.Text(diagnosis, "status") != "supported")
                throw new InvalidOperationException("Unexpected diagnosis");
            var prediction = await Backend.Call("forecast", payload);
            var risk = Backend.Object(Backend.Items(prediction, "forecasts").First());
            if (Backend.Text(risk, "status") != "elevated_risk" || Backend.Text(risk, "historical_frequency") != "0.6")
                throw new InvalidOperationException("Unexpected forecast");
            events.RemoveAll(e => Backend.Text(e, "id") == "lot-feed");
            if (Backend.Text(await Backend.Call("diagnose", payload), "status") != "provisional")
                throw new InvalidOperationException("Expected provisional verdict after removing the lot record");
            return "PASS: CSV import, diagnosis, source removal, and failure forecast";
        }
    }
}
