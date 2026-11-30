using Microsoft.Win32;

namespace OcrMiniApp;

/// <summary>
/// 在当前用户 HKCU 下注册资源管理器右键菜单（无需管理员）。
/// MultiSelectModel=Player：多选时一次启动并传入多个文件参数。
/// </summary>
internal static class ShellMenu
{
    public const string VerbName = "ZhonghanOcrRecognize";
    public const string DisplayName = "中翰OCR识别";

    private static readonly string[] Extensions =
    {
        ".pdf", ".png", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff", ".gif", ".webp", ".jfif"
    };

    public static bool IsInstalled()
    {
        // check one extension
        using var k = Registry.CurrentUser.OpenSubKey(
            $@"Software\Classes\SystemFileAssociations\.pdf\shell\{VerbName}");
        return k != null;
    }

    public static void Install(string exePath)
    {
        if (!File.Exists(exePath))
            throw new FileNotFoundException("找不到程序", exePath);

        exePath = Path.GetFullPath(exePath);
        var icon = exePath; // use exe icon
        // Also try sibling ico
        var ico = Path.Combine(Path.GetDirectoryName(exePath)!, "OCR智能识别.ico");
        if (File.Exists(ico)) icon = ico;

        foreach (var ext in Extensions)
        {
            var baseKey = $@"Software\Classes\SystemFileAssociations\{ext}\shell\{VerbName}";
            using (var shell = Registry.CurrentUser.CreateSubKey(baseKey))
            {
                shell.SetValue("", DisplayName);
                shell.SetValue("MUIVerb", DisplayName);
                shell.SetValue("Icon", $"\"{icon}\"");
                // Player: one process, multiple file args — 支持资源管理器多选
                shell.SetValue("MultiSelectModel", "Player");
            }
            using (var cmd = Registry.CurrentUser.CreateSubKey(baseKey + @"\command"))
            {
                // "%1" repeated by Explorer as multiple quoted paths when MultiSelectModel=Player
                cmd.SetValue("", $"\"{exePath}\" \"%1\"");
            }
        }

        // Also register under * for when associations differ (still MultiSelect)
        // Skip * to avoid cluttering all file types.

        // Directory background? no
        // Also support "Directory" for folder OCR
        using (var shell = Registry.CurrentUser.CreateSubKey(
                   $@"Software\Classes\Directory\shell\{VerbName}"))
        {
            shell.SetValue("", DisplayName + "（文件夹）");
            shell.SetValue("MUIVerb", DisplayName + "（文件夹）");
            shell.SetValue("Icon", $"\"{icon}\"");
        }
        using (var cmd = Registry.CurrentUser.CreateSubKey(
                   $@"Software\Classes\Directory\shell\{VerbName}\command"))
        {
            cmd.SetValue("", $"\"{exePath}\" \"%1\"");
        }

        // Notify shell
        SHChangeNotify(0x08000000, 0x0000, IntPtr.Zero, IntPtr.Zero);
    }

    public static void Uninstall()
    {
        foreach (var ext in Extensions)
        {
            try
            {
                Registry.CurrentUser.DeleteSubKeyTree(
                    $@"Software\Classes\SystemFileAssociations\{ext}\shell\{VerbName}", false);
            }
            catch { /* ignore */ }
        }
        try
        {
            Registry.CurrentUser.DeleteSubKeyTree(
                $@"Software\Classes\Directory\shell\{VerbName}", false);
        }
        catch { /* ignore */ }

        SHChangeNotify(0x08000000, 0x0000, IntPtr.Zero, IntPtr.Zero);
    }

    [System.Runtime.InteropServices.DllImport("shell32.dll")]
    private static extern void SHChangeNotify(uint wEventId, uint uFlags, IntPtr dwItem1, IntPtr dwItem2);
}
