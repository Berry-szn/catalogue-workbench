@echo off
rem Build the Windows app. Run from an Anaconda Prompt in the project folder,
rem with the workbench environment active:
rem     conda activate workbench
rem     packaging\build_exe.bat

pip install "pyinstaller>=6"
if errorlevel 1 exit /b 1
pyinstaller --noconfirm --distpath dist --workpath build packaging\workbench.spec
if errorlevel 1 (
    echo The build failed. Run the app from source instead: python -m workbench
    exit /b 1
)
echo.
echo Built dist\CatalogueWorkbench\CatalogueWorkbench.exe
echo Running the self-test on the built app. A window reports the result.
start /wait "" dist\CatalogueWorkbench\CatalogueWorkbench.exe --selftest
if errorlevel 1 (
    echo The self-test FAILED. Do not demo from this build; run from source.
    exit /b 1
)
echo The self-test passed. Copy the whole dist\CatalogueWorkbench folder, not just the exe.
