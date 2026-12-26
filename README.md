<p align="center">
  <img src="resources/app.svg" width="64" height="64" alt="PointLab Studio">
</p>

<h1 align="center">PointLab Studio</h1>

<p align="center">
  <strong>点云与多传感器数据的桌面工作台</strong><br>
  浏览 · 同步 · 标定 · 建图 · 地形 · 标注 · 导出
</p>

<p align="center">
  <img src="https://img.shields.io/badge/version-v3.1.2-2563eb?style=flat-square" alt="v3.1.2">
  <img src="https://img.shields.io/badge/desktop-Windows_x64_%7C_Ubuntu_amd64-475569?style=flat-square" alt="Windows x64 与 Ubuntu amd64">
  <img src="https://img.shields.io/badge/python-3.12-475569?style=flat-square" alt="Python 3.12">
</p>

<p align="center">
  <a href="https://github.com/jarviscccwl/PointLabStudio/releases/tag/v3.1.2"><strong>下载 v3.1.2</strong></a>
  &nbsp; · &nbsp; <a href="#5-分钟上手">5 分钟上手</a>
  &nbsp; · &nbsp; <a href="#安装与运行">安装与运行</a>
  &nbsp; · &nbsp; <a href="docs/usage.md">使用手册</a>
  &nbsp; · &nbsp; <a href="#从源码运行">源码运行</a>
  &nbsp; · &nbsp; <a href="https://github.com/jarviscccwl/PointLabStudio/issues">问题反馈</a>
</p>

---

PointLab Studio 用于浏览点云与多路录包、标定相机、拼接彩色地图、分析地形变化和标注目标。按 `Ctrl+K` 查找工具，按 `F1` 打开[图解指南](docs/guide.png)。

首次使用可点「体验两期地形」，再点底部的「对比两期高程」查看填挖方量。示例在内存中生成，`Ctrl+Z` 可移除。

![PointLab Studio 首页，可直接打开文件、文件夹或工作区](docs/workbench.png)

## 5 分钟上手

1. 把文件或采集目录拖入窗口。在概览中勾选话题和帧范围，点「加入浏览」。
2. 在双窗格检查点云与图像。用方向键切帧，在「显示设置 → 时间匹配」调整时钟、容差和偏移。
3. 点大小默认 0.5，按 `+` 或 `−` 调整。地面网格默认关闭，可从「视图」开启。点右上角切换正交方向，按 `R` 恢复透视。
4. 从「分析」打开时间匹配诊断、相机标定、建图或地形分析。图像上方的「融合」可导入参数并检查投影。
5. 用 `Ctrl+S` 保存工作区，下次可从「最近打开」继续。用 `Ctrl+E` 在后台导出场景点云，可在状态栏查看进度和取消任务。录包的区间导出在播放条右侧。

[操作步骤与快捷键](docs/usage.md)

## 主要功能

| 任务 | 可用工具 |
| --- | --- |
| 浏览与同步 | 话题筛选、时间定位、双窗格匹配、时差诊断、邻帧预载、六面正交视图与比例尺 |
| 标定与融合 | 针孔或鱼眼内参、对应点外参、双目标定、去畸变、图像赋色和 3D 框投影 |
| 点云处理 | 坐标变换、套索选点、测量、双边平滑、局部几何特征、分割、配准与网格重建 |
| 建图 | 序列 ICP、首尾闭环、同步图像赋色、观测次数筛选与轨迹导出 |
| 地形 | 渐进形态地面提取、两期高程差、填挖方量、沿线剖面与坡度 |
| 目标标注 | 三视图框选、跨帧关联、手工修正、框内点批量导出 |

## 导出什么，得到什么

| 需要的结果 | 操作与格式 |
| :--- | :--- |
| **导出当前视图** | `Ctrl+Shift+E` 保存 PNG，正交视图附带比例尺 |
| **生成双目点云** | 「分析 → 双目相机」用同步原图生成带颜色、视差和深度的点云，可导出米制深度 TIFF |
| **导出地形数据** | 高程或高差栅格保存为 ASC，剖面统计保存为 CSV，结果点云可加入场景 |
| **分享融合动画** | 播放条「导出」→ MP4 / GIF；可选同步双窗格、投影图像或点云画面，自定义名称、尺寸和速度 |
| **保存画面或帧点云** | 播放条「导出」→ PNG、PLY、PCD 或 PNG＋PLY；画面包含已启用的投影点和 3D 框，点云保留源坐标、字段及 RGB |
| **提取有框目标** | 「提取框内点」下拉菜单 →「导出有框帧点云…」；PCD / PLY，多帧追加原始帧号 |
| **交付标注或继续编辑** | 单独导出标注 JSON；`Ctrl+S` 保存 `.pls` 工作区 |

