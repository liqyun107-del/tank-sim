"""Single deterministic simulation owner; wall time never enters model execution."""
from copy import deepcopy
from bisect import bisect_right, bisect_left
from importlib.metadata import version
import math
import platform
import sys
import numpy as np
from tanksim import __version__
from tanksim.config import resolve_config, merge
from tanksim.models.params import FourParams
from tanksim.models import four_tank as four, two_tank as two
from tanksim.scale.mapping import projection, lifting
from tanksim.sim.integrator import step as integrate
from tanksim.sim.noise import RandomStreams, DOMAIN, MECHANISM
from tanksim.sim.excitation import Excitation

BALANCE_COLUMNS=['pump_in','bottom_out','overflow','process_volume','boundary_correction','limited_out','balance_residual']

def initial_state(spec,eq,n,hmax):
    if isinstance(spec,str):
        if spec=='zero': return np.zeros(n)
        if eq is None: raise ValueError('当前参数没有可达平衡点，不能使用 steady 初值')
        return eq.copy()
    x=np.asarray(spec,dtype=float)
    if np.any(x<0) or np.any(x>hmax): raise ValueError('初值超出实际模型箱高')
    return x.copy()


def linear_model(module,x,u,p,dt):
    try:
        result=module.linearize(x,u,p)
        result.update(four.zoh(result['A'],result['B'],result['f_ref'],dt))
        return result
    except ValueError as e:
        return {'available':False,'reason':str(e)}

