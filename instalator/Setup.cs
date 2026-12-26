using System;
using System.ComponentModel;
using System.Diagnostics;
using System.IO;
using System.IO.Compression;
using System.Linq;
using System.Reflection;
using System.Threading;
using System.Threading.Tasks;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Markup;
using System.Windows.Media.Imaging;
using Microsoft.Win32;
using Forms = System.Windows.Forms;

[assembly: AssemblyTitle("Instalace VHS nahrávače")]
[assembly: AssemblyProduct("VHS nahrávač")]

// Jedno exe: se ZIPem přilepeným na konci instaluje, bez něj (Odinstalovat.exe) odinstalovává.
// Když v ZIPu není Python, je to jen aktualizace: vymění soubory programu a zbytek nechá být.
public static class Setup
{
    const string Key = @"Software\Microsoft\Windows\CurrentVersion\Uninstall\VHS-nahravac", Folder = "VHS GRABBER", Name = "VHS nahrávač";
    static readonly string Me = Assembly.GetExecutingAssembly().Location;
    // jen tohle instalačka vytváří a jen tohle smí smazat; cokoliv jiného ve složce zůstane
    static readonly string[] Dirs = { "python", "modely", "__pycache__" },
        Files = { "nahravac.pyw", "vhs.py", "ai.py", "zvuk.py", "aktualizace.py", "popisky.json", "requirements.txt", "ikona.ico" };

