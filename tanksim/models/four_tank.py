"""Johansson four-tank model, affine local models, and reference I/O zeros."""
import numpy as np
from scipy.linalg import expm
from .params import validate_state_input

C_REF = np.array([[1.,0.,0.,0.],[0.,1.,0.,0.]])


def flows(x,u,p):
    x,u=validate_state_input(x,u,p,4)
    q=p.a*np.sqrt(2*p.g*x)
    pumps=p.k*u
    incoming=np.array([p.gamma[0]*pumps[0],p.gamma[1]*pumps[1],(1-p.gamma[1])*pumps[1],(1-p.gamma[0])*pumps[0]])
    return q,incoming


def rhs(x,u,p):
    q,incoming=flows(x,u,p)
    incoming[:2]+=q[2:]
    return (incoming-q)/p.A


def equilibrium(u,p):
    _,u=validate_state_input(np.zeros(4),u,p,4)
    if np.any(p.a==0):
        raise ValueError('blocked outlet: no unique finite equilibrium')
    pump=p.k*u
    q=np.array([p.gamma[0]*pump[0]+(1-p.gamma[1])*pump[1],p.gamma[1]*pump[1]+(1-p.gamma[0])*pump[0],(1-p.gamma[1])*pump[1],(1-p.gamma[0])*pump[0]])
    x=(q/p.a)**2/(2*p.g)
    if np.any(x>p.h_max+1e-12):
        raise ValueError('unreachable equilibrium exceeds physical tank height')
    return x


def linearize(x,u,p):
    x,u=validate_state_input(x,u,p,4)
    if np.any(x<=0):
        raise ValueError('linearization requires strictly positive liquid levels')
    derivative=p.a*np.sqrt(p.g/(2*x))
    A=np.diag(-derivative/p.A)
    A[0,2]=derivative[2]/p.A[0]; A[1,3]=derivative[3]/p.A[1]
    B=np.array([[p.gamma[0]*p.k[0]/p.A[0],0.],[0.,p.gamma[1]*p.k[1]/p.A[1]],[0.,(1-p.gamma[1])*p.k[1]/p.A[2]],[(1-p.gamma[0])*p.k[0]/p.A[3],0.]])
    return dict(A=A,B=B,f_ref=rhs(x,u,p),x_ref=x.copy(),u_ref=u.copy())


def zoh(A,B,f_ref,dt):
    A=np.asarray(A,float); B=np.asarray(B,float); f_ref=np.asarray(f_ref,float)
    n=A.shape[0]; m=B.shape[1]
    if A.shape!=(n,n) or B.shape[0]!=n or f_ref.shape!=(n,) or not np.isfinite(dt) or dt<=0:
        raise ValueError('invalid affine local model or sampling period')
    augmented=np.zeros((n+m+1,n+m+1))
    augmented[:n,:n]=A; augmented[:n,n:n+m]=B; augmented[:n,-1]=f_ref
    E=expm(augmented*dt)
    return dict(Ad=E[:n,:n],Bd=E[:n,n:n+m],cd=E[:n,-1])


def observability_rank(A,C):
    A=np.asarray(A,float); C=np.asarray(C,float)
    if C.shape[0]==0:
        return 0
    return int(np.linalg.matrix_rank(np.vstack([C@np.linalg.matrix_power(A,i) for i in range(A.shape[0])]),tol=1e-10))


def transmission_zeros(x,u,p):
    """Finite zeros for two pump inputs and lower-level outputs C_REF only."""
    x,u=validate_state_input(x,u,p,4)
    if np.any(x<=0) or np.any(p.a<=0):
        raise ValueError('transmission zeros require positive reference levels and outlets')
    tau=p.A*np.sqrt(2*x/p.g)/p.a
    product=float(np.prod(p.gamma))
    coefficients=np.array([product*tau[2]*tau[3],product*(tau[2]+tau[3]),p.gamma.sum()-1.])
    coefficients=np.trim_zeros(coefficients,'f')
    return np.roots(coefficients) if coefficients.size>1 else np.array([],dtype=float)
