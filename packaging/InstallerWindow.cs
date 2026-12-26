using System;
using System.ComponentModel;
using System.Diagnostics;
using System.IO;
using System.Reflection;
using System.Threading.Tasks;
using System.Windows;
using System.Windows.Automation;
using System.Windows.Controls;
using System.Windows.Input;
using System.Windows.Media;
using System.Windows.Media.Imaging;
using Forms = System.Windows.Forms;

internal sealed class InstallerWindow : System.Windows.Window
{
    public Func<string, bool, IProgress<int>, string> Run { get; set; }
    public Func<string, bool, IProgress<int>, string> RemoveExisting { get; set; }
    public Func<string, bool, IProgress<int>, string> ExtractOnly { get; set; }

    private const string Product = "PointLab Studio";
    private bool uninstall;
    private readonly TextBlock heading = new TextBlock { FontSize = 17, FontWeight = FontWeights.SemiBold };
    private readonly TextBox path = new TextBox();
    private readonly CheckBox desktop = new CheckBox { Content = "创建桌面快捷方式" };
    private readonly CheckBox extract = new CheckBox {
        Content = "仅解压到此目录，不创建快捷方式或登记卸载项",
        VerticalContentAlignment = VerticalAlignment.Center, Margin = new Thickness(0, 14, 0, 0)
    };
    private readonly CheckBox launch = new CheckBox {
        Content = "完成后启动 " + Product, Visibility = Visibility.Collapsed,
        VerticalContentAlignment = VerticalAlignment.Center, Margin = new Thickness(0, 8, 0, 0)
    };
    private readonly StackPanel options = new StackPanel();
    private readonly StackPanel progress = new StackPanel { Visibility = Visibility.Hidden };
    private readonly ProgressBar bar = new ProgressBar { Height = 7, BorderThickness = new Thickness(0) };
    private readonly TextBlock percent = new TextBlock { HorizontalAlignment = HorizontalAlignment.Right };
    private readonly TextBlock message = new TextBlock { TextWrapping = TextWrapping.Wrap, Visibility = Visibility.Collapsed };
    private readonly Button primary;
    private readonly Button secondary;
    private bool busy;
    private bool complete;

