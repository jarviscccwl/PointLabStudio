**下载 [Windows x64](https://github.com/jarviscccwl/PointLabStudio/releases/download/v3.1.2/PointLabStudio-v3.1.2-Windows-x64-Setup.exe) [Ubuntu amd64](https://github.com/jarviscccwl/PointLabStudio/releases/download/v3.1.2/PointLabStudio-v3.1.2-Ubuntu-amd64.deb)**

# PointLab Studio

同步查看点云与图像，标注 3D 目标，进行[标定与建图](docs/usage.md#标定与建图)和[地形分析](docs/usage.md#高程与土方分析)。

![PointLab Studio 工作台显示内置河谷点云，左侧可切换上期和本期，右侧显示点数与空间范围](docs/valley-workspace.png)

## 安装 v3.1.2

**Windows 10 / 11**　双击下载的 `.exe`，选择可写的空文件夹，按提示安装。安装包使用 `wenlin` 的自签名证书。

**Ubuntu 22.04 / 24.04**　在下载目录打开终端，运行以下命令。

```bash
sudo apt install ./PointLabStudio-v3.1.2-Ubuntu-amd64.deb
```

两个安装包均自带 Python。[安装与驱动要求](docs/usage.md#安装与运行) · [SHA-256 校验文件](https://github.com/jarviscccwl/PointLabStudio/releases/download/v3.1.2/SHA256SUMS.txt) · [版本说明](https://github.com/jarviscccwl/PointLabStudio/releases/tag/v3.1.2)

## 对比两期地形

1. 在左侧点「体验两期地形」，载入内置的河谷点云示例。
2. 在底部点「对比两期高程」，保留默认参数，点「计算变化」查看填方量和挖方量。
3. 点「查看变化图」，橙色表示填方，蓝色表示挖方。

<p align="center">
  <a href="docs/valley-analysis.png"><img src="docs/valley-analysis.png" width="43%" alt="高程与土方分析窗口，显示河谷两期点云、计算参数和填挖方量"></a>
  <a href="docs/valley-changes.png"><img src="docs/valley-changes.png" width="55%" alt="河谷高程变化图，左上橙色区域为填方，右下蓝色区域为挖方"></a>
</p>

## 打开自己的数据

将点云文件或[采集包](docs/usage.md#采集包浏览)拖入窗口，或按 `Ctrl+O` 打开文件。按 `Ctrl+K` 查找工具，按 `F1` 打开[图解指南](docs/guide.png)。

按 `Ctrl+S` 保存工作区，并保留原始数据。按 `Ctrl+E` 导出当前点云。要[导出连续多帧](docs/usage.md#选择区间与导出融合结果)，点播放条右侧的「导出」。

[使用手册](docs/usage.md) · [支持格式与限制](docs/usage.md#文件格式与使用限制) · [从源码运行](docs/usage.md#从源码运行) · [构建安装包](docs/usage.md#构建发布包) · [常见问题](docs/usage.md#设置与排错) · [提交问题](https://github.com/jarviscccwl/PointLabStudio/issues)
