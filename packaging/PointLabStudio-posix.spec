"""Build on the target macOS or Ubuntu architecture."""
import sys
from importlib.metadata import PackageNotFoundError
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_dynamic_libs, copy_metadata

root = Path(SPECPATH).parent
sys.path.insert(0, str(root))
from core import __version__

if sys.platform not in ("darwin", "linux"):
    raise RuntimeError("Build this spec on macOS or Linux, not Windows.")

datas = [(str(root / "resources" / pattern), "resources") for pattern in ("*.svg", "*.png")]
datas.append((str(root / "resources" / "guides" / "*.png"), "resources/guides"))
for package in ("pygfx.data_files", "pygfx.renderers.wgpu.wgsl", "wgpu", "dash", "plotly"):
    datas += collect_data_files(package)
# Both Open3D distributions export the same Python package.
try:
    datas += copy_metadata("open3d-cpu")
except PackageNotFoundError:
    datas += copy_metadata("open3d")
for package in ("numpy", "scipy", "pygfx", "wgpu", "rendercanvas", "laspy", "pye57", "dash", "plotly"):
    datas += copy_metadata(package)
binaries = []
for package in ("open3d", "wgpu", "pye57"):
    binaries += collect_dynamic_libs(package)
binaries = [(src, dst) for src, dst in binaries if "torch_ops" not in src]

a = Analysis(
    [str(root / "run.py")], pathex=[str(root)], binaries=binaries, datas=datas,
    hookspath=[str(root / "packaging" / "hooks")],
    hiddenimports=[
        "wgpu.backends.auto", "wgpu.backends.wgpu_native", "rendercanvas.qt",
        "laspy", "lazrs", "laspy._compression.lazrsbackend", "pye57", "pye57.libe57",
        "mcap", "mcap.reader", "mcap.stream_reader", "mcap.summary", "mcap.records",
        "mcap_ros2", "mcap_ros2.reader", "mcap_ros2.writer", "mcap_ros2.decoder",
        "mcap_ros2._dynamic", "mcap_ros2._cdr", "lz4", "lz4.frame", "zstandard",
    ],
    excludes=["tkinter", "IPython", "jupyter", "notebook", "pytest", "_pytest", "pip",
              "ipykernel", "debugpy", "jupyter_client", "jupyter_core", "torch", "tensorflow", "mitsuba"],
)
if sys.platform == "linux":
    # Load Ubuntu's own GLib, OpenSSL and graphics stack. Bundling Jammy's
    # system libraries can break newer GTK themes and Vulkan drivers.
    a.exclude_system_libraries()
    # A wheel may also supply its own copy of the C++ runtime.
    a.binaries = [entry for entry in a.binaries if not Path(entry[0]).name.startswith(
        ("libstdc++.so", "libgcc_s.so"))]
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="PointLabStudio",
          debug=False, strip=False, upx=False, console=False,
          target_arch="arm64" if sys.platform == "darwin" else None)
collection = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, name="PointLabStudio")
if sys.platform == "darwin":
    from PyInstaller.config import CONF
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QImage, QPainter
    from PySide6.QtSvg import QSvgRenderer

    icon = Path(CONF["workpath"]) / "app.png"
    image = QImage(1024, 1024, QImage.Format_ARGB32)
    image.fill(Qt.transparent)
    with QPainter(image) as painter:
        QSvgRenderer(str(root / "resources" / "app.svg")).render(painter)
    image.save(str(icon))
    app = BUNDLE(collection, name="PointLabStudio.app", version=__version__, icon=str(icon),
                 bundle_identifier="com.pointlabstudio.desktop",
                 info_plist={"NSHighResolutionCapable": True,
                             "CFBundleDisplayName": "PointLab Studio",
                             "NSHumanReadableCopyright": "© wenlin",
                             "LSMinimumSystemVersion": "14.0"})
