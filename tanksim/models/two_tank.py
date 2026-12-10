"""Independent two-tank source model: equilibrium matched, not dynamically exact."""
from dataclasses import dataclass, fields
import numpy as np
from .params import vector, validate_state_input


@dataclass
class TwoParams:
    A: np.ndarray
    a: np.ndarray
    k: np.ndarray
    gamma: np.ndarray
    g: float = 981.
    h_max: np.ndarray = None
    v_max: float = 10.

    def __post_init__(self):
        if self.h_max is None:
            self.h_max=np.full(2,20.)
        self.validate()

    def validate(self):
        for name in ('A','a','k','gamma','h_max'):
            setattr(self,name,vector(getattr(self,name),2,name,scalar=name=='h_max'))
        if np.any(self.A<=0) or np.any(self.a<0) or np.any(self.k<=0) or np.any(self.h_max<=0):
            raise ValueError('A, k and h_max must be positive; a must be nonnegative')
        if np.any((self.gamma<0)|(self.gamma>1)):
            raise ValueError('gamma must lie in [0,1]')
        for name in ('g','v_max'):
            v=float(getattr(self,name))
            if not np.isfinite(v) or v<=0:
                raise ValueError(f'{name} must be positive and finite')
            setattr(self,name,v)
        return self

    def to_dict(self):
        return {f.name:(getattr(self,f.name).tolist() if isinstance(getattr(self,f.name),np.ndarray) else getattr(self,f.name)) for f in fields(self)}

    @classmethod
    def from_dict(cls,data):
        if not isinstance(data, dict) or set(data)-{f.name for f in fields(cls)}:
            raise ValueError('invalid physical parameter fields')
        return cls(**data)


def flows(x,u,p):
    x,u=validate_state_input(x,u,p,2)
    q=p.a*np.sqrt(2*p.g*x)
    pump=p.k*u
    incoming=np.array([p.gamma[0]*pump[0]+(1-p.gamma[1])*pump[1],p.gamma[1]*pump[1]+(1-p.gamma[0])*pump[0]])
    return q,incoming


def rhs(x,u,p):
    q,incoming=flows(x,u,p)
    return (incoming-q)/p.A


def equilibrium(u,p):
    if np.any(p.a==0):
        raise ValueError('blocked outlet: no unique finite equilibrium')
    _,incoming=flows(np.zeros(2),u,p)
    x=(incoming/p.a)**2/(2*p.g)
    if np.any(x>p.h_max+1e-12):
        raise ValueError('unreachable equilibrium exceeds physical tank height')
    return x


def calibrate(four,x_ref,u_ref,mismatch=None):
    """Calibrate nominal outlets, then apply fixed relative changes (.1 = +10%)."""
    x_ref,u_ref=validate_state_input(x_ref,u_ref,four,4)
    area=np.array([four.A[0]+four.A[2],four.A[1]+four.A[3]])
    z=np.array([four.A[0]*x_ref[0]+four.A[2]*x_ref[2],four.A[1]*x_ref[1]+four.A[3]*x_ref[3]])/area
    if np.any(z<=0):
        raise ValueError('independent source calibration requires a positive aggregate reference')
    nominal=TwoParams(A=area,a=four.a[:2]*np.sqrt(x_ref[:2]/z),k=four.k.copy(),gamma=four.gamma.copy(),g=four.g,h_max=np.array([four.A[0]*four.h_max[0]+four.A[2]*four.h_max[2],four.A[1]*four.h_max[1]+four.A[3]*four.h_max[3]])/area,v_max=four.v_max)
    actual=nominal.to_dict()
    for name, relative_change in (mismatch or {}).items():
        if name not in ('A','a','k','gamma'):
            raise ValueError(f'unsupported mismatch parameter: {name}')
        relative_change=np.asarray(relative_change,float)
        if relative_change.ndim==0:
            relative_change=np.full(2,float(relative_change))
        relative_change=vector(relative_change,2,f'{name} mismatch')
        actual[name]=(np.asarray(actual[name])*(1+relative_change)).tolist()
    return nominal,TwoParams.from_dict(actual)


def linearize(x,u,p):
    x,u=validate_state_input(x,u,p,2)
    if np.any(x<=0):
        raise ValueError('linearization requires strictly positive liquid levels')
    derivative=p.a*np.sqrt(p.g/(2*x))
    A=np.diag(-derivative/p.A)
    B=np.array([[p.gamma[0]*p.k[0],(1-p.gamma[1])*p.k[1]],[(1-p.gamma[0])*p.k[0],p.gamma[1]*p.k[1]]])/p.A[:,None]
    return dict(A=A,B=B,f_ref=rhs(x,u,p),x_ref=x.copy(),u_ref=u.copy())
