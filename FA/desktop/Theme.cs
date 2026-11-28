using System;
using System.Collections.Generic;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.Globalization;
using System.Linq;
using System.Windows.Forms;

namespace DrHouseDesktop
{
    internal static class Theme
    {
        internal static readonly Color Canvas = Color.FromArgb(245, 246, 240);
        internal static readonly Color Paper = Color.White;
        internal static readonly Color Text = Color.FromArgb(28, 40, 32);
        internal static readonly Color Muted = Color.FromArgb(88, 101, 89);
        internal static readonly Color Border = Color.FromArgb(225, 231, 219);
        internal static readonly Color Accent = Color.FromArgb(45, 78, 54);
        internal static readonly Color AccentBg = Color.FromArgb(228, 238, 213);
        internal static readonly Color Deep = Color.FromArgb(23, 37, 30);
        internal static readonly Color DeepActive = Color.FromArgb(39, 59, 47);
        internal static readonly Color Pale = Color.FromArgb(174, 192, 171);
        internal static readonly Color Good = Color.FromArgb(39, 102, 60);
        internal static readonly Color Lime = Color.FromArgb(212, 234, 157);
        internal static readonly Color Warn = Color.FromArgb(151, 78, 13);
        internal static readonly Color Sand = Color.FromArgb(250, 240, 221);
        internal static readonly Color Neutral = Color.FromArgb(235, 238, 228);
        internal static readonly Color Blush = Color.FromArgb(248, 231, 225);

        internal static Font Font(float size, bool bold = false)
        {
            return new Font("Segoe UI", size, bold ? FontStyle.Bold : FontStyle.Regular);
        }

        internal static Label Label(string text, float size, Color color, bool bold = false)
        {
            return new Label { Text = text, Font = Font(size, bold), ForeColor = color,
                               AutoSize = true, Margin = new Padding(0) };
        }

        internal static Button Button(string text, EventHandler click, bool primary = false)
        {
            var btn = new SurfaceButton { Text = text, AutoSize = true, MinimumSize = new Size(52, 36),
                                   Padding = new Padding(12, 0, 12, 0), Margin = new Padding(0, 0, 8, 0),
                                   FlatStyle = FlatStyle.Flat, Cursor = Cursors.Hand, UseVisualStyleBackColor = false,
                                   Font = Font(9.5f, true), BackColor = primary ? Accent : Paper,
                                   ForeColor = primary ? Color.White : Text };
            btn.FlatAppearance.BorderColor = primary ? Accent : Border;
            btn.Click += click;
            return btn;
        }

        internal static TableLayoutPanel Table(int columns, Color background)
        {
            return new TableLayoutPanel { ColumnCount = columns, BackColor = background,
                                          Dock = DockStyle.Fill, Margin = Padding.Empty };
        }

        internal static TableLayoutPanel Card(string title)
        {
            var table = Surface(Paper);
            table.RowStyles.Add(new RowStyle(SizeType.Absolute, 32));
            table.Controls.Add(Label(title, 13, Text, true), 0, 0);
            return table;
        }

        internal static TableLayoutPanel Surface(Color color, int columns = 1)
        {
            return new RoundedTable { ColumnCount = columns, Dock = DockStyle.Fill, BackColor = color,
                Padding = new Padding(16, 13, 16, 12), Margin = new Padding(0, 0, 0, 11) };
        }

        internal static Label Badge(string text, Color color, Color fill)
        {
            return new SurfaceLabel { Text = text, ForeColor = color, BackColor = fill, AutoSize = true,
                Font = Font(9, true), Padding = new Padding(9, 4, 9, 4), Margin = new Padding(0) };
        }

