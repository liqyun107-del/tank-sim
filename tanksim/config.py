"""Configuration normalization. Resolved configs are self-contained replay inputs."""
from copy import deepcopy
from pathlib import Path
import csv
import hashlib
import json
import math
import numpy as np
import yaml
from tanksim.models.params import preset, FourParams


def merge(base, update):
    result = deepcopy(base)
    for key, value in update.items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = merge(result[key], value)
        else:
            result[key] = deepcopy(value)
    return result


def default_config(preset_name='p_minus'):
    if preset_name not in ('p_minus', 'p_plus'):
        raise ValueError('未知工况')
    u = 3.15 if preset_name == 'p_plus' else 3.0
    return dict(schema_version=2, preset=preset_name, params=preset(preset_name).to_dict(),
        duration=60.0, dt=.05, fine_period=1.0, coarse_period=5.0,
        fine_phase=0.0, coarse_phase=0.0, warmup=0.0, seed=42, trial_id=0,
        initial='steady', mapping='column_volume', max_ticks=100000,
        source=dict(enabled=False, initial='steady', mismatch={}),
        # Distinct channel streams and hold times excite both pumps from the
        # nominal equilibrium; keep P− aligned with the packaged PRBS preset.
        inputs=[dict(kind='prbs', bias=u, amplitude=.25, hold=10.0),
                dict(kind='prbs', bias=u, amplitude=.20, hold=13.0)],
        events=[], process=dict(mode='off', target_sigma=[0.0]*4, source_sigma=[0.0]*2),
        observation=dict(channels=[0,1], fine_sigma=[.03]*4, coarse_sigma=[.03]*2,
            dropout=0.0, outlier_probability=0.0, outlier_amplitude=0.0, quantum=0.0))


def finite(value, name, lower=None, upper=None):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ValueError(f'{name} 必须是有限数值')
    if lower is not None and value < lower or upper is not None and value > upper:
        raise ValueError(f'{name} 超出合法范围 [{lower}, {upper}]')
    return value


def vector(value, size, name, lower=0):
    a = np.asarray(value, dtype=float)
    if a.shape != (size,) or not np.isfinite(a).all() or (a < lower).any():
        raise ValueError(f'{name} 需要 {size} 个 ≥{lower} 的有限数值')
    return a.tolist()


