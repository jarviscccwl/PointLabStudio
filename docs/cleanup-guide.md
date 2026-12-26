# 维护与清理指南

## 保留文件

| 用途 | 路径 |
| --- | --- |
| 源码、入口与资源 | `apps/`、`core/`、`ui/`、`resources/`、`run.py`、`start.bat` |
| 开发、测试与构建 | `.venv/`、`pyproject.toml`、`requirements*.txt`、`tests/`、`packaging/` |
| 版本与文档 | `.git/`、`.github/`、`README.md`、`docs/` |
| 安装包和校验文件 | `dist/v3.1.2/` 中的 Windows、Ubuntu 安装包和 `SHA256SUMS.txt` |
| 本地归档和签名文件 | `PointLabStudio-Releases/`、`PointLabStudio-Signing/` |

整理旧包时，先核对同版校验清单，并确认新版已能安装和启动。保留 `dist/.PointLabStudio/` 中的本地设置。

工作区 `*.pls`、同名 `*.assets/` 目录、源数据、标定文件及导出结果属于用户文件。移动工作区时保留它们的相对位置。

## 缓存与构建中间文件

关闭对应程序或任务后，可清理以下缓存与临时文件。

| 路径 | 说明 |
| --- | --- |
| `build/` | PyInstaller 和安装程序的构建中间文件 |
| `.tmp/pygfx/` | 字体缓存 |
| `__pycache__/`、`*.pyc` | 字节码缓存 |
| `.pytest_cache/`、`pytest-of-*/`、`.ruff_cache/` | 测试和静态检查缓存 |

## 运行测试

在装有 pytest 的开发环境中，按文件分进程运行 Qt 和 GPU 测试，隔离窗口资源。以下命令将字体缓存放在项目内。

```powershell
$env:PYGFX_DATA_DIR = "$PWD\.tmp\pygfx"
New-Item -ItemType Directory -Path $env:PYGFX_DATA_DIR -Force | Out-Null
$env:PYTHONDONTWRITEBYTECODE = "1"
foreach ($f in Get-ChildItem tests\test_*.py) {
  .venv\Scripts\python.exe -B -m pytest $f.FullName -q -p no:cacheprovider
  if ($LASTEXITCODE -ne 0) { throw "测试失败 $($f.Name)" }
}
```

[从源码运行](usage.md#从源码运行) · [构建安装包](usage.md#构建发布包) · [校验和安装](usage.md#安装与运行)