        internal static void PaintSurface(Control control, Graphics g, Color fill, Color border, int radius)
        {
            if (control.Width < 2 || control.Height < 2) return;
            g.Clear(control.Parent == null ? Canvas : control.Parent.BackColor);
            g.SmoothingMode = SmoothingMode.AntiAlias;
            Rectangle r = new Rectangle(0, 0, control.Width - 1, control.Height - 1);
            int diameter = Math.Min(radius * 2, Math.Min(r.Width, r.Height));
            using (var path = new GraphicsPath())
            using (var brush = new SolidBrush(fill))
            using (var pen = new Pen(border))
            {
                path.AddArc(r.Left, r.Top, diameter, diameter, 180, 90);
                path.AddArc(r.Right - diameter, r.Top, diameter, diameter, 270, 90);
                path.AddArc(r.Right - diameter, r.Bottom - diameter, diameter, diameter, 0, 90);
                path.AddArc(r.Left, r.Bottom - diameter, diameter, diameter, 90, 90);
                path.CloseFigure();
                g.FillPath(brush, path);
                g.DrawPath(pen, path);
            }
        }

        internal static DataGridView Grid(bool readOnly)
        {
            var grid = new DataGridView {
                Dock = DockStyle.Fill, ReadOnly = readOnly, EnableHeadersVisualStyles = false,
                BackgroundColor = Paper, BorderStyle = BorderStyle.None, GridColor = Border,
                CellBorderStyle = DataGridViewCellBorderStyle.SingleHorizontal,
                ColumnHeadersBorderStyle = DataGridViewHeaderBorderStyle.None,
                RowHeadersVisible = false, SelectionMode = DataGridViewSelectionMode.FullRowSelect,
                MultiSelect = !readOnly, AllowUserToAddRows = false, AllowUserToDeleteRows = false,
                AllowUserToResizeRows = false, RowTemplate = { Height = 34 },
                ColumnHeadersHeight = 34, ColumnHeadersHeightSizeMode = DataGridViewColumnHeadersHeightSizeMode.DisableResizing
            };
            grid.ColumnHeadersDefaultCellStyle.BackColor = Canvas;
            grid.ColumnHeadersDefaultCellStyle.ForeColor = Muted;
            grid.ColumnHeadersDefaultCellStyle.Font = Font(9, true);
            grid.DefaultCellStyle.Font = Font(10);
            grid.DefaultCellStyle.ForeColor = Text;
            grid.DefaultCellStyle.SelectionBackColor = AccentBg;
            grid.DefaultCellStyle.SelectionForeColor = Text;
            return grid;
        }
    }

    internal sealed class RoundedTable : TableLayoutPanel
    {
        internal RoundedTable() { DoubleBuffered = true; ResizeRedraw = true; }
        protected override void OnPaintBackground(PaintEventArgs e)
        {
            Theme.PaintSurface(this, e.Graphics, BackColor, Theme.Border, Math.Max(4, LogicalToDeviceUnits(13)));
        }
    }

    internal sealed class SurfaceLabel : Label
    {
        protected override void OnPaintBackground(PaintEventArgs e)
        {
            Theme.PaintSurface(this, e.Graphics, BackColor, BackColor, Math.Max(4, LogicalToDeviceUnits(10)));
        }
    }

    internal class SurfaceButton : Button
    {
        private bool hover;
        internal SurfaceButton() { DoubleBuffered = true; ResizeRedraw = true; }
        protected override void OnMouseEnter(EventArgs e) { base.OnMouseEnter(e); hover = true; Invalidate(); }
        protected override void OnMouseLeave(EventArgs e) { base.OnMouseLeave(e); hover = false; Invalidate(); }
        protected override void OnPaint(PaintEventArgs e)
        {
            Color fill = hover && Enabled ? ControlPaint.Light(BackColor, .12f) : BackColor;
            if (!Enabled) fill = Theme.Neutral;
            Color border = FlatAppearance.BorderSize == 0 ? fill : FlatAppearance.BorderColor;
            Theme.PaintSurface(this, e.Graphics, fill, border, Math.Max(4, LogicalToDeviceUnits(9)));
            TextRenderer.DrawText(e.Graphics, Text, Font, ClientRectangle, Enabled ? ForeColor : Theme.Muted,
                TextFormatFlags.HorizontalCenter | TextFormatFlags.VerticalCenter | TextFormatFlags.NoPrefix);
            if (Focused && ShowFocusCues)
            {
                Rectangle focus = ClientRectangle;
                focus.Inflate(-4, -4);
                ControlPaint.DrawFocusRectangle(e.Graphics, focus);
            }
        }
    }

