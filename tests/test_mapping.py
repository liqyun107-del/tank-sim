import numpy as np
import pytest
from tanksim.models.params import FourParams,preset
from tanksim.models.four_tank import equilibrium
from tanksim.scale.mapping import projection,lifting,lift

@pytest.mark.parametrize('kind',['column_volume','column_sum','column_mean','row_sum'])
def test_every_projection_and_proportional_right_inverse(kind):
    p=FourParams(A=[17,29,31,47]); x=equilibrium([3,3],p)
    Pi=projection(kind,p); L,limits,fallback=lifting(Pi,x,p.h_max)
    np.testing.assert_allclose(Pi@L,np.eye(2),atol=1e-14,rtol=0)
    np.testing.assert_allclose(lift(Pi@x,Pi,L,p.h_max),x,atol=1e-14,rtol=1e-14)
    assert np.all(limits>0) and not np.any(fallback)
    eta=x-L@(Pi@x); np.testing.assert_allclose(Pi@eta,0,atol=1e-14)
    if kind=='column_volume':
        np.testing.assert_allclose(Pi@x,[(17*x[0]+31*x[2])/48,(29*x[1]+47*x[3])/76])
    elif kind=='column_sum':
        np.testing.assert_allclose(Pi@x,[x[0]+x[2],x[1]+x[3]])
    elif kind=='column_mean':
        np.testing.assert_allclose(Pi@x,[(x[0]+x[2])/2,(x[1]+x[3])/2])
    else:
        np.testing.assert_allclose(Pi@x,[x[0]+x[1],x[2]+x[3]])

@pytest.mark.parametrize('kind',['column_volume','column_sum','column_mean','row_sum'])
def test_zero_reference_fallback(kind):
    p=FourParams(A=[17,29,31,47]); Pi=projection(kind,p)
    L,limits,fallback=lifting(Pi,np.zeros(4),p.h_max)
    assert np.all(fallback)
    assert np.isfinite(L).all()
    np.testing.assert_allclose(Pi@L,np.eye(2),atol=1e-14)
    np.testing.assert_allclose(Pi@lift([1,2],Pi,L,p.h_max),[1,2],atol=1e-14)

def test_proportional_physical_limit_and_constrained_redistribution():
    p=preset(); Pi=projection('column_volume',p); x=equilibrium([3,3],p)
    L,limits,fallback=lifting(Pi,x,p.h_max)
    assert L[0,0]>1.7
    assert limits[0]<12
    with pytest.raises(ValueError,match='height'): lift([15,15],Pi,L,p.h_max)
    result=lift([15,15],Pi,L,p.h_max,constrained=True)
    assert np.all(result>=0) and np.all(result<=p.h_max)
    np.testing.assert_allclose(Pi@result,[15,15],atol=1e-12)
    with pytest.raises(ValueError,match='feasible'): lift([21,15],Pi,L,p.h_max,constrained=True)

@pytest.mark.parametrize('kind',['column_volume','column_sum','column_mean','row_sum'])
def test_constrained_lifting_at_full_capacity_with_zero_weights(kind):
    p=FourParams(A=[17,29,31,47],h_max=[10,20,30,40]); Pi=projection(kind,p)
    ref=np.array([1.,0.,0.,1.]); L,_,_=lifting(Pi,ref,p.h_max)
    result=lift(Pi@p.h_max,Pi,L,p.h_max,constrained=True)
    np.testing.assert_allclose(result,p.h_max,atol=1e-10)

def test_lifting_does_not_recover_hidden_component():
    p=preset(); Pi=projection('column_volume',p); ref=equilibrium([3,3],p)
    L,_,_=lifting(Pi,ref,p.h_max)
    x=ref+np.array([.2,-.3,-.2,.3]); z=Pi@x
    reconstructed=lift(z,Pi,L,p.h_max)
    assert np.linalg.norm(reconstructed-x)>.1
    np.testing.assert_allclose(Pi@(x-reconstructed),0,atol=1e-14)

def test_mapping_rejects_invalid_objects():
    p=preset()
    with pytest.raises(ValueError): projection('arbitrary',p)
    with pytest.raises(ValueError): lifting(np.ones((2,4)),np.zeros(4),p.h_max)
    Pi=projection('column_volume',p); L,_,_=lifting(Pi,np.zeros(4),p.h_max)
    with pytest.raises(ValueError): lift([-1,1],Pi,L,p.h_max)