    public InstallerWindow(string folder, bool uninstall, string version, bool portable, bool portableOnly)
    {
        this.uninstall = uninstall;
        Title = Product + (uninstall ? " 卸载" : " 安装");
        WindowStartupLocation = WindowStartupLocation.CenterScreen;
        ResizeMode = ResizeMode.CanMinimize;
        Width = Math.Min(600, SystemParameters.WorkArea.Width);
        MaxHeight = SystemParameters.WorkArea.Height;
        SizeToContent = SizeToContent.Height;
        UseLayoutRounding = true;
        FontFamily = new FontFamily("Microsoft YaHei UI, Segoe UI");
        FontSize = 14;
        Background = Brushes.White;
        Foreground = Ink(0x16243A);
        TextOptions.SetTextFormattingMode(this, TextFormattingMode.Display);

        var root = new DockPanel();
        Content = root;
        var banner = new Image {
            Height = Math.Min(192, SystemParameters.WorkArea.Height * 0.36),
            Stretch = Stretch.UniformToFill
        };
        using (var stream = Assembly.GetExecutingAssembly().GetManifestResourceStream("Header.bmp"))
            banner.Source = BitmapFrame.Create(stream, BitmapCreateOptions.None, BitmapCacheOption.OnLoad);
        RenderOptions.SetBitmapScalingMode(banner, BitmapScalingMode.HighQuality);
        DockPanel.SetDock(banner, Dock.Top);
        root.Children.Add(banner);

        var buttons = new StackPanel { Orientation = Orientation.Horizontal, HorizontalAlignment = HorizontalAlignment.Right };
        secondary = MakeButton("取消", false);
        secondary.Click += CancelOrOpen;
        buttons.Children.Add(secondary);
        primary = MakeButton(uninstall ? "确认卸载" : "安装", true);
        primary.Margin = new Thickness(10, 0, 0, 0);
        primary.IsDefault = !uninstall;
        primary.Click += Confirm;
        buttons.Children.Add(primary);
        var footer = new Border {
            Background = Ink(0xF7F9FC), BorderBrush = Ink(0xE2E8F0), BorderThickness = new Thickness(0, 1, 0, 0),
            Padding = new Thickness(28, 16, 28, 16), Child = buttons
        };
        DockPanel.SetDock(footer, Dock.Bottom);
        root.Children.Add(footer);

        var body = new StackPanel { Margin = new Thickness(28, 23, 28, 24) };
        root.Children.Add(new ScrollViewer { Content = body, VerticalScrollBarVisibility = ScrollBarVisibility.Auto });
        var title = new Grid { Margin = new Thickness(0, 0, 0, 14) };
        heading.Text = uninstall ? "确认卸载 " + Product + "？" : "安装位置";
        title.Children.Add(heading);
        title.Children.Add(new TextBlock {
            Text = "v" + version.TrimStart('v'), FontFamily = new FontFamily("Segoe UI"),
            Foreground = Ink(0x60728B), VerticalAlignment = VerticalAlignment.Center,
            HorizontalAlignment = HorizontalAlignment.Right
        });
        body.Children.Add(title);

        var stage = new Grid();
        stage.Children.Add(options);
        stage.Children.Add(progress);
        body.Children.Add(stage);
        var row = new DockPanel();
        options.Children.Add(row);
        path.Text = folder;
        path.IsReadOnly = uninstall;
        path.TextWrapping = uninstall ? TextWrapping.Wrap : TextWrapping.NoWrap;
        path.BorderThickness = new Thickness(0);
        path.Background = Brushes.Transparent;
        path.VerticalContentAlignment = VerticalAlignment.Center;
        AutomationProperties.SetName(path, "安装位置");
        if (!uninstall)
        {
            var browse = MakeButton("浏览…", false);
            browse.Margin = new Thickness(10, 0, 0, 0);
            browse.Click += Browse;
            DockPanel.SetDock(browse, Dock.Right);
            row.Children.Add(browse);
            extract.IsChecked = portable;
            extract.IsEnabled = !portableOnly;
            if (portableOnly)
                extract.Content = "仅解压 · 当前无登记权限，解压后可直接运行";
            options.Children.Add(extract);
            desktop.Margin = new Thickness(0, 10, 0, 0);
            desktop.VerticalContentAlignment = VerticalAlignment.Center;
            var choice = new Grid();
            choice.Children.Add(desktop);
            var remove = MakeButton("卸载现有版本", false);
            remove.HorizontalAlignment = HorizontalAlignment.Right;
            remove.Margin = new Thickness(0, 8, 0, 0);
            remove.Click += delegate {
                this.uninstall = true;
                Run = RemoveExisting;
                Title = Product + " 卸载";
                heading.Text = "确认卸载 " + Product + "？";
                path.IsReadOnly = true;
                browse.Visibility = choice.Visibility = extract.Visibility = Visibility.Collapsed;
                primary.Content = "确认卸载";
                primary.IsEnabled = true;
                primary.IsDefault = false;
                message.Visibility = Visibility.Collapsed;
                secondary.Focus();
            };
            Action refresh = delegate {
                bool unpack = extract.IsChecked == true;
                bool existing = !unpack && WindowsSetup.IsInstalled(path.Text.Trim());
                remove.Visibility = existing ? Visibility.Visible : Visibility.Collapsed;
                desktop.Visibility = existing || unpack ? Visibility.Collapsed : Visibility.Visible;
                heading.Text = unpack ? "解压位置" : "安装位置";
                primary.Content = unpack ? "解压" : "安装";
                primary.IsEnabled = !existing;
            };
            path.TextChanged += delegate { refresh(); };
            extract.Checked += delegate { refresh(); };
            extract.Unchecked += delegate { refresh(); };
            refresh();
            choice.Children.Add(remove);
            options.Children.Add(choice);
        }
        var field = new Border {
            MinHeight = 38, BorderBrush = Ink(0xCCD6E3), BorderThickness = new Thickness(1),
            CornerRadius = new CornerRadius(6), Padding = new Thickness(8, 5, 8, 5), Child = path
        };
        path.IsKeyboardFocusedChanged += delegate { field.BorderBrush = Ink(path.IsKeyboardFocused ? 0x1765DC : 0xCCD6E3); };
        row.Children.Add(field);

        bar.Foreground = Ink(0x1765DC);
        bar.Background = Ink(0xE4EBF7);
        progress.Children.Add(bar);
        percent.Margin = new Thickness(0, 6, 0, 0);
        percent.Foreground = Ink(0x486079);
        progress.Children.Add(percent);
        progress.Children.Add(launch);
        message.Margin = new Thickness(0, 12, 0, 0);
        body.Children.Add(message);
        PreviewKeyDown += delegate(object sender, KeyEventArgs e) {
            if (e.Key == Key.Escape && !busy) Close();
        };
    }

    private async void Confirm(object sender, RoutedEventArgs e)
    {
        if (complete) { Finish(); return; }
        string target = path.Text.Trim();
        if (target.Length == 0)
        {
            ShowMessage("请选择安装目录。", true);
            path.Focus();
            return;
        }
        bool unpack = !uninstall && extract.IsChecked == true;
        var operation = unpack ? ExtractOnly : Run;
        bool shortcut = !unpack && desktop.IsChecked == true;
        busy = true;
        primary.IsEnabled = secondary.IsEnabled = false;
        options.Visibility = Visibility.Hidden;
        progress.Visibility = Visibility.Visible;
        message.Visibility = Visibility.Collapsed;
        heading.Text = uninstall ? "正在卸载" : unpack ? "正在解压" : "正在安装";
        bar.Value = 0;
        percent.Text = "0%";
        var reporter = new Progress<int>(value => {
            bar.Value = value;
            percent.Text = bar.Value.ToString("0") + "%";
        });
        string result;
        try
        {
            result = await Task.Run(() => operation(target, shortcut, reporter));
        }
        catch (Exception error)
        {
            heading.Text = uninstall ? "卸载失败" : unpack ? "解压失败" : "安装失败";
            progress.Visibility = Visibility.Hidden;
            options.Visibility = Visibility.Visible;
            primary.Content = "重试";
            ShowMessage(error.Message, true);
            return;
        }
        finally
        {
            busy = false;
            primary.IsEnabled = secondary.IsEnabled = true;
        }
        complete = true;
        heading.Text = uninstall ? "卸载完成" : unpack ? "解压完成" : "安装完成";
        bar.Value = 100;
        percent.Text = "100%";
        if (!string.IsNullOrWhiteSpace(result))
        {
            if (!uninstall) heading.Text = "程序已安装，部分设置未完成";
            ShowMessage(result, !uninstall);
        }
        else if (!uninstall)
        {
            launch.Visibility = Visibility.Visible;
            launch.IsChecked = true;
        }
        primary.Content = "完成";
        primary.IsDefault = true;
        if (uninstall) secondary.Visibility = Visibility.Collapsed;
        else secondary.Content = "打开文件夹";
        primary.Focus();
    }

