using System.IO;
using System.Web.Script.Serialization;
using System.Text;
using System.Security.Cryptography;
using System;
using System.Drawing;
using System.Windows.Forms;
using System.Runtime.InteropServices;
using System.Diagnostics;
using System.Linq;
using System.Collections.Generic;
class Station : Form
{
    [StructLayout(LayoutKind.Sequential)]
    struct R
    {
        public int l, t, r, b;
        public R(Rectangle x)
        {
            l = x.Left;
            t = x.Top;
            r = x.Right;
            b = x.Bottom;
        }
    }
    [StructLayout(LayoutKind.Sequential)]
    struct Props
    {
        public uint flags;
        public R dest, src;
        public byte opacity;
        public int visible, client;
    }
    [DllImport("dwmapi.dll")]
    static extern int DwmRegisterThumbnail(IntPtr dest, IntPtr src, out IntPtr thumb);
    [DllImport("dwmapi.dll")]
    static extern int DwmUnregisterThumbnail(IntPtr thumb);
    [DllImport("dwmapi.dll")]
    static extern int DwmQueryThumbnailSourceSize(IntPtr thumb, out Size size);
    [DllImport("dwmapi.dll")]
    static extern int DwmUpdateThumbnailProperties(IntPtr thumb, ref Props p);
    [DllImport("user32.dll")]
    static extern bool IsIconic(IntPtr h);
    [DllImport("user32.dll")]
    static extern bool IsWindow(IntPtr h);
    [DllImport("user32.dll")]
    static extern bool SetProcessDPIAware();
    static JavaScriptSerializer json = new JavaScriptSerializer() { MaxJsonLength = 8000000 };
    static string dir =
        Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "PrintCamStation");
    static string path = Path.Combine(dir, "devices.json");
    static Color ink = Color.FromArgb(12, 21, 30), card = Color.FromArgb(25, 39, 52),
                 mint = Color.FromArgb(105, 230, 197), grey = Color.FromArgb(169, 189, 205);
    static string Safe(string code)
    {
        return code == "" ? ""
                          : Convert.ToBase64String(ProtectedData.Protect(Encoding.UTF8.GetBytes(code), null,
                                                                         DataProtectionScope.CurrentUser));
    }
    static string Read(string code)
    {
        return String.IsNullOrEmpty(code) ? ""
                                          : Encoding.UTF8.GetString(ProtectedData.Unprotect(
                                                Convert.FromBase64String(code), null, DataProtectionScope.CurrentUser));
    }
    public class Setup
    {
        public string name, kind, ip, key, source;
    }
    class Feed
    {
        public Setup cfg;
        public Process proc;
        public Bitmap img;
        public Rectangle area;
        public string state = "", job = "", camera = "";
        public double pct = -1;
        public DateTime seen, updated;
        public double interval = 1;
        public int samples;
        public void Calibrate(DateTime now)
        {
            var gap = (now - seen).TotalSeconds;
            if (seen != DateTime.MinValue && gap > 0 && gap < 12)
            {
                samples = Math.Min(8, samples + 1);
                interval += (gap - interval) / samples;
            }
            seen = now;
        }
        public IntPtr[] thumbs = new IntPtr[2];
        public IntPtr window;
        public bool mirror
        {
            get {
                return cfg.ip == "" || ((cfg.kind == "P2S" || cfg.kind == "A1 mini") && String.IsNullOrEmpty(cfg.key));
            }
        }
        public void clear()
        {
            for (int i = 0; i < 2; i++)
            {
                if (thumbs[i] != IntPtr.Zero)
                    DwmUnregisterThumbnail(thumbs[i]);
                thumbs[i] = IntPtr.Zero;
            }
        }
        public void stop()
        {
            clear();
            if (proc != null)
            {
                try
                {
                    proc.StandardInput.Close();
                }
                catch
                {
                }
                proc.Dispose();
                proc = null;
            }
            if (img != null)
                img.Dispose();
            img = null;
        }
    }
    List<Feed> feeds = new List<Feed>();
    Timer tick = new Timer();
    int zoom = -1;
    public Station()
    {
        Directory.CreateDirectory(dir);
        Text = "PrintCam Station";
        BackColor = ink;
        DoubleBuffered = true;
        MinimumSize = new Size(1000, 720);
        WindowState = FormWindowState.Maximized;
        KeyPreview = true;
        if (File.Exists(path))
            try
            {
                foreach (var cfg in json.Deserialize<Setup[]>(File.ReadAllText(path)).Take(6))
                    if (cfg != null && (cfg.ip == "" || PrivateIP(cfg.ip)))
                        feeds.Add(new Feed { cfg = cfg });
            }
            catch
            {
                MessageBox.Show("Unable to read local settings. Back up devices.json before saving new settings.");
            }
        Shown += delegate
        {
            foreach (var f in feeds)
                Start(f);
            LayoutCards();
            tick.Start();
            if (feeds.Count == 0)
                Scan();
        };
        tick.Interval = 1000;
        tick.Tick += delegate
        {
            LayoutCards();
        };
        Resize += delegate
        {
            if (IsHandleCreated)
                LayoutCards();
        };
        FormClosed += delegate
        {
            tick.Stop();
            foreach (var f in feeds)
                f.stop();
        };
        KeyDown += (s, e) =>
        {
            if (e.KeyCode == Keys.Escape)
            {
                zoom = -1;
                LayoutCards();
            }
        };
        MouseClick += (s, e) =>
        {
            if (e.Y < 90)
            {
                if (e.X > ClientSize.Width - 220 && feeds.Count < 6)
                    Edit(null);
                else if (e.X > ClientSize.Width - 410)
                    Scan();
                else
                {
                    zoom = -1;
                    LayoutCards();
                }
                return;
            }
            foreach (var f in feeds)
                if (f.area.Contains(e.Location))
                {
                    if (e.Y < f.area.Top + 64 || e.Button == MouseButtons.Right)
                        Edit(f);
                    else
                    {
                        zoom = zoom < 0 ? feeds.IndexOf(f) : -1;
                        LayoutCards();
                    }
                    break;
                }
        };
    }

    static string Python = Path.Combine(Application.StartupPath, @".venv\Scripts\python.exe");
    public class Found
    {
        public Setup[] devices { get; set; }
        public string[] warnings { get; set; }
    }
    static Found Discover()
    {
        using (var p = new Process())
        {
            p.StartInfo = new ProcessStartInfo(Python, "discover.py") { WorkingDirectory = Application.StartupPath,
                                                                        UseShellExecute = false, CreateNoWindow = true,
                                                                        RedirectStandardOutput = true,
                                                                        RedirectStandardError = true };
            p.Start();
            if (!p.WaitForExit(25000))
            {
                p.Kill();
                throw new TimeoutException();
            }
            if (p.ExitCode != 0)
                throw new IOException();
            return new JavaScriptSerializer().Deserialize<Found>(p.StandardOutput.ReadToEnd());
        }
    }
    void Scan()
    {
        using (var d =
                   new Form { Text = "PrintCam Station  /  Find printers", ClientSize = new Size(650, 430),
                              StartPosition = FormStartPosition.CenterParent,
                              FormBorderStyle = FormBorderStyle.FixedDialog, MaximizeBox = false, MinimizeBox = false })
        {
            var note = new Label { Left = 20, Top = 15, Width = 610, Height = 55,
                                   Text = "Listening for local printer announcements (about 15 seconds)..." };
            var list = new CheckedListBox { Left = 20, Top = 78, Width = 610, Height = 215, CheckOnClick = true };
            var add = new Button {
                Text = "Set up selected", Enabled = false, Left = 435, Top = 370, Width = 195, Height = 42
            };
            var manual = new Button { Text = "Add manually", Left = 20, Top = 370, Width = 165, Height = 42 };
            var help =
                new Label { Left = 20, Top = 295, Width = 605, Height = 68,
                            Text = "Choose printers you recognise. Check each address before entering an access " +
                                   "code. Camera sizing is automatic. This does not run hardware calibration." };
            d.Controls.AddRange(new Control[] { note, list, help, manual, add });
            Setup[] choices = new Setup[0];
            d.Shown += async delegate
            {
                try
                {
                    var result = await System.Threading.Tasks.Task.Run(() => Discover());
                    if (d.IsDisposed)
                        return;
                    choices = result.devices.Where(c => PrivateIP(c.ip) && !feeds.Any(f => f.cfg.ip == c.ip)).ToArray();
                    foreach (var c in choices)
                        list.Items.Add(c.kind + "       " + c.ip);
                    note.Text = choices.Length + " new printer(s) found. " +
                                (result.warnings.Length == 0
                                     ? "Missing a printer? Add it manually."
                                     : "Discovery unavailable for " + string.Join(", ", result.warnings));
                    add.Enabled = choices.Length > 0 && feeds.Count < 6;
                }
                catch
                {
                    if (!d.IsDisposed)
                        note.Text = "Discovery failed. Run Setup.cmd or add a printer manually.";
                }
            };
            manual.Enabled = feeds.Count < 6;
            manual.Click += delegate
            {
                d.Close();
                Edit(null);
            };
            add.Click += delegate
            {
                var selected = list.CheckedIndices.Cast<int>().Select(i => choices[i]).ToList();
                if (selected.Count == 0 || selected.Count + feeds.Count > 6)
                {
                    MessageBox.Show("Select between one and " + (6 - feeds.Count) + " printers.");
                    return;
                }
                d.Close();
                foreach (var c in selected)
                {
                    c.name = c.kind + "  " + c.ip.Split('.').Last();
                    c.key = "";
                    Edit(null, c);
                }
            };
            d.ShowDialog(this);
        }
    }
    void Edit(Feed f, Setup detected = null)
    {
        using (var d =
                   new Form { Text = "Local printer", ClientSize = new Size(470, 415),
                              StartPosition = FormStartPosition.CenterParent,
                              FormBorderStyle = FormBorderStyle.FixedDialog, MaximizeBox = false, MinimizeBox = false })
        {
            var c = detected ?? (f == null ? new Setup { name = "", ip = "", kind = "Snapmaker", key = "" } : f.cfg);
            var name = new TextBox { Text = c.name };
            var kind = new ComboBox { DropDownStyle = ComboBoxStyle.DropDownList };
            kind.Items.AddRange(new[] { "Snapmaker", "Kobra X", "P2S", "A1 mini" });
            kind.SelectedItem = c.kind;
            var ip = new TextBox { Text = c.ip };
            var code = new TextBox { UseSystemPasswordChar = true };
            code.Enabled = c.kind == "P2S" || c.kind == "A1 mini";
            kind.SelectedIndexChanged += delegate
            {
                code.Enabled = kind.Text == "P2S" || kind.Text == "A1 mini";
            };
            Control[] items = { name, kind, ip, code };
            string[] labels = { "Display name", "Printer model", "Local IPv4", "Bambu access code" };
            for (int i = 0; i < 4; i++)
            {
                d.Controls.Add(new Label { Text = labels[i], Left = 18, Top = 23 + 45 * i, Width = 155 });
                items[i].SetBounds(182, 20 + i * 45, 260, 32);
                d.Controls.Add(items[i]);
            }
            d.Controls.Add(new Label { Left = 18, Top = 205, Width = 426, Height = 66,
                                       Text = "Use a trusted printer address. Leave the code blank to keep it. Enter " +
                                              "a dash to forget it. Optional slicer window below." });
            var source = new ComboBox { Left = 18, Top = 272, Width = 420, Text = c.source ?? "" };
            foreach (var p in Process.GetProcesses().Where(p => p.ProcessName == "AnycubicSlicerNext" ||
                                                                p.ProcessName == "bambu-studio"))
                if (p.MainWindowTitle != "")
                    source.Items.Add(p.MainWindowTitle);
            d.Controls.Add(source);
            var save = new Button { Text = "Connect", Left = 315, Top = 333, Width = 126, Height = 40 };
            var remove =
                new Button { Text = "Remove", Left = 18, Top = 333, Width = 110, Height = 40, Enabled = f != null };
            d.Controls.Add(save);
            d.Controls.Add(remove);
            remove.Click += delegate
            {
                if (MessageBox.Show("Remove this view?", "PrintCam Station", MessageBoxButtons.YesNo) ==
                    DialogResult.Yes)
                {
                    f.stop();
                    feeds.Remove(f);
                    d.Close();
                    Save();
                }
            };
            save.Click += delegate
            {
                string a = ip.Text.Trim(), k = kind.Text;
                if (name.Text.Trim() == "" || (a != "" && !PrivateIP(a)) || (a == "" && k == "Snapmaker"))
                {
                    MessageBox.Show("Enter a name and a private IPv4 address.");
                    return;
                }
                var key = k == "P2S" || k == "A1 mini" ? (code.Text == "-"           ? ""
                                                          : code.Text != ""          ? Safe(code.Text)
                                                          : a == c.ip && k == c.kind ? c.key
                                                                                     : "")
                                                       : "";
                if (f == null)
                {
                    f = new Feed();
                    feeds.Add(f);
                }
                else
                    f.stop();
                f.cfg = new Setup { name = name.Text.Trim(), kind = k, ip = a, key = key, source = source.Text };
                f.window = IntPtr.Zero;
                f.pct = -1;
                f.job = f.state = f.camera = "";
                f.updated = f.seen = DateTime.MinValue;
                f.samples = 0;
                f.interval = 1;
                d.Close();
                Save();
                Start(f);
                LayoutCards();
            };
            d.ShowDialog(this);
        }
    }
    bool PrivateIP(string a)
    {
        System.Net.IPAddress ip;
        if (!System.Net.IPAddress.TryParse(a, out ip) || ip.ToString() != a)
            return false;
        var b = ip.GetAddressBytes();
        return b.Length == 4 && (b[0] == 10 || b[0] == 192 && b[1] == 168 || b[0] == 172 && b[1] >= 16 && b[1] <= 31);
    }
    void Save()
    {
        File.WriteAllText(path, json.Serialize(feeds.Select(f => f.cfg).ToArray()));
        zoom = -1;
        LayoutCards();
    }
    void Start(Feed f)
    {
        if (f.mirror)
        {
            f.state = f.cfg.kind == "Kobra X" ? "Needs LAN address" : "Needs access code";
            return;
        }
        try
        {
            f.state = "Connecting";
            var p = new Process();
            p.StartInfo = new ProcessStartInfo(Python, "-u monitor.py") { WorkingDirectory = Application.StartupPath,
                                                                          UseShellExecute = false,
                                                                          CreateNoWindow = true,
                                                                          RedirectStandardInput = true,
                                                                          RedirectStandardOutput = true,
                                                                          RedirectStandardError = true };
            p.OutputDataReceived += (s, e) =>
            {
                if (e.Data == null || IsDisposed)
                    return;
                try
                {
                    BeginInvoke((Action)delegate {
                        if (f.proc == p)
                            Receive(f, e.Data);
                    });
                }
                catch
                {
                }
            };
            p.ErrorDataReceived += (s, e) =>
            {};
            p.Start();
            f.proc = p;
            p.BeginOutputReadLine();
            p.BeginErrorReadLine();
            p.StandardInput.WriteLine(json.Serialize(new { ip = f.cfg.ip, kind = f.cfg.kind, code = Read(f.cfg.key) }));
            p.StandardInput.Flush();
        }
        catch
        {
            f.state = "Check Python installation";
        }
    }
    void Receive(Feed f, string line)
    {
        try
        {
            var d = json.Deserialize<Dictionary<string, object>>(line);
            if (d.ContainsKey("image"))
            {
                using (var ms = new MemoryStream(Convert.FromBase64String((string)d["image"]))) using (
                    var b = new Bitmap(ms))
                {
                    var prev = f.img;
                    f.img = new Bitmap(b);
                    if (prev != null)
                        prev.Dispose();
                    f.Calibrate(DateTime.Now);
                    f.camera = "";
                }
            }
            if (d.ContainsKey("camera"))
                f.camera = (string)d["camera"];
            if (d.ContainsKey("state"))
            {
                f.updated = DateTime.Now;
                f.state = (string)d["state"];
                f.pct = Convert.ToDouble(d["pct"]);
                f.job = d.ContainsKey("job") ? (string)d["job"] : "";
            }
            Invalidate(f.area);
        }
        catch
        {
            f.state = "Invalid response";
        }
    }
    Rectangle View(Rectangle a)
    {
        return new Rectangle(a.X + 12, a.Y + 64, a.Width - 24, a.Height - 166);
    }
    Rectangle Fit(Rectangle r, Size s)
    {
        double k = Math.Min((double)r.Width / s.Width, (double)r.Height / s.Height);
        int w = (int)(s.Width * k), h = (int)(s.Height * k);
        return new Rectangle(r.X + (r.Width - w) / 2, r.Y + (r.Height - h) / 2, w, h);
    }
    void Mirror(Feed f)
    {
        bool any = f.cfg.kind == "Kobra X";
        if (String.IsNullOrEmpty(f.cfg.source))
            return;
        if (!IsWindow(f.window))
        {
            f.clear();
            var ps = Process.GetProcessesByName(any ? "AnycubicSlicerNext" : "bambu-studio")
                         .Where(p => p.MainWindowHandle != IntPtr.Zero);
            var proc = ps.FirstOrDefault(p => p.MainWindowTitle == f.cfg.source);
            if (proc == null)
                return;
            f.window = proc.MainWindowHandle;
        }
        if (IsIconic(f.window))
        {
            f.clear();
            return;
        }
        for (int i = 0; i < 2; i++)
        {
            if (f.thumbs[i] == IntPtr.Zero && DwmRegisterThumbnail(Handle, f.window, out f.thumbs[i]) != 0)
                return;
            Size z;
            if (DwmQueryThumbnailSourceSize(f.thumbs[i], out z) != 0)
            {
                f.clear();
                return;
            }
            var c = any ? (i == 0 ? new Rectangle(276, 446, 555, 414) : new Rectangle(279, 191, 542, 202))
                        : (i == 0 ? new Rectangle(237, 116, 824, 465) : new Rectangle(370, 687, 565, 110));
            double sx = z.Width / (any ? 1707.0 : 1689), sy = z.Height / (any ? 912.0 : 900);
            if (Math.Abs(sx / sy - 1) > .04)
            {
                f.clear();
                return;
            }
            var a = f.area;
            var box = i == 0 ? new Rectangle(a.X + 12, a.Y + 64, a.Width - 24, a.Height - 215)
                             : new Rectangle(a.X + 10, a.Bottom - 144, a.Width - 20, 133);
            var dest = Fit(box, c.Size);
            var prop = new Props { flags = 31,
                                   opacity = 255,
                                   visible = 1,
                                   client = 0,
                                   src = new R(new Rectangle((int)(c.X * sx), (int)(c.Y * sy), (int)(c.Width * sx),
                                                             (int)(c.Height * sy))),
                                   dest = new R(dest) };
            DwmUpdateThumbnailProperties(f.thumbs[i], ref prop);
        }
    }
    void LayoutCards()
    {
        if (WindowState == FormWindowState.Minimized)
            return;
        int n = zoom < 0 ? feeds.Count : 1, cols = n > 4 ? 3 : n > 1 ? 2 : 1, rows = n > cols ? 2 : 1;
        int w = (ClientSize.Width - 24) / cols, h = (ClientSize.Height - 138) / rows;
        for (int i = 0; i < feeds.Count; i++)
        {
            var f = feeds[i];
            if (zoom >= 0 && zoom != i)
            {
                f.area = Rectangle.Empty;
                f.clear();
                continue;
            }
            int k = zoom < 0 ? i : 0;
            f.area = new Rectangle(18 + k % cols * w, 90 + k / cols * h, w - 12, h - 12);
            if (f.mirror)
                Mirror(f);
        }
        Invalidate();
    }
    void Txt(Graphics g, string t, int x, int y, int size, Color color, int width = 1300)
    {
        using (var font = new Font("Segoe UI", size, FontStyle.Regular, GraphicsUnit.Pixel))
            TextRenderer.DrawText(g, t, font, new Rectangle(x, y, width, size + 14), color,
                                  TextFormatFlags.NoPrefix | TextFormatFlags.EndEllipsis | TextFormatFlags.SingleLine |
                                      TextFormatFlags.VerticalCenter);
    }
    protected override void OnPaint(PaintEventArgs e)
    {
        var g = e.Graphics;
        int w = ClientSize.Width;
        Txt(g, "PrintCam Station", 20, 15, 37, Color.White);
        Txt(g, DateTime.Now.ToString("HH:mm:ss"), 365, 25, 23, mint);
        Txt(g, "Scan network", w - 395, 22, 22, mint);
        if (feeds.Count < 6)
            Txt(g, "+  Add printer", w - 188, 22, 22, mint);
        if (feeds.Count == 0)
            Txt(g, "Add a printer to start monitoring", 26, 124, 26, grey);
        foreach (var f in feeds)
        {
            var a = f.area;
            if (a.IsEmpty)
                continue;
            using (var b = new SolidBrush(card)) g.FillRectangle(b, a);
            Txt(g, f.cfg.name, a.X + 14, a.Y + 8, 26, Color.White, a.Width - 208);
            bool fresh = (DateTime.Now - f.seen).TotalSeconds < Math.Max(6, Math.Min(30, 4 * f.interval));
            string label = f.mirror        ? (f.thumbs[0] != IntPtr.Zero ? "Slicer" : "Set up")
                           : fresh         ? "LAN   " + f.seen.ToString("HH:mm:ss")
                           : f.img != null ? "Stale image"
                                           : "Setup";
            Txt(g, label + "   ...", a.Right - 189, a.Y + 14, 19, fresh ? mint : Color.Orange, 185);
            if (f.mirror && f.thumbs[0] != IntPtr.Zero)
                continue;
            var v = View(a);
            g.FillRectangle(Brushes.Black, v);
            if (f.img != null)
                g.DrawImage(f.img, Fit(v, f.img.Size));
            else
                Txt(g, f.camera != "" ? f.camera : f.state, v.X + 20, v.Y + v.Height / 2 - 24, 22, grey, v.Width - 35);
            bool stale = (DateTime.Now - f.updated).TotalSeconds > 40 && f.updated != DateTime.MinValue;
            Txt(g, stale ? "Status stale" : f.state, a.X + 12, a.Bottom - 95, 23, stale ? Color.Orange : mint,
                a.Width - 122);
            if (f.pct >= 0)
                Txt(g, f.pct.ToString("0.#") + "%", a.Right - 102, a.Bottom - 95, 24, Color.White, 100);
            Txt(g, f.job, a.X + 12, a.Bottom - 55, 18, grey, a.Width - 24);
            if (f.pct > 0)
                using (var b = new SolidBrush(mint))
                    g.FillRectangle(b, a.X, a.Bottom - 5, (int)(Math.Min(f.pct, 100) * a.Width / 100), 5);
        }
        Txt(g, "Click a heading to configure   /   Click a camera to enlarge   /   Esc returns to all printers", 18,
            ClientSize.Height - 44, 18, grey);
    }
    [STAThread]
    static void Main()
    {
        SetProcessDPIAware();
        Application.EnableVisualStyles();
        Application.Run(new Station());
    }
}
