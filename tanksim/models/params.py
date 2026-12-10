"""Validated physical parameters. Units: cm, s, V."""
from dataclasses import dataclass, field, fields
import numpy as np


def vector(value, length, name, scalar=False):
    arr = np.asarray(value, dtype=float)
    if scalar and arr.ndim == 0:
        arr = np.full(length, float(arr))
    if arr.shape != (length,) or not np.all(np.isfinite(arr)):
        raise ValueError(f'{name} must contain {length} finite values')
    return arr.copy()


@dataclass
class FourParams:
    A: np.ndarray = field(default_factory=lambda: np.array([28.,32.,28.,32.]))
    a: np.ndarray = field(default_factory=lambda: np.array([.071,.057,.071,.057]))
    k: np.ndarray = field(default_factory=lambda: np.array([3.33,3.35]))
    gamma: np.ndarray = field(default_factory=lambda: np.array([.70,.60]))
    g: float = 981.
    h_max: np.ndarray = field(default_factory=lambda: np.full(4,20.))
    v_max: float = 10.

    def __post_init__(self):
        self.validate()

    def validate(self):
        for name, n in [('A',4),('a',4),('k',2),('gamma',2),('h_max',4)]:
            setattr(self, name, vector(getattr(self,name),n,name,scalar=name=='h_max'))
        if np.any(self.A<=0) or np.any(self.a<0) or np.any(self.k<=0) or np.any(self.h_max<=0):
            raise ValueError('A, k and h_max must be positive; a must be nonnegative')
        if np.any((self.gamma<0)|(self.gamma>1)):
            raise ValueError('gamma must lie in [0,1]')
        for name in ('g','v_max'):
            value=float(getattr(self,name))
            if not np.isfinite(value) or value<=0:
                raise ValueError(f'{name} must be positive and finite')
            setattr(self,name,value)
        return self

    def to_dict(self):
        return {f.name:(getattr(self,f.name).tolist() if isinstance(getattr(self,f.name),np.ndarray) else getattr(self,f.name)) for f in fields(self)}

    @classmethod
    def from_dict(cls, data):
        if not isinstance(data, dict) or set(data)-{f.name for f in fields(cls)}:
            raise ValueError('invalid physical parameter fields')
        return cls(**data)


def preset(name='p_minus'):
    if name in ('p_minus','P-','P−'):
        return FourParams()
    if name in ('p_plus','P+','P＋'):
        return FourParams(k=[3.14,3.29],gamma=[.43,.34])
    raise ValueError(f'unknown operating point: {name}')


def validate_state_input(x, u, p, n):
    x=vector(x,n,'state'); u=vector(u,2,'input')
    if np.any(x<0):
        raise ValueError('state must be nonnegative')
    if np.any((u<0)|(u>p.v_max)):
        raise ValueError(f'pump voltage must lie in [0,{p.v_max}]')
    return x,u