class Runner:
    def __init__(self,config=None):
        self.config=resolve_config(config)
        c=self.config
        self.p=FourParams.from_dict(c['params'])
        self.streams=RandomStreams(c['seed'],c['trial_id'])
        self.excitation=Excitation(c['inputs'],c['duration'],self.streams)
        self.u_ref=np.array([i.get('bias',self.excitation.value(0)[k]) for k,i in enumerate(c['inputs'])])
        self.reference_error=None
        try: self.x_ref=four.equilibrium(self.u_ref,self.p)
        except ValueError as e:
            self.reference_error=str(e); self.x_ref=None
        self.Pi=projection(c['mapping'],self.p)
        ref=self.x_ref if self.x_ref is not None else np.zeros(4)
        self.Lambda,self.lift_limits,self.lift_fallback=lifting(self.Pi,ref,self.p.h_max)
        self.nominal=None; self.src=None
        if c['mapping']=='column_volume' and self.x_ref is not None and np.all(self.Pi@self.x_ref>0):
            self.nominal,self.src=two.calibrate(self.p,self.x_ref,self.u_ref,c['source']['mismatch'])
        if c['source']['enabled'] and self.src is None:
            raise ValueError('独立粗模型需要可达非零名义参考点进行标定')
        self.x=initial_state(c['initial'],self.x_ref,4,self.p.h_max)
        self.z=None
        if c['source']['enabled']:
            try: src_eq=two.equilibrium(self.u_ref,self.src)
            except ValueError: src_eq=None
            self.z=initial_state(c['source']['initial'],src_eq,2,self.src.h_max)
        self.events=deepcopy(c['events']); self.event_index=0; self.event_log=[]
        # Validate the entire source event sequence before generating any data.
        src_check=deepcopy(self.src)
        for event in self.events:
            if event.get('domain','target')=='source':
                src_check=type(src_check).from_dict(merge(src_check.to_dict(),event['set']))
                src_check.validate()
        self.tick=0; self.t=0.0; self.rows=[]; self.failed=None
        self._numerical_target=0.0; self._numerical_source=0.0
        self.initial_x=self.x.copy(); self.initial_z=None if self.z is None else self.z.copy()
        self._initial_model=self._model()
        self._apply_events(0.0)
        self._record(np.zeros(7),np.zeros(7),np.zeros(4),np.zeros(2),True)

    @property
    def done(self): return self.t>=self.config['duration']-1e-12

    def _model(self):
        c=self.config
        cf=np.eye(4)[c['observation']['channels']]
        target=linear_model(four,self.x_ref,self.u_ref,self.p,c['dt']) if self.x_ref is not None else {'available':False,'reason':self.reference_error}
        rank=None; zeros=[]
        if 'A' in target:
            rank=four.observability_rank(target['A'],cf)
            try: zeros=four.transmission_zeros(self.x_ref,self.u_ref,self.p)
            except ValueError: pass
        gamma_sum=float(np.sum(self.p.gamma))
        regular=self.x_ref is not None and np.all(self.x_ref>0) and np.all(np.asarray(self.p.gamma)>0) and np.all(np.asarray(self.p.gamma)<1) and np.all(np.asarray(self.p.a)>0)
        phase='degenerate' if not regular else ('origin_zero' if abs(gamma_sum-1)<1e-12 else ('minimum_phase' if gamma_sum>1 else 'nonminimum_phase'))
        mode=c['process']['mode']
        qscale=0 if mode=='off' else (c['dt'] if mode=='diffusion' else 1)
        out=dict(target={'params':self.p.to_dict(),'linear':target},Pi=self.Pi,Lambda=self.Lambda,
            lift_limits=self.lift_limits,lift_fallback=self.lift_fallback,C_f=cf,C_ref=np.eye(4)[:2],
            observability_rank=rank,transmission_zeros=zeros,reference_error=self.reference_error,
            phase_classification_for_C_ref=phase,
            noise=deepcopy(c['process']),observation=deepcopy(c['observation']),dt=c['dt'])
        out['process_covariance_per_tick']={domain:np.diag(np.array(c['process'][domain+'_sigma'])**2*qscale) for domain in ('target','source')}
        out['measurement_covariance_before_outliers_quantization_dropouts']={domain:np.diag(np.array(c['observation'][domain+'_sigma'])**2) for domain in ('fine','coarse')}
        for name,p in [('nominal_source',self.nominal),('actual_source',self.src)]:
            if p is not None:
                out[name]={'params':p.to_dict(),'linear':linear_model(two,self.Pi@self.x_ref,self.u_ref,p,c['dt'])}
            else: out[name]=None
        return out

    def _apply_events(self,t):
        while self.event_index<len(self.events) and self.events[self.event_index]['time']<=t+1e-12:
            e=self.events[self.event_index]
            domain=e.get('domain','target')
            p=self.p if domain=='target' else self.src
            updated=type(p).from_dict(merge(p.to_dict(),e['set'])); updated.validate()
            if domain=='target': self.p=updated
            else: self.src=updated
            self.event_log.append(dict(sequence=self.event_index,applied_time=float(e['time']),domain=domain,set=deepcopy(e['set'])))
            self.event_index+=1

    def schedule_event(self,event):
        """An online change must be tied to a future tick and becomes replay config."""
        if event['time']<=self.t+1e-12: raise ValueError('在线事件必须安排在未来 tick')
        candidate=deepcopy(self.config); candidate['events'].append(event)
        candidate=resolve_config(candidate)
        if event.get('domain','target')=='source':
            type(self.src).from_dict(merge(self.src.to_dict(),event['set'])).validate()
        self.config=candidate
        self.events=deepcopy(candidate['events'])

    def _advance_segment(self,start,end,ledger,source_ledger):
        if end<=start+1e-14:return
        u=self.excitation.value((start+end)/2)
        self.x,d=integrate(self.x,u,self.p,end-start,kind='four')
        for i,k in enumerate(('pump_in','bottom_out','overflow')): ledger[i]+=d[k]
        ledger[5]+=d['limited_out']
        ledger[4]+=d.get('numerical_correction',0.0)
        self._numerical_target+=d.get('numerical_correction',0.0)
        if self.z is not None:
            self.z,d=integrate(self.z,u,self.src,end-start,kind='two')
            for i,k in enumerate(('pump_in','bottom_out','overflow')): source_ledger[i]+=d[k]
            source_ledger[5]+=d['limited_out']
            source_ledger[4]+=d.get('numerical_correction',0.0)
            self._numerical_source+=d.get('numerical_correction',0.0)

    def _kick(self,x,p,domain,n):
        xi=self.streams.normal(domain,'process',n)
        sigma=np.array(self.config['process'][domain+'_sigma'])
        mode=self.config['process']['mode']
        amplitude=0 if mode=='off' else (math.sqrt(self.config['dt']) if mode=='diffusion' else 1)
        raw=sigma*amplitude*xi
        next_x=np.clip(x+raw,0,p.h_max)
        return next_x,xi,float(p.A@raw),float(p.A@(next_x-x-raw))

    def step(self,count=1):
        if isinstance(count,bool) or not isinstance(count,int) or count<0: raise ValueError('step count须为非负整数')
        if self.failed is not None: raise ValueError('运行已失败，请重置后继续')
        for _ in range(count):
            if self.done: break
            backup=(self.x.copy(),None if self.z is None else self.z.copy(),self.p,self.src,self.t,self.tick,self.event_index,len(self.event_log))
            try:
                with np.errstate(over='raise',invalid='raise',divide='raise'):
                    self._one_step()
            except Exception as exc:
                self.x,self.z,self.p,self.src,self.t,self.tick,self.event_index,log_length=backup
                del self.event_log[log_length:]
                self.failed=str(exc)
                raise ValueError(f'运行失败，已保留最后完整 tick：{exc}') from exc
        return self

    def _one_step(self):
        c=self.config
        end=min((self.tick+1)*c['dt'],c['duration'])
        full=abs(end-(self.tick+1)*c['dt'])<1e-10
        old_x=self.x.copy(); old_z=None if self.z is None else self.z.copy()
        ledger=np.zeros(7); sledger=np.zeros(7)
        self._numerical_target=0.0; self._numerical_source=0.0
        boundaries=[]
        for event in self.events[self.event_index:]:
            if event['time']>=end-1e-12: break
            if event['time']>self.t+1e-12: boundaries.append(event['time'])
        jumps=self.excitation.boundaries
        boundaries.extend(jumps[bisect_right(jumps,self.t+1e-12):bisect_left(jumps,end-1e-12)])
        start=self.t
        for stop in sorted(set(boundaries)):
            self._advance_segment(start,stop,ledger,sledger)
            self._apply_events(stop); start=stop
        self._advance_segment(start,end,ledger,sledger)
        txi=np.zeros(4); sxi=np.zeros(2)
        if full:
            self.x,txi,ledger[3],correction=self._kick(self.x,self.p,'target',4)
            ledger[4]+=correction
            # Always consume the source stream, even if the source model is disabled.
            if self.z is not None:
                self.z,sxi,sledger[3],correction=self._kick(self.z,self.src,'source',2)
                sledger[4]+=correction
            else: sxi=self.streams.normal('source','process',2)
        self.t=float(end); self.tick+=1
        self._apply_events(end)
        ledger[6]=float(self.p.A@(self.x-old_x))-ledger[0]+ledger[1]+ledger[2]-ledger[3]-ledger[4]
        if self.z is not None:
            sledger[6]=float(self.src.A@(self.z-old_z))-sledger[0]+sledger[1]+sledger[2]-sledger[3]-sledger[4]
        self._record(ledger,sledger,txi,sxi,full)

    def _record(self,ledger,sledger,txi,sxi,on_grid):
        c=self.config; u=self.excitation.value(self.t); projected=self.Pi@self.x
        if any(not np.isfinite(a).all() for a in (self.x,projected,ledger,sledger)) or self.z is not None and not np.isfinite(self.z).all():
            raise ValueError('物理状态或水量记账溢出，请检查参数幅值与积分步长')
        def sampled(domain):
            period=round(c[domain+'_period']/c['dt']); phase=round(c[domain+'_phase']/c['dt'])
            return on_grid and self.tick>=phase and (self.tick-phase)%period==0
        installed=np.zeros(4,dtype=bool); installed[c['observation']['channels']]=True
        fine=self.streams.observe('fine',self.x,installed,sampled('fine'),c['observation'])
        coarse=self.streams.observe('coarse',projected if self.z is None else self.z,np.ones(2,dtype=bool),sampled('coarse'),c['observation'])
        structural=np.full(2,np.nan); mismatch=np.full(2,np.nan)
        if self.nominal is not None:
            structural=self.Pi@four.rhs(self.x,u,self.p)-two.rhs(projected,u,self.nominal)
            mismatch=two.rhs(projected,u,self.nominal)-two.rhs(projected,u,self.src)
        row=dict(t=self.t,u_target=u.copy(),u_source=u.copy() if self.z is not None else np.empty(0),
            target_state=self.x.copy(),target_projection=projected,
            source_state=np.empty(0) if self.z is None else self.z.copy(),
            nominal_structure_residual=structural,mismatch_residual=mismatch,
            source_minus_target_projection=np.empty(0) if self.z is None else self.z-projected,
            target_process_innovation=txi,source_process_innovation=sxi,
            target_balance=ledger,source_balance=sledger,scoring_mask=self.t>=c['warmup'],
            target_numerical_correction=self._numerical_target,source_numerical_correction=self._numerical_source,
            target_gamma=np.array(self.p.gamma),target_k=np.array(self.p.k),target_a=np.array(self.p.a),
            source_gamma=np.empty(0) if self.z is None else np.array(self.src.gamma),
            source_boundary_hit=np.empty(0,dtype=bool) if self.z is None else (self.z<=1e-12)|(self.z>=np.array(self.src.h_max)-1e-12),
            target_boundary_hit=(self.x<=1e-12)|(self.x>=np.array(self.p.h_max)-1e-12))
        for prefix,obs in [('fine',fine),('coarse',coarse)]:
            row.update({prefix+'_'+key:value for key,value in obs.items()})
        self.rows.append(row)

    def run(self):
        while not self.done:self.step(min(1000,math.ceil((self.config['duration']-self.t)/self.config['dt'])))
        return self.dataset()

    def dataset(self):
        data={key:np.asarray([row[key] for row in self.rows]) for key in self.rows[0]}
        c=deepcopy(self.config)
        quality=dict(boundary_hit_rate=float(data['target_boundary_hit'].mean()),
            source_boundary_hit_rate=None if self.z is None else float(data['source_boundary_hit'].mean()),
            fine_missing_rate=float(1-data['fine_valid'].sum()/data['fine_sampled'].sum()) if data['fine_sampled'].any() else None,
            coarse_missing_rate=float(1-data['coarse_valid'].sum()/data['coarse_sampled'].sum()) if data['coarse_sampled'].any() else None,
            max_balance_residual=float(np.max(np.abs(data['target_balance'][:,-1]))),
            max_source_balance_residual=float(np.max(np.abs(data['source_balance'][:,-1]))),
            source_target_rmse=None if self.z is None else float(np.sqrt(np.mean(data['source_minus_target_projection']**2))),
            structure_rms=None if self.nominal is None else float(np.sqrt(np.mean(data['nominal_structure_residual']**2))))
        meta=dict(config=c,initial_target=self.initial_x,initial_source=self.initial_z,event_log=deepcopy(self.event_log),
            complete=self.done,recorded_until=self.t,failure=self.failed,version=__version__,model_version='ssprk2-flux-v2',
            coarse_domain='target_virtual_sensor' if self.z is None else 'independent_source',
            environment=dict(python=sys.version,platform=platform.platform(),machine=platform.machine(),
                numpy_build=getattr(np.__config__,'CONFIG',{}),
                packages={name:version(name) for name in ('numpy','scipy','PyYAML','fastapi','uvicorn')}),
            random_keys=dict(generator='PCG64',entropy_order=['seed','trial_id','domain','mechanism','channel'],domain=DOMAIN,mechanism=MECHANISM),
            units=dict(t='s',state='cm',voltage='V',balance='cm^3',residual='cm/s'),
            balance_columns=BALANCE_COLUMNS,recording='base ticks plus final partial interval; off-grid events in event_log',
            residual_convention='interior ODE excluding overflow, flux limiting and stochastic shocks; nominal source stays fixed after calibration',
            boundary_rate_convention='fraction of recorded state samples times channels at zero or physical tank height',
            input_convention='u(t) is right-continuous; interval midpoint used for smooth input',
            reproducibility='bitwise arrays in identical environment; cross-environment comparison needs numerical tolerance')
        return dict(schema_version=2,meta=meta,model=deepcopy(self._initial_model),data=data,quality=quality)
