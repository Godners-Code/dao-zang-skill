@echo off
rem =====================================================================
rem  dao-zang skill 便携启动器 (Windows)
rem  道藏知识库离线检索与原文提取 — 任意目录直接调用, 自动定位 Python 与工作区
rem
rem  用法:
rem    daozang.cmd query   "问题" [topN] [--source 关键词] [--engine auto|text|semantic] [--original] [--context N]
rem    daozang.cmd extract <文件名关键词> <块序号> [--context N] [--list]
rem    daozang.cmd check   [--selftest]
rem    daozang.cmd model   [--dir 目录] [--base-url 镜像] [--quantized]
rem    daozang.cmd help
rem
rem  环境变量:
rem    DAOZANG_PYTHON     python.exe 完整路径 (默认: py -3, 再退 python)
rem    DAOZANG_WORKSPACE  道藏工作区 (默认: 从当前目录或本 skill 目录向上找)
rem
rem  注意: query/extract 后的附加参数最多 8 个 (含引号参数计 1 个)。
rem =====================================================================
setlocal EnableExtensions
chcp 65001 >nul

set "SKILL_DIR=%~dp0"

rem ---- 定位 Python: DAOZANG_PYTHON > py -3 > python ----
set "PYEXE="
if defined DAOZANG_PYTHON set "PYEXE=%DAOZANG_PYTHON%"
if not defined PYEXE ( where py >nul 2>nul && set "PYEXE=py -3" )
if not defined PYEXE ( where python >nul 2>nul && set "PYEXE=python" )
if not defined PYEXE (
    echo [dao-zang] ERROR: Python not found.
    echo [dao-zang] Install Python 3.10+ and add it to PATH, or set DAOZANG_PYTHON.
    exit /b 2
)

set "CMD=%~1"
if not defined CMD goto usage
if /i "%CMD%"=="query"   set "SCRIPT=query_daozang.py"     & goto run
if /i "%CMD%"=="q"       set "SCRIPT=query_daozang.py"     & goto run
if /i "%CMD%"=="extract" set "SCRIPT=extract_original.py"  & goto run
if /i "%CMD%"=="e"       set "SCRIPT=extract_original.py"  & goto run
if /i "%CMD%"=="check"   set "SCRIPT=check_env.py"         & goto run
if /i "%CMD%"=="c"       set "SCRIPT=check_env.py"         & goto run
if /i "%CMD%"=="model"   set "SCRIPT=setup_local_model.py" & goto run
if /i "%CMD%"=="m"       set "SCRIPT=setup_local_model.py" & goto run
if /i "%CMD%"=="help"    goto usage
if /i "%CMD%"=="/?"      goto usage
echo [dao-zang] Unknown command: %CMD%
goto usage

:run
rem 经 call 转一层, %* 即等于 %2..%9, 引号与中文均原样传递
call :runpy %2 %3 %4 %5 %6 %7 %8 %9
exit /b %ERRORLEVEL%

:runpy
if defined DAOZANG_PYTHON (
    "%DAOZANG_PYTHON%" "%SKILL_DIR%%SCRIPT%" %*
) else (
    %PYEXE% "%SKILL_DIR%%SCRIPT%" %*
)
exit /b %ERRORLEVEL%

:usage
echo [dao-zang] dao-zang skill launcher - 道藏知识库离线检索与原文提取
echo.
echo Usage:
echo   daozang.cmd query   "question" [topN] [--source kw] [--engine auto^|text^|semantic] [--original] [--context N]
echo   daozang.cmd extract ^<file-kw^> ^<chunk-index^> [--context N] [--list]
echo   daozang.cmd check   [--selftest]
echo   daozang.cmd model   [--dir dir] [--base-url mirror] [--quantized]
echo   daozang.cmd help
echo.
echo Examples:
echo   daozang.cmd query "周天火候" 5
echo   daozang.cmd query "天地悉皆归" 3 --source 清静妙经
echo   daozang.cmd query "内丹修炼" 3 --original
echo   daozang.cmd extract 清静经 --list
echo   daozang.cmd check --selftest
echo.
echo Env:
echo   DAOZANG_PYTHON     python.exe full path (default: py -3 / python)
echo   DAOZANG_WORKSPACE  workspace dir (default: auto-detect upward)
exit /b 0
