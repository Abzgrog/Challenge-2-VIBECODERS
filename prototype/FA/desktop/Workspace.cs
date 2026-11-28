using System;
using System.Collections.Generic;
using System.Drawing;
using System.Drawing.Imaging;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Runtime.InteropServices;
using System.Threading.Tasks;
using System.Windows.Forms;
using D = System.Collections.Generic.Dictionary<string, object>;

namespace DrHouseDesktop
{
    internal sealed partial class Workspace : Form
    {
        private readonly Panel content = new Panel { Dock = DockStyle.Fill, BackColor = Theme.Canvas };
        private readonly List<StepButton> navigation = new List<StepButton>();
        private readonly Label status = Theme.Label("Loading workspace…", 9, Theme.Muted);
        private readonly Label summary = Theme.Label("", 10, Theme.Pale);
        private readonly DataGridView data = Theme.Grid(false);
        private readonly DataGridView ranking = Theme.Grid(true);
        private readonly DataGridView sensors = Theme.Grid(true);
        private readonly TextBox forecastDetails = TextArea();
        private readonly TextBox line = Field(), product = Field(), incidentTime = Field(), symptoms = Field();
        private readonly TextBox initial = Field(), asset = Field(), mode = Field(), forecastTime = Field();
        private readonly RiskChart riskChart = new RiskChart { Dock = DockStyle.Fill };
        private readonly Button runDiagnosis, runForecast;
        private readonly TextBox hypothesis = new TextBox { Multiline = true, Dock = DockStyle.Fill, Font = Theme.Font(11),
                                                            BorderStyle = BorderStyle.FixedSingle };
        private readonly Panel[] pages;
        private List<Dictionary<string, object>> ranked = new List<Dictionary<string, object>>();
        private D lastDiagnosis = new D(), lastForecast = new D();
        private bool busy;
        private int active;

        [DllImport("user32.dll")]
        private static extern IntPtr GetWindowDpiAwarenessContext(IntPtr window);

        [DllImport("user32.dll")]
        private static extern bool AreDpiAwarenessContextsEqual(IntPtr first, IntPtr second);

