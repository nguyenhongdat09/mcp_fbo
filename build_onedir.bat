@echo off
REM Build FastBusiness MCP Server (onedir) -> dist/fastbusiness_mcp/

echo.
echo Building FastBusiness MCP Server...
echo.

python --version >nul 2>&1
if errorlevel 1 (
    echo [ERROR] Python not found
    pause
    exit /b 1
)

if exist .venv\Scripts\activate.bat call .venv\Scripts\activate.bat

python -m PyInstaller --version >nul 2>&1
if errorlevel 1 python -m pip install pyinstaller

if exist build rmdir /s /q build
if exist dist rmdir /s /q dist

python -m PyInstaller fastbusiness_mcp.spec --clean --noconfirm
if errorlevel 1 (
    echo [ERROR] Build failed
    pause
    exit /b 1
)

if not exist "dist\fastbusiness_mcp\fastbusiness_mcp.exe" (
    echo [ERROR] Output not found
    pause
    exit /b 1
)

REM Copy config va file batch canh exe de user tien su dung
copy /Y config.yaml dist\fastbusiness_mcp\config.yaml >nul
copy /Y docs\cach_cai_hook.txt dist\fastbusiness_mcp\cach_cai_hook.txt >nul
if exist config_path.yaml (
    copy /Y config_path.yaml dist\fastbusiness_mcp\_config_path.yaml >nul
) else if exist config_path.yaml.example (
    copy /Y config_path.yaml.example dist\fastbusiness_mcp\_config_path.yaml >nul
)
copy /Y rebuild_all.bat dist\fastbusiness_mcp\rebuild_all.bat >nul

REM key.json khong duoc ship kem build — xoa neu con sot (exe se tu tao lai khi user chay)
if exist dist\fastbusiness_mcp\key.json del /f /q dist\fastbusiness_mcp\key.json

echo.
echo [OK] Build successful: dist\fastbusiness_mcp\fastbusiness_mcp.exe
echo.
pause
