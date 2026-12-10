"""Run isolated UI configuration logic; no claim of browser rendering coverage."""
import json
from pathlib import Path
import shutil
import subprocess
import pytest
from tanksim.config import load_config, resolve_config

ROOT=Path(__file__).resolve().parents[1]

def test_frontend_preserves_unedited_channel_settings_and_active_config():
    node=shutil.which('node')
    if node is None:
        pytest.skip('Node is optional and only used for isolated frontend control tests')
    fixtures=[load_config(p) for p in sorted((ROOT/'tanksim/configs').glob('*.yaml'))]
    fixtures.append(resolve_config())  # Opening the default page must preserve both PRBS channels.
    fixtures.append(resolve_config({'inputs':[{'kind':'sine','bias':3,'amplitude':.2,'period':10,'phase':0}]*2}))
    result=subprocess.run([node,'tests/frontend_config.cjs'],input=json.dumps(fixtures),text=True,capture_output=True,cwd=ROOT,timeout=10)
    assert result.returncode==0,result.stdout+result.stderr
