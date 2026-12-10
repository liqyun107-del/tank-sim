"""Numerical acceptance against independent differential-equation solutions."""
import numpy as np
import pytest
from scipy.integrate import solve_ivp

from tanksim.models.params import FourParams, preset
from tanksim.models import four_tank as four, two_tank as two
from tanksim.sim.integrator import step


def integrate(x, u, p, duration, dt, kind='four'):
    x = np.array(x, dtype=float)
    trajectory = [x.copy()]
    total = dict(pump_in=0., bottom_out=0., overflow=0., limited_out=0., numerical_correction=0.)
    n = round(duration / dt)
    assert np.isclose(n * dt, duration)
    for _ in range(n):
        x, ledger = step(x, u, p, dt, kind=kind)
        trajectory.append(x.copy())
        for key in total:
            total[key] += ledger[key]
    return np.asarray(trajectory), total


@pytest.mark.parametrize('preset_name,voltage', [('p_minus', 3.), ('p_plus', 3.15)])
def test_ssprk2_reference_accuracy_and_step_halving(preset_name, voltage):
    p = preset(preset_name); u = np.full(2, voltage)
    hstar = four.equilibrium(u, p)
    initial = .4 * hstar + np.array([1., 1., .2, .1])
    reference = solve_ivp(lambda t, x: four.rhs(x, u, p), (0, 60), initial,
                          method='DOP853', rtol=1e-11, atol=1e-12, dense_output=True)
    assert reference.success
    errors = []
    for dt in (.1, .05, .025):
        values, ledger = integrate(initial, u, p, 60, dt)
        times = np.arange(len(values)) * dt
        error = np.max(np.abs(values - reference.sol(times).T))
        errors.append(error)
        assert error < .002
        volume_change = p.A @ (values[-1] - initial)
        independently_accounted = ledger['pump_in'] - ledger['bottom_out'] - ledger['overflow'] + ledger['numerical_correction']
        np.testing.assert_allclose(volume_change, independently_accounted, atol=1e-8, rtol=1e-9)
    # Smooth positive trajectories should exhibit second-order global convergence.
    assert errors[0] / errors[1] > 3.5
    assert errors[1] / errors[2] > 3.5


@pytest.mark.parametrize('preset_name,voltage', [('p_minus', 3.), ('p_plus', 3.15)])
def test_finite_time_convergence_from_half_equilibrium(preset_name, voltage):
    p = preset(preset_name); u = np.full(2, voltage)
    expected = four.equilibrium(u, p)
    trajectory, _ = integrate(.5 * expected, u, p, 2000, .1)
    np.testing.assert_allclose(trajectory[-1], expected, atol=.02, rtol=1e-4)
    assert np.isfinite(trajectory).all()


def test_single_bottom_tank_draining_matches_closed_form_through_dryout():
    p = FourParams(); initial = np.array([5., 0., 0., 0.]); dt = .025
    trajectory, ledger = integrate(initial, np.zeros(2), p, 80, dt)
    times = np.arange(len(trajectory)) * dt
    expected = np.maximum(np.sqrt(initial[0]) - (p.a[0] / p.A[0]) * np.sqrt(p.g / 2) * times, 0) ** 2
    np.testing.assert_allclose(trajectory[:, 0], expected, atol=2e-5, rtol=1e-5)
    assert np.max(np.abs(trajectory[:, 1:])) == 0
    assert np.all(trajectory >= 0)
    assert trajectory[-1, 0] < 1e-12
    np.testing.assert_allclose(ledger['bottom_out'], p.A[0] * initial[0], atol=1e-8, rtol=1e-10)
    assert ledger['overflow'] == 0
    assert ledger['limited_out'] > 0


def test_near_empty_tanks_remain_nonnegative_and_conserve_transferred_water():
    p = FourParams(); initial = np.array([1e-16, 0., 1e-12, 1e-20])
    trajectory, ledger = integrate(initial, np.zeros(2), p, 1., .1)
    assert np.isfinite(trajectory).all()
    assert np.all(trajectory >= 0)
    assert np.all(trajectory <= p.h_max)
    assert ledger['limited_out'] > 0
    np.testing.assert_allclose(p.A @ (trajectory[-1] - initial),
                               -ledger['bottom_out'] + ledger['numerical_correction'],
                               atol=1e-20, rtol=1e-10)


def test_overflow_is_accounted_separately_from_bottom_discharge():
    p = FourParams(); initial = np.full(4, 19.99); u = np.full(2, 10.)
    trajectory, ledger = integrate(initial, u, p, 20., .05)
    assert ledger['overflow'] > 0
    assert ledger['bottom_out'] > 0
    np.testing.assert_allclose(ledger['pump_in'], 20. * np.sum(p.k * u), atol=1e-8, rtol=1e-12)
    np.testing.assert_allclose(p.A @ (trajectory[-1] - initial),
                               ledger['pump_in'] - ledger['bottom_out'] - ledger['overflow'] + ledger['numerical_correction'],
                               atol=1e-8, rtol=1e-9)
    assert np.all(trajectory >= 0) and np.all(trajectory <= p.h_max)


def test_completely_blocked_full_tanks_spill_all_incoming_water():
    p = FourParams(a=np.zeros(4)); initial = p.h_max.copy(); u = np.array([3., 4.])
    with pytest.raises(ValueError, match='blocked'):
        four.equilibrium(u, p)
    trajectory, ledger = integrate(initial, u, p, 5., .1)
    np.testing.assert_array_equal(trajectory, np.tile(initial, (len(trajectory), 1)))
    assert ledger['bottom_out'] == 0
    np.testing.assert_allclose(ledger['overflow'], 5. * p.k @ u, atol=1e-9, rtol=1e-12)
    assert ledger['limited_out'] == 0


def test_independent_two_tank_source_has_its_own_instantaneous_and_interval_balance():
    fine = preset('p_minus'); u = np.array([3., 3.])
    _, source = two.calibrate(fine, four.equilibrium(u, fine), u, {'A': [.1, -.1], 'a': .1})
    initial = .3 * two.equilibrium(u, source)
    physical_outflow = np.sum(source.a * np.sqrt(2 * source.g * initial))
    np.testing.assert_allclose(source.A @ two.rhs(initial, u, source),
                               np.sum(source.k * u) - physical_outflow, atol=1e-12, rtol=1e-12)
    trajectory, ledger = integrate(initial, u, source, 60., .05, kind='two')
    reference = solve_ivp(lambda t, x: two.rhs(x, u, source), (0, 60.), initial,
                          method='DOP853', rtol=1e-11, atol=1e-12)
    np.testing.assert_allclose(trajectory[-1], reference.y[:, -1], atol=.002, rtol=1e-5)
    np.testing.assert_allclose(source.A @ (trajectory[-1] - initial),
                               ledger['pump_in'] - ledger['bottom_out'] - ledger['overflow'] + ledger['numerical_correction'],
                               atol=1e-8, rtol=1e-9)


@pytest.mark.parametrize('dt', [0., -.1, float('nan'), float('inf')])
def test_integrator_rejects_invalid_time_increment(dt):
    with pytest.raises(ValueError):
        step(np.ones(4), np.ones(2), FourParams(), dt)
