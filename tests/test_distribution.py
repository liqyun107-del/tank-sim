"""Packaged scenarios, launch ownership, and installable resource regressions."""
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import zipfile

import numpy as np
import pytest

from tanksim.config import load_config
from tanksim.launcher import reserve_socket
from tanksim.sim.runner import Runner

ROOT=Path(__file__).resolve().parents[1]

@pytest.mark.parametrize('name',['p_minus','p_plus','transfer_mismatch','sparse_fine'])
def test_packaged_scenarios_are_valid_and_executable(name):
    config=load_config(ROOT/'tanksim'/'configs'/f'{name}.yaml')
    assert config['duration']==600
    assert [inp['kind'] for inp in config['inputs']]==['prbs','prbs']
    assert config['inputs'][0]['hold']!=config['inputs'][1]['hold']
    config['duration']=.2
    runner=Runner(config); ds=runner.run()
    assert ds['meta']['complete']
    assert np.isfinite(ds['data']['target_state']).all()
    if name=='p_plus':
        assert config['params']['k']==[3.14,3.29]
        assert ds['model']['phase_classification_for_C_ref']=='nonminimum_phase'
    if name=='transfer_mismatch':
        assert ds['meta']['coarse_domain']=='independent_source'
        assert ds['data']['source_state'].shape==(5,2)
        nominal=ds['model']['nominal_source']['params']; actual=ds['model']['actual_source']['params']
        np.testing.assert_allclose(actual['a'],np.array(nominal['a'])*1.1)
        np.testing.assert_allclose(actual['k'],np.array(nominal['k'])*.9)
    if name=='sparse_fine':
        assert config['fine_period']==5 and config['coarse_period']==1
        assert ds['model']['observability_rank']==2


def test_launcher_refuses_busy_port_without_contacting_service():
    listener=socket.socket()
    try:
        try:
            listener.bind(('127.0.0.1',8000)); listener.listen()
        except OSError:
            # An already running local server is also an occupied-port fixture.
            listener.close()
        with pytest.raises(RuntimeError,match='已被占用'):
            reserve_socket()
    finally:
        listener.close()


def test_wheel_contains_frontend_and_all_presets(tmp_path):
    env=os.environ.copy(); env['TMPDIR']=str(ROOT/'.tmp'); env['PIP_CACHE_DIR']=str(ROOT/'.cache'/'pip')
    build=subprocess.run([sys.executable,'-m','build','--no-isolation','--wheel','--outdir',str(tmp_path)],cwd=ROOT,env=env,capture_output=True,text=True,timeout=60)
    assert build.returncode==0,build.stdout+build.stderr
    wheel=next(tmp_path.glob('*.whl'))
    with zipfile.ZipFile(wheel) as archive:
        names=archive.namelist()
        for resource in ('web/index.html','web/app.js','web/style.css','configs/p_minus.yaml','configs/p_plus.yaml','configs/transfer_mismatch.yaml','configs/sparse_fine.yaml'):
            assert 'tanksim/'+resource in names
        assert 'tanksim/launcher.py' in names


def test_launch_script_is_executable_and_has_local_cache_policy():
    script=ROOT/'start.command'
    assert os.access(script,os.X_OK)
    contents=script.read_text()
    for expected in ('TMPDIR=', 'PIP_CACHE_DIR=', 'TANKSIM_TMPDIR=', 'requirements.lock', '--no-build-isolation --no-deps', '-m tanksim.launcher'):
        assert expected in contents


def test_double_click_script_smoke_from_another_working_directory(tmp_path):
    env=os.environ.copy()
    env.update(TANKSIM_NO_BROWSER='1',TANKSIM_SMOKE='1',TMPDIR=str(ROOT/'.tmp'),TANKSIM_TMPDIR=str(ROOT/'.tmp'),PIP_CACHE_DIR=str(ROOT/'.cache'/'pip'))
    result=subprocess.run([str(ROOT/'start.command')],cwd=tmp_path,env=env,capture_output=True,text=True,timeout=90)
    assert result.returncode==0,result.stdout+result.stderr
    assert '冒烟通过' in result.stdout
    # The child server has stopped, and its socket ownership was released.
    listener=reserve_socket()
    listener.close()
