@echo off
setlocal
title Install MediaVideo
rem Installs MediaVideo on a Windows computer, or updates it. This one file is all you need to share.
rem MEDIAVIDEO_REPO, MEDIAVIDEO_DIR and MEDIAVIDEO_TEST are only for the automatic check on GitHub.

set "REPO=https://github.com/osnquantum/MediaVideo.git"
if defined MEDIAVIDEO_REPO set "REPO=%MEDIAVIDEO_REPO%"
set "DEST=%USERPROFILE%\MediaVideo-App"
if exist "%USERPROFILE%\Documents\GitHub\MediaVideo\.git" set "DEST=%USERPROFILE%\Documents\GitHub\MediaVideo"
if exist "%USERPROFILE%\OneDrive\Documents\GitHub\MediaVideo\.git" set "DEST=%USERPROFILE%\OneDrive\Documents\GitHub\MediaVideo"
if defined MEDIAVIDEO_DIR set "DEST=%MEDIAVIDEO_DIR%"

echo.
echo   MediaVideo will be installed on this computer.
echo   If Windows asks for permission, choose Yes.
echo   If a GitHub sign-in opens, use an account that may open the MediaVideo repository.
echo.

echo [1/5] Git
call :findgit
if defined GIT goto python
where winget >nul 2>nul || goto nogit
winget install -e --id Git.Git --accept-package-agreements --accept-source-agreements
call :findgit
if defined GIT goto python
:nogit
echo.
echo   Git could not be installed by itself. The download page opens now.
echo   Install Git, then open this file again.
start "" "https://git-scm.com/download/win"
goto failed

:python
echo [2/5] Python
call :findpython
if defined PY goto drive
where winget >nul 2>nul || goto nopython
winget install -e --id Python.Python.3.12 --scope user --accept-package-agreements --accept-source-agreements
call :findpython
if defined PY goto drive
:nopython
echo.
echo   Python could not be installed by itself. The download page opens now.
echo   Install Python and tick "Add python.exe to PATH", then open this file again.
start "" "https://www.python.org/downloads/"
goto failed

:drive
echo [3/5] Google Drive
if defined MEDIAVIDEO_TEST goto program
set "NEWDRIVE="
if exist "%ProgramFiles%\Google\Drive File Stream" goto program
where winget >nul 2>nul || goto nodrive
winget install -e --id Google.GoogleDrive --accept-package-agreements --accept-source-agreements
set "NEWDRIVE=1"
if exist "%ProgramFiles%\Google\Drive File Stream" goto program
:nodrive
set "NEWDRIVE=1"
echo   Google Drive could not be installed by itself. The download page opens now.
echo   MediaVideo is installed anyway. You can install Google Drive afterwards.
start "" "https://www.google.com/drive/download/"

:program
echo [4/5] MediaVideo
if exist "%DEST%\.git" goto update
if exist "%DEST%\" goto notempty
"%GIT%" clone "%REPO%" "%DEST%"
if errorlevel 1 goto noclone
goto shortcut
:update
echo   MediaVideo is already here. Getting the newest version.
"%GIT%" -C "%DEST%" pull --ff-only
if errorlevel 1 echo   The newest version could not be loaded. The version on this computer is used.
goto shortcut
:notempty
echo.
echo   This folder already exists but is not a MediaVideo installation:
echo   %DEST%
echo   Rename it, then open this file again. Nothing was changed in it.
goto failed
:noclone
echo.
echo   MediaVideo could not be downloaded. Check two things:
echo   - the internet connection
echo   - the GitHub account: the repository is private, so its owner must invite you first
goto failed

:shortcut
echo [5/5] Shortcut on the desktop
set "MV_DEST=%DEST%"
powershell -NoProfile -ExecutionPolicy Bypass -Command "$d=$env:MV_DEST; $s=(New-Object -ComObject WScript.Shell).CreateShortcut((Join-Path ([Environment]::GetFolderPath('Desktop')) 'MediaVideo.lnk')); $s.TargetPath=(Join-Path $d 'Start-Windows.bat'); $s.WorkingDirectory=$d; $s.IconLocation=(Join-Path $d 'web\icon.ico'); $s.Save()"
if errorlevel 1 echo   No shortcut was made. Open Start-Windows.bat in %DEST% instead.

echo.
echo   Finished. MediaVideo is in:  %DEST%
echo   From now on, start it with the MediaVideo icon on the desktop.
if defined NEWDRIVE echo   Google Drive is new here: open it and sign in with the clinic's Google account.
echo   Close the old Mayas Auto Promo app if it is still running.
echo.
if defined MEDIAVIDEO_TEST exit /b 0
start "MediaVideo" /D "%DEST%" cmd /c Start-Windows.bat
echo   MediaVideo opens in your browser in about a minute. You can close this window.
pause
exit /b 0

:failed
echo.
if not defined MEDIAVIDEO_TEST pause
exit /b 1

:findgit
set "GIT="
for %%G in (git.exe) do if not "%%~$PATH:G"=="" set "GIT=%%~$PATH:G"
if not defined GIT if exist "%ProgramFiles%\Git\cmd\git.exe" set "GIT=%ProgramFiles%\Git\cmd\git.exe"
if not defined GIT if exist "%LOCALAPPDATA%\Programs\Git\cmd\git.exe" set "GIT=%LOCALAPPDATA%\Programs\Git\cmd\git.exe"
exit /b 0

:findpython
set "PY="
where py >nul 2>nul && py -3 -c "import sys;sys.exit(sys.version_info<(3,9))" >nul 2>nul && set "PY=1"
if not defined PY python -c "import sys;sys.exit(sys.version_info<(3,9))" >nul 2>nul && set "PY=1"
if not defined PY if exist "%LOCALAPPDATA%\Programs\Python\Python312\python.exe" set "PY=1"
exit /b 0
