import numpy as np
import pytest
from scipy.integrate import solve_ivp
from tanksim.models.params import FourParams,preset
from tanksim.models import four_tank as four,two_tank as two
from tanksim.scale.mapping import projection

@pytest.mark.parametrize('name,u,expected',[('p_minus',[3.,3.],[12.26296815,12.78316261,1.63393723,1.40903527]),('p_plus',[3.15,3.15],[12.44186307,13.16680915,4.73025675,4.98633089])])
def test_analytic_equilibrium_and_pump_presets(name,u,expected):
    p=preset(name); x=four.equilibrium(u,p)
    np.testing.assert_allclose(x,expected,atol=1e-5,rtol=0)
    assert np.max(abs(four.rhs(x,u,p)))<1e-12
    assert np.all(p.k==([3.14,3.29] if name=='p_plus' else [3.33,3.35]))

@pytest.mark.parametrize('name', ['p_minus','p_plus'])
def test_jacobians_against_centered_difference(name):
    p=preset(name); u=np.array([3.,3.]); x=four.equilibrium(u,p)*.8
    m=four.linearize(x,u,p); eps=1e-5
    A=np.column_stack([(four.rhs(x+np.eye(4)[i]*eps,u,p)-four.rhs(x-np.eye(4)[i]*eps,u,p))/(2*eps) for i in range(4)])
    B=np.column_stack([(four.rhs(x,u+np.eye(2)[i]*eps,p)-four.rhs(x,u-np.eye(2)[i]*eps,p))/(2*eps) for i in range(2)])
    np.testing.assert_allclose(m['A'],A,atol=1e-8,rtol=1e-6)
    np.testing.assert_allclose(m['B'],B,atol=1e-8,rtol=1e-6)

@pytest.mark.parametrize('update', [{'A':[0,1,1,1]},{'a':[-1,0,1,1]},{'k':[0,1]},{'gamma':[-.01,.5]},{'gamma':[.5,1.01]},{'h_max':0},{'g':float('nan')},{'v_max':-1}])
def test_invalid_parameters(update):
    with pytest.raises(ValueError): FourParams.from_dict({**preset().to_dict(),**update})

def test_parameters_roundtrip_and_blockage():
    p=preset(); assert FourParams.from_dict(p.to_dict()).to_dict()==p.to_dict()
    p.a[2]=0
    assert np.isfinite(four.rhs(np.zeros(4),[0,0],p)).all()
    with pytest.raises(ValueError,match='blocked'): four.equilibrium([3,3],p)

def test_unreachable_and_invalid_input():
    with pytest.raises(ValueError,match='height'): four.equilibrium([10,10],preset())
    with pytest.raises(ValueError,match='voltage'): four.rhs(np.ones(4),[-1,1],preset())
    with pytest.raises(ValueError,match='positive'): four.linearize(np.zeros(4),[1,1],preset())

def test_instantaneous_mass_balance():
    p=FourParams(A=[17,29,31,47]); x=np.array([4.,10.,3.,8.]); u=np.array([2.8,3.5])
    volume_derivative=p.A@four.rhs(x,u,p)
    expected=p.k@u-np.sum(p.a[:2]*np.sqrt(2*p.g*x[:2]))
    np.testing.assert_allclose(volume_derivative,expected,atol=1e-12,rtol=1e-12)

def test_affine_zoh_including_drift():
    p=preset(); x=four.equilibrium([3,3],p)*.75; u=np.array([3.,3.])
    m=four.linearize(x,u,p); d=four.zoh(m['A'],m['B'],m['f_ref'],.7)
    dx=np.array([.02,-.01,.01,-.03]); du=np.array([.03,-.02])
    ref=solve_ivp(lambda t,v:m['A']@v+m['B']@du+m['f_ref'],[0,.7],dx,rtol=1e-12,atol=1e-14).y[:,-1]
    np.testing.assert_allclose(d['Ad']@dx+d['Bd']@du+d['cd'],ref,atol=1e-12,rtol=1e-10)
    assert np.linalg.norm(d['cd'])>0

def test_linearized_small_perturbation_response():
    p=preset(); u=np.array([3.,3.]); x=four.equilibrium(u,p)
    m=four.linearize(x,u,p); d=four.zoh(m['A'],m['B'],m['f_ref'],2.)
    dx=np.array([1e-3,-1e-3,1e-4,-1e-4]); du=np.array([1e-3,-1e-3])
    truth=solve_ivp(lambda t,v:four.rhs(v,u+du,p),[0,2.],x+dx,rtol=1e-12,atol=1e-13).y[:,-1]
    np.testing.assert_allclose(x+d['Ad']@dx+d['Bd']@du+d['cd'],truth,atol=2e-8,rtol=0)

@pytest.mark.parametrize('name,positive',[('p_minus',False),('p_plus',True)])
def test_reference_transmission_zeros(name,positive):
    p=preset(name); x=four.equilibrium([3,3],p); roots=four.transmission_zeros(x,[3,3],p)
    assert len(roots)==2
    assert bool(np.any(roots.real>0)) is positive

def test_origin_zero_and_observability():
    p=FourParams(gamma=[.4,.6]); x=four.equilibrium([2.5,2.5],p)
    assert np.min(abs(four.transmission_zeros(x,[2.5,2.5],p)))<1e-14
    A=four.linearize(x,[3,3],p)['A']
    assert four.observability_rank(A,np.eye(4)[[0]])==2
    assert four.observability_rank(A,np.eye(4)[[2]])==1
    assert four.observability_rank(A,np.eye(4)[:2])==4
    assert four.observability_rank(A,np.empty((0,4)))==0

def test_coarse_calibration_and_structural_difference():
    p=preset(); u=np.array([3.,3.]); x=four.equilibrium(u,p); Pi=projection('column_volume',p)
    n,a=two.calibrate(p,x,u,{})
    np.testing.assert_allclose(two.equilibrium(u,n),Pi@x,atol=1e-12)
    np.testing.assert_allclose(n.a,[.09432179,.07650398],atol=1e-8)
    perturbed=x.copy(); perturbed[0]+=.3; perturbed[2]-=.3
    np.testing.assert_allclose(Pi@perturbed,Pi@x,atol=1e-12)
    assert np.linalg.norm(Pi@four.rhs(perturbed,u,p)-two.rhs(Pi@perturbed,u,n))>1e-4
    _,m=two.calibrate(p,x,u,{'a':.1,'k':[-.1,.1]})
    np.testing.assert_allclose(m.a,1.1*n.a); np.testing.assert_allclose(m.k,[.9,1.1]*n.k)
    assert not np.allclose(two.equilibrium(u,m),Pi@x)

def test_coarse_jacobian_and_roundtrip():
    p=preset(); u=np.array([3.,3.]); x=four.equilibrium(u,p); n,a=two.calibrate(p,x,u,{})
    z=two.equilibrium(u,n)*.8; eps=1e-5; m=two.linearize(z,u,n)
    jac=np.column_stack([(two.rhs(z+np.eye(2)[i]*eps,u,n)-two.rhs(z-np.eye(2)[i]*eps,u,n))/(2*eps) for i in range(2)])
    np.testing.assert_allclose(m['A'],jac,atol=1e-8,rtol=1e-6)
    assert two.TwoParams.from_dict(n.to_dict()).to_dict()==n.to_dict()
