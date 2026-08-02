#!/usr/bin/env python3
"""
start_all.py - Opens each service in a separate VS Code terminal tab
Run from VS Code terminal: python start_all.py
"""

import subprocess
import time
import os

LMS_DIR = os.path.dirname(os.path.abspath(__file__))

services = [
    ("BookService-8001",     "python book_service.py 8001"),
    ("BookService-8002",     "python book_service.py 8002"),
    ("UserService",          "python user_service.py"),
    ("BorrowService",        "python borrow_service.py"),
    ("NotificationService",  "python notification_service.py"),
    ("HeartbeatMonitor",     "python heartbeat_monitor.py"),
    ("LoadBalancer",         "python load_balancer.py"),
    ("Gateway",              "python gateway.py"),
]

print("=" * 55)
print("  LMS - Starting All Services")
print("  Each service opens in a separate VS Code terminal")
print("=" * 55)

for name, cmd in services:
    # This opens a new VS Code terminal tab for each service
    vscode_cmd = f'code --reuse-window .'
    
    # Send command to VS Code to create new terminal with the service
    ps_cmd = (
        f'$terminal = $host.UI.RawUI; '
        f'code --reuse-window .'
    )
    
    # Use VS Code's workbench action to create named terminal
    script = f"""
import subprocess, os
subprocess.Popen(
    ['code', '--reuse-window', '.'],
    cwd=r'{LMS_DIR}'
)
"""
    
    # Simplest reliable way - use Windows Terminal if available, else cmd
    try:
        # Try Windows Terminal first (wt)
        subprocess.Popen(
            f'wt -w 0 new-tab --title "{name}" cmd /k "cd /d {LMS_DIR} && {cmd}"',
            shell=True
        )
        print(f"  ✅ {name} → Windows Terminal tab")
    except:
        # Fallback to regular cmd window
        subprocess.Popen(
            f'start "{name}" cmd /k "cd /d {LMS_DIR} && {cmd}"',
            shell=True
        )
        print(f"  ✅ {name} → CMD window")
    
    time.sleep(0.8)

print("\n  ✅ All services launched!")
print("\n  💡 Demo Tips:")
print("     • Kill BookService-8001 tab → LoadBalancer auto-routes to 8002")
print("     • Kill BookService-8002 tab → Circuit breaker opens")
print("     • Both killed → graceful error shown in frontend")
print("=" * 55)