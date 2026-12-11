@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo ============================================
echo   智慧停车管理系统
echo   浏览器打开 http://127.0.0.1:8000/login/
echo   按 Ctrl+C 停止服务
echo ============================================
echo.
".venv\Scripts\python.exe" manage.py runserver 127.0.0.1:8000
echo.
echo 服务已停止，按任意键关闭窗口。
pause >nul