def resolve_config(raw=None):
    raw = {} if raw is None else deepcopy(raw)
    if not isinstance(raw, dict):
        raise ValueError('配置必须为 JSON/YAML 对象')
    base = default_config(raw.get('preset', 'p_minus'))
    unknown = set(raw)-set(base)
    if unknown:
        raise ValueError(f'未知配置字段: {sorted(unknown)}')
    c = merge(base, raw)
    for key in ('params', 'source', 'process', 'observation'):
        if not isinstance(c[key], dict):
            raise ValueError(f'{key} 必须为对象')
    if not isinstance(c['source'].get('mismatch'), dict):
        raise ValueError('source.mismatch 必须为对象')
    if not isinstance(c['inputs'], list) or any(not isinstance(i, dict) for i in c['inputs']):
        raise ValueError('inputs 必须为两个输入配置对象组成的列表')
    if not isinstance(c['events'], list) or any(not isinstance(e, dict) for e in c['events']):
        raise ValueError('events 必须为事件对象列表')
    if c['schema_version'] != 2:
        raise ValueError('仅支持配置版本2')
    for section in ('source', 'process', 'observation'):
        if set(c[section])-set(base[section]):
            raise ValueError(f'{section} 含未知字段')
    p = FourParams.from_dict(c['params']); p.validate(); c['params'] = p.to_dict()
    finite(c['dt'], 'dt', 1e-5, .1)
    finite(c['duration'], 'duration', 0, 1e7)
    finite(c['warmup'], 'warmup', 0, c['duration'])
    for key in ('seed', 'trial_id', 'max_ticks'):
        if isinstance(c[key], bool) or not isinstance(c[key], int) or c[key] < 0:
            raise ValueError(f'{key} 必须为非负整数')
    if not 1 <= c['max_ticks'] <= 100000:
        raise ValueError('max_ticks 必须在1至100000之间')
    if math.ceil(c['duration']/c['dt']-1e-10) > c['max_ticks']:
        raise ValueError('运行超过 max_ticks 内存上限')
    for prefix in ('fine', 'coarse'):
        period, phase = c[prefix+'_period'], c[prefix+'_phase']
        finite(period, prefix+'_period', c['dt']); finite(phase, prefix+'_phase', 0)
        if phase >= period:
            raise ValueError('采样相位必须小于周期')
        for value in (period, phase):
            if abs(value/c['dt']-round(value/c['dt'])) > 1e-8:
                raise ValueError('观测周期和相位必须为 dt 整数倍')
    if c['mapping'] not in ('column_volume','column_sum','column_mean','row_sum'):
        raise ValueError('未知映射')
    if not isinstance(c['source']['enabled'], bool):
        raise ValueError('source.enabled 必须为布尔值')
    if c['source']['enabled'] and c['mapping'] != 'column_volume':
        raise ValueError('独立粗模型仅支持 column_volume')
    for key, val in c['source']['mismatch'].items():
        if key not in ('A','a','k','gamma'):
            raise ValueError('失配参数仅支持 A,a,k,gamma')
        a = np.asarray(val, dtype=float)
        if a.shape not in ((), (2,)) or not np.isfinite(a).all():
            raise ValueError('失配须为有限相对比例（标量或两通道）')
    for initial, size, upper in ((c['initial'],4,np.asarray(p.h_max)), (c['source']['initial'],2, np.array([max(p.h_max[0],p.h_max[2]),max(p.h_max[1],p.h_max[3])]))):
        if isinstance(initial, str):
            if initial not in ('zero','steady'):
                raise ValueError('初值模式须为 zero 或 steady')
        elif (np.asarray(vector(initial,size,'initial')) > upper).any():
            raise ValueError('初值超出箱高')
    obs = c['observation']
    channels = obs['channels']
    if not isinstance(channels,list) or any(type(i) is not int or i not in range(4) for i in channels) or len(set(channels))!=len(channels):
        raise ValueError('channels 须为无重复的0至3通道列表')
    for key,n in (('fine_sigma',4),('coarse_sigma',2)):
        obs[key] = vector(obs[key],n,key)
    for key in ('dropout','outlier_probability'):
        finite(obs[key],key,0,1)
    for key in ('outlier_amplitude','quantum'):
        finite(obs[key],key,0)
    if c['process']['mode'] not in ('off','discrete','diffusion'):
        raise ValueError('未知过程模式')
    for key,n in (('target_sigma',4),('source_sigma',2)):
        c['process'][key] = vector(c['process'][key],n,key)
    if len(c['inputs']) != 2:
        raise ValueError('必须配置两路输入')
    for inp in c['inputs']:
        kind = inp.get('kind')
        if kind not in ('constant','steps','prbs','sine','csv'):
            raise ValueError('未知输入类型')
        keys={'constant':{'kind','bias'},'steps':{'kind','points'},
              'prbs':{'kind','bias','amplitude','hold'},'sine':{'kind','bias','amplitude','period','phase'},
              'csv':{'kind','rows','path','sha256'}}[kind]
        if set(inp)-keys:
            raise ValueError(f'{kind} 输入含未知字段: {sorted(set(inp)-keys)}')
        if kind in ('constant','prbs','sine') and 'bias' not in inp:
            raise ValueError(f'{kind} 输入需要 bias')
        if kind in ('prbs','sine'):
            inp.setdefault('amplitude',0.0)
        if kind=='prbs': inp.setdefault('hold',1.0)
        if kind=='sine':
            inp.setdefault('period',10.0); inp.setdefault('phase',0.0)
        if kind == 'csv':
            rows = inp.get('rows')
            if rows is None and 'path' in inp:
                with Path(inp['path']).open(newline='') as f:
                    rd = csv.DictReader(f)
                    if rd.fieldnames != ['t','v1','v2']:
                        raise ValueError('CSV列必须为 t,v1,v2')
                    rows = [[float(r[k]) for k in rd.fieldnames] for r in rd]
            arr = np.asarray(rows,dtype=float)
            if arr.ndim!=2 or arr.shape[1]!=3 or len(arr)<1 or not np.isfinite(arr).all():
                raise ValueError('CSV 内容无效')
            if arr[0,0]!=0 or np.any(np.diff(arr[:,0])<=0) or arr[-1,0]<c['duration']:
                raise ValueError('CSV时间需从0严格递增并覆盖duration')
            if np.any(arr[:,1:]<0) or np.any(arr[:,1:]>p.v_max):
                raise ValueError('CSV电压越界')
            inp['rows']=arr.tolist(); inp.pop('path',None)
            inp['sha256']=hashlib.sha256(json.dumps(inp['rows'],separators=(',',':')).encode()).hexdigest()
        elif kind == 'steps':
            points = np.asarray(inp.get('points'),dtype=float)
            if points.ndim!=2 or points.shape[1]!=2 or len(points)<1 or not np.isfinite(points).all() or points[0,0]!=0 or np.any(np.diff(points[:,0])<=0):
                raise ValueError('阶跃 points 须从0严格递增，格式[[t,value],...]')
            if np.any(points[:,1]<0) or np.any(points[:,1]>p.v_max):
                raise ValueError('阶跃电压越界')
        else:
            bias=finite(inp.get('bias',0),'bias',0,p.v_max)
            amp=finite(inp.get('amplitude',0),'amplitude',0)
            if kind!='constant' and (bias-amp<0 or bias+amp>p.v_max):
                raise ValueError('激励幅值导致电压越界')
            if kind=='prbs':
                finite(inp.get('hold',1),'hold',1e-4)
                if c['duration']/inp.get('hold',1)>200000:
                    raise ValueError('PRBS 跳变超过200000次，请增大hold')
            if kind=='sine':
                finite(inp.get('period',10),'period',1e-4); finite(inp.get('phase',0),'phase')
    for e in c['events']:
        if set(e)-{'time','domain','set'}: raise ValueError('事件字段仅 time/domain/set')
        if 'time' not in e or not isinstance(e.get('set'),dict):
            raise ValueError('事件需要 time 和 set 对象')
        finite(e['time'],'event.time',0,c['duration'])
        if e.get('domain','target') not in ('target','source'): raise ValueError('事件域无效')
        if e.get('domain','target')=='source' and not c['source']['enabled']: raise ValueError('源域未启用')
        if not e.get('set') or set(e['set'])-{'a','k','gamma'}: raise ValueError('在线事件仅支持 a,k,gamma')
        # Full parameter validation also occurs when applying to the actual source model.
        if e.get('domain','target')=='target':
            FourParams.from_dict(merge(c['params'],e['set'])).validate()
    c['events'] = sorted(c['events'],key=lambda e:e['time']) # stable for simultaneous events
    return c


def load_config(path_or_dict):
    if isinstance(path_or_dict,dict): return resolve_config(path_or_dict)
    path=Path(path_or_dict)
    with path.open() as f: raw=yaml.safe_load(f)
    if not isinstance(raw,dict): raise ValueError('配置必须为映射')
    inputs=raw.get('inputs',[])
    if isinstance(inputs,list):
        for inp in inputs:
            if isinstance(inp,dict) and inp.get('kind')=='csv' and 'path' in inp:
                inp['path']=str((path.parent/inp['path']).resolve())
    return resolve_config(raw)
