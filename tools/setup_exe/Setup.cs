// pulsr-setup.exe — один маленький файл, который можно просто переслать.
// Скачивает свежий pulsr.zip с сайта программы, сверяет SHA-256 из pulsr.json,
// распаковывает во %TEMP%\pulsr-setup и открывает обычное окно установки Pulsr.
// Собирается встроенным в Windows компилятором C# (.NET Framework 4.8): tools\build.py setup-exe
using System;
using System.Diagnostics;
using System.Drawing;
using System.Globalization;
using System.IO;
using System.IO.Compression;
using System.Net;
using System.Security.Cryptography;
using System.Text.RegularExpressions;
using System.Threading;
using System.Windows.Forms;

static class Setup
{
    const string Site = "https://pulsr-delta.vercel.app/";
    const long MaxZip = 80L * 1024 * 1024;

    static string lang = "en";

    static string T(string uk, string ru, string en)
    {
        return lang == "uk" ? uk : lang == "ru" ? ru : en;
    }

    // Язык — как у Windows. Здесь их три, поэтому для всех остальных — английский:
    // он понятнее, чем украинский, на испанской или корейской Windows.
    static string PickLang(string ui)
    {
        return ui == "uk" || ui == "ru" ? ui : "en";
    }

    [STAThread]
    static int Main()
    {
        lang = PickLang(CultureInfo.CurrentUICulture.TwoLetterISOLanguageName);
        Application.EnableVisualStyles();
        Application.SetCompatibleTextRenderingDefault(false);
        try { SetProcessDPIAware(); } catch (Exception) { }

        var form = new Form
        {
            Text = "Pulsr",
            FormBorderStyle = FormBorderStyle.FixedDialog,
            MaximizeBox = false,
            MinimizeBox = true,
            StartPosition = FormStartPosition.CenterScreen,
            ClientSize = new Size(460, 130),
            Font = new Font("Segoe UI", 10f),
            BackColor = Color.White,
        };
        try { form.Icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath); } catch (Exception) { }
        var label = new Label
        {
            Left = 20, Top = 20, Width = 420, Height = 44,
            Text = T("Завантажую Pulsr з сайту…", "Скачиваю Pulsr с сайта…",
                     "Downloading Pulsr…"),
        };
        var bar = new ProgressBar { Left = 20, Top = 72, Width = 420, Height = 22, Maximum = 1000 };
        form.Controls.Add(label);
        form.Controls.Add(bar);
        form.AutoScaleMode = AutoScaleMode.Dpi;

