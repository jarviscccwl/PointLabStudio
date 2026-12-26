using System;
using System.Collections.Generic;
using System.IO;
using System.IO.Compression;
using System.Linq;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Runtime.InteropServices.ComTypes;
using System.Security;
using System.Security.AccessControl;
using System.Windows;
using Microsoft.Win32;

[assembly: AssemblyCompany("wenlin")]
[assembly: AssemblyProduct("PointLab Studio")]
[assembly: AssemblyTitle("PointLab Studio Setup")]

internal static class WindowsSetup
{
    const string Product = "PointLab Studio";
    const string Exe = "PointLabStudio.exe";
    const string Uninstaller = "Uninstall.exe";
    const string UninstallRoot = @"Software\Microsoft\Windows\CurrentVersion\Uninstall";
    const string Key = UninstallRoot + @"\PointLabStudio";
    static readonly Assembly Self = Assembly.GetExecutingAssembly();
    static readonly string Version = Self.GetName().Version.ToString(3);
    static readonly StringComparer Paths = StringComparer.OrdinalIgnoreCase;

    [STAThread]
    static int Main(string[] args)
    {
        bool silent = args.Contains("/quiet");
        bool portable = args.Contains("/portable");
        try
        {
            if (silent && args.Contains("/check"))
            {
                if (portable) VerifyPayload();
                else if (!CanRegister()) return 3;
                return 0;
            }
            bool removing = !Self.GetManifestResourceNames().Contains("Payload.zip");
            string folder = Path.GetDirectoryName(Self.Location);
            bool portableOnly = false;
            if (!removing)
            {
                removing = args.Contains("/uninstall");
                portableOnly = !removing && !silent && !CanRegister();
                portable = portable || portableOnly;
                folder = args.FirstOrDefault(a => a.StartsWith("/dir=", StringComparison.OrdinalIgnoreCase));
                folder = folder != null ? folder.Substring(5) : DefaultFolder(portable);
            }
            if (portable && removing) throw new IOException("仅解压模式不能卸载程序。");
            Func<string, bool, IProgress<int>, string> run = removing
                ? (Func<string, bool, IProgress<int>, string>)Remove : Install;
            if (!silent)
            {
                var window = new InstallerWindow(folder, removing, Version, portable, portableOnly) {
                    Run = run, ExtractOnly = Extract, RemoveExisting = Remove
                };
                new Application().Run(window);
                return 0;
            }
            string note = portable ? Extract(folder, false, null) : run(folder, args.Contains("/desktop"), null);
            if (note.Length > 0) { Console.Error.WriteLine(note); return 2; }
            return 0;
        }
        catch (Exception error)
        {
            if (silent) Console.Error.WriteLine(error);
            else MessageBox.Show(error.Message, Product, MessageBoxButton.OK, MessageBoxImage.Error);
            return 1;
        }
    }

    static void VerifyPayload()
    {
        using (var zip = new ZipArchive(Self.GetManifestResourceStream("Payload.zip"), ZipArchiveMode.Read))
        using (var list = new StreamReader(Self.GetManifestResourceStream("Files.txt")))
        {
            var names = new HashSet<string>(list.ReadToEnd().Split(
                new[] { '\n', '\r' }, StringSplitOptions.RemoveEmptyEntries), Paths);
            names.Add(Uninstaller);
            if (!names.Contains(Exe) || names.Count != zip.Entries.Count)
                throw new InvalidDataException("安装文件清单不完整。");
            foreach (var file in zip.Entries)
            {
                if (!names.Remove(file.FullName.Replace('/', '\\')))
                    throw new InvalidDataException("安装文件与清单不符。");
                using (var input = file.Open()) input.CopyTo(Stream.Null);
            }
        }
    }

