@echo off
setlocal
rem 定位 shim.cfg：优先用脚本自身目录；但 npm 生成的 .bin\*.cmd 会在 endLocal 后
rem 以裸名调用 node，此时 %%~dp0 会退化为当前工作目录，故回退为扫描 PATH 查找。
rem 不用写死路径：bat/shim.cfg 编码跟随系统 ANSI 代码页（见 app/shim.py），
rem 在 chcp 与文件编码不一致的终端里中文路径可能被解码成 ?。
set "C=%%~dp0shim.cfg"
if not exist "%%C%%" set "C="
if not defined C for %%%%d in ("%%PATH:;=";"%%") do if not defined C if exist "%%%%~d\shim.cfg" set "C=%%%%~d\shim.cfg"
if not exist "%%C%%" echo DevBox: 未找到 shim.cfg，请重新在面板中切换版本。& exit /b 1
for /f "tokens=2 delims==" %%%%a in ('findstr /b /i "%(tool)s_bin=" "%%C%%"') do set T=%%%%a
if not defined T echo DevBox: %(tool)s 未选择版本，请先在面板中切换。& exit /b 1
set T=%%T:"=%%
rem 同步当前选中的 JDK 到 JAVA_HOME，使 mvn 等依赖 JAVA_HOME 的子进程使用同一版本
for /f "tokens=2 delims==" %%%%a in ('findstr /b /i "java_home=" "%%C%%"') do set JH=%%%%a
if defined JH set JH=%%JH:"=%%
if defined JH set "JAVA_HOME=%%JH%%"
if defined JH set "PATH=%%JH%%\bin;%%PATH%%"
if not exist "%%T%%\%(exe)s" echo DevBox: 目标不存在 %%T%%\%(exe)s & exit /b 2
"%%T%%\%(exe)s" %%*
