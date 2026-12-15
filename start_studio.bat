@echo off
chcp 65001 >nul
echo ========================================================
echo   🀄 雀神スタジオ (Janshin Studio) - Local Mahjong AI
echo   起動中: http://127.0.0.1:8000
echo ========================================================
start "" http://127.0.0.1:8000
python -m uvicorn app:app --host 127.0.0.1 --port 8000
pause

