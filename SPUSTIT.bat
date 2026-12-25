@echo off
setlocal
cd /d "%~dp0"
if exist venv\hotovo4.txt goto run
set PY=
py -3.13 -c "" >nul 2>nul && set PY=py -3.13
if not defined PY py -3.12 -c "" >nul 2>nul && set PY=py -3.12
if not defined PY py -3.14 -c "" >nul 2>nul && set PY=py -3.14
if defined PY goto install
echo Doinstaluji Python 3.13 z python.org, tvoje soucasna verze zustane...
py install -y 3.13
py -3.13 -c "" >nul 2>nul && set PY=py -3.13
if not defined PY goto nopython
:install
echo Prvni spusteni: stahuji potrebne casti, muze to trvat nekolik minut...
%PY% -m venv venv --clear
if errorlevel 1 goto fail
venv\Scripts\python -m pip install -r requirements.txt
if errorlevel 1 goto fail
echo Stahuji AI modely, asi 450 MB...
venv\Scripts\python ai.py
if errorlevel 1 goto fail
echo ok> venv\hotovo4.txt
:run
start "" venv\Scripts\pythonw nahravac.pyw
exit /b 0
:nopython
echo Chybi Python 3.13. Verze 3.15 zatim nestaci, chybi pro ni knihovny.
echo Nepodarilo se ho doinstalovat. Stahni ho z https://www.python.org/downloads/ a spust me znovu.
echo Tvoje soucasna verze Pythonu muze zustat.
pause
exit /b 1
:fail
echo.
echo Instalace se nepovedla. Posli mi text chyby vyse.
pause
exit /b 1
