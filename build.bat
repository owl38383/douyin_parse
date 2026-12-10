@echo off
setlocal

".venv\Scripts\pyside6-deploy.exe" -c pysidedeploy.spec -f
if errorlevel 1 exit /b %errorlevel%

if not exist "Yingsu.exe" (
    echo 打包失败：未找到 Yingsu.exe
    exit /b 1
)

if not exist "dist" mkdir "dist"
copy /y "Yingsu.exe" "dist\yingsu.exe" >nul
echo 打包完成：dist\yingsu.exe