    internal sealed class StepButton : Button
    {
        internal int Number;
        internal string Caption;
        internal bool Selected;
        internal bool Completed;
        private bool hovering;

        internal StepButton() { DoubleBuffered = true; ResizeRedraw = true; }
        protected override void OnMouseEnter(EventArgs e) { base.OnMouseEnter(e); hovering = true; Invalidate(); }
        protected override void OnMouseLeave(EventArgs e) { base.OnMouseLeave(e); hovering = false; Invalidate(); }
        protected override void OnPaint(PaintEventArgs e)
        {
            var g = e.Graphics;
            Color fill = Selected || hovering ? Theme.DeepActive : Theme.Deep;
            Theme.PaintSurface(this, g, fill, fill, LogicalToDeviceUnits(10));
            int x = LogicalToDeviceUnits(9), diameter = LogicalToDeviceUnits(24);
            if (Number > 0)
            {
                var disk = new Rectangle(x, (Height - diameter) / 2, diameter, diameter);
                bool lit = Selected || Completed;
                using (var brush = new SolidBrush(lit ? Theme.Lime : Color.FromArgb(56, 70, 61)))
                    g.FillEllipse(brush, disk);
                using (var glyph = Theme.Font(9, true))
                    TextRenderer.DrawText(g, Completed && !Selected ? "✓" : Number.ToString(), glyph, disk,
                        lit ? Theme.Deep : Theme.Pale, TextFormatFlags.HorizontalCenter | TextFormatFlags.VerticalCenter);
                x += diameter + LogicalToDeviceUnits(10);
            }
            var text = new Rectangle(x, Caption == null ? 0 : LogicalToDeviceUnits(3), Width - x - 4, LogicalToDeviceUnits(Caption == null ? 33 : 18));
            TextRenderer.DrawText(g, Text, Font, text, Color.White,
                TextFormatFlags.VerticalCenter | TextFormatFlags.EndEllipsis | TextFormatFlags.NoPrefix);
            if (Caption != null)
                using (var small = Theme.Font(8))
                    TextRenderer.DrawText(g, Caption, small, new Rectangle(x, text.Bottom, text.Width, LogicalToDeviceUnits(14)),
                        Theme.Pale, TextFormatFlags.VerticalCenter | TextFormatFlags.EndEllipsis | TextFormatFlags.NoPrefix);
            if (Focused && ShowFocusCues) ControlPaint.DrawFocusRectangle(g, ClientRectangle);
        }
    }

    internal sealed class RiskChart : Control
    {
        internal double? Rate;
        internal double? Baseline;

        internal RiskChart() { DoubleBuffered = true; BackColor = Theme.Paper; }

        protected override void OnPaint(PaintEventArgs e)
        {
            base.OnPaint(e);
            var g = e.Graphics;
            g.SmoothingMode = SmoothingMode.AntiAlias;
            using (var font = Theme.Font(9.5f))
            using (var brush = new SolidBrush(Theme.Muted))
            using (var track = new SolidBrush(Theme.Canvas))
            {
                int span = Math.Max(0, Width - 138);
                DrawBar(g, font, brush, track, "Comparable", Rate, Theme.Accent, span, 11);
                DrawBar(g, font, brush, track, "Baseline", Baseline, Theme.Muted, span, 53);
            }
        }

        private static void DrawBar(Graphics g, Font font, Brush text, Brush track, string label,
                                    double? value, Color color, int width, int y)
        {
            g.DrawString(label, font, text, 0, y);
            g.DrawString(value.HasValue ? value.Value.ToString("P0") : "—", font, text, width + 95, y);
            g.FillRectangle(track, 91, y + 3, width, 15);
            if (value.HasValue)
                using (var brush = new SolidBrush(color)) g.FillRectangle(brush, 91, y + 3, (float)(width * value.Value), 15);
        }
    }

