// Pop 3D.exe: starts the app in its bundled Python, with no console window.
// Built by packaging/build.ps1 with the C# compiler that ships with Windows; @VERSION@ is filled in there.
using System;
using System.Diagnostics;
using System.IO;
using System.Reflection;
using System.Text;
using System.Windows.Forms;

[assembly: AssemblyTitle("Pop 3D")]
[assembly: AssemblyDescription("Turn any video into 3D")]
[assembly: AssemblyProduct("Pop 3D")]
[assembly: AssemblyCompany("Nik Ivanoff")]
[assembly: AssemblyCopyright("Copyright (c) 2026 Nik Ivanoff. MIT licence.")]
[assembly: AssemblyVersion("@VERSION@.0")]
[assembly: AssemblyFileVersion("@VERSION@.0")]

static class Launcher
{
    [STAThread]
    static int Main(string[] args)
    {
        string dir = Path.GetDirectoryName(Assembly.GetExecutingAssembly().Location);
        string python = Path.Combine(dir, "python", "pythonw.exe");
        string app = Path.Combine(dir, "app", "pop3d_app.py");
        if (!File.Exists(python) || !File.Exists(app))
        {
            MessageBox.Show("Pop 3D is missing some of its files. Please install it again.", "Pop 3D",
                            MessageBoxButtons.OK, MessageBoxIcon.Warning);
            return 1;
        }
        var cmd = new StringBuilder(Quote(app) + " --child");
        foreach (string a in args) cmd.Append(' ').Append(Quote(a));
        var start = new ProcessStartInfo(python, cmd.ToString()) { UseShellExecute = false, WorkingDirectory = dir };
        // the bundled Python must not pick up another Python's settings or packages
        start.EnvironmentVariables.Remove("PYTHONHOME");
        start.EnvironmentVariables.Remove("PYTHONPATH");
        start.EnvironmentVariables["PYTHONNOUSERSITE"] = "1";
        try
        {
            Process.Start(start);
            return 0;
        }
        catch (Exception e)
        {
            MessageBox.Show("Pop 3D couldn't start.\n\n" + e.Message, "Pop 3D", MessageBoxButtons.OK, MessageBoxIcon.Warning);
            return 1;
        }
    }

    // Quote one argument the way the Windows C runtime parses a command line.
    static string Quote(string s)
    {
        if (s.Length > 0 && s.IndexOfAny(new[] { ' ', '\t', '"' }) < 0) return s;
        var b = new StringBuilder("\"");
        int slashes = 0;
        foreach (char c in s)
        {
            if (c == '\\') { slashes++; continue; }
            if (c == '"') { b.Append('\\', slashes * 2 + 1); b.Append('"'); }
            else { b.Append('\\', slashes); b.Append(c); }
            slashes = 0;
        }
        b.Append('\\', slashes * 2);
        b.Append('"');
        return b.ToString();
    }
}
