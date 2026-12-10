"""Conservative, positive SSPRK2 with explicit physical overflow accounting."""
import numpy as np
from tanksim.models import four_tank, two_tank
from tanksim.models.params import validate_state_input


def _euler(x,u,p,dt,kind):
    volume=p.A*x
    q,pumps=(four_tank.flows if kind=='four' else two_tank.flows)(x,u,p)
    out=np.minimum(q,volume/dt)
    incoming=pumps.copy()
    if kind=='four':
        incoming[:2]+=out[2:]
    next_volume=volume+dt*(incoming-out)
    # Roundoff only: physically all outgoing volume was limited above.
    correction=float(np.maximum(-next_volume,0).sum())
    next_volume=np.maximum(next_volume,0)
    excess=np.maximum(next_volume-p.A*p.h_max,0)
    next_volume-=excess
    ledger=dict(pump_in=float(pumps.sum()*dt),bottom_out=float(out[:2].sum()*dt),overflow=float(excess.sum()),limited_out=float((q-out).sum()*dt),numerical_correction=correction)
    return next_volume/p.A,ledger


def step(x,u,p,dt,kind='four'):
    if kind not in ('four','two'):
        raise ValueError('kind must be four or two')
    if not np.isfinite(dt) or dt<=0:
        raise ValueError('integration dt must be positive and finite')
    x,u=validate_state_input(x,u,p,4 if kind=='four' else 2)
    if np.any(x>p.h_max+1e-12):
        raise ValueError('initial liquid level exceeds physical tank height')
    y1,ledger1=_euler(x,u,p,dt,kind)
    y2,ledger2=_euler(y1,u,p,dt,kind)
    result=.5*(x+y2)
    ledger={name:.5*(ledger1[name]+ledger2[name]) for name in ledger1}
    return result,ledger
