@echo off
chcp 65001 >nul
title Arabic Voice Studio - Online (Tailscale Funnel)
echo.
echo ============================================
echo   استوديو الصوت العربي - نسخة أونلاين
echo ============================================
echo.
echo 1) تشغيل الأداة على الجهاز...
start "" /min cmd /c "python app.py"
timeout /t 10 >nul
echo 2) فتح لينك أونلاين عن طريق Tailscale Funnel...
echo    (أول مرة بس: هيطلعلك لينك، افتحه واضغط الموافقة)
echo.
tailscale funnel --bg 7860
echo.
echo ============================================
echo   اللينك بتاعك:
tailscale funnel status
echo ============================================
echo.
echo ابعت اللينك ده لأي حد يشتغل معاك. مفيش باسورد.
echo لازم الجهاز يفضل شغال ومش نايم طول ما حد بيستخدمه.
echo لإيقاف اللينك: stop_online.bat
echo.
pause
