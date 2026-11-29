@echo off
rem Start the ShiftPlanner web app (Windows): double-click this file.
rem Uses uv to run Streamlit with Python 3.12 and the packages in requirements.txt;
rem the environment is kept in uv's cache, not in the project folder.

cd /d "%~dp0"

set UV=uv
where uv >nul 2>nul
if errorlevel 1 set UV=%USERPROFILE%\.local\bin\uv.exe

if not exist "data\source" (
    echo No data in data\source.
    pause
    exit /b 1
)

"%UV%" run --python 3.12 --with-requirements requirements.txt streamlit run app.py

rem Keep the window open if something went wrong, to read the error.
if errorlevel 1 pause
