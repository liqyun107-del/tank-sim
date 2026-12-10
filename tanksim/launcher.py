"""Own a local server process, open its browser, and clean up on exit."""
from __future__ import annotations

import json
import os
from pathlib import Path
import signal
import socket
import subprocess
import sys
import time
from urllib.error import URLError
from urllib.request import Request, urlopen
import webbrowser

URL = 'http://127.0.0.1:8000'


def request_json(path, payload=None):
    body=None if payload is None else json.dumps(payload).encode('utf-8')
    request=Request(URL+path,data=body,headers={'Content-Type':'application/json'} if body else {})
    with urlopen(request,timeout=3) as response:
        return json.load(response)


def reserve_socket():
    """Keep ownership across process startup: no port-check/startup race."""
    listener=socket.socket(socket.AF_INET,socket.SOCK_STREAM)
    listener.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1)
    try:
        listener.bind(('127.0.0.1',8000))
        listener.listen(128)
    except OSError:
        listener.close()
        raise RuntimeError('127.0.0.1:8000 已被占用；请停止占用程序后重试。不会连接或停止已有服务。') from None
    return listener


def smoke_check():
    with urlopen(URL+'/',timeout=3) as response:
        html=response.read().decode('utf-8')
        if response.status!=200 or '水箱' not in html:
            raise RuntimeError('首页冒烟检查失败')
    for path in ('/static/app.js','/static/style.css'):
        with urlopen(URL+path,timeout=3) as response:
            if response.status!=200 or not response.read():
                raise RuntimeError(f'静态资源冒烟检查失败：{path}')
    state=request_json('/api/state')
    stepped=request_json('/api/control',{'action':'step','run_id':state['run_id']})
    if stepped['t']<=state['t'] or len(stepped['latest']['target_state'])!=4:
        raise RuntimeError('仿真接口未返回有效推进数据')
    exported=request_json('/api/export?format=json&run_id='+state['run_id'])
    if exported['schema_version']!=2 or len(exported['data']['t'])<2:
        raise RuntimeError('导出接口冒烟检查失败')
    from websockets.sync.client import connect
    with connect(URL.replace('http://','ws://')+'/ws',open_timeout=3) as stream:
        frame=json.loads(stream.recv(timeout=3))
        if frame['run_id']!=state['run_id'] or len(frame['latest']['target_state'])!=4:
            raise RuntimeError('WebSocket 数据推送冒烟检查失败')
    print('冒烟通过：首页、静态资源、状态、仿真推进、JSON导出、WebSocket推送。',flush=True)


def main():
    process=None
    listener=None
    previous_handler=None
    try:
        project=Path(__file__).resolve().parents[1]
        temporary=Path(os.environ.get('TANKSIM_TMPDIR',project/'.tmp')).resolve()
        temporary.mkdir(parents=True,exist_ok=True)
        env=os.environ.copy()
        env.update(TMPDIR=str(temporary),TANKSIM_TMPDIR=str(temporary),PYTHONDONTWRITEBYTECODE='1')
        listener=reserve_socket()
        env['TANKSIM_LISTEN_FD']=str(listener.fileno())
        process=subprocess.Popen([sys.executable,'-m','tanksim.server'],env=env,pass_fds=(listener.fileno(),))
        listener.close(); listener=None
        def stop(signum,frame):
            raise KeyboardInterrupt
        previous_handler=signal.signal(signal.SIGTERM,stop)
        deadline=time.monotonic()+30
        while True:
            if process.poll() is not None:
                raise RuntimeError(f'本地服务启动失败（退出码 {process.returncode}）')
            try:
                health=request_json('/api/health')
                if health.get('app')=='tanksim':
                    break
            except (URLError,TimeoutError,OSError,json.JSONDecodeError):
                pass
            if time.monotonic()>=deadline:
                raise RuntimeError('等待本地服务就绪超过30秒')
            time.sleep(.1)
        print('水箱仿真已就绪：'+URL,flush=True)
        if os.environ.get('TANKSIM_SMOKE')=='1':
            smoke_check()
            return 0
        if os.environ.get('TANKSIM_NO_BROWSER')!='1':
            webbrowser.open(URL,new=2)
        return process.wait()
    except KeyboardInterrupt:
        print('\n正在停止本地服务……',flush=True)
        return 0
    except Exception as exc:
        print(f'启动失败：{exc}',file=sys.stderr,flush=True)
        return 1
    finally:
        if listener is not None:
            listener.close()
        if process is not None and process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill(); process.wait(timeout=5)
        if previous_handler is not None:
            signal.signal(signal.SIGTERM,previous_handler)


if __name__=='__main__':
    raise SystemExit(main())
