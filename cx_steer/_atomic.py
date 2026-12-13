"""原子替换的跨平台小工具。

Windows 上 `os.replace` 在目标文件正被其他线程/进程读取时会抛
`PermissionError: [WinError 5] 拒绝访问`（共享冲突），而 POSIX 上是原子改名。
这里做有限次短退避重试：读侧只要不是永久占用，写侧就能完成替换，避免
`job.json` 在“写入/读取”并发时偶发失败。
"""

from __future__ import annotations

import os
import time
from pathlib import Path

#: 重试次数与退避（总窗口约 0.24 s）
RETRIES = 12
BACKOFF_S = 0.02


def replace_with_retry(src: str | Path, dst: str | Path) -> None:
    """`os.replace(src, dst)`，对 `PermissionError` 做有限重试。

    Args:
        src: 临时文件路径（与目标同目录）。
        dst: 目标文件路径。

    Raises:
        PermissionError: 重试用尽后仍被占用（调用方清理临时文件）。
    """
    for attempt in range(RETRIES):
        try:
            os.replace(src, dst)
            return
        except PermissionError:
            if attempt == RETRIES - 1:
                raise
            time.sleep(BACKOFF_S)