        internal Workspace(bool autoLoad)
        {
            Text = "Dr. House — Manufacturing Diagnostics";
            Font = Theme.Font(10);
            BackColor = Theme.Canvas;
            MinimumSize = new Size(1000, 735);
            ClientSize = new Size(1360, 872);
            StartPosition = FormStartPosition.CenterScreen;
            AutoScaleDimensions = new SizeF(96, 96);
            AutoScaleMode = AutoScaleMode.Dpi;

            runDiagnosis = Theme.Button("Run investigation  →", async (s, e) => {
                if (!String.IsNullOrWhiteSpace(hypothesis.Text) && String.IsNullOrWhiteSpace(initial.Text))
                {
                    status.Text = "Interpret and confirm the starting hypothesis, or clear it to run without one.";
                    hypothesis.Focus();
                    return;
                }
                await RunAnalysis(false);
            }, true);
            runForecast = Theme.Button("Run forecast", async (s, e) => await RunAnalysis(true), true);
            pages = new[] { IncidentPage(), InvestigationPage(), DiagnosisPage(), ForecastPage(), DataPage() };
            var shell = Theme.Table(2, Theme.Canvas);
            shell.ColumnStyles.Add(new ColumnStyle(SizeType.Absolute, 210));
            shell.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100));
            shell.RowStyles.Add(new RowStyle(SizeType.Percent, 100));
            shell.Controls.Add(Sidebar(), 0, 0);
            var main = Theme.Table(1, Theme.Canvas);
            main.Padding = new Padding(34, 18, 34, 9);
            main.RowStyles.Add(new RowStyle(SizeType.Percent, 100));
            main.RowStyles.Add(new RowStyle(SizeType.Absolute, 24));
            main.Controls.Add(content, 0, 0);
            main.Controls.Add(status, 0, 1);
            status.Anchor = AnchorStyles.Left;
            shell.Controls.Add(main, 1, 0);
            Controls.Add(shell);
            ActivatePage(0);
            if (autoLoad) Shown += async (s, e) => await LoadDemo(false);
        }

        protected override void OnFormClosed(FormClosedEventArgs e)
        {
            foreach (Panel page in pages)
                if (page.Parent == null) page.Dispose();
            base.OnFormClosed(e);
        }

        internal async Task RenderPreview(string directory)
        {
            await LoadDemo(false);
            await Interpret();
            ConfirmHypothesis();
            SavePreview(directory, 0, "incident");
            await RunAnalysis(false);
            SavePreview(directory, 1, "investigation");
            SavePreview(directory, 2, "verdict");
            await RunAnalysis(true);
            SavePreview(directory, 3, "forecast");
            if (!verdictLead.Text.Contains("B17") || riskChart.Rate != .6 || data.Rows.Count == 0)
                throw new InvalidOperationException("Preview did not render the expected backend results.");
            bool perMonitorV2 = AreDpiAwarenessContextsEqual(GetWindowDpiAwarenessContext(Handle), new IntPtr(-4));
            File.WriteAllText(Path.Combine(directory, "passed.txt"),
                "Rendered four screens with the bundled backend. PerMonitorV2: " + perMonitorV2 + ", device DPI: " + DeviceDpi);
        }

        private void SavePreview(string directory, int page, string stem)
        {
            ActivatePage(page);
            PerformLayout();
            Update();
            using (var bitmap = new Bitmap(Width, Height))
            {
                DrawToBitmap(bitmap, new Rectangle(Point.Empty, Size));
                bitmap.Save(Path.Combine(directory, stem + ".png"), ImageFormat.Png);
            }
        }

        private static TextBox Field()
        {
            return new TextBox { Dock = DockStyle.Fill, Font = Theme.Font(10), BorderStyle = BorderStyle.FixedSingle,
                                 Margin = new Padding(0, 2, 11, 0) };
        }

        private static TextBox TextArea()
        {
            return new TextBox { Dock = DockStyle.Fill, Font = Theme.Font(10), Multiline = true, ReadOnly = true,
                                 ScrollBars = ScrollBars.Vertical, BackColor = Theme.Paper,
                                 ForeColor = Theme.Text, BorderStyle = BorderStyle.None, TabStop = false };
        }

        private Control Sidebar()
        {
            var rail = Theme.Table(1, Theme.Deep);
            rail.Padding = new Padding(16, 24, 16, 14);
            foreach (int height in new[] {54, 34, 55, 55, 55, 14, 42, 42}) rail.RowStyles.Add(new RowStyle(SizeType.Absolute, height));
            rail.RowStyles.Add(new RowStyle(SizeType.Percent, 100));
            rail.RowStyles.Add(new RowStyle(SizeType.Absolute, 76));
            rail.RowStyles.Add(new RowStyle(SizeType.Absolute, 30));
            var brand = Theme.Table(2, Theme.Deep);
            brand.ColumnStyles.Add(new ColumnStyle(SizeType.Absolute, 43));
            brand.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100));
            var mark = Theme.Badge("H", Theme.Deep, Theme.Lime);
            mark.Font = Theme.Font(15, true);
            mark.Padding = Padding.Empty;
            mark.AutoSize = false;
            mark.Size = new Size(33, 33);
            mark.TextAlign = ContentAlignment.MiddleCenter;
            brand.Controls.Add(mark, 0, 0);
            var brandText = Theme.Table(1, Theme.Deep);
            brandText.RowStyles.Add(new RowStyle(SizeType.Absolute, 27));
            brandText.Controls.Add(Theme.Label("Dr. House", 14, Color.White, true), 0, 0);
            brandText.Controls.Add(Theme.Label("Root cause analysis", 8, Theme.Pale), 0, 1);
            brand.Controls.Add(brandText, 1, 0);
            rail.Controls.Add(brand, 0, 0);
            var navigationTitle = Theme.Label("INVESTIGATION", 8, Theme.Pale, true);
            navigationTitle.Anchor = AnchorStyles.Left | AnchorStyles.Bottom;
            navigationTitle.Margin = new Padding(0, 0, 0, 8);
            rail.Controls.Add(navigationTitle, 0, 1);
            var names = new[] { "Incident", "Investigation", "Verdict", "Failure forecast", "Data workspace" };
            var captions = new[] {"Symptom & hypothesis", "Test every cause", "Cause & evidence"};
            for (int index = 0; index < names.Length; index++)
            {
                int target = index;
                var btn = new StepButton { Text = names[index], Number = index < 3 ? index + 1 : 0,
                    Caption = index < 3 ? captions[index] : null, Dock = DockStyle.Fill, Font = Theme.Font(10),
                    BackColor = Theme.Deep, FlatStyle = FlatStyle.Flat, Cursor = Cursors.Hand, Margin = new Padding(0, 0, 0, 5) };
                btn.Click += (s, e) => ActivatePage(target);
                navigation.Add(btn);
                rail.Controls.Add(btn, 0, index < 3 ? index + 2 : index + 3);
            }
            var current = Theme.Surface(Theme.DeepActive);
            current.Padding = new Padding(10, 10, 7, 8);
            current.Controls.Add(Theme.Label("CURRENT CASE", 8, Theme.Pale, true), 0, 0);
            var railCase = Theme.Label("Manufacturing incident", 9, Color.White);
            line.TextChanged += (s, e) => railCase.Text = String.IsNullOrWhiteSpace(line.Text) ? "Manufacturing incident" : line.Text.Trim() + "  ·  Defect rate";
            current.Controls.Add(railCase, 0, 1);
            rail.Controls.Add(current, 0, 9);
            rail.Controls.Add(summary, 0, 10);
            return rail;
        }

        private void ActivatePage(int index)
        {
            active = index;
            if (pages[index].Parent != content)
            {
                content.SuspendLayout();
                content.Controls.Clear();
                content.Controls.Add(pages[index]);
                content.ResumeLayout(true);
            }
            for (int i = 0; i < navigation.Count; i++)
            {
                navigation[i].Selected = i == index;
                navigation[i].Completed = i < 3 && (index < 3 ? i < index : lastDiagnosis.Count > 0 && i < 2);
                navigation[i].Invalidate();
            }
        }

        private async Task<bool> Work(string pending, Func<Task> action)
        {
            if (busy) return false;
            busy = true;
            status.Text = pending;
            status.ForeColor = Theme.Muted;
            runDiagnosis.Enabled = runForecast.Enabled = false;
            UseWaitCursor = true;
            try { await action(); return true; }
            catch (Exception ex)
            {
                status.Text = "Operation failed. " + ex.Message.Split('\n')[0].Trim();
                status.ForeColor = Theme.Warn;
                MessageBox.Show(this, ex.Message, "Dr. House", MessageBoxButtons.OK, MessageBoxIcon.Warning);
                return false;
            }
            finally { busy = false; runDiagnosis.Enabled = runForecast.Enabled = true; UseWaitCursor = false; }
        }

        private async Task LoadDemo(bool analyze)
        {
            bool loaded = await Work("Loading demo data…", async () => {
                string demo = Path.Combine(Backend.Root, "demo");
                var events = await Backend.Import(new[] {"operations.csv", "materials.csv", "drive-history.csv"}
                    .Select(name => Path.Combine(demo, name)));
                var incident = Backend.Load("incident.json");
                line.Text = Backend.Text(incident, "line");
                product.Text = Backend.Text(incident, "product");
                incidentTime.Text = Backend.Text(incident, "at");
                hypothesis.Text = "I think new trainees made mistakes on Line 3.";
                initial.Clear();
                symptoms.Text = String.Join(", ", Backend.Object(Backend.Value(incident, "symptoms"))
                    .Select(x => x.Key + "=" + Convert.ToString(x.Value, CultureInfo.InvariantCulture)));
                var forecast = Backend.Load("forecast.json");
                asset.Text = Backend.Text(forecast, "asset");
                mode.Text = Backend.Text(forecast, "mode");
                forecastTime.Text = Backend.Text(forecast, "at");
                WriteData(events);
                status.Text = "Demo data loaded.";
                RefreshIncidentSources();
            });
            if (loaded && analyze) await RunAnalysis(false);
        }

        private async Task ImportData()
        {
            if (busy) return;
            using (var dialog = new OpenFileDialog { Multiselect = true, Filter = "CSV files (*.csv)|*.csv",
                                                       Title = "Open manufacturing data" })
            {
                if (dialog.ShowDialog(this) != DialogResult.OK) return;
                var paths = dialog.FileNames;
                await Work("Reading CSV…", async () => {
                    var rows = await Backend.Import(paths);
                    WriteData(rows);
                    RefreshIncidentSources();
                    status.Text = "Imported " + rows.Count + " events from " + paths.Length + " file(s). Run an analysis to refresh results.";
                });
            }
        }

        private async Task RunAnalysis(bool prediction)
        {
            await Work(prediction ? "Estimating failure risk…" : "Checking hypotheses…", async () => {
                var body = new D { {"events", ReadData()} };
                if (prediction)
                {
                    body["request"] = new D { {"asset", asset.Text.Trim()}, {"mode", mode.Text.Trim()},
                                              {"at", forecastTime.Text.Trim()} };
                    lastForecast = await Backend.Call("forecast", body);
                    RenderForecast();
                }
                else
                {
                    body["incident"] = new D { {"line", line.Text.Trim()}, {"product", product.Text.Trim()},
                                               {"at", incidentTime.Text.Trim()}, {"starting_hypothesis", initial.Text.Trim()},
                                               {"symptoms", ReadSymptoms()} };
                    body["top"] = Int32.MaxValue;
                    lastDiagnosis = await Backend.Call("diagnose", body);
                    RenderInvestigation();
                    RenderDiagnosis();
                    ActivatePage(1);
                }
                status.Text = prediction ? "Forecast updated from workspace events." : "Investigation updated from workspace events.";
            });
        }

        private D ReadSymptoms()
        {
            var result = new D();
            foreach (var entry in symptoms.Text.Split(new[] {','}, StringSplitOptions.RemoveEmptyEntries))
            {
                string[] pair = entry.Trim().Split('=');
                double weight = 1;
                if (pair.Length > 2 || String.IsNullOrWhiteSpace(pair[0]) || (pair.Length == 2 &&
                    (!Double.TryParse(pair[1], NumberStyles.Float, CultureInfo.InvariantCulture, out weight)
                        || Double.IsNaN(weight) || Double.IsInfinity(weight) || weight <= 0)))
                    throw new FormatException("Use comma-separated symptom IDs with optional weights, such as high_scrap=2, long_cycle=1.");
                result[pair[0].Trim()] = weight;
            }
            return result;
        }

        private void ExportResult()
        {
            if (active == 0 || active == 4 || busy) return;
            D result = active < 3 ? lastDiagnosis : lastForecast;
            if (result.Count == 0) { status.Text = "Run an analysis before exporting."; return; }
            using (var dialog = new SaveFileDialog { Filter = "JSON result (*.json)|*.json", DefaultExt = "json",
                                                     FileName = active < 3 ? "diagnosis.json" : "forecast.json" })
            {
                if (dialog.ShowDialog(this) != DialogResult.OK) return;
                try { File.WriteAllText(dialog.FileName, Backend.Serialize(result)); status.Text = "Result exported."; }
                catch (Exception ex) { MessageBox.Show(this, ex.Message, "Could not export result"); }
            }
        }
    }
}
