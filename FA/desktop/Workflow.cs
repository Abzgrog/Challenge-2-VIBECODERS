using System;
using System.Collections.Generic;
using System.Drawing;
using System.Globalization;
using System.Linq;
using System.Threading.Tasks;
using System.Windows.Forms;
using D = System.Collections.Generic.Dictionary<string, object>;

namespace DrHouseDesktop
{
    internal sealed partial class Workspace
    {
        private readonly QualityChart incidentChart = new QualityChart { Dock = DockStyle.Fill };
        private readonly QualityChart verdictChart = new QualityChart { Dock = DockStyle.Fill };
        private readonly List<FlowLayoutPanel> causeColumns = new List<FlowLayoutPanel>();
        private Label incidentMetric, metricDetail, incidentState, investigationHeading, hypothesisStatus, crossLink;
        private Label startingFinding, startingReason;
        private readonly List<Label> sourceStates = new List<Label>(), sourceReliability = new List<Label>();
        private readonly List<Label> columnCounts = new List<Label>();
        private D proposed = new D();

        private Panel IncidentPage()
        {
            TableLayoutPanel body;
            Label heading, description;
            var page = BuildPage("What went wrong, and what do you think caused it?",
                            "Describe the symptom and your first guess. Dr. House checks it against every data source.",
                            1, out body, out heading, out description);
            body.RowStyles.Add(new RowStyle(SizeType.Absolute, 438));
            body.RowStyles.Add(new RowStyle(SizeType.Absolute, 54));
            body.RowStyles.Add(new RowStyle(SizeType.Percent, 100));
            var cols = Theme.Table(2, Theme.Canvas);
            cols.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 61));
            cols.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 39));
            var left = Theme.Table(1, Theme.Canvas);
            left.Margin = new Padding(0, 0, 13, 0);
            left.RowStyles.Add(new RowStyle(SizeType.Absolute, 172));
            left.RowStyles.Add(new RowStyle(SizeType.Percent, 100));
            var inputs = Theme.Card("Incident");
            inputs.RowStyles.Add(new RowStyle(SizeType.Absolute, 54));
            var metric = Theme.Table(2, Theme.Paper);
            metric.ColumnStyles.Add(new ColumnStyle(SizeType.AutoSize));
            metric.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100));
            incidentMetric = Theme.Label("—", 28, Theme.Text, true);
            incidentMetric.Margin = new Padding(0, 0, 14, 0);
            metricDetail = Theme.Label("Defect rate", 10, Theme.Muted);
            metricDetail.Anchor = AnchorStyles.Left;
            metric.Controls.Add(incidentMetric, 0, 0);
            metric.Controls.Add(metricDetail, 1, 0);
            inputs.Controls.Add(metric, 0, 1);
            inputs.Controls.Add(Fields(new[] {"LINE", "PRODUCT", "CUTOFF (ISO 8601)", "SYMPTOM IDS"},
                new[] {line, product, incidentTime, symptoms}, new float[] {11, 12, 37, 40}), 0, 2);
            left.Controls.Add(inputs, 0, 0);
            var guess = Theme.Card("Your hypothesis");
            guess.RowStyles.Add(new RowStyle(SizeType.Absolute, 84));
            guess.RowStyles.Add(new RowStyle(SizeType.Absolute, 45));
            guess.RowStyles.Add(new RowStyle(SizeType.Absolute, 34));
            guess.RowStyles.Add(new RowStyle(SizeType.Percent, 100));
            var editor = Theme.Surface(Theme.Paper, 2);
            editor.Padding = new Padding(11, 8, 6, 3);
            editor.Margin = new Padding(0, 0, 0, 5);
            editor.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100));
            editor.ColumnStyles.Add(new ColumnStyle(SizeType.AutoSize));
            editor.RowStyles.Add(new RowStyle(SizeType.Percent, 100));
            editor.RowStyles.Add(new RowStyle(SizeType.Absolute, 35));
            hypothesis.BorderStyle = BorderStyle.None;
            editor.Controls.Add(hypothesis, 0, 0);
            editor.SetColumnSpan(hypothesis, 2);
            var hint = Theme.Label("Write in plain language or enter a catalog ID", 9, Theme.Muted);
            hint.Anchor = AnchorStyles.Left;
            editor.Controls.Add(hint, 0, 1);
            editor.Controls.Add(Theme.Button("Interpret", async (s, e) => await Interpret()), 1, 1);
            guess.Controls.Add(editor, 0, 1);
            var confirmation = Theme.Surface(Theme.Neutral, 2);
            confirmation.Padding = new Padding(8, 3, 2, 2);
            confirmation.Margin = new Padding(0, 0, 0, 3);
            confirmation.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100));
            confirmation.ColumnStyles.Add(new ColumnStyle(SizeType.AutoSize));
            hypothesisStatus = Theme.Label("Interpret the hypothesis, then confirm the match.", 9, Theme.Muted);
            hypothesisStatus.AutoEllipsis = true;
            hypothesisStatus.AutoSize = false;
            hypothesisStatus.TextAlign = ContentAlignment.MiddleLeft;
            hypothesisStatus.Dock = DockStyle.Fill;
            confirmation.Controls.Add(hypothesisStatus, 0, 0);
            confirmation.Controls.Add(Actions(Theme.Button("Clear", (s, e) => hypothesis.Clear()),
                Theme.Button("Confirm", (s, e) => ConfirmHypothesis(), true)), 1, 0);
            guess.Controls.Add(confirmation, 0, 2);
            var explanation = Theme.Label("The interpreter maps your wording to a catalog entry. Every applicable cause is still evaluated.", 9, Theme.Muted);
            explanation.AutoSize = false;
            explanation.Dock = DockStyle.Fill;
            explanation.TextAlign = ContentAlignment.MiddleLeft;
            guess.Controls.Add(explanation, 0, 3);
            guess.Controls.Add(Actions(Theme.Button("Staffing", (s, e) => hypothesis.Text = "trainee"),
                Theme.Button("Machine settings", (s, e) => hypothesis.Text = "parameter_change"),
                Theme.Button("Material lot", (s, e) => hypothesis.Text = "lot_change")), 0, 4);
            hypothesis.TextChanged += (s, e) => {
                initial.Clear();
                proposed = new D();
                hypothesisStatus.Text = String.IsNullOrWhiteSpace(hypothesis.Text)
                    ? "No starting hypothesis. The system will test all applicable causes."
                    : "Interpret the hypothesis, then confirm the match.";
            };
            left.Controls.Add(guess, 0, 1);
            cols.Controls.Add(left, 0, 0);
            var sources = Theme.Card("Data sources");
            sources.Dock = DockStyle.Top;
            sources.Height = 389;
            sources.RowStyles.Add(new RowStyle(SizeType.Absolute, 42));
            var sourceHint = Theme.Label("Each source has a reliability weight. Missing records are flagged.", 9, Theme.Muted);
            sourceHint.AutoSize = false;
            sourceHint.Dock = DockStyle.Fill;
            sources.Controls.Add(sourceHint, 0, 1);
            string[] names = {"Production output", "Shift log", "Equipment log", "Material lots", "Shop environment"};
            string[] systems = {"Production records", "Staffing and operations", "Machine and sensor events", "Stock and test results", "Ambient conditions and utilities"};
            for (int index = 0; index < names.Length; index++)
            {
                var row = Theme.Table(3, Theme.Paper);
                row.Padding = new Padding(0, 5, 0, 0);
                row.RowCount = 1;
                row.RowStyles.Add(new RowStyle(SizeType.Percent, 100));
                row.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 62));
                row.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 38));
                row.ColumnStyles.Add(new ColumnStyle(SizeType.AutoSize));
                row.Paint += (s, e) => { using (var pen = new Pen(Theme.Border)) e.Graphics.DrawLine(pen, 0, 0, row.Width, 0); };
                var info = Theme.Table(1, Theme.Paper);
                info.RowCount = 2;
                info.RowStyles.Add(new RowStyle(SizeType.Absolute, 22));
                info.RowStyles.Add(new RowStyle(SizeType.Percent, 100));
                info.Controls.Add(Theme.Label(names[index], 10, Theme.Text, true), 0, 0);
                info.Controls.Add(Theme.Label(systems[index], 8, Theme.Muted), 0, 1);
                row.Controls.Add(info, 0, 0);
                var reliability = Theme.Label("—", 8, Theme.Muted);
                reliability.Anchor = AnchorStyles.Right;
                reliability.Margin = new Padding(0, 0, 7, 0);
                sourceReliability.Add(reliability);
                row.Controls.Add(reliability, 1, 0);
                var state = Theme.Badge("Missing", Theme.Warn, Theme.Sand);
                state.Anchor = AnchorStyles.Right;
                sourceStates.Add(state);
                row.Controls.Add(state, 2, 0);
                sources.RowStyles.Add(new RowStyle(SizeType.Absolute, 56));
                sources.Controls.Add(row, 0, index + 2);
            }
            cols.Controls.Add(sources, 1, 0);
            body.Controls.Add(cols, 0, 1);
            var command = Theme.Surface(Theme.Neutral, 2);
            command.Margin = Padding.Empty;
            command.Padding = new Padding(12, 7, 5, 4);
            command.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100));
            command.ColumnStyles.Add(new ColumnStyle(SizeType.AutoSize));
            incidentState = Theme.Label("Data quality is reflected in the ranking.", 9, Theme.Muted);
            incidentState.Anchor = AnchorStyles.Left;
            command.Controls.Add(incidentState, 0, 0);
            command.Controls.Add(runDiagnosis, 1, 0);
            body.Controls.Add(command, 0, 2);
            body.Controls.Add(new Panel { Dock = DockStyle.Fill, BackColor = Theme.Canvas }, 0, 3);
            line.TextChanged += (s, e) => RefreshIncidentSources();
            product.TextChanged += (s, e) => RefreshIncidentSources();
            incidentTime.TextChanged += (s, e) => RefreshIncidentSources();
            return page;
        }

        private async Task Interpret()
        {
            string guess = hypothesis.Text.Trim();
            if (guess.Length == 0) return;
            await Work("Interpreting starting hypothesis…", async () => {
                D catalog = await Backend.Call("catalog", new D());
                if (hypothesis.Text.Trim() != guess) return;
                string lower = guess.ToLowerInvariant();
                var aliases = new Dictionary<string, string[]> {
                    {"trainee", new[] {"trainee", "training", "new worker", "new employee", "нович", "стаж"}},
                    {"lot_change", new[] {"supplier", "new lot", "material lot", "batch", "партия", "поставщик"}},
                    {"shared_resource", new[] {"pressure", "compressor", "compressed air", "давлен", "компресс"}},
                    {"restart_setup", new[] {"restart", "setup", "перезапуск"}},
                    {"maintenance_change", new[] {"maintenance", "repair", "ремонт"}},
                    {"parameter_change", new[] {"setting", "parameter", "настройк"}},
                    {"storage_exposure", new[] {"moist", "humid", "warehouse", "влаж", "склад"}},
                    {"overload", new[] {"wear", "overload", "runtime", "износ", "нагруз"}}
                };
                var templates = Backend.Items(catalog, "templates").Select(Backend.Object).ToList();
                var direct = templates.FirstOrDefault(item => Backend.Text(item, "id") == lower);
                var matches = templates.Where(item => aliases.ContainsKey(Backend.Text(item, "id")) &&
                    aliases[Backend.Text(item, "id")].Any(alias => lower.Contains(alias))).ToList();
                proposed = direct ?? (matches.Count == 1 ? matches[0] : new D());
                initial.Clear();
                hypothesisStatus.Text = proposed.Count > 0 ? "Suggested: " + Title(Backend.Text(proposed, "id")) + " · Confirm to use it."
                    : "No unambiguous match. Enter a catalog ID or clear the hypothesis.";
                status.Text = proposed.Count > 0 ? "Hypothesis mapped locally." : "Hypothesis needs a clearer match.";
            });
        }

        private void ConfirmHypothesis()
        {
            if (proposed.Count == 0) { status.Text = "Interpret the hypothesis first."; return; }
            initial.Text = Backend.Text(proposed, "id");
            hypothesisStatus.Text = "Confirmed · " + Title(initial.Text);
            status.Text = "Starting hypothesis confirmed.";
        }

        private void RefreshIncidentSources()
        {
            if (incidentMetric == null || sourceStates.Count == 0) return;
            var rows = ReadData();
            var groups = new[] {
                new[] {"Production output", "quality", "production_stop"}, new[] {"Shift log", "staffing", "setup_check", "training_pause"},
                new[] {"Equipment log", "cycle_change", "setting_change", "process_check", "runtime", "maintenance", "restart", "sensor"},
                new[] {"Material lots", "material_use", "storage_assignment", "lab_test"}, new[] {"Shop environment", "ambient", "resource_alarm"}
            };
            int connected = 0;
            for (int index = 0; index < groups.Length; index++)
            {
                var group = groups[index];
                var matching = rows.Where(row => group.Skip(1).Contains(Backend.Text(row, "kind"))).ToList();
                bool present = matching.Count > 0;
                sourceStates[index].Text = present ? "Available" : "Missing";
                sourceStates[index].ForeColor = present ? Theme.Accent : Theme.Warn;
                sourceStates[index].BackColor = present ? Theme.AccentBg : Theme.Sand;
                sourceReliability[index].Text = "No data";
                if (matching.Count > 0)
                {
                    connected++;
                    double average = matching.Average(row => {
                        string raw = Backend.Text(row,"reliability");
                        double confidence;
                        return raw.Length == 0 ? 1 : Double.TryParse(raw, NumberStyles.Float, CultureInfo.InvariantCulture, out confidence) ? confidence : 0;
                    });
                    sourceReliability[index].Text = "Reliability " + average.ToString("0.00", CultureInfo.InvariantCulture);
                }
            }
            incidentState.Text = connected + " of " + groups.Length + " source groups present in the workspace";
            RefreshCharts(rows);
            var history = incidentChart.Points.Where(point => point.Line == line.Text.Trim()).OrderBy(p => p.At).ToList();
            var latest = history.LastOrDefault();
            incidentMetric.Text = latest == null ? "—" : latest.Value.ToString("0.#", CultureInfo.InvariantCulture) + "%";
            metricDetail.Text = latest == null ? "No defect-rate measurements in scope" : "Defect rate on " + latest.Line;
            if (history.Count > 1)
                metricDetail.Text += Environment.NewLine + "Earlier measurements: " + history.Take(history.Count - 1)
                    .Average(point => point.Value).ToString("0.0", CultureInfo.InvariantCulture) + "% average";
        }

        private Panel InvestigationPage()
        {
            TableLayoutPanel body;
            Label explanation;
            var page = BuildPage("Investigation", "Required conditions and evidence from the three decision models.", 2,
                                 out body, out investigationHeading, out explanation);
            body.RowStyles.Add(new RowStyle(SizeType.Absolute, 73));
            body.RowStyles.Add(new RowStyle(SizeType.Percent, 63));
            body.RowStyles.Add(new RowStyle(SizeType.Percent, 37));
            var starting = Theme.Surface(Theme.Paper, 2);
            starting.Padding = new Padding(12, 6, 12, 5);
            starting.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 40));
            starting.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 60));
            startingFinding = Theme.Label("Starting hypothesis", 10, Theme.Text, true);
            startingFinding.Dock = DockStyle.Fill;
            startingFinding.AutoSize = false;
            startingFinding.TextAlign = ContentAlignment.MiddleLeft;
            startingReason = Theme.Label("Run the investigation from the Incident page.", 9, Theme.Muted);
            startingReason.Dock = DockStyle.Fill;
            startingReason.AutoSize = false;
            startingReason.TextAlign = ContentAlignment.MiddleLeft;
            starting.Controls.Add(startingFinding, 0, 0);
            starting.Controls.Add(startingReason, 1, 0);
            body.Controls.Add(starting, 0, 1);
            var cols = Theme.Table(3, Theme.Canvas);
            for (int i = 0; i < 3; i++) cols.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100f / 3));
            var headers = new[] {"Ruled out", "Insufficient data", "Candidates"};
            var badgeColors = new[] {Theme.Blush, Theme.Sand, Theme.AccentBg};
            for (int i = 0; i < headers.Length; i++)
            {
                var card = Theme.Surface(Theme.Neutral, 2);
                card.Padding = new Padding(10, 10, 10, 8);
                card.Margin = new Padding(0, 0, i < 2 ? 12 : 0, 11);
                card.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100));
                card.ColumnStyles.Add(new ColumnStyle(SizeType.AutoSize));
                card.RowStyles.Add(new RowStyle(SizeType.Absolute, 35));
                card.RowStyles.Add(new RowStyle(SizeType.Percent, 100));
                var badge = Theme.Badge(headers[i], i == 2 ? Theme.Accent : Theme.Warn, badgeColors[i]);
                card.Controls.Add(badge, 0, 0);
                var count = Theme.Label("0", 9, Theme.Muted, true);
                count.Anchor = AnchorStyles.Right | AnchorStyles.Top;
                columnCounts.Add(count);
                card.Controls.Add(count, 1, 0);
                var list = new FlowLayoutPanel { FlowDirection = FlowDirection.TopDown, WrapContents = false,
                                                 Dock = DockStyle.Fill, AutoScroll = true, BackColor = Theme.Neutral, Margin = Padding.Empty };
                list.Resize += (s, e) => SizeCauseRows((FlowLayoutPanel)s);
                causeColumns.Add(list);
                card.Controls.Add(list, 0, 1);
                card.SetColumnSpan(list, 2);
                cols.Controls.Add(card, i, 0);
            }
            body.Controls.Add(cols, 0, 2);
            var linked = Theme.Surface(Theme.Paper, 2);
            linked.Margin = Padding.Empty;
            linked.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 34));
            linked.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 66));
            var finding = Theme.Table(1, Theme.Paper);
            finding.RowStyles.Add(new RowStyle(SizeType.Absolute, 23));
            finding.RowStyles.Add(new RowStyle(SizeType.Percent, 100));
            finding.RowStyles.Add(new RowStyle(SizeType.Absolute, 42));
            finding.Controls.Add(Theme.Label("CROSS-LINK", 8, Theme.Muted, true), 0, 0);
            crossLink = Theme.Label("The combined evidence will appear here.", 10, Theme.Text);
            crossLink.AutoSize = false;
            crossLink.Dock = DockStyle.Fill;
            finding.Controls.Add(crossLink, 0, 1);
            finding.Controls.Add(Actions(Theme.Button("See verdict  →", (s, e) => ActivatePage(2), true)), 0, 2);
            linked.Controls.Add(finding, 0, 0);
            linked.Controls.Add(incidentChart, 1, 0);
            body.Controls.Add(linked, 0, 3);
            return page;
        }

        private static void SizeCauseRows(FlowLayoutPanel column)
        {
            int width = Math.Max(125, column.ClientSize.Width - 20);
            foreach (Control item in column.Controls)
                item.MaximumSize = new Size(width, 0);
        }

        private static void AddCause(FlowLayoutPanel column, string title, string text)
        {
            var card = new SurfaceLabel { Text = title + Environment.NewLine + text, AutoSize = true,
                BackColor = Theme.Paper, ForeColor = Theme.Text, Font = Theme.Font(9.5f),
                Padding = new Padding(10), Margin = new Padding(0, 0, 2, 7) };
            column.Controls.Add(card);
        }

        private void RenderInvestigation()
        {
            var start = Backend.Object(Backend.Value(lastDiagnosis, "starting_hypothesis"));
            investigationHeading.Text = Backend.Text(lastDiagnosis,"candidate_count") + " causes tested against the available data";
            string initialState = Backend.Text(start, "status");
            var rejectedInitial = Backend.Items(start, "candidates").Select(Backend.Object).FirstOrDefault();
            startingFinding.Text = start.Count == 0 ? "No starting hypothesis" :
                (rejectedInitial == null ? Title(Backend.Text(start, "id")) : Backend.Text(rejectedInitial, "label"));
            startingReason.Text = start.Count == 0 ? "The system evaluated every applicable cause." : Title(initialState);
            if (rejectedInitial != null)
            {
                var failed = Backend.Items(rejectedInitial, "conditions").Select(Backend.Object)
                    .FirstOrDefault(condition => Backend.Text(condition, "status") == "refuted");
                if (failed != null) startingReason.Text = "Ruled out  ·  " +
                    ObservedValue(Backend.Object(Backend.Value(failed, "evidence"))) + " in the shift record.";
            }
            foreach (FlowLayoutPanel col in causeColumns)
            {
                while (col.Controls.Count > 0) col.Controls[0].Dispose();
            }
            foreach (D cause in Backend.Items(lastDiagnosis, "rejected").Select(Backend.Object))
            {
                var checks = Backend.Items(cause, "conditions").Select(Backend.Object);
                string reason = String.Join(" ", checks.Where(test => Backend.Text(test, "status") == "refuted")
                    .Select(test => "Failed condition: " + Backend.Text(test, "condition")));
                AddCause(causeColumns[0], Backend.Text(cause, "label"), reason);
            }
            var eligible = Backend.Items(lastDiagnosis, "top_causes").Select(Backend.Object).ToList();
            foreach (D cause in eligible)
            {
                var unseen = Backend.Items(cause, "conditions").Select(Backend.Object)
                    .Where(check => Backend.Text(check, "status") == "unknown").ToList();
                bool unknown = unseen.Count > 0 || Number(cause, "evidence_score").GetValueOrDefault() <= 0
                    || Number(cause, "coverage").GetValueOrDefault() == 0;
                string explanation = unseen.Count > 0 ? "Missing: " + Backend.Text(unseen[0], "condition")
                    : unknown ? "Current evidence is insufficient to support this cause."
                    : "Evidence score " + Backend.Text(cause,"evidence_score") + " · " + Percent(cause, "coverage") + " explained";
                AddCause(causeColumns[unknown ? 1 : 2], Backend.Text(cause,"label"), explanation);
            }
            for (int i = 0; i < causeColumns.Count; i++)
            {
                SizeCauseRows(causeColumns[i]);
                columnCounts[i].Text = causeColumns[i].Controls.Count.ToString(CultureInfo.InvariantCulture);
            }
            var clue = eligible.Take(1).SelectMany(cause => Backend.Items(cause,"evidence")).Select(Backend.Object)
                               .FirstOrDefault(item => Backend.Text(item,"model") == "cross_link");
            crossLink.Text = clue == null ? "No cross-source signal supports the leading cause." :
                "Shared signal found" + Environment.NewLine + Environment.NewLine + Backend.Text(clue,"description");
            RefreshIncidentSources();
        }

        private void RefreshCharts(List<D> rows)
        {
            var selectedProduct = product.Text.Trim();
            DateTimeOffset cutoff;
            if (!DateTimeOffset.TryParse(incidentTime.Text, CultureInfo.InvariantCulture, DateTimeStyles.AllowWhiteSpaces, out cutoff))
                cutoff = DateTimeOffset.MaxValue;
            var points = new List<QualityPoint>();
            DateTimeOffset? change = null;
            foreach (D row in rows)
            {
                if (selectedProduct.Length > 0 && Backend.Text(row,"product") != selectedProduct) continue;
                DateTimeOffset at;
                if (!DateTimeOffset.TryParse(Backend.Text(row, "at"), CultureInfo.InvariantCulture, DateTimeStyles.AllowWhiteSpaces, out at) || at > cutoff) continue;
                string kind = Backend.Text(row, "kind");
                string sourceLine = Backend.Text(row, "line");
                if (kind == "material_use" && sourceLine == line.Text.Trim() && (!change.HasValue || at > change.Value)) change = at;
                double value;
                double count, scrap;
                if (kind != "quality") continue;
                if (Double.TryParse(Backend.Text(row,"produced"), NumberStyles.Float, CultureInfo.InvariantCulture, out count) && count > 0 &&
                    Double.TryParse(Backend.Text(row,"scrap"), NumberStyles.Float, CultureInfo.InvariantCulture, out scrap))
                    value = 100 * scrap / count;
                else if (!Double.TryParse(Backend.Text(row,"value"), NumberStyles.Float, CultureInfo.InvariantCulture, out value)) continue;
                if (value >= 0 && value <= 100) points.Add(new QualityPoint { At = at, Line = sourceLine, Value = value });
            }
            foreach (var chart in new[] {incidentChart, verdictChart})
            {
                chart.Points = points;
                chart.FocusLine = line.Text.Trim();
                chart.MaterialChange = change;
                chart.Invalidate();
            }
        }
    }
}
