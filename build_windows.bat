@echo off
rem 윈도우 실행 파일 빌드: dist\칼바람증강Addon\칼바람증강Addon.exe
rem 필요: Python 3.12 (python.org 설치본, 설치 시 "Add python.exe to PATH" 체크)
rem 화면 엔진: Microsoft Edge WebView2 (윈도우 10/11 대부분 기본 설치)
chcp 65001 > nul
cd /d "%~dp0"
if not exist .venv python -m venv .venv
if errorlevel 1 exit /b 1
.venv\Scripts\pip install -q -r requirements-build.txt
if errorlevel 1 exit /b 1
if not exist web\data.json .venv\Scripts\python build_data.py
if errorlevel 1 exit /b 1
rem 담기 전에: 배포 데이터가 지금 rules.json 으로 만들어진 것인지 본다.
rem build_data.py 가 중간에 죽어도 옛 web/data.json 이 남아 있으면 그대로 담겨
rem '규칙은 고쳤는데 프로그램에는 안 들어간' EXE 가 나간다 (2026-12-05 v0.1.96 P5)
.venv\Scripts\python tools\data_check.py
if errorlevel 1 (
  echo.
  echo 빌드를 멈췄어요: 배포 데이터가 지금 규칙과 안 맞아요. python build_data.py 를 돌린 뒤 다시 하세요.
  pause
  exit /b 1
)
.venv\Scripts\pyinstaller --noconfirm --windowed --name 칼바람증강Addon ^
  --add-data "web;web" --add-data "rules.json;." ^
  --hidden-import build_data --hidden-import champion_data --hidden-import lol_calc --hidden-import lcu --hidden-import patch_check --hidden-import overlay --hidden-import augocr --collect-all winrt --hidden-import hudicons --hidden-import gamelog --hidden-import xxhash ^
  desktop.py
rem 안 쓰는 화면 엔진 데이터를 지우고 아이콘은 zip 한 파일로 (버전 폴더 파일 수를 줄인다)
if errorlevel 1 exit /b 1
.venv\Scripts\python tools\slim_bundle.py dist\칼바람증강Addon
echo 완료: dist\칼바람증강Addon\칼바람증강Addon.exe
pause