        int result = 1;
        form.Shown += delegate
        {
            var worker = new Thread(delegate ()
            {
                try
                {
                    string py = Prepare(form, label, bar);
                    form.Invoke((MethodInvoker)delegate
                    {
                        label.Text = T("Відкриваю встановлення…", "Открываю установку…",
                                       "Opening the installer…");
                    });
                    var psi = new ProcessStartInfo(py, "-m pulsr setup")
                    {
                        UseShellExecute = false,
                        WorkingDirectory = Path.GetDirectoryName(Path.GetDirectoryName(py)),
                    };
                    Process.Start(psi);
                    result = 0;
                    Thread.Sleep(1500);
                }
                catch (Exception e)
                {
                    string why = e is WebException
                        ? T("Немає зв’язку з сайтом. Перевірте інтернет і запустіть цей файл ще раз.",
                            "Нет связи с сайтом. Проверьте интернет и запустите этот файл ещё раз.",
                            "Can't reach the website. Check the internet and run this file again.")
                        : T("Не вдалося підготувати встановлення: ", "Не получилось подготовить установку: ",
                            "Could not prepare the installation: ") + e.Message;
                    form.Invoke((MethodInvoker)delegate
                    {
                        MessageBox.Show(form, why + "\n\n" + T(
                            "Можна також завантажити програму вручну: ",
                            "Можно также скачать программу вручную: ",
                            "You can also download it by hand: ") + Site,
                            "Pulsr", MessageBoxButtons.OK, MessageBoxIcon.Warning);
                    });
                }
                form.BeginInvoke((MethodInvoker)form.Close);
            });
            worker.IsBackground = true;
            worker.Start();
        };
        Application.Run(form);
        return result;
    }

    static string Prepare(Form form, Label label, ProgressBar bar)
    {
        ServicePointManager.SecurityProtocol = (SecurityProtocolType)3072 | (SecurityProtocolType)12288;
        string json;
        using (var wc = new WebClient())
        {
            wc.Headers[HttpRequestHeader.UserAgent] = "pulsr-setup";
            wc.Headers[HttpRequestHeader.CacheControl] = "no-cache";
            json = wc.DownloadString(Site + "pulsr.json");
        }
        string zipName = Field(json, "zip");
        string sha = Field(json, "sha256").ToLowerInvariant();
        long size = long.Parse(Regex.Match(json, "\"size\"\\s*:\\s*(\\d+)").Groups[1].Value);
        if (!Regex.IsMatch(zipName, "^[A-Za-z0-9._-]+\\.zip$") || !Regex.IsMatch(sha, "^[0-9a-f]{64}$")
            || size <= 0 || size > MaxZip)
            throw new InvalidDataException("pulsr.json");

        string dest = Path.Combine(Path.GetTempPath(), "pulsr-setup");
        if (Directory.Exists(dest)) Directory.Delete(dest, true);
        Directory.CreateDirectory(dest);
        string zipPath = Path.Combine(Path.GetTempPath(), "pulsr-setup.zip");

        var request = (HttpWebRequest)WebRequest.Create(Site + zipName);
        request.UserAgent = "pulsr-setup";
        request.AllowAutoRedirect = false; // архив — только с этого сайта
        using (var resp = (HttpWebResponse)request.GetResponse())
        using (var input = resp.GetResponseStream())
        using (var output = File.Create(zipPath))
        using (var hash = SHA256.Create())
        {
            if (resp.StatusCode != HttpStatusCode.OK) throw new WebException(resp.StatusCode.ToString());
            var buf = new byte[256 * 1024];
            long got = 0;
            int n, lastShown = -1;
            while ((n = input.Read(buf, 0, buf.Length)) > 0)
            {
                got += n;
                if (got > size) throw new InvalidDataException("size");
                hash.TransformBlock(buf, 0, n, null, 0);
                output.Write(buf, 0, n);
                int permille = (int)(got * 1000 / size);
                if (permille != lastShown)
                {
                    lastShown = permille;
                    long mb = got / (1024 * 1024), total = size / (1024 * 1024);
                    form.BeginInvoke((MethodInvoker)delegate
                    {
                        bar.Value = Math.Min(permille, 1000);
                        label.Text = T("Завантажую Pulsr з сайту… ", "Скачиваю Pulsr с сайта… ",
                                       "Downloading Pulsr… ") + mb + " / " + total + T(" МБ", " МБ", " MB");
                    });
                }
            }
            hash.TransformFinalBlock(buf, 0, 0);
            string actual = BitConverter.ToString(hash.Hash).Replace("-", "").ToLowerInvariant();
            if (got != size || actual != sha)
                throw new InvalidDataException(T("файл пошкоджений при завантаженні, спробуйте ще раз",
                    "файл повреждён при скачивании, попробуйте ещё раз",
                    "the file was damaged while downloading, try again"));
        }

        form.BeginInvoke((MethodInvoker)delegate
        {
            label.Text = T("Розпаковую…", "Распаковываю…", "Unpacking…");
        });
        string root = Path.GetFullPath(dest) + Path.DirectorySeparatorChar;
        using (var zip = ZipFile.OpenRead(zipPath))
        {
            foreach (var entry in zip.Entries)
            {
                string target = Path.GetFullPath(Path.Combine(dest, entry.FullName));
                if (!target.StartsWith(root, StringComparison.OrdinalIgnoreCase))
                    throw new InvalidDataException(entry.FullName);
                if (entry.FullName.EndsWith("/")) { Directory.CreateDirectory(target); continue; }
                Directory.CreateDirectory(Path.GetDirectoryName(target));
                entry.ExtractToFile(target, true);
            }
        }
        File.Delete(zipPath);
        string py = Path.Combine(dest, "Pulsr", "python", "pythonw.exe");
        if (!File.Exists(py)) throw new InvalidDataException("pythonw.exe");
        return py;
    }

    static string Field(string json, string name)
    {
        var m = Regex.Match(json, "\"" + name + "\"\\s*:\\s*\"([^\"]*)\"");
        if (!m.Success) throw new InvalidDataException(name);
        return m.Groups[1].Value;
    }

    [System.Runtime.InteropServices.DllImport("user32.dll")]
    static extern bool SetProcessDPIAware();
}
