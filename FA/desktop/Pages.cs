using System;
using System.Collections.Generic;
using System.Drawing;
using System.Globalization;
using System.Linq;
using System.Text;
using System.Windows.Forms;
using D = System.Collections.Generic.Dictionary<string, object>;

namespace DrHouseDesktop
{
    internal sealed partial class Workspace
    {
        private Label verdict, verdictLead, forecastState, eventCount;
        private Label verdictHeader, verdictCaption;
        private TextBox keyNote, nextNote, residualNote;
        private readonly DataGridView evidenceGrid = Theme.Grid(true);

        private static FlowLayoutPanel Actions(params Control[] controls)
        {
            var row = new FlowLayoutPanel { AutoSize = true, AutoSizeMode = AutoSizeMode.GrowAndShrink,
                                            WrapContents = false, Margin = new Padding(0) };
            row.Controls.AddRange(controls);
            return row;
        }

        private static Panel Page(string title, string caption, out TableLayoutPanel body, params Control[] buttons)
        {
            Label heading, description;
            return BuildPage(title, caption, 0, out body, out heading, out description, buttons);
        }

        private static Panel BuildPage(string title, string caption, int step, out TableLayoutPanel body,
                                       out Label titleLabel, out Label description, params Control[] buttons)
        {
            var page = new Panel { Dock = DockStyle.Fill, BackColor = Theme.Canvas };
            body = Theme.Table(1, Theme.Canvas);
            string stage = step == 1 ? "Incident" : step == 2 ? "Investigation" : "Verdict";
            body.RowStyles.Add(new RowStyle(SizeType.Absolute, step == 0 ? 67 : 126));
            var masthead = Theme.Table(1, Theme.Canvas);
            if (step > 0)
            {
                masthead.RowStyles.Add(new RowStyle(SizeType.Absolute, 45));
                var crumb = Theme.Table(2, Theme.Canvas);
                crumb.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100));
                crumb.ColumnStyles.Add(new ColumnStyle(SizeType.AutoSize));
                crumb.Margin = new Padding(0, 0, 0, 9);
                var path = Theme.Label("Plant workspace   /   " + (step == 1 ? "New investigation" : stage), 9, Theme.Muted);
                path.Anchor = AnchorStyles.Left;
                crumb.Controls.Add(path, 0, 0);
                var badge = Theme.Badge("●  Local workspace", Theme.Accent, Theme.Paper);
                badge.Anchor = AnchorStyles.Right;
                crumb.Controls.Add(badge, 1, 0);
                crumb.Paint += (s, e) => { using (var pen = new Pen(Theme.Border)) e.Graphics.DrawLine(pen, 0, crumb.Height - 1, crumb.Width, crumb.Height - 1); };
                masthead.Controls.Add(crumb, 0, 0);
            }
            var header = Theme.Table(2, Theme.Canvas);
            header.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100));
            header.ColumnStyles.Add(new ColumnStyle(SizeType.AutoSize));
            var heading = Theme.Table(1, Theme.Canvas);
            if (step > 0)
            {
                heading.RowStyles.Add(new RowStyle(SizeType.Absolute, 19));
                heading.Controls.Add(Theme.Label("STEP " + step + " OF 3  ·  " + stage.ToUpperInvariant(), 8, Theme.Muted, true), 0, 0);
            }
            int titleRow = step == 0 ? 0 : 1;
            heading.RowStyles.Add(new RowStyle(SizeType.Absolute, 34));
            heading.RowStyles.Add(new RowStyle(SizeType.Percent, 100));
            titleLabel = Theme.Label(title, step == 0 ? 22 : 19, Theme.Text, true);
            description = Theme.Label(caption, 10, Theme.Muted);
            heading.Controls.Add(titleLabel, 0, titleRow);
            heading.Controls.Add(description, 0, titleRow + 1);
            header.Controls.Add(heading, 0, 0);
            FlowLayoutPanel actions = Actions(buttons);
            actions.Anchor = AnchorStyles.Right | AnchorStyles.Top;
            actions.Margin = new Padding(4, 7, 0, 0);
            header.Controls.Add(actions, 1, 0);
            masthead.Controls.Add(header, 0, step == 0 ? 0 : 1);
            body.Controls.Add(masthead, 0, 0);
            page.Controls.Add(body);
            return page;
        }

        private static TableLayoutPanel Fields(string[] names, TextBox[] controls, float[] widths)
        {
            var table = Theme.Table(names.Length, Theme.Paper);
            table.RowStyles.Add(new RowStyle(SizeType.Absolute, 21));
            table.RowStyles.Add(new RowStyle(SizeType.Percent, 100));
            for (int index = 0; index < names.Length; index++)
            {
                table.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, widths[index]));
                table.Controls.Add(Theme.Label(names[index], 9, Theme.Muted, true), index, 0);
                table.Controls.Add(controls[index], index, 1);
            }
            return table;
        }

        private Panel DiagnosisPage()
        {
            TableLayoutPanel body;
            var page = BuildPage("Verdict", "Leading explanation and the evidence behind it.", 3,
                                 out body, out verdictHeader, out verdictCaption);
            body.RowStyles.Add(new RowStyle(SizeType.Percent, 47));
            body.RowStyles.Add(new RowStyle(SizeType.Percent, 53));
            body.RowStyles.Add(new RowStyle(SizeType.Absolute, 48));
            var overview = Theme.Table(2, Theme.Canvas);
            overview.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 39));
            overview.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 61));
            var lead = Theme.Card("Leading cause");
            lead.BackColor = Theme.AccentBg;
            lead.Margin = new Padding(0, 0, 12, 11);
            lead.RowStyles.Add(new RowStyle(SizeType.Absolute, 38));
            lead.RowStyles.Add(new RowStyle(SizeType.Absolute, 26));
            lead.RowStyles.Add(new RowStyle(SizeType.Percent, 100));
            verdictLead = Theme.Label("Awaiting investigation", 13, Theme.Text, true);
            verdictLead.AutoSize = false;
            verdictLead.AutoEllipsis = true;
            verdictLead.Dock = DockStyle.Fill;
            lead.Controls.Add(verdictLead, 0, 1);
            verdict = Theme.Label("Run a diagnosis to see the current verdict.", 9, Theme.Muted, true);
            lead.Controls.Add(verdict, 0, 2);
            ranking.Columns.Add(new DataGridViewTextBoxColumn { HeaderText = "Cause", AutoSizeMode = DataGridViewAutoSizeColumnMode.Fill });
            ranking.Columns.Add(new DataGridViewTextBoxColumn { HeaderText = "Rank share", Width = 85 });
            ranking.Columns.Add(new DataGridViewTextBoxColumn { HeaderText = "Covered", Width = 71 });
            ranking.BackgroundColor = Theme.AccentBg;
            ranking.ColumnHeadersDefaultCellStyle.BackColor = Theme.AccentBg;
            ranking.DefaultCellStyle.BackColor = Theme.AccentBg;
            ranking.DefaultCellStyle.SelectionBackColor = Theme.Neutral;
            ranking.ColumnHeadersHeight = 24;
            ranking.RowTemplate.Height = 34;
            ranking.DefaultCellStyle.WrapMode = DataGridViewTriState.True;
            ranking.AutoSizeRowsMode = DataGridViewAutoSizeRowsMode.AllCells;
            ranking.DefaultCellStyle.Padding = new Padding(2, 3, 2, 3);
            ranking.SelectionChanged += (s, e) => RenderEvidence();
            lead.Controls.Add(ranking, 0, 3);
            var trends = Theme.Card("Defect rate by line");
            trends.Controls.Add(verdictChart, 0, 1);
            overview.Controls.Add(lead, 0, 0);
            overview.Controls.Add(trends, 1, 0);
            body.Controls.Add(overview, 0, 1);
            var panes = Theme.Table(2, Theme.Canvas);
            panes.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 63));
            panes.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 37));
            var evidence = Theme.Card("Why this verdict?");
            evidence.Margin = new Padding(0, 0, 12, 11);
            string[] headings = {"Fact", "Source records", "Observed", "Effect"};
            float[] widths = {38, 25, 23, 14};
            for (int i = 0; i < headings.Length; i++)
                evidenceGrid.Columns.Add(new DataGridViewTextBoxColumn { HeaderText = headings[i], FillWeight = widths[i],
                    AutoSizeMode = DataGridViewAutoSizeColumnMode.Fill, SortMode = DataGridViewColumnSortMode.NotSortable });
            evidenceGrid.DefaultCellStyle.WrapMode = DataGridViewTriState.True;
            evidenceGrid.AutoSizeRowsMode = DataGridViewAutoSizeRowsMode.AllCells;
            evidenceGrid.DefaultCellStyle.Padding = new Padding(3, 6, 3, 6);
            evidence.Controls.Add(evidenceGrid, 0, 1);
            panes.Controls.Add(evidence, 0, 0);
            var findings = Theme.Table(1, Theme.Canvas);
            foreach (int portion in new[] {30, 44, 26}) findings.RowStyles.Add(new RowStyle(SizeType.Percent, portion));
            findings.Controls.Add(VerdictNote("Key evidence", Theme.Paper, out keyNote), 0, 0);
            findings.Controls.Add(VerdictNote("Next checks", Theme.Paper, out nextNote), 0, 1);
            findings.Controls.Add(VerdictNote("Unexplained residual", Theme.Neutral, out residualNote), 0, 2);
            panes.Controls.Add(findings, 1, 0);
            body.Controls.Add(panes, 0, 2);
            var bottom = Theme.Surface(Theme.Neutral, 2);
            bottom.Padding = new Padding(12, 3, 5, 3);
            bottom.Margin = Padding.Empty;
            bottom.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100));
            bottom.ColumnStyles.Add(new ColumnStyle(SizeType.AutoSize));
            var foot = Theme.Label("Decision support  ·  Verify the mechanism before acting", 9, Theme.Muted);
            foot.Anchor = AnchorStyles.Left;
            bottom.Controls.Add(foot, 0, 0);
            bottom.Controls.Add(Theme.Button("Export report", (s, e) => ExportResult()), 1, 0);
            body.Controls.Add(bottom, 0, 3);
            return page;
        }

        private static Control VerdictNote(string heading, Color color, out TextBox text)
        {
            var card = Theme.Surface(color);
            card.Padding = new Padding(13, 8, 13, 7);
            card.RowStyles.Add(new RowStyle(SizeType.Absolute, 23));
            card.RowStyles.Add(new RowStyle(SizeType.Percent, 100));
            card.Controls.Add(Theme.Label(heading.ToUpperInvariant(), 8, Theme.Accent, true), 0, 0);
            text = TextArea();
            text.Font = Theme.Font(10);
            text.BackColor = color;
            card.Controls.Add(text, 0, 1);
            return card;
        }

        private Panel ForecastPage()
        {
            TableLayoutPanel body;
            var page = Page("Failure forecast", "Compare current sensor trends with completed historical episodes.", out body,
                            Theme.Button("Export JSON", (s, e) => ExportResult()), runForecast);
            body.RowStyles.Add(new RowStyle(SizeType.Absolute, 112));
            body.RowStyles.Add(new RowStyle(SizeType.Percent, 100));
            var request = Theme.Card("Forecast context");
            request.Controls.Add(Fields(new[] {"ASSET", "OPERATING MODE", "AS OF (ISO 8601)"},
                new[] {asset, mode, forecastTime}, new float[] {20, 29, 51}), 0, 1);
            body.Controls.Add(request, 0, 1);
            var panes = Theme.Table(2, Theme.Canvas);
            panes.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 50));
            panes.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 50));
            var risk = Theme.Card("Historical failure frequency");
            risk.Margin = new Padding(0, 0, 9, 0);
            risk.RowStyles.Add(new RowStyle(SizeType.Absolute, 28));
            risk.RowStyles.Add(new RowStyle(SizeType.Absolute, 96));
            risk.RowStyles.Add(new RowStyle(SizeType.Percent, 100));
            forecastState = Theme.Label("Run a forecast to compare episodes.", 10, Theme.Muted, true);
            risk.Controls.Add(forecastState, 0, 1);
            risk.Controls.Add(riskChart, 0, 2);
            risk.Controls.Add(forecastDetails, 0, 3);
            var signals = Theme.Card("Sensor trends");
            signals.Margin = Padding.Empty;
            sensors.Columns.Add(new DataGridViewTextBoxColumn { HeaderText = "Sensor", AutoSizeMode = DataGridViewAutoSizeColumnMode.Fill });
            sensors.Columns.Add(new DataGridViewTextBoxColumn { HeaderText = "Rate / h", Width = 83 });
            sensors.Columns.Add(new DataGridViewTextBoxColumn { HeaderText = "Threshold", Width = 85 });
            sensors.Columns.Add(new DataGridViewTextBoxColumn { HeaderText = "Pattern", Width = 80 });
            signals.Controls.Add(sensors, 0, 1);
            panes.Controls.Add(risk, 0, 0);
            panes.Controls.Add(signals, 1, 0);
            body.Controls.Add(panes, 0, 2);
            return page;
        }

        private Panel DataPage()
        {
            TableLayoutPanel body;
            var page = Page("Data workspace", "Edit values, timestamps and source reliability, then rerun either analysis.", out body,
                            Theme.Button("Reload demo", async (s, e) => await LoadDemo(false)),
                            Theme.Button("Import CSV", async (s, e) => await ImportData(), true));
            body.RowStyles.Add(new RowStyle(SizeType.Percent, 100));
            var card = Theme.Card("Source events");
            card.Margin = Padding.Empty;
            card.RowStyles.Add(new RowStyle(SizeType.Absolute, 42));
            card.RowStyles.Add(new RowStyle(SizeType.Percent, 100));
            eventCount = Theme.Label("0 events", 9, Theme.Muted, true);
            eventCount.Padding = new Padding(9, 8, 0, 0);
            card.Controls.Add(Actions(Theme.Button("Add row", (s,e) => AddRow()),
                                      Theme.Button("Remove selected", (s,e) => RemoveRows()), eventCount), 0, 1);
            data.SelectionMode = DataGridViewSelectionMode.CellSelect;
            data.EditMode = DataGridViewEditMode.EditOnKeystrokeOrF2;
            data.CellEndEdit += (s, e) => status.Text = "Input changed. Rerun an analysis to refresh results.";
            card.Controls.Add(data, 0, 2);
            BodyDataColumns(new[] {"id", "at", "kind", "source", "reliability"});
            body.Controls.Add(card, 0, 1);
            return page;
        }

        private void BodyDataColumns(IEnumerable<string> columns)
        {
            data.Columns.Clear();
            foreach (string key in columns)
            {
                int width = key == "at" || key == "observed_until" ? 195 : key == "id" ? 155 : 113;
                data.Columns.Add(new DataGridViewTextBoxColumn { Name = key, HeaderText = key, Width = width,
                    SortMode = DataGridViewColumnSortMode.NotSortable });
            }
        }

        private void WriteData(List<D> events)
        {
            var standard = new[] {"id", "at", "kind", "source", "reliability"};
            var columns = standard.Concat(events.SelectMany(row => row.Keys)).Distinct(StringComparer.Ordinal).ToArray();
            data.Rows.Clear();
            BodyDataColumns(columns);
            foreach (D item in events)
                data.Rows.Add(columns.Select(key => (object)Backend.Text(item, key)).ToArray());
            UpdateCount();
        }

        private List<D> ReadData()
        {
            data.EndEdit();
            var events = new List<D>();
            foreach (DataGridViewRow row in data.Rows)
            {
                var item = new D();
                foreach (DataGridViewColumn column in data.Columns)
                    item[column.Name] = Convert.ToString(row.Cells[column.Index].Value, CultureInfo.InvariantCulture) ?? "";
                if (item.Values.Any(value => !String.IsNullOrWhiteSpace(Convert.ToString(value)))) events.Add(item);
            }
            return events;
        }

        private void AddRow()
        {
            if (busy) return;
            int index = data.Rows.Add();
            data.CurrentCell = data.Rows[index].Cells[0];
            data.BeginEdit(true);
            UpdateCount();
        }

        private void RemoveRows()
        {
            if (busy) return;
            data.EndEdit();
            foreach (int row in data.SelectedCells.Cast<DataGridViewCell>().Select(cell => cell.RowIndex)
                                                             .Distinct().OrderByDescending(index => index).ToArray())
                data.Rows.RemoveAt(row);
            UpdateCount();
            status.Text = "Rows removed from the workspace. Rerun to refresh results.";
        }

        private void UpdateCount()
        {
            eventCount.Text = data.Rows.Count + " events";
            summary.Text = data.Rows.Count + " workspace events";
        }

        private static double? Number(D item, string key)
        {
            var value = Backend.Value(item, key);
            return value == null ? (double?)null : Convert.ToDouble(value, CultureInfo.InvariantCulture);
        }

        private static string Percent(D item, string key)
        {
            double? number = Number(item, key);
            return number.HasValue ? number.Value.ToString("P0", CultureInfo.InvariantCulture) : "—";
        }

        private static string Title(string value) { return value.Replace('_', ' '); }

        private void RenderDiagnosis()
        {
            bool supported = Backend.Text(lastDiagnosis, "status") == "supported";
            verdict.ForeColor = supported ? Theme.Good : Theme.Warn;
            verdict.Text = (supported ? "Supported verdict" : "Provisional verdict") + "  ·  " +
                Backend.Text(lastDiagnosis, "candidate_count") + " hypotheses checked";
            ranked = Backend.Items(lastDiagnosis, "top_causes").Take(4).Select(Backend.Object).ToList();
            verdictHeader.Text = ranked.Count > 0 ? Backend.Text(ranked[0], "label") : "The cause remains uncertain";
            verdictLead.Text = ranked.Count > 0 ? verdictHeader.Text.Replace(" is associated with the deviation", "") : "No eligible cause";
            var start = Backend.Object(Backend.Value(lastDiagnosis, "starting_hypothesis"));
            verdictCaption.Text = Backend.Text(start, "status") == "refuted"
                ? "The starting hypothesis was ruled out. Review the evidence behind the leading cause."
                : "Review the leading explanation and the observations behind it.";
            ranking.Rows.Clear();
            foreach (D item in ranked)
                ranking.Rows.Add(Backend.Text(item, "label"), Percent(item, "rating_share"), Percent(item, "coverage"));
            RenderEvidence();
        }

        private void RenderEvidence()
        {
            if (lastDiagnosis.Count == 0) return;
            var starting = Backend.Object(Backend.Value(lastDiagnosis, "starting_hypothesis"));
            var reasons = Backend.Items(lastDiagnosis, "provisional_reasons").Select(x => Title(Convert.ToString(x))).ToArray();
            var unexplained = Backend.Items(lastDiagnosis, "unexplained_residual").Select(x => Title(Convert.ToString(x))).ToArray();
            residualNote.Text = unexplained.Length > 0 ? "Unexplained: " + String.Join(", ", unexplained)
                : "All declared symptoms are covered by the leading explanation.";
            if (reasons.Length > 0)
                residualNote.Text += Environment.NewLine + "Provisional: " + String.Join(", ", reasons);
            var key = Backend.Object(Backend.Value(lastDiagnosis, "key_evidence"));
            string keyId = Backend.Text(key, "removed_event_id");
            keyNote.Text = key.Count == 0 ? "No decisive record identified." :
                "Without " + keyId + ", the verdict is " + Title(Backend.Text(key, "verdict_after_removal")) + ".";
            if (Object.Equals(Backend.Value(key, "leader_changed"), true))
                keyNote.Text += Environment.NewLine + "The leading cause changes when this record is removed.";
            evidenceGrid.Rows.Clear();
            int selected = ranking.CurrentRow == null ? 0 : ranking.CurrentRow.Index;
            if (selected >= 0 && selected < ranked.Count)
            {
                D cause = ranked[selected];
                foreach (D clue in Backend.Items(cause, "evidence").Select(Backend.Object))
                {
                    double contribution = Number(clue, "contribution").GetValueOrDefault();
                    var records = Backend.Items(clue, "events").Select(Backend.Object).ToList();
                    bool decisive = selected == 0 && keyId.Length > 0 && records.Any(item => Backend.Text(item, "id") == keyId);
                    AddEvidence(Backend.Text(clue, "description"), records,
                        decisive ? "Key evidence" : contribution >= 0 ? "Supports" : "Conflicts",
                        decisive ? Theme.AccentBg : contribution >= 0 ? Theme.Neutral : Theme.Blush);
                }
                nextNote.Text = Backend.Text(cause, "next_check");
                if (selected == 0 && ranked.Count > 1 && Backend.Text(ranked[1], "next_check") != nextNote.Text)
                    nextNote.Text += Environment.NewLine + Environment.NewLine + "Alternative: " + Backend.Text(ranked[1], "next_check");
            }
            else nextNote.Text = "Collect more evidence before choosing a check.";
            if (Backend.Text(starting, "status") == "refuted")
                foreach (D rejected in Backend.Items(starting, "candidates").Select(Backend.Object))
                    foreach (D condition in Backend.Items(rejected, "conditions").Select(Backend.Object))
                        if (Backend.Text(condition, "status") == "refuted")
                            AddEvidence(Backend.Text(condition, "condition"),
                                new[] { Backend.Object(Backend.Value(condition, "evidence")) }, "Rules out guess", Theme.Blush);
            evidenceGrid.ClearSelection();
        }

        private void AddEvidence(string fact, IEnumerable<D> events, string effect, Color color)
        {
            var sources = events.Select(item => Backend.Text(item, "source") + " / " + Backend.Text(item, "id"));
            int i = evidenceGrid.Rows.Add(fact, String.Join(Environment.NewLine, sources),
                String.Join(Environment.NewLine, events.Select(ObservedValue)), effect);
            evidenceGrid.Rows[i].Cells[3].Style.BackColor = color;
        }

        private static string ObservedValue(D item)
        {
            var fields = Backend.Object(Backend.Value(item, "fields"));
            string kind = Backend.Text(item, "kind"), lot = Backend.Text(fields, "lot"), value = Backend.Text(fields, "value");
            if (kind == "staffing") return Backend.Text(fields, "trainees") + " trainees";
            if (kind == "material_use") return lot + " → " + Backend.Text(fields, "line");
            if (kind == "quality" && value.Length > 0) return value + "% scrap · " + Backend.Text(fields, "line");
            if (value.Length > 0) return value + " · " + Title(kind);
            return Title(kind);
        }


        private void RenderForecast()
        {
            sensors.Rows.Clear();
            var results = Backend.Items(lastForecast, "forecasts").Select(Backend.Object).ToList();
            D first = results.FirstOrDefault() ?? new D();
            string state = Backend.Text(first, "status");
            forecastState.Text = results.Count == 0 ? "No forecast profiles configured." :
                CultureInfo.InvariantCulture.TextInfo.ToTitleCase(Title(state)) + " · " + Backend.Text(first, "horizon_hours") + " h";
            forecastState.ForeColor = state == "no_elevated_risk_detected" ? Theme.Good : Theme.Warn;
            riskChart.Rate = Number(first, "historical_frequency");
            riskChart.Baseline = Number(first, "baseline_frequency");
            riskChart.Invalidate();
            var notes = new StringBuilder();
            foreach (D result in results)
            {
                notes.AppendLine(Title(Backend.Text(result,"failure_type")) + "  ·  " + Title(Backend.Text(result,"status")));
                notes.AppendLine(Backend.Text(result, "failures_after_comparable_incidents") + " failures in " +
                    Backend.Text(result, "comparable_incidents") + " comparable episodes");
                notes.AppendLine(Backend.Text(result, "history_size") + " valid historical episodes in this asset and mode");
                var interval = Backend.Items(result, "frequency_interval_95").Select(x => Convert.ToDouble(x).ToString("P0", CultureInfo.InvariantCulture)).ToArray();
                if (interval.Length > 0) notes.AppendLine("95% frequency interval: " + String.Join(" – ", interval));
                notes.AppendLine();
            }
            forecastDetails.Text = notes.ToString();
            foreach (var item in Backend.Object(Backend.Value(first, "sensor_trends")))
            {
                D trend = Backend.Object(item.Value);
                sensors.Rows.Add(item.Key, Backend.Text(trend, "slope_per_hour"), Backend.Text(trend, "rise_threshold"),
                                Object.Equals(Backend.Value(trend, "rising"), true) ? "Rising" : "Stable");
            }
        }
    }
}
