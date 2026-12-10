"""Independent acceptance checks for timing, replay and stochastic isolation."""
from copy import deepcopy
import numpy as np
import pytest

from tanksim.config import default_config, resolve_config
from tanksim.sim.runner import Runner


def config(**changes):
    c = default_config()
    c.update(duration=1.0, dt=.1, fine_period=.2, coarse_period=.5)
    c['observation'].update(fine_sigma=[0.] * 4, coarse_sigma=[0.] * 2)
    c.update(changes)
    return c


def run(c):
    return Runner(resolve_config(c)).run()


def assert_data_equal(a, b):
    assert a['data'].keys() == b['data'].keys()
    for key in a['data']:
        np.testing.assert_array_equal(a['data'][key], b['data'][key], err_msg=key)


@pytest.mark.parametrize('fine_period,coarse_period', [(.2, .5), (.5, .2)])
def test_both_sampling_directions_and_incomplete_final_tick(fine_period, coarse_period):
    ds = run(config(duration=1.15, fine_period=fine_period, coarse_period=coarse_period))
    t = np.asarray(ds['data']['t'])
    np.testing.assert_allclose(t, list(np.arange(12) * .1) + [1.15], atol=1e-14)
    for name, period, n in [('fine', fine_period, 4), ('coarse', coarse_period, 2)]:
        installed = np.asarray(ds['data'][name + '_installed'])
        expected = np.isclose(t / period, np.round(t / period), atol=1e-12, rtol=0)
        np.testing.assert_array_equal(ds['data'][name + '_sampled'], expected[:, None] & installed)
        np.testing.assert_array_equal(ds['data'][name + '_valid'], ds['data'][name + '_sampled'])
        assert np.asarray(ds['data'][name + '_observation']).shape == (len(t), n)
    assert not np.asarray(ds['data']['fine_sampled'])[-1].any()
    assert not np.asarray(ds['data']['coarse_sampled'])[-1].any()


def test_sampling_phases_initial_sample_and_warmup_mask():
    ds = run(config(fine_period=.3, fine_phase=.1, coarse_period=.5, coarse_phase=.2, warmup=.45))
    d = ds['data']; t = np.asarray(d['t'])
    fine_times = t[np.asarray(d['fine_sampled'])[:, 0]]
    coarse_times = t[np.asarray(d['coarse_sampled'])[:, 0]]
    np.testing.assert_allclose(fine_times, [.1, .4, .7, 1.0], atol=1e-14)
    np.testing.assert_allclose(coarse_times, [.2, .7], atol=1e-14)
    np.testing.assert_array_equal(d['scoring_mask'], t >= .45)
    assert not np.asarray(d['fine_valid'])[0].any()


def test_offgrid_event_changes_only_following_state_and_preserves_final_state():
    c = config(duration=.27, initial=[1., 2., 3., 4.])
    baseline = run(c)
    c['events'] = [{'time': .15, 'domain': 'target', 'set': {'gamma': [.25, .3]}}]
    changed = run(c)
    np.testing.assert_allclose(changed['data']['t'], [0, .1, .2, .27], atol=1e-14)
    np.testing.assert_array_equal(changed['data']['target_state'][:2], baseline['data']['target_state'][:2])
    assert not np.allclose(changed['data']['target_state'][2:], baseline['data']['target_state'][2:])


def test_simultaneous_event_order_is_stable():
    c = config(initial=[1., 2., 3., 4.])
    event1 = {'time': .15, 'domain': 'target', 'set': {'gamma': [.2, .3]}}
    event2 = {'time': .15, 'domain': 'target', 'set': {'gamma': [.8, .6]}}
    c['events'] = [event1, event2]
    both = run(c)
    c['events'] = [event2]
    final_only = run(c)
    np.testing.assert_array_equal(both['data']['target_state'], final_only['data']['target_state'])
    c['events'] = [event2, event1]
    reversed_order = run(c)
    assert not np.allclose(both['data']['target_state'][-1], reversed_order['data']['target_state'][-1])


def test_initial_event_applies_before_initial_observation_with_explicit_initial_state():
    c = config(initial=[1., 2., 3., 4.])
    c['events'] = [{'time': 0., 'set': {'gamma': [.5, .4]}}]
    with_event = run(c)
    c['events'] = []; c['params']['gamma'] = [.5, .4]
    configured = run(c)
    np.testing.assert_array_equal(with_event['data']['target_state'], configured['data']['target_state'])
    np.testing.assert_array_equal(with_event['data']['fine_observation'], configured['data']['fine_observation'])


