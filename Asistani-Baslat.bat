@echo off
title Kisisel Asistan
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\baslat.ps1"
if errorlevel 1 pause
