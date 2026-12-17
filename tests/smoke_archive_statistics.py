"""Reproducible browser smoke; starts/stops only synthetic local fixtures."""
import os
import argparse
from pathlib import Path
import socket
import subprocess
import sys
import time

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'outputs/fix-goal-20261108/smoke'


def port():
    with socket.socket() as sock:
        sock.bind(('127.0.0.1',0));return sock.getsockname()[1]


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--branding-only',action='store_true')
    parser.add_argument('--ui-followup-only',action='store_true')
    parser.add_argument('--ux-brief-only',action='store_true')
    parser.add_argument('--row-height-only',action='store_true')
    parser.add_argument('--icons-only',action='store_true')
    parser.add_argument('--output-dir',type=Path,default=OUT)
    args=parser.parse_args();output=args.output_dir
    output.mkdir(parents=True,exist_ok=True)
    env=dict(os.environ,PYTHONPATH=str(ROOT)+os.pathsep+str(ROOT/'tests'))
    standard=['--archive','--cards','--combined']
    scenarios=[
        ('browser_archive.py',[('UX_TEST_URL',standard)]),
        ('browser_statistics_ux.py',[('UX_TEST_URL',standard)]),
        ('browser_wrapped_audit.py',[('WRAPPED_PRO_URL',standard),('WRAPPED_FREE_URL',['--free'])]),
        ('browser_fix_goal.py',[('FIX_TEST_URL',standard+['--archive-pages'])]),
        ('browser_ui_regressions.py',[('UI_FIX_URL',['--archive','--cards','--rankings','--deep-data'])]),
        ('browser_branding.py',[('UX_TEST_URL',standard)]),
        ('browser_m3_fixes.py',[('UI_PRO_URL',standard),('UI_FREE_URL',['--free'])]),
        ('browser_ui_followup.py',[('UX_TEST_URL',standard)]),
        ('browser_pro_onboarding.py',[('UX_TEST_URL',standard)]),
        ('browser_import.py',[('UX_TEST_URL',standard)]),
        ('browser_row_height.py',[('UX_TEST_URL',standard)]),
        ('browser_icons.py',[('UX_TEST_URL',standard)]),
    ]
    if args.branding_only:scenarios=[s for s in scenarios if s[0]=='browser_branding.py']
    if args.icons_only:scenarios=[s for s in scenarios if s[0]=='browser_icons.py']
    if args.ui_followup_only:scenarios=[s for s in scenarios if s[0]=='browser_ui_followup.py']
    if args.ux_brief_only:scenarios=[s for s in scenarios if s[0] in ('browser_pro_onboarding.py','browser_import.py')]
    if args.row_height_only:scenarios=[s for s in scenarios if s[0]=='browser_row_height.py']
    for script,fixtures in scenarios:
        processes=[];logs=[];scenario_env=dict(env,BRAND_ARTIFACT_DIR=str(output/'browser'),SMOKE_ARTIFACT_DIR=str(output/'browser'))
        try:
            for name,options in fixtures:
                selected=port();log=(output/(script+'-'+name+'-server.log')).open('w',encoding='utf-8');logs.append(log)
                process=subprocess.Popen([sys.executable,'tests/browser_fixture.py','--port',str(selected),*options],
                    cwd=ROOT,env=env,stdout=log,stderr=subprocess.STDOUT,
                    creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
                processes.append(process)
                deadline=time.monotonic()+20
                while True:
                    if process.poll() is not None:raise RuntimeError('Synthetic fixture exited: '+name)
                    try:
                        with socket.create_connection(('127.0.0.1',selected),timeout=.1):break
                    except OSError:
                        if time.monotonic()>deadline:raise TimeoutError('Synthetic fixture startup: '+name)
                        time.sleep(.05)
                scenario_env[name]='http://127.0.0.1:'+str(selected)
            with (output/(script+'.log')).open('w',encoding='utf-8') as log:
                subprocess.run([sys.executable,'tests/'+script],cwd=ROOT,env=scenario_env,stdout=log,
                               stderr=subprocess.STDOUT,check=True,timeout=420 if script in ('browser_ui_regressions.py','browser_m3_fixes.py','browser_row_height.py') else 180)
            print(script+': passed',flush=True)
        finally:
            for process in processes:process.terminate()
            for process in processes:
                try:process.wait(timeout=10)
                except subprocess.TimeoutExpired:process.kill();process.wait()
            for log in logs:log.close()


if __name__=='__main__':main()
