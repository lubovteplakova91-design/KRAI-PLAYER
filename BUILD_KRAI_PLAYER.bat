@echo off
setlocal
chcp 65001 >nul
title KRAI PLAYER - Windows 11 x64 offline installer builder
cd /d "%~dp0" || exit /b 1
cls
echo ============================================================
echo       KRAI PLAYER - СБОРКА УСТАНОВЩИКА ДЛЯ WINDOWS 11
echo ============================================================
echo.
echo На этом компьютере сборки скрипт сам загрузит временные
 echo инструменты сборки и необходимые библиотеки.
echo На компьютере, куда устанавливается плеер, ничего скачивать
 echo или устанавливать отдельно НЕ НУЖНО.
echo.
echo Требуется интернет только для СБОРКИ установщика.
echo Свободное место: рекомендуется не менее 5 ГБ.
echo.
pause
powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -File "%~dp0build_windows.ps1"
if errorlevel 1 goto :fail
echo.
echo ГОТОВО! Установщик находится в папке release:
echo %~dp0release\KRAI_Setup.exe
start "" explorer "%~dp0release"
pause
exit /b 0
:fail
echo.
echo СБОРКА НЕ УДАЛАСЬ. Скопируй сюда текст ошибки выше.
pause
exit /b 1
