@echo off
setlocal
py -3.12 "%~dp0windows\qwen4-rtx4090\launch.py" %*
exit /b %errorlevel%
