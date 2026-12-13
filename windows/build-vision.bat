@echo off
rem Own-tower strata-vision (0.2.25+) for Qwen4's mmproj (docs/QWEN4_35B.md section 10): CPU reader, MSVC + Ninja.
setlocal
call "C:\Program Files\Microsoft Visual Studio\2022\Community\VC\Auxiliary\Build\vcvars64.bat" >nul || exit /b 1
set "TREE=%~dp0..\Strata-228m"
set "CMAKE=%TREE%\.buildtools\Scripts\cmake.exe"
set "PATH=%TREE%\.buildtools\Scripts;%PATH%"
"%CMAKE%" -S "%TREE%\terminal\tools\vision" -B "%TREE%\build-vision" -G Ninja -DCMAKE_BUILD_TYPE=Release -DSTRATA_PORTABLE=OFF || exit /b 2
"%CMAKE%" --build "%TREE%\build-vision" --target strata-vision -j 12 || exit /b 3
echo BUILD_DONE
