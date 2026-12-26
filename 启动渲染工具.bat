@echo off
chcp 65001 >nul
cd /d "%~dp0程序"
where pythonw >nul 2>nul && (start "" pythonw -B main.py & exit /b)
where pyw >nul 2>nul && (start "" pyw -3 -B main.py & exit /b)
echo 没有找到 Python。请先安装 Python 3，安装时勾选 Add to PATH。
pause