    static string DefaultFolder(bool portable)
    {
        if (portable)
            return Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
                                "Programs", Product + " " + Version);
        string installed = Registry.GetValue(@"HKEY_CURRENT_USER\" + Key, "InstallLocation", null) as string;
        if (installed != null && IsInstalled(installed)) return installed;
        return Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "Programs", Product);
    }

    static bool CanRegister()
    {
        try { CheckRegistrationAccess(); return true; }
        catch (IOException) { return false; }
    }

    static void CheckRegistrationAccess()
    {
        // Only request the right needed for a per-user uninstall entry.
        try
        {
            using (Registry.CurrentUser.OpenSubKey(UninstallRoot,
                RegistryKeyPermissionCheck.ReadWriteSubTree, RegistryRights.CreateSubKey)) { }
        }
        catch (SecurityException ex) { throw RegistrationDenied(ex); }
        catch (UnauthorizedAccessException ex) { throw RegistrationDenied(ex); }
    }

    static IOException RegistrationDenied(Exception ex)
    {
        return new IOException("无法登记卸载项，请选择“仅解压”将程序保存到空目录。", ex);
    }

    internal static bool IsInstalled(string folder)
    {
        if (string.IsNullOrWhiteSpace(folder) || folder.IndexOfAny(Path.GetInvalidPathChars()) >= 0) return false;
        return File.Exists(Path.Combine(folder, Exe)) && File.Exists(Path.Combine(folder, Uninstaller));
    }

    static string Install(string folder, bool desktop, IProgress<int> progress)
    {
        CheckRegistrationAccess();
        return WriteFiles(folder, desktop, false, progress);
    }

    static string Extract(string folder, bool unused, IProgress<int> progress)
    {
        return WriteFiles(folder, false, true, progress);
    }

    static string WriteFiles(string folder, bool desktop, bool portable, IProgress<int> progress)
    {
        if (!Path.IsPathRooted(folder) || Path.GetPathRoot(folder).Length == folder.Length)
            throw new IOException("请选择完整的安装文件夹路径。");
        folder = Path.GetFullPath(folder).TrimEnd('\\');
        if (Directory.Exists(folder) && Directory.EnumerateFileSystemEntries(folder).Any())
            throw new IOException("请选择其他空文件夹，已有内容会保留。");
        try { Directory.CreateDirectory(folder); }
        catch (UnauthorizedAccessException)
        {
            throw new IOException("无法写入所选目录。请选择有写入权限的文件夹，例如安装包旁的新文件夹。");
        }

        var written = new List<string>();
        try
        {
            using (var zip = new ZipArchive(Self.GetManifestResourceStream("Payload.zip"), ZipArchiveMode.Read))
            {
                long total = zip.Entries.Sum(f => f.Length), done = 0;
                int last = -1;
                foreach (var file in zip.Entries)
                {
                    if (portable && Paths.Equals(file.FullName, Uninstaller)) continue;
                    string dest = Inside(folder, file.FullName);
                    Directory.CreateDirectory(Path.GetDirectoryName(dest));
                    using (var output = new FileStream(dest, FileMode.CreateNew, FileAccess.Write))
                    using (var input = file.Open())
                    {
                        written.Add(dest);
                        input.CopyTo(output);
                        if (output.Length != file.Length) throw new IOException("安装包内容不完整。");
                    }
                    done += file.Length;
                    int percent = (int)(done * 96 / total);
                    if (progress != null && percent != last) progress.Report(percent);
                    last = percent;
                }
            }
        }
        catch
        {
            DeleteFiles(folder, written, null);
            throw;
        }
        if (portable)
        {
            if (progress != null) progress.Report(100);
            return "";
        }
        var notes = new List<string>();
        Integrate(notes, "登记卸载项", delegate {
            using (var key = Registry.CurrentUser.CreateSubKey(Key))
            {
                key.SetValue("DisplayName", Product);
                key.SetValue("Publisher", "wenlin");
                key.SetValue("DisplayVersion", Version);
                key.SetValue("InstallLocation", folder);
                key.SetValue("DisplayIcon", Path.Combine(folder, Exe));
                key.SetValue("UninstallString", "\"" + Path.Combine(folder, Uninstaller) + "\"");
                key.SetValue("NoModify", 1);
                key.SetValue("NoRepair", 1);
            }
        });
        Integrate(notes, "创建开始菜单入口", () => Shortcut(folder, Environment.SpecialFolder.Programs, true));
        if (desktop)
            Integrate(notes, "创建桌面快捷方式", () => Shortcut(folder, Environment.SpecialFolder.DesktopDirectory, true));
        if (progress != null) progress.Report(100);
        return string.Join("\n", notes);
    }

    static string Remove(string folder, bool desktop, IProgress<int> progress)
    {
        folder = Path.GetFullPath(folder).TrimEnd('\\');
        string uninstall = Path.Combine(folder, Uninstaller);
        if (!File.Exists(uninstall)) throw new IOException("未找到 PointLab Studio 卸载程序。");
        var identity = AssemblyName.GetAssemblyName(uninstall);
        if (identity.Name != "Uninstall" || !identity.Version.Equals(Self.GetName().Version))
            throw new IOException("请选择对应版本的 PointLab Studio 安装目录。");
        string[] files;
        using (var list = new StreamReader(Self.GetManifestResourceStream("Files.txt")))
            files = list.ReadToEnd().Split(new[] { '\n', '\r' }, StringSplitOptions.RemoveEmptyEntries);
        var paths = files.Select(name => Inside(folder, name)).ToList();
        bool self = Paths.Equals(uninstall, Self.Location);
        if (!self) paths.Add(uninstall);
        DeleteFiles(folder, paths, progress);
        var notes = new List<string>();
        Integrate(notes, "移除开始菜单入口", () => Shortcut(folder, Environment.SpecialFolder.Programs, false));
        Integrate(notes, "移除桌面快捷方式", () => Shortcut(folder, Environment.SpecialFolder.DesktopDirectory, false));
        Integrate(notes, "移除卸载登记", delegate {
            if (Paths.Equals(Registry.GetValue(@"HKEY_CURRENT_USER\" + Key, "InstallLocation", null) as string, folder))
                Registry.CurrentUser.DeleteSubKey(Key);
        });
        if (self) notes.Add("关闭窗口后，可删除目录中的 Uninstall.exe。");
        return string.Join("\n", notes);
    }

    static string Inside(string folder, string name)
    {
        string path = Path.GetFullPath(Path.Combine(folder, name));
        if (!path.StartsWith(folder.TrimEnd('\\') + "\\", StringComparison.OrdinalIgnoreCase))
            throw new InvalidDataException("安装文件路径无效。");
        return path;
    }

    static void DeleteFiles(string folder, IList<string> paths, IProgress<int> progress)
    {
        var dirs = new HashSet<string>(Paths);
        foreach (string path in paths)
        {
            for (string dir = Path.GetDirectoryName(path); dir != null && dir.Length >= folder.Length; dir = Path.GetDirectoryName(dir))
            {
                if (!dirs.Add(dir)) break;
                if (Directory.Exists(dir) && (File.GetAttributes(dir) & FileAttributes.ReparsePoint) != 0)
                    throw new IOException("安装目录包含重定向链接，请检查 " + dir);
            }
        }
        int i = 0;
        foreach (string path in paths)
        {
            File.Delete(path);
            if (progress != null) progress.Report(++i * 100 / paths.Count);
        }
        foreach (string dir in dirs.OrderByDescending(d => d.Length))
            if (Directory.Exists(dir) && !Directory.EnumerateFileSystemEntries(dir).Any()) Directory.Delete(dir);
    }

    static void Integrate(List<string> notes, string step, Action operation)
    {
        Exception error;
        try { operation(); return; }
        catch (UnauthorizedAccessException ex) { error = ex; }
        catch (SecurityException ex) { error = ex; }
        catch (IOException ex) { error = ex; }
        catch (COMException ex) { error = ex; }
        notes.Add(string.Format("{0}失败（0x{1:X8}）\n{2}", step, error.HResult, error.Message));
    }

    static void Shortcut(string folder, Environment.SpecialFolder place, bool create)
    {
        string location = Environment.GetFolderPath(place);
        if (location.Length == 0) throw new IOException("Windows 未返回快捷方式的目标目录。");
        string path = Path.Combine(location, Product + ".lnk");
        string target = Path.Combine(folder, Exe);
        if (!create && !File.Exists(path)) return;
        var link = (IShellLinkW)new ShellLink();
        var file = (IPersistFile)link;
        if (File.Exists(path))
        {
            file.Load(path, 0);
            var current = new System.Text.StringBuilder(1024);
            link.GetPath(current, current.Capacity, IntPtr.Zero, 4);
            if (!Paths.Equals(current.ToString(), target))
            {
                if (create) throw new IOException("已存在同名快捷方式。");
                return;
            }
        }
        if (!create) { File.Delete(path); return; }
        link.SetPath(target);
        link.SetWorkingDirectory(folder);
        file.Save(path, true);
    }

    [ComImport, Guid("00021401-0000-0000-C000-000000000046")]
    class ShellLink { }

    [ComImport, Guid("000214F9-0000-0000-C000-000000000046"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    interface IShellLinkW
    {
        void GetPath([Out, MarshalAs(UnmanagedType.LPWStr)] System.Text.StringBuilder path, int size, IntPtr data, int flags);
        void GetIDList(); void SetIDList(); void GetDescription(); void SetDescription(); void GetWorkingDirectory();
        void SetWorkingDirectory([MarshalAs(UnmanagedType.LPWStr)] string folder);
        void GetArguments(); void SetArguments(); void GetHotkey(); void SetHotkey(); void GetShowCmd(); void SetShowCmd();
        void GetIconLocation(); void SetIconLocation(); void SetRelativePath(); void Resolve();
        void SetPath([MarshalAs(UnmanagedType.LPWStr)] string file);
    }
}