区间导出包含起止两端，帧号对应当前导入的浏览范围，「全部帧」也指该范围。多帧画面/点云追加浏览帧号；有框目标批量提取追加原始帧号。动画采用设定帧率，缺少匹配图像时显示空白占位，不沿用上一帧。

有匹配图像且启用赋色时，点云导出为有效采样点写入 RGB，并以 `image_color_valid` 标明；其余点保留源 RGB，没有源 RGB 时使用中性灰。高度、强度等显示色带不会写成点云 RGB。覆盖已有文件前确认，导出可取消，结束后恢复浏览位置与视角。

## 安装与运行

两个安装包都自带 Python 运行环境。下载后可用 [SHA256SUMS.txt](https://github.com/jarviscccwl/PointLabStudio/releases/download/v3.1.2/SHA256SUMS.txt) 核对文件。

- [下载 Windows 10 / 11 x64 安装包](https://github.com/jarviscccwl/PointLabStudio/releases/download/v3.1.2/PointLabStudio-v3.1.2-Windows-x64-Setup.exe)。运行安装程序，选择可写的空目录。安装程序使用 `wenlin` 自签名证书，Windows 可能提示发布者不受信任。
- [下载 Ubuntu 22.04 / 24.04 amd64 安装包](https://github.com/jarviscccwl/PointLabStudio/releases/download/v3.1.2/PointLabStudio-v3.1.2-Ubuntu-amd64.deb)。在安装包目录运行 `sudo apt install ./PointLabStudio-v3.1.2-Ubuntu-amd64.deb`，再从应用菜单打开 PointLab Studio。

[校验、安装与卸载](docs/usage.md#安装与运行) · [历史版本](https://github.com/jarviscccwl/PointLabStudio/releases)

## 从源码运行

在 Windows 上使用 Python 3.12，在项目根目录运行以下命令。环境配置完成后可直接双击 `start.bat`。

```powershell
py -3.12 -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
.\start.bat
```

[其他系统与命令行用法](docs/usage.md#从源码运行) · [构建安装包](docs/usage.md#构建发布包)

## 格式与使用边界

| 数据 | 支持格式 |
| :--- | :--- |
| 点云读取 | BIN、PLY、PCD、XYZ、PTS、LAS / LAZ、E57、NPY / NPZ、数值 TXT / CSV / TSV |
| 采集包 | PCAP / PCAPNG、MCAP、ROS1 BAG、ROS2 MCAP / SQLite 目录、DB3、奥比 SDK BAG、森云 UYVY/Zstd |
| 图像与文本 | PNG、JPEG、BMP、TIFF、WebP、GIF；TXT、LOG、CSV、TSV、JSON、YAML |
| 标定导入 | JSON、ROS / OpenCV YAML、TXT / CSV 矩阵、TOML、NPY / NPZ，以及包含这些文件的 ZIP |
| 普通点云导出 | PLY、PCD、LAS、PTS、XYZ；采集包区间输出与标注见上表 |

- **PCAP 协议**：目前支持 RoboSense EM4 非压缩数据；其他厂商协议、EM4 压缩/分片数据尚未支持。
- 投影需要相机内参、点云到相机的外参和正确的时间关系。奥比深度到彩色的包内外参只适用于同一设备。
- 序列建图适用于有充分重叠的短序列，输出几何点云和相对轨迹。长距离累计漂移、动态物体和时间不同步会影响结果，首尾闭环需要路线回到起点附近，暂不支持 IMU 运动补偿。
- **目标关联**：依据局部几何产生建议，不自动识别类别。遮挡、相似目标、稀疏点及较大运动可能导致错误，需逐帧检查；不支持跨长时间遮挡重识别。
- **大数据与预览**：首次索引需要扫描。部分大点云可能采用采样加载，此时普通场景处理与导出只包含已加载点，请留意提示。融合图像预览最多投影 50,000 点，这个上限不限制点云数据导出。
- **动画与工作区**：MP4 使用 `mp4v`，GIF 有 256 色及 10 ms 时间精度限制，动画按设定帧率播放。移动或分享工作区时，需一起保留源数据、`.pls` 和已有的 `.assets`。

更多消息编码、点字段和格式限制见[使用手册](docs/usage.md#文件格式与使用限制)。

## 文档与反馈

[文档目录](docs/README.md) · [设置与排错](docs/usage.md#设置与排错) · [提交问题](https://github.com/jarviscccwl/PointLabStudio/issues)
