@echo off
chcp 65001 >nul
title Arabic Voice Studio - stop online
echo إيقاف لينك Funnel...
tailscale funnel reset
echo.
echo اللينك اتقفل. الأداة المحلية لو شغالة هتفضل شغالة على http://127.0.0.1:7860
pause
