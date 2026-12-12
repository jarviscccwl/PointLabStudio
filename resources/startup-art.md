# 启动视觉

`startup-art.png` 是为 PointLab Studio 生成的点云汽车背景，`app.svg` 是应用图标。两者都是运行资源。

`ui/startup.py` 使用 Qt 绘制扫描光、标题、版本和进度。启动页在独立进程中显示，加载完成后退出。
