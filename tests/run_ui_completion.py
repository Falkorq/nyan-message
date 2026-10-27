"""Own fresh synthetic fixtures on unused ports; clean process trees on Windows.

python tests/run_ui_completion.py [--targeted-only] [--preferences] [--freemium]
Never imports app.py, reads .env, opens the working DB, or contacts Telegram.
"""
import argparse
import os
from pathlib import Path
import socket
import subprocess
import sys
import time
import urllib.request

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'outputs'/'journey-improvements-2026-10-27'


def available_port():
    with socket.socket() as sock:
        sock.bind(('127.0.0.1',0));return sock.getsockname()[1]


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--targeted-only',action='store_true')
    parser.add_argument('--preferences',action='store_true')
    parser.add_argument('--freemium',action='store_true')
    args=parser.parse_args()
    OUT.mkdir(parents=True,exist_ok=True)
    env={**os.environ,'PYTHONUTF8':'1','BOT_USERNAME':'SyntheticNyanBot','PYTHONPATH':str(ROOT)+os.pathsep+str(ROOT/'tests')}
    if args.targeted_only:env['UI_TARGETED_ONLY']='1'
    else:env.pop('UI_TARGETED_ONLY',None)
    processes=[];logs=[]
    flags=subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0
    try:
        for plan,options in [('PRO',['--deep-data','--combined']),('FREE',['--free'])]:
            port=available_port();url=f'http://127.0.0.1:{port}'
            log=(OUT/f'fixture-{plan.lower()}.log').open('w',encoding='utf-8');logs.append(log)
            process=subprocess.Popen([sys.executable,'tests/browser_fixture.py','--port',str(port),*options],
                cwd=ROOT,env=env,stdout=log,stderr=log,creationflags=flags)
            processes.append(process);env[f'UI_{plan}_URL']=url
            deadline=time.monotonic()+20
            while True:
                if process.poll() is not None:raise RuntimeError(f'Synthetic {plan} fixture failed; see {log.name}')
                try:
                    with urllib.request.urlopen(url,timeout=1) as response:
                        if response.status==200:break
                except OSError:
                    if time.monotonic()>deadline:raise RuntimeError('Synthetic fixture startup timed out')
                    time.sleep(.1)
        subprocess.run([sys.executable,'tests/browser_ui_completion.py'],cwd=ROOT,env=env,check=True)
        subprocess.run([sys.executable,'tests/browser_journey.py'],cwd=ROOT,env=env,check=True)
        if args.preferences:
            subprocess.run([sys.executable,'tests/browser_preferences.py'],cwd=ROOT,env={**env,'UX_TEST_URL':env['UI_PRO_URL']},check=True)
        if args.freemium:
            subprocess.run([sys.executable,'tests/browser_freemium.py'],cwd=ROOT,env={**env,'UX_TEST_URL':env['UI_FREE_URL']},check=True)
    finally:
        for process in reversed(processes):
            if process.poll() is None:
                if os.name=='nt':
                    subprocess.run(['taskkill','/PID',str(process.pid),'/T','/F'],stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,creationflags=flags)
                else:process.terminate()
                try:process.wait(timeout=5)
                except subprocess.TimeoutExpired:process.kill();process.wait()
        for log in logs:log.close()


if __name__=='__main__':main()
