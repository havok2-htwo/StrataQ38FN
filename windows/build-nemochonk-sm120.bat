@echo off
rem NemoChonk-Nano-95B-A7B engines (Strata v0.2.36.1, engine 0.1.88) for the RTX 5090, Windows, CUDA 12.8.
rem Tree: ..\Strata-236 = git worktree of Strata-228m at tag v0.2.36.1 (plus our windows\patches\nemochonk-*.diff, if any).
rem Standalone build of engine\src\nemochonk: ncx (the .strata pack runtime, shipped as strata-nemochonk.exe),
rem strata-nemochonk (PR #10138 GGUF engine, kept as strata-nemochonk-pr.exe) and the vision/cpu-expert tests.
rem Arch MUST be 120a: plain 120 silently turns off the Blackwell MXFP4 expert kernels ("[ncx] BW experts ... on").
setlocal
call "C:\Program Files\Microsoft Visual Studio\2022\Community\VC\Auxiliary\Build\vcvars64.bat" >nul || exit /b 1
set "TREE=%~dp0..\Strata-236"
rem pip CMake/Ninja from the 228m tree's .buildtools venv (VS 2022's CMake 3.25 is too old)
set "TOOLS=%~dp0..\Strata-228m\.buildtools\Scripts"
set "CMAKE=%TOOLS%\cmake.exe"
set "PATH=%TOOLS%;%PATH%"
set "CUDA=C:/Program Files/NVIDIA GPU Computing Toolkit/CUDA/v12.8"
set "SRC=%TREE%\engine\src\nemochonk"
set "BUILD=%TREE%\build-nemochonk-sm120"
if exist "%BUILD%\CMakeCache.txt" del "%BUILD%\CMakeCache.txt"
if exist "%BUILD%\CMakeFiles" rmdir /s /q "%BUILD%\CMakeFiles"
"%CMAKE%" -S "%SRC%" -B "%BUILD%" -G Ninja -DCMAKE_BUILD_TYPE=Release ^
  -DCMAKE_CUDA_COMPILER="%CUDA%/bin/nvcc.exe" -DCUDAToolkit_ROOT="%CUDA%" ^
  -DCMAKE_CUDA_ARCHITECTURES=120a || exit /b 2
"%CMAKE%" --build "%BUILD%" --target ncx strata-nemochonk ncx_vision_test ncx_cpu_expert_test ncx_convtier_test ncx_sample_test -j 16 || exit /b 3
copy /y "%BUILD%\ncx.exe" "%BUILD%\strata-nemochonk-ncx.exe" >nul
echo BUILD_DONE