    private void Finish()
    {
        if (launch.IsChecked == true)
        {
            string folder = Path.GetFullPath(path.Text.Trim());
            try
            {
                Process.Start(new ProcessStartInfo(Path.Combine(folder, "PointLabStudio.exe")) {
                    WorkingDirectory = folder, UseShellExecute = true
                });
            }
            catch (Win32Exception error)
            {
                ShowMessage("无法启动 " + Product + "。" + error.Message, true);
                return;
            }
        }
        Close();
    }

    private void ShowMessage(string text, bool error)
    {
        message.Text = text;
        message.Foreground = Ink(error ? 0xBA3030 : 0x486079);
        message.Visibility = Visibility.Visible;
    }

    private void Browse(object sender, RoutedEventArgs e)
    {
        using (var dialog = new Forms.FolderBrowserDialog())
        {
            dialog.Description = "选择安装目录";
            if (Directory.Exists(path.Text)) dialog.SelectedPath = path.Text;
            if (dialog.ShowDialog() != Forms.DialogResult.OK) return;
            string folder = dialog.SelectedPath;
            path.Text = string.Equals(Path.GetFileName(folder), Product, StringComparison.OrdinalIgnoreCase)
                ? folder : Path.Combine(folder, Product);
            path.CaretIndex = path.Text.Length;
            path.Focus();
        }
    }

    private void CancelOrOpen(object sender, RoutedEventArgs e)
    {
        if (!complete) { Close(); return; }
        try
        {
            Process.Start(new ProcessStartInfo(path.Text.Trim()) { UseShellExecute = true, Verb = "open" });
        }
        catch (Win32Exception error) { ShowMessage(error.Message, true); }
    }

    protected override void OnClosing(CancelEventArgs e)
    {
        if (busy) e.Cancel = true;
        else base.OnClosing(e);
    }

    private static SolidColorBrush Ink(int rgb)
    {
        return new SolidColorBrush(Color.FromRgb((byte)(rgb >> 16), (byte)(rgb >> 8), (byte)rgb));
    }

    private static Button MakeButton(string text, bool accent)
    {
        var surface = new FrameworkElementFactory(typeof(Border), "surface");
        surface.SetValue(Border.CornerRadiusProperty, new CornerRadius(7));
        surface.SetValue(Border.BackgroundProperty, accent ? Ink(0x1765DC) : Brushes.White);
        surface.SetValue(Border.BorderBrushProperty, accent ? Brushes.Transparent : Ink(0xCDD7E4));
        surface.SetValue(Border.BorderThicknessProperty, new Thickness(1));
        surface.SetValue(Border.PaddingProperty, new Thickness(18, 0, 18, 0));
        var content = new FrameworkElementFactory(typeof(ContentPresenter));
        content.SetValue(FrameworkElement.HorizontalAlignmentProperty, HorizontalAlignment.Center);
        content.SetValue(FrameworkElement.VerticalAlignmentProperty, VerticalAlignment.Center);
        surface.AppendChild(content);
        var template = new ControlTemplate(typeof(Button)) { VisualTree = surface };
        var hover = new Trigger { Property = IsMouseOverProperty, Value = true };
        hover.Setters.Add(new Setter(Border.BackgroundProperty, Ink(accent ? 0x1256C3 : 0xEDF4FE), "surface"));
        template.Triggers.Add(hover);
        var pressed = new Trigger { Property = Button.IsPressedProperty, Value = true };
        pressed.Setters.Add(new Setter(Border.BackgroundProperty, Ink(accent ? 0x104699 : 0xDDEAFF), "surface"));
        template.Triggers.Add(pressed);
        var disabled = new Trigger { Property = IsEnabledProperty, Value = false };
        disabled.Setters.Add(new Setter(OpacityProperty, 0.5, "surface"));
        template.Triggers.Add(disabled);
        return new Button {
            Content = text, Template = template, Height = 38, MinWidth = accent ? 112 : 86,
            Foreground = accent ? Brushes.White : Ink(0x243955),
            FontWeight = accent ? FontWeights.SemiBold : FontWeights.Normal
        };
    }
}
