@echo off
rem Qwen3.8-Flash-Next (flash_next) MIT Looped-Adapter (--loop-adapter, lokaler Schalter STRATA_FORCE_LOOP in cmake/strata_geometry.cmake).
rem Qwen4 engine (q4_lite) of merge-228-l6b for the RTX 5090 (sm_120), Windows, CUDA 12.8.
rem Tree: ..\Strata-228m = Niko1221/Strata v0.2.28 + linux\patches\v0.2.28-merge\v0.2.28..merge-228-l6b.diff
rem Flags = linux/build-228.sh (production) + (strata-228m2-q4lite), arch 120 instead of 86.
setlocal
call "C:\Program Files\Microsoft Visual Studio\2022\Community\VC\Auxiliary\Build\vcvars64.bat" >nul || exit /b 1
set "TREE=%~dp0..\Strata-228m"
rem VS 2022's bundled CMake 3.25 has no CUDA20 dialect for nvcc: pip CMake in the tree's .buildtools venv
rem (once: python -m venv ..\Strata-228m\.buildtools  and  .buildtools\Scripts\pip install cmake ninja)
set "CMAKE=%TREE%\.buildtools\Scripts\cmake.exe"
set "PATH=%TREE%\.buildtools\Scripts;%PATH%"
rem forward slashes: CMake reads backslashes in cache values as escapes
set "CUDA=C:/Program Files/NVIDIA GPU Computing Toolkit/CUDA/v12.8"
set "SRC=%TREE%\engine"
set "BUILD=%TREE%\build-flashnext-loop-sm120"
if exist "%BUILD%\CMakeCache.txt" del "%BUILD%\CMakeCache.txt"
if exist "%BUILD%\CMakeFiles" rmdir /s /q "%BUILD%\CMakeFiles"
"%CMAKE%" -S "%SRC%" -B "%BUILD%" -G Ninja -DCMAKE_BUILD_TYPE=Release ^
  -DSTRATA_ENABLE_CUDA=ON -DCMAKE_CUDA_COMPILER="%CUDA%/bin/nvcc.exe" -DCUDAToolkit_ROOT="%CUDA%" ^
  -DCMAKE_CUDA_ARCHITECTURES=120 -DSTRATA_NATIVE_EXPERTS=ON -DSTRATA_Q6K_EXPERTS=ON ^
  -DSTRATA_BUILD_TESTS=OFF -DSTRATA_FORCE_LOOP=ON || exit /b 2
"%CMAKE%" --build "%BUILD%" --target strata -j 12 || exit /b 3
echo BUILD_DONE
