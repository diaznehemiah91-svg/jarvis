@echo off
REM ============================================================
REM  Start LA CENTRAL SRT automatically with Windows.
REM  Creates a shortcut to start_jarvis.bat in the Startup folder.
REM  Run this once. To undo, delete JARVIS.lnk from shell:startup.
REM ============================================================

setlocal
set VBS="%TEMP%\jarvis_shortcut.vbs"

echo Set oWS = WScript.CreateObject("WScript.Shell")          >  %VBS%
echo sLink = oWS.SpecialFolders("Startup") ^& "\JARVIS.lnk"   >> %VBS%
echo Set oLink = oWS.CreateShortcut(sLink)                    >> %VBS%
echo oLink.TargetPath = "%~dp0start_jarvis.bat"               >> %VBS%
echo oLink.WorkingDirectory = "%~dp0"                         >> %VBS%
echo oLink.WindowStyle = 7                                    >> %VBS%
echo oLink.Description = "LA CENTRAL SRT"                     >> %VBS%
echo oLink.Save                                               >> %VBS%

cscript /nologo %VBS%
del %VBS%

echo.
echo  [+] LA CENTRAL SRT now starts with Windows.
echo      Shortcut created in your Startup folder (shell:startup).
echo.
echo  To remove autostart: press Win+R, type  shell:startup
echo  and delete  JARVIS.lnk
echo.
pause
