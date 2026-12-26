"""单文件写入与分块进度，供点云导出和工作区保存使用。"""
from contextlib import contextmanager
import os
from pathlib import Path
import tempfile

from core.cancellation import CancelCb, check_cancel
from core.progress import ProgressCb, report_progress


@contextmanager
def atomic_output(path, *, cancel: CancelCb = None):
    """在目标目录写临时文件，完整写入后再替换；保留扩展名供格式识别。"""
    check_cancel(cancel)
    target = os.path.abspath(path)
    fd, temporary = tempfile.mkstemp(
        prefix=".pointlab-", suffix=os.path.splitext(target)[1], dir=os.path.dirname(target))
    os.close(fd)
    try:
        yield temporary
        check_cancel(cancel)
        os.replace(temporary, target)
    except BaseException:
        Path(temporary).unlink(missing_ok=True)
        raise


def output_blocks(count: int, size: int, progress: ProgressCb, cancel: CancelCb):
    for start in range(0, count, size):
        check_cancel(cancel)
        end = min(start + size, count)
        yield slice(start, end)
        report_progress(progress, end / count)
