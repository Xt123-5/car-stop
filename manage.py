#!/usr/bin/env python
"""智慧停车管理系统 —— 命令行入口。"""
import os
import sys


def main():
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
    try:
        from django.core.management import execute_from_command_line
    except ImportError as exc:
        raise ImportError(
            "无法导入 Django，请确认已安装并在正确的解释器下运行："
            "py -3.9 -m pip install django==4.2.*"
        ) from exc
    execute_from_command_line(sys.argv)


if __name__ == "__main__":
    main()
