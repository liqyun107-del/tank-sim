"""Disjoint two-group projections. Lifting never recovers hidden components."""
import numpy as np


def projection(kind,p):
    if kind=='column_volume':
        L=p.A[0]+p.A[2]; R=p.A[1]+p.A[3]
        return np.array([[p.A[0]/L,0,p.A[2]/L,0],[0,p.A[1]/R,0,p.A[3]/R]])
    if kind=='column_sum':
        return np.array([[1.,0,1,0],[0,1,0,1]])
    if kind=='column_mean':
        return .5*projection('column_sum',p)
    if kind=='row_sum':
        return np.array([[1.,1,0,0],[0,0,1,1]])
    raise ValueError(f'unknown projection: {kind}')


def _validate(Pi,hmax):
    Pi=np.asarray(Pi,float); hmax=np.asarray(hmax,float)
    if Pi.shape!=(2,4) or hmax.shape!=(4,) or not np.all(np.isfinite(Pi)) or not np.all(np.isfinite(hmax)) or np.any(hmax<=0) or np.any(Pi<0):
        raise ValueError('invalid projection or tank height')
    if np.any(np.count_nonzero(Pi,axis=0)!=1) or np.any(np.sum(Pi,axis=1)<=0):
        raise ValueError('projection requires disjoint nonempty groups covering all states')
    return Pi,hmax


def lifting(Pi,x_ref,h_max):
    Pi,h_max=_validate(Pi,h_max); x_ref=np.asarray(x_ref,float)
    if x_ref.shape!=(4,) or not np.all(np.isfinite(x_ref)) or np.any(x_ref<0) or np.any(x_ref>h_max):
        raise ValueError('reference state is outside physical bounds')
    z=Pi@x_ref
    Lambda=np.zeros((4,2)); fallback=np.zeros(2,dtype=bool); limits=np.zeros(2)
    for j in range(2):
        mask=Pi[j]>0
        if z[j]>0:
            Lambda[mask,j]=x_ref[mask]/z[j]
        else:
            fallback[j]=True
            Lambda[mask,j]=Pi[j,mask]/np.dot(Pi[j,mask],Pi[j,mask])
        positive=Lambda[:,j]>0
        limits[j]=np.min(h_max[positive]/Lambda[positive,j])
    return Lambda,limits,fallback


def lift(z,Pi,Lambda,hmax,constrained=False):
    Pi,hmax=_validate(Pi,hmax); z=np.asarray(z,float); Lambda=np.asarray(Lambda,float)
    if z.shape!=(2,) or not np.all(np.isfinite(z)) or np.any(z<0) or Lambda.shape!=(4,2) or not np.all(np.isfinite(Lambda)) or np.any(Lambda<0) or not np.allclose(Pi@Lambda,np.eye(2),atol=1e-12,rtol=1e-12):
        raise ValueError('invalid coarse state or right inverse')
    proposed=Lambda@z
    if np.all(proposed<=hmax+1e-12):
        return np.minimum(proposed,hmax)
    if not constrained:
        raise ValueError('proportional lifting exceeds physical tank height; use constrained=True')
    if np.any(z>Pi@hmax+1e-12):
        raise ValueError('coarse state has no bounded feasible lifting')
    result=np.zeros(4)
    for j in range(2):
        ids=np.where(Pi[j]>0)[0]
        remaining=float(z[j]); active=ids.copy()
        for _ in range(len(ids)+1):
            if active.size==0:
                break
            local_weights=Lambda[active,j].copy()
            if np.dot(Pi[j,active],local_weights)<=0:
                local_weights=Pi[j,active].copy()
            allocation=remaining*local_weights/np.dot(Pi[j,active],local_weights)
            clipped=allocation>hmax[active]
            if not np.any(clipped):
                result[active]=allocation
                break
            saturated=active[clipped]
            result[saturated]=hmax[saturated]
            remaining-=float(np.dot(Pi[j,saturated],hmax[saturated]))
            active=active[~clipped]
    if not np.allclose(Pi@result,z,atol=1e-10,rtol=1e-12):
        raise ValueError('coarse state has no bounded feasible lifting')
    return result