def stochastic_config():
    c = config(duration=2.15)
    c['process'] = dict(mode='diffusion', target_sigma=[.02] * 4, source_sigma=[.03] * 2)
    c['observation'].update(fine_sigma=[.1] * 4, coarse_sigma=[.1] * 2,
                            dropout=.15, outlier_probability=.2, outlier_amplitude=.3)
    c['inputs'] = [dict(kind='prbs', bias=3., amplitude=.25, hold=.2),
                   dict(kind='prbs', bias=3., amplitude=.4, hold=.3)]
    c['events'] = [{'time': .735, 'set': {'gamma': [.65, .55]}}]
    return c


def test_same_seed_and_chunked_execution_are_bitwise_equal():
    c = stochastic_config()
    whole = run(c)
    assert_data_equal(whole, run(c))
    runner = Runner(resolve_config(c))
    while not runner.done:
        runner.step(3)
    assert runner.t == pytest.approx(c['duration'])
    assert_data_equal(whole, runner.dataset())


def test_sensor_cadence_channels_and_outlier_settings_do_not_change_process_or_innovations():
    c = stochastic_config()
    original = run(c)
    c['fine_period'] = .5; c['coarse_period'] = .2
    c['observation'].update(channels=[0, 2, 3], fine_sigma=[.7] * 4,
                            dropout=.9, outlier_probability=.9, outlier_amplitude=2.)
    changed = run(c)
    for key in ('target_state', 'target_process_innovation', 'u_target', 'fine_innovation', 'coarse_innovation'):
        np.testing.assert_array_equal(original['data'][key], changed['data'][key], err_msg=key)


def test_source_activation_does_not_change_target_random_streams():
    c = stochastic_config()
    target_only = run(c)
    c['source']['enabled'] = True
    c['source']['mismatch'] = {'a': .1, 'k': -.1}
    paired = run(c)
    for key in ('target_state', 'target_process_innovation', 'u_target', 'fine_innovation', 'fine_observation'):
        np.testing.assert_array_equal(target_only['data'][key], paired['data'][key], err_msg=key)
    assert np.asarray(target_only['data']['source_state']).shape[1] == 0
    assert np.asarray(paired['data']['source_state']).shape[1] == 2
    assert not np.allclose(paired['data']['source_state'], paired['data']['target_projection'])


def test_process_amplitude_changes_states_but_not_standardized_innovations():
    c = stochastic_config()
    first = run(c)
    c['process']['target_sigma'] = [.2] * 4
    second = run(c)
    for key in ('target_process_innovation', 'fine_innovation', 'coarse_innovation', 'u_target'):
        np.testing.assert_array_equal(first['data'][key], second['data'][key], err_msg=key)
    assert not np.allclose(first['data']['target_state'], second['data']['target_state'])


def test_diffusion_and_corresponding_discrete_shocks_have_same_scale():
    c = stochastic_config()
    c['process']['mode'] = 'diffusion'
    diffusion = run(c)
    c['process']['mode'] = 'discrete'
    c['process']['target_sigma'] = (np.array(c['process']['target_sigma']) * np.sqrt(c['dt'])).tolist()
    discrete = run(c)
    np.testing.assert_allclose(diffusion['data']['target_state'], discrete['data']['target_state'], atol=1e-13, rtol=0)
    # An incomplete trailing tick is deterministic propagation, with no extra shock.
    assert np.asarray(diffusion['data']['target_balance'])[-1, 3] == 0


def test_missing_measurement_reasons_are_distinct_and_coarse_domain_is_correct():
    c = config()
    c['observation'].update(channels=[0], dropout=1.)
    ds = run(c); d = ds['data']
    assert np.asarray(d['fine_installed'])[:, 0].all()
    assert not np.asarray(d['fine_installed'])[:, 1:].any()
    assert not np.asarray(d['fine_valid']).any()
    np.testing.assert_array_equal(d['fine_dropout'], d['fine_sampled'])
    assert np.isnan(np.asarray(d['fine_observation'])).all()
    c['observation']['dropout'] = 0.
    c['source'].update(enabled=True, mismatch={'a': .1})
    d = run(c)['data']
    valid = np.asarray(d['coarse_valid'])
    np.testing.assert_array_equal(np.asarray(d['coarse_observation'])[valid], np.asarray(d['source_state'])[valid])
    c['source']['enabled'] = False
    d = run(c)['data']; valid = np.asarray(d['coarse_valid'])
    np.testing.assert_array_equal(np.asarray(d['coarse_observation'])[valid], np.asarray(d['target_projection'])[valid])


