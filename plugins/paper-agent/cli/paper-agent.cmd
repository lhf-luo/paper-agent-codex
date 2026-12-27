@echo off
rem Paper Agent Codex plugin launcher
python -I -B -X utf8 "%~dp0paper_agent.py" %*
exit /b %errorlevel%
