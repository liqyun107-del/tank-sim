from copy import deepcopy
import json
import numpy as np
import pytest
from tanksim.config import resolve_config, load_config
from tanksim.sim.excitation import Excitation
from tanksim.sim.noise import RandomStreams

@pytest.mark.parametrize('patch',[
    {'dt':0}, {'fine_period':.13}, {'coarse_phase':5}, {'duration':float('nan')},
    {'initial':[21,1,1,1]}, {'params':{'A':[0,32,28,32]}},
    {'params':{'gamma':[1.1,.5]}}, {'process':{'target_sigma':[-1]*4}},
    {'source':{'enabled':True},'mapping':'row_sum'},
    {'inputs':[{'kind':'prbs','bias':.1,'amplitude':1},{'kind':'constant','bias':3}]},
    {'observation':{'channels':[0,0]}}, {'observation':{'dropout':1.1}},
    {'seed':-1},{'duration':100001,'dt':.05}, {'nonsense':2},
])
def test_reject_invalid(patch):
    with pytest.raises((ValueError,TypeError)): resolve_config(patch)

def test_csv_embedded_and_portable(tmp_path):
    path=tmp_path/'pump.csv'; path.write_text('t,v1,v2\n0,1,2\n0.17,3,4\n1,2,2\n')
    cfg=tmp_path/'test.yaml'
    cfg.write_text('duration: 1\ninputs:\n - {kind: csv, path: pump.csv}\n - {kind: csv, path: pump.csv}\n')
    c=load_config(cfg); path.unlink()
    assert 'path' not in c['inputs'][0]
    assert len(c['inputs'][0]['sha256'])==64
    restored=resolve_config(json.loads(json.dumps(c)))
    e=Excitation(restored['inputs'],1,RandomStreams(1,1))
    np.testing.assert_equal(e.value(.16),[1,2]); np.testing.assert_equal(e.value(.17),[3,4])
    assert .17 in e.boundaries

@pytest.mark.parametrize('rows',[[[.1,1,1],[1,2,2]],[[0,1,1],[0,2,2]],[[0,1,1],[.5,2,2]],[[0,-1,1],[1,2,2]]])
def test_bad_csv(rows):
    with pytest.raises(ValueError): resolve_config({'duration':1,'inputs':[{'kind':'csv','rows':rows}]*2})

def test_prbs_two_independent_inputs_and_fixed_seed():
    c=resolve_config({'duration':10,'inputs':[{'kind':'prbs','bias':3,'amplitude':.2,'hold':.25}]*2})
    a=Excitation(c['inputs'],10,RandomStreams(42,0)); b=Excitation(c['inputs'],10,RandomStreams(42,0))
    x=np.array([a.value(t) for t in np.arange(0,10,.25)])
    np.testing.assert_equal(x,np.array([b.value(t) for t in np.arange(0,10,.25)]))
    assert not np.array_equal(x[:,0],x[:,1])