def test_process_balance_accounts_for_noise_projection_and_overflow():
    c = config(duration=3., initial=[19.99] * 4)
    c['inputs'] = [dict(kind='constant', bias=10.), dict(kind='constant', bias=10.)]
    c['process'] = dict(mode='discrete', target_sigma=[8.] * 4, source_sigma=[0.] * 2)
    d = run(c)['data']; h = np.asarray(d['target_state'])
    balance = np.asarray(d['target_balance'])
    area = np.array(c['params']['A'])
    changes = np.diff(h @ area)
    accounted = balance[1:, 0] - balance[1:, 1] - balance[1:, 2] + balance[1:, 3] + balance[1:, 4]
    np.testing.assert_allclose(changes, accounted, atol=2e-10, rtol=1e-11)
    assert (h >= 0).all() and (h <= 20).all()
    assert np.any(balance[:, 4] != 0)
    assert np.any(balance[:, 2] > 0)


def test_standardized_innovations_have_gaussian_moments_and_independent_channels():
    c = config(duration=400., fine_period=.1, coarse_period=.1)
    c['process'] = dict(mode='diffusion', target_sigma=[.001] * 4, source_sigma=[.001] * 2)
    c['source']['enabled'] = True
    d = run(c)['data']
    samples = np.column_stack([np.asarray(d[key])[1:] for key in (
        'target_process_innovation', 'source_process_innovation', 'fine_innovation', 'coarse_innovation')])
    assert samples.shape[0] == 4000
    assert np.max(np.abs(samples.mean(axis=0))) < .065
    assert np.max(np.abs(samples.var(axis=0) - 1)) < .1
    corr = np.corrcoef(samples, rowvar=False)
    assert np.max(np.abs(corr - np.eye(corr.shape[0]))) < .065


def test_resolved_config_and_event_log_replay_source_and_target():
    c = stochastic_config()
    c['source'].update(enabled=True, mismatch={'a': [.1, -.05], 'k': .05})
    c['events'] += [{'time': .4, 'domain': 'source', 'set': {'k': [3.1, 3.2]}}]
    first = run(c)
    replayed = run(first['meta']['config'])
    assert_data_equal(first, replayed)
    assert first['meta']['event_log'] == replayed['meta']['event_log']
    assert [e['applied_time'] for e in first['meta']['event_log']] == [.4, .735]
    assert first['meta']['coarse_domain'] == 'independent_source'
    np.testing.assert_array_equal(first['meta']['initial_target'], first['data']['target_state'][0])
    np.testing.assert_array_equal(first['meta']['initial_source'], first['data']['source_state'][0])


@pytest.mark.parametrize('raw', [
    [], {'source': None}, {'process': []}, {'observation': 3}, {'params': False},
    {'source': {'mismatch': None}}, {'inputs': [1, 2]}, {'events': None},
    {'events': [{}]}, {'events': [{'time': 0, 'set': None}]}, {'events': [1]},
    {'initial': {'bad': 1}}, {'observation': {'fine_sigma': {'bad': 1}}},
    {'source': {'mismatch': {'a': {}}}},
    {'inputs': [{'kind': 'steps', 'points': {}}, {'kind': 'constant', 'bias': 3}]},
])
def test_malformed_configuration_has_a_clear_validation_error(raw):
    with pytest.raises((ValueError, TypeError)):
        resolve_config(raw)


@pytest.mark.parametrize('input_yaml', ['inputs: [1, 2]\n', 'inputs: null\n'])
def test_yaml_loader_validates_inputs_before_resolving_csv_paths(tmp_path, input_yaml):
    from tanksim.config import load_config
    path = tmp_path / 'invalid.yaml'
    path.write_text(input_yaml, encoding='utf-8')
    with pytest.raises(ValueError):
        load_config(path)


def test_source_relative_mismatch_is_applied_after_nominal_calibration_and_not_recalibrated():
    c = config(duration=.3)
    c['source'].update(enabled=True, mismatch={'a': .1, 'k': -.1})
    c['events'] = [{'time': .15, 'domain': 'target', 'set': {'gamma': [.5, .4]}}]
    runner = Runner(resolve_config(c))
    nominal_a, nominal_k = runner.nominal.a.copy(), runner.nominal.k.copy()
    np.testing.assert_allclose(runner.src.a, 1.1 * nominal_a, atol=1e-15, rtol=1e-15)
    np.testing.assert_allclose(runner.src.k, .9 * nominal_k, atol=1e-15, rtol=1e-15)
    runner.run()
    np.testing.assert_array_equal(runner.nominal.a, nominal_a)
    np.testing.assert_array_equal(runner.nominal.k, nominal_k)
    np.testing.assert_allclose(runner.src.a, 1.1 * nominal_a, atol=1e-15, rtol=1e-15)


def test_dry_reference_does_not_claim_a_regular_linear_phase_classification():
    c = config(duration=0., initial='zero', inputs=[{'kind': 'constant', 'bias': 0.}] * 2)
    ds = run(c)
    assert ds['model']['target']['linear']['available'] is False
    assert ds['model']['phase_classification_for_C_ref'] in ('degenerate', 'undefined')