    static string Desktop { get { return Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.DesktopDirectory), Name + ".lnk"); } }
    static string Menu { get { return Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.Programs), Name + ".lnk"); } }
    static string Installed { get { using (var k = Registry.CurrentUser.OpenSubKey(Key)) return k == null ? null : k.GetValue("InstallLocation") as string; } }
    static string Default { get { return Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ProgramFiles), Folder); } }

    static void MustNotRun(string dir)
    {
        string python = Path.Combine(dir, "python") + "\\";
        foreach (var p in Process.GetProcessesByName("pythonw").Concat(Process.GetProcessesByName("python")))
        {
            string exe = null; try { exe = p.MainModule.FileName; } catch (Exception) { } // cizí proces
            if (exe != null && exe.StartsWith(python, StringComparison.OrdinalIgnoreCase)) throw new IOException("VHS nahrávač je spuštěný. Zavři ho a zkus to znovu.");
        }
    }

    static void Clean(string dir)
    {
        foreach (string d in Dirs) { string x = Path.Combine(dir, d); if (Directory.Exists(x)) Directory.Delete(x, true); }
        foreach (string f in Files) File.Delete(Path.Combine(dir, f));
    }

    static bool Foreign(string dir) { return Directory.Exists(dir) && !File.Exists(Path.Combine(dir, "Odinstalovat.exe")) && Directory.EnumerateFileSystemEntries(dir).Any(); }
    // prázdnou nebo novou složku použije rovnou; na disku a mezi cizími soubory si udělá vlastní
    static string Target(string dir) { dir = Path.GetFullPath(dir); return Foreign(dir) || dir == Path.GetPathRoot(dir) ? Path.Combine(dir, Folder) : dir; }

    static long Size { get { using (var zip = ZipFile.OpenRead(Me)) return zip.Entries.Sum(e => e.Length); } }

    static void Check(string dir)
    {
        string disk = Path.GetPathRoot(dir); long need = Size + 300000000;
        if (!Directory.Exists(disk)) throw new IOException("Disk " + disk + " tu není. Vyber jinou složku.");
        if (Directory.Exists(dir))
        {
            // bez našeho Odinstalovat.exe (je v ZIPu první) to není stará instalace a nic se v ní mazat nesmí
            if (Foreign(dir)) throw new IOException("Ve složce " + dir + " už jsou jiné soubory. Vyber jinou.");
            MustNotRun(dir);
        }
        else if (new DriveInfo(disk).AvailableFreeSpace < need) throw new IOException("Na disku " + disk + " není dost místa, potřebuju " + (need / 1e9).ToString("0.0") + " GB.");
    }

    static void Unpack(string dir, Action<double> progress)
    {
        Check(dir);
        using (var zip = ZipFile.OpenRead(Me))
        {
            long total = zip.Entries.Sum(e => e.Length), done = 0;
            if (Directory.Exists(dir)) Clean(dir);
            Directory.CreateDirectory(dir);
            foreach (var e in zip.Entries)
            {
                string to = Path.Combine(dir, e.FullName.Replace('/', '\\')); Directory.CreateDirectory(Path.GetDirectoryName(to));
                e.ExtractToFile(to, true); done += e.Length; progress(100.0 * done / total);
            }
        }
    }

    // zkusí v nejbližší existující složce něco vytvořit; do Program Files smí jen správce
    static bool NeedsAdmin(string dir)
    {
        while (!Directory.Exists(dir)) dir = Path.GetDirectoryName(dir);
        string probe = Path.Combine(dir, Path.GetRandomFileName());
        try { Directory.CreateDirectory(probe); Directory.Delete(probe); return false; } catch (UnauthorizedAccessException) { return true; }
    }

    // jako správce běží jen kopírování a mazání; zástupce, zápis ve Windows i program zůstávají uživateli
    static void Elevated(string args, string failed)
    {
        try { using (var p = Process.Start(new ProcessStartInfo(Me, args) { Verb = "runas", UseShellExecute = true })) { p.WaitForExit(); if (p.ExitCode != 0) throw new IOException(failed); } }
        catch (Win32Exception e) { if (e.NativeErrorCode != 1223) throw; throw new IOException("Bez povolení od Windows to v téhle složce nejde. Zkus to znovu a klikni na Ano."); }
    }

    static void Install(string dir, bool desktop, Action<double> progress)
    {
        dir = Path.GetFullPath(dir).TrimEnd('\\'); Check(dir);
        if (NeedsAdmin(dir)) { progress(-1); Elevated("--rozbal \"" + dir + "\"", "Soubory se nepodařilo zkopírovat."); } else Unpack(dir, progress);
        Shortcut(Menu, dir); if (desktop) Shortcut(Desktop, dir); else File.Delete(Desktop);
        using (var k = Registry.CurrentUser.CreateSubKey(Key))
        {
            k.SetValue("DisplayName", Name); k.SetValue("DisplayVersion", Assembly.GetExecutingAssembly().GetName().Version.ToString(3)); k.SetValue("DisplayIcon", Path.Combine(dir, "ikona.ico"));
            k.SetValue("InstallLocation", dir); k.SetValue("UninstallString", "\"" + Path.Combine(dir, "Odinstalovat.exe") + "\"");
            k.SetValue("NoModify", 1); k.SetValue("NoRepair", 1); k.SetValue("EstimatedSize", (int)(Size / 1024));
        }
    }

    static void Start(string dir) { Process.Start(new ProcessStartInfo(Path.Combine(dir, @"python\pythonw.exe"), "\"" + Path.Combine(dir, "nahravac.pyw") + "\"") { UseShellExecute = false, WorkingDirectory = dir }); }

    // program se teprve zavírá, nebo si nový soubor zrovna prohlíží antivir
    static void Patiently(Action a) { for (int i = 0; ; i++) try { a(); return; } catch (Exception) { if (i == 40) throw; Thread.Sleep(250); } }

    static void Replace(string dir)
    {
        using (var zip = ZipFile.OpenRead(Me))
        {
            var files = zip.Entries.ToDictionary(e => Path.Combine(dir, e.FullName));
            // staré se začnou měnit, až když jsou všechny nové celé na disku
            try { foreach (var f in files) f.Value.ExtractToFile(f.Key + ".nova", true); }
            catch (Exception) { foreach (var f in files) File.Delete(f.Key + ".nova"); throw; }
            foreach (var f in files) { Patiently(() => File.Delete(f.Key)); Patiently(() => File.Move(f.Key + ".nova", f.Key)); }
        }
    }

    static int Update(string dir)
    {
        int result = 1;
        try
        {
            if (dir == null || Foreign(dir) || !File.Exists(Path.Combine(dir, @"python\pythonw.exe"))) { MessageBox.Show("Tohle je jen aktualizace. Nejdřív nainstaluj celý VHS nahrávač.", Name); return 1; }
            string libs; using (var zip = ZipFile.OpenRead(Me)) using (var r = new StreamReader(zip.GetEntry("requirements.txt").Open())) libs = r.ReadToEnd();
            if (File.ReadAllText(Path.Combine(dir, "requirements.txt")) != libs) throw new IOException("Tahle verze potřebuje celou novou instalačku z GitHubu.");
            Patiently(() => MustNotRun(dir));
            if (NeedsAdmin(dir)) Elevated("--prepis \"" + dir + "\"", "Soubory se nepodařilo vyměnit."); else Replace(dir);
            if (string.Equals(Installed, dir, StringComparison.OrdinalIgnoreCase)) using (var k = Registry.CurrentUser.CreateSubKey(Key)) k.SetValue("DisplayVersion", Assembly.GetExecutingAssembly().GetName().Version.ToString(3));
            result = 0;
        }
        catch (Exception e) { MessageBox.Show("Aktualizace se nepovedla: " + e.Message, Name, MessageBoxButton.OK, MessageBoxImage.Error); }
        try { MustNotRun(dir); } catch (IOException) { return result; } // pořád běží, druhé okno netřeba
        Start(dir); return result; // i po nezdaru, stará verze jede dál
    }

    static void Shortcut(string file, string dir)
    {
        dynamic l = ((dynamic)Activator.CreateInstance(Type.GetTypeFromProgID("WScript.Shell"))).CreateShortcut(file);
        l.TargetPath = Path.Combine(dir, @"python\pythonw.exe"); l.Arguments = "\"" + Path.Combine(dir, "nahravac.pyw") + "\"";
        l.WorkingDirectory = dir; l.IconLocation = Path.Combine(dir, "ikona.ico"); l.Description = Name; l.Save();
    }

    static void Remove(string dir)
    {
        Clean(dir);
        // běžící exe se samo smazat nemůže; složka zmizí, jen když v ní nic nezbylo
        Process.Start(new ProcessStartInfo("cmd.exe", "/c ping -n 5 127.0.0.1 >nul & del \"" + Me + "\" & rmdir \"" + dir + "\"") { CreateNoWindow = true, UseShellExecute = false, WorkingDirectory = Path.GetTempPath() });
    }

    static int Uninstall(bool ask)
    {
        string dir = Path.GetDirectoryName(Me);
        if (ask && MessageBox.Show("Odinstalovat VHS nahrávač?\n\nNahraná videa zůstanou, kde jsou.", Name, MessageBoxButton.YesNo, MessageBoxImage.Question) != MessageBoxResult.Yes) return 0;
        try
        {
            MustNotRun(dir); if (NeedsAdmin(dir)) Elevated("--smaz", "Soubory se nepodařilo smazat."); else Remove(dir);
            File.Delete(Menu); File.Delete(Desktop); Registry.CurrentUser.DeleteSubKeyTree(Key, false);
            return 0;
        }
        catch (Exception e) { if (ask) MessageBox.Show("Odinstalování se nepovedlo: " + e.Message, Name, MessageBoxButton.OK, MessageBoxImage.Error); else Console.Error.WriteLine(e); return 1; }
    }

    static Stream Resource(string name) { return Assembly.GetExecutingAssembly().GetManifestResourceStream(name); }

    static int Window()
    {
        Window w; using (var x = Resource("Setup.xaml")) w = (Window)XamlReader.Load(x);
        var folder = (TextBox)w.FindName("Folder"); var desk = (CheckBox)w.FindName("Desktop"); var go = (Button)w.FindName("Go");
        var msg = (TextBlock)w.FindName("Msg"); var bar = (ProgressBar)w.FindName("Bar"); var options = (FrameworkElement)w.FindName("Options");
        using (var x = Resource("ikona.ico")) { var sizes = BitmapDecoder.Create(x, BitmapCreateOptions.None, BitmapCacheOption.OnLoad).Frames; w.Icon = sizes[0]; ((Image)w.FindName("Logo")).Source = sizes.OrderBy(i => i.PixelWidth).Last(); }
        ((TextBlock)w.FindName("Version")).Text = "Verze " + Assembly.GetExecutingAssembly().GetName().Version.ToString(3);
        string old = Installed; bool have = old != null && Directory.Exists(old), busy = false;
        folder.Text = have ? old : Default; if (have) desk.IsChecked = File.Exists(Desktop);
        msg.Text = have ? "Program už nainstalovaný máš, tímhle ho nahradíš. Nastavení i nahraná videa zůstanou." : "Všechno je uvnitř, nic se nestahuje. Program zabere asi 2 GB. Když se Windows zeptá na povolení, klikni na Ano.";
        if (have) { go.Content = "Nainstalovat znovu"; folder.IsEnabled = false; ((Button)w.FindName("Browse")).IsEnabled = false; }
        ((Button)w.FindName("Browse")).Click += delegate
        {
            using (var d = new Forms.FolderBrowserDialog { SelectedPath = folder.Text, Description = "Kam VHS nahrávač nainstalovat?" })
                if (d.ShowDialog() == Forms.DialogResult.OK) folder.Text = d.SelectedPath;
        };
        w.Closing += (s, e) => { e.Cancel = busy; };
        go.Click += async delegate
        {
            string dir = folder.Text.Trim();
            if (!Path.IsPathRooted(dir)) { msg.Text = "Vyber složku, kam se má program nainstalovat."; return; }
            bool desktop = desk.IsChecked == true, ok = false; busy = true; go.IsEnabled = false; options.Visibility = Visibility.Collapsed; bar.Visibility = Visibility.Visible; msg.Text = "Instaluju, potrvá to asi 2 minuty…";
            try { await Task.Run(() => Install(dir = Target(dir), desktop, p => w.Dispatcher.BeginInvoke((Action)(() => { bar.IsIndeterminate = p < 0; bar.Value = Math.Max(0, p); })))); ok = true; }
            catch (Exception e) { msg.Text = "Nepovedlo se to: " + e.Message; }
            busy = false; go.IsEnabled = true; bar.Visibility = Visibility.Collapsed;
            if (!ok) { options.Visibility = Visibility.Visible; return; }
            Start(dir); w.Close();
        };
        return new Application().Run(w);
    }

    static bool HasPayload { get { try { using (var z = ZipFile.OpenRead(Me)) return z.Entries.Count > 0; } catch (InvalidDataException) { return false; } } }

    // --tise: bez oken, pro zkoušku instalačky (instalace: --tise SLOŽKA)
    [STAThread]
    public static int Main(string[] args)
    {
        string mode = args.Length > 0 ? args[0] : ""; bool quiet = mode == "--tise", full = HasPayload;
        // spouští se samo jako správce, viz Elevated
        if (mode == "--smaz" && !full) { try { Remove(Path.GetDirectoryName(Me)); return 0; } catch (Exception) { return 1; } }
        if (mode == "--rozbal" && full) { try { Unpack(args[1], p => { }); return 0; } catch (Exception) { return 1; } }
        if (mode == "--prepis" && full) { try { Replace(args[1]); return 0; } catch (Exception) { return 1; } }
        if (!full) return Uninstall(!quiet);
        if (mode == "--aktualizuj") return Update(args[1]);
        using (var z = ZipFile.OpenRead(Me)) if (z.GetEntry("python/pythonw.exe") == null) return Update(Installed);
        if (!quiet) return Window();
        try { Install(args[1], false, p => { }); return 0; } catch (Exception e) { Console.Error.WriteLine(e); return 1; }
    }
}
