@echo off
setlocal
set "STT_INSTALL_DIR=%LOCALAPPDATA%\Speech to Text\app"
where git.exe >nul 2>&1 || goto prerequisites
where python.exe >nul 2>&1 || goto prerequisites

if not exist "%STT_INSTALL_DIR%\.git" (
    git clone --single-branch --branch main https://github.com/118luka/speech-to-text.git "%STT_INSTALL_DIR%"
    if errorlevel 1 goto failed
)
if not exist "%STT_INSTALL_DIR%\.venv\Scripts\python.exe" (
    python -m venv "%STT_INSTALL_DIR%\.venv"
    if errorlevel 1 goto failed
)
"%STT_INSTALL_DIR%\.venv\Scripts\python.exe" -m pip install -r "%STT_INSTALL_DIR%\requirements-desktop.txt"
if errorlevel 1 goto failed
powershell.exe -NoProfile -Command "$shortcut = (New-Object -ComObject WScript.Shell).CreateShortcut((Join-Path ([Environment]::GetFolderPath('Programs')) 'Speech to Text.lnk')); $shortcut.TargetPath = Join-Path $env:STT_INSTALL_DIR '.venv\Scripts\pythonw.exe'; $shortcut.Arguments = [string][char]34 + (Join-Path $env:STT_INSTALL_DIR 'stt_qt.py') + [char]34; $shortcut.WorkingDirectory = $env:STT_INSTALL_DIR; $shortcut.IconLocation = Join-Path $env:STT_INSTALL_DIR 'stt-icon.ico'; $shortcut.Save()"
if errorlevel 1 goto failed
start "" /b "%STT_INSTALL_DIR%\.venv\Scripts\pythonw.exe" "%STT_INSTALL_DIR%\stt_qt.py"
exit /b 0

:prerequisites
echo Bitte Git fuer Windows und Python installieren und diese Datei erneut starten.
pause
exit /b 1

:failed
echo Installation fehlgeschlagen. Pruefe die Meldungen und deinen GitHub-Zugriff.
pause
exit /b 1