    internal sealed class QualityChart : Control
    {
        internal List<QualityPoint> Points = new List<QualityPoint>();
        internal DateTimeOffset? MaterialChange;
        internal string FocusLine;

        internal QualityChart() { DoubleBuffered = true; BackColor = Theme.Paper; }

        protected override void OnPaint(PaintEventArgs e)
        {
            base.OnPaint(e);
            var g = e.Graphics;
            g.SmoothingMode = SmoothingMode.AntiAlias;
            using (var font = Theme.Font(8.5f))
            using (var text = new SolidBrush(Theme.Muted))
            using (var grid = new Pen(Theme.Border))
            {
                if (Points.Count == 0 || Width < 150 || Height < 90)
                {
                    g.DrawString("No quality measurements in the selected scope.", font, text, 4, 6);
                    return;
                }
                var start = Points.Min(p => p.At);
                var end = Points.Max(p => p.At);
                var duration = Math.Max(1, (end - start).TotalMinutes);
                int left = LogicalToDeviceUnits(35), right = Width - LogicalToDeviceUnits(30),
                    top = LogicalToDeviceUnits(37), bottom = Height - LogicalToDeviceUnits(27);
                if (bottom <= top || right <= left) return;
                double scale = Math.Max(4, Math.Ceiling(Points.Max(p => p.Value) / 4) * 4);
                Func<DateTimeOffset, float> x = at => (float)(left + (at - start).TotalMinutes / duration * (right - left));
                Func<double, float> y = value => (float)(bottom - value / scale * (bottom - top));
                for (int i = 0; i <= 4; i++)
                {
                    float row = y(scale * i / 4);
                    g.DrawLine(grid, left, row, right, row);
                    g.DrawString((scale * i / 4).ToString("0") + "%", font, text, 0, row - LogicalToDeviceUnits(7));
                }
                g.DrawString(start.ToString("dd MMM", CultureInfo.InvariantCulture), font, text, left, bottom + 7);
                g.DrawString(end.ToString("dd MMM", CultureInfo.InvariantCulture), font, text, right - 33, bottom + 7);
                if (MaterialChange.HasValue && MaterialChange >= start && MaterialChange <= end)
                {
                    float mark = x(MaterialChange.Value);
                    using (var pen = new Pen(Theme.Muted) { DashStyle = DashStyle.Dash }) g.DrawLine(pen, mark, top, mark, bottom);
                    g.DrawString("Lot change", font, text, Math.Min(mark + 4, right - LogicalToDeviceUnits(67)), LogicalToDeviceUnits(18));
                }
                Color[] references = {Color.FromArgb(143, 155, 136), Color.FromArgb(94, 117, 93), Color.FromArgb(130, 143, 156)};
                int referenceIndex = 0;
                float legend = left;
                foreach (var series in Points.GroupBy(p => p.Line).OrderBy(p => p.Key == FocusLine))
                {
                    var points = series.OrderBy(p => p.At).Select(p => new PointF(x(p.At), y(p.Value))).ToArray();
                    bool focused = series.Key == FocusLine;
                    Color color = focused ? Color.FromArgb(173, 80, 46) : references[referenceIndex++ % references.Length];
                    using (var pen = new Pen(color, focused ? 2.5f : 1.25f))
                    using (var dot = new SolidBrush(color))
                    {
                        if (legend + LogicalToDeviceUnits(60) < right)
                        {
                            int mark = LogicalToDeviceUnits(13);
                            g.DrawLine(pen, legend, mark / 2f, legend + mark, mark / 2f);
                            g.DrawString(series.Key, font, text, legend + mark + 4, 0);
                            legend += mark + g.MeasureString(series.Key, font).Width + LogicalToDeviceUnits(18);
                        }
                        if (points.Length > 1) g.DrawLines(pen, points);
                        var last = points[points.Length - 1];
                        g.FillEllipse(dot, last.X - 3, last.Y - 3, 6, 6);
                    }
                }
            }
        }
    }

    internal sealed class QualityPoint
    {
        internal DateTimeOffset At;
        internal string Line;
        internal double Value;
    }
}
