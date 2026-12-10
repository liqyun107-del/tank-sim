"""Exercise a running local server and compare every exported array with core replay."""
import io
import json
from pathlib import Path
import sys
import time
import zipfile
import httpx
import numpy as np
from websockets.sync.client import connect
from tanksim.io.export import load_dataset
from tanksim.sim.runner import Runner

base=sys.argv[1] if len(sys.argv)>1 else 'http://127.0.0.1:8000'
output=Path(__file__).resolve().parents[1]/'artifacts'/'smoke'
output.mkdir(parents=True,exist_ok=True)
report={}
with httpx.Client(base_url=base,timeout=20) as client:
    for path in ('/api/health','/','/static/app.js','/static/style.css','/api/config','/api/model','/api/presets'):
        result=client.get(path);result.raise_for_status();report[path]={'status':result.status_code,'bytes':len(result.content)}
    assert '水箱实验室' in client.get('/').text
    assert client.get('/api/health').json()['app']=='tanksim'
    current=client.get('/api/state').json()
    c={'duration':.35,'dt':.05,'fine_period':.1,'coarse_period':.05,
       'source':{'enabled':True,'mismatch':{'a':.1}},
       'inputs':[{'kind':'prbs','bias':3,'amplitude':.2,'hold':.1},{'kind':'prbs','bias':3,'amplitude':.1,'hold':.15}],
       'process':{'mode':'diffusion','target_sigma':[.01]*4,'source_sigma':[.01]*2}}
    result=client.post('/api/reset',json={'config':c,'run_id':current['run_id']});result.raise_for_status();state=result.json();rid=state['run_id']
    assert client.post('/api/control',json={'run_id':current['run_id'],'action':'run'}).status_code==409
    response=client.post('/api/event',json={'run_id':rid,'set':{'gamma':[.65,.55]}});response.raise_for_status()
    with connect(base.replace('http','ws',1)+'/ws?window=0&limit=4',origin=base,open_timeout=5) as ws:
        initial=json.loads(ws.recv(timeout=5));assert initial['run_id']==rid
        response=client.post('/api/control',json={'run_id':rid,'action':'step'});response.raise_for_status();assert response.json()['t']==.05
        client.post('/api/control',json={'run_id':rid,'action':'speed','speed':200}).raise_for_status()
        client.post('/api/control',json={'run_id':rid,'action':'run'}).raise_for_status()
        start=time.monotonic()
        while time.monotonic()-start<5:
            state=json.loads(ws.recv(timeout=5))
            if state['status']=='completed':break
        assert state['status']=='completed'
        assert len(state['tail']['t'])<=4
        report['websocket']={'status':'passed','final_t':state['t'],'records':state['total_records'],'bounded_points':len(state['tail']['t'])}
    # Disconnect doesn't alter or discard stored research data.
    assert client.get('/api/state').json()['total_records']==8
    replay=Runner(client.get('/api/config').json()).run()
    assert client.get('/api/model').json()['target']['params']['gamma']==[.65,.55]
    for fmt in ('json','npz','mat','csv'):
        response=client.get('/api/export',params={'format':fmt,'run_id':rid});response.raise_for_status()
        if fmt=='csv':
            with zipfile.ZipFile(io.BytesIO(response.content)) as z:
                assert set(z.namelist())=={'data.csv','data.meta.json'}
                for name in z.namelist():(output/name).write_bytes(z.read(name))
            path=output/'data.csv'
        else:
            path=output/f'data.{fmt}';path.write_bytes(response.content)
        restored=load_dataset(path)
        for key,value in replay['data'].items():np.testing.assert_array_equal(restored['data'][key],value,err_msg=f'{fmt}: {key}')
        report['export_'+fmt]={'status':'passed','bytes':len(response.content),'arrays':len(replay['data'])}
    assert client.post('/api/control',json={'run_id':rid,'action':'pause'},headers={'Origin':'https://example.com'}).status_code==403
    report['foreign_origin']='rejected'
report['visual_browser']='not tested: browser access host unavailable; native Chrome tool not authorized'
(output/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2))
print(json.dumps(report,ensure_ascii=False,indent=2))
