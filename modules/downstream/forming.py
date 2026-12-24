"""Explicitly approximate springback and bounded, non-regressing DfM proposals.

The springback model integrates an elastic-perfectly-plastic stress distribution
through a rectangular strip and unloads elastically. It is a calculation aid,
not a press-brake or stamping simulation; hardening, tension and tooling contact
must be established from the shop's bend trial before a production allowance.
"""
from __future__ import annotations

import math
from typing import Callable


SPRINGBACK_SOURCE = 'https://web.mit.edu/2.31/www/fall01/beam.pdf'
REPORT_SPRINGBACK_SOURCE = ('source-reference-omitted'
                           'modules/m11_dfm/check.py')


def report_springback_estimate(*, thickness_mm: float, inside_radius_mm: float,
                              bend_angle_deg: float, elastic_modulus_mpa: float,
                              yield_stress_mpa: float) -> dict:
    """Reproduce the progress-report branch's Gardiner-style radius estimate.

    Formula/arc-length construction adapted from upstream,
    M4-M8 branch m10-m13, commit 4aa683a, modules/m11_dfm/check.py.
    The CAD inside radius is treated as the tool radius, as in that source;
    the predicted relaxed radius is therefore reported separately.
    """
    values=(thickness_mm,inside_radius_mm,bend_angle_deg,elastic_modulus_mpa,yield_stress_mpa)
    if not all(math.isfinite(v) for v in values):
        raise ValueError('Springback inputs must be finite.')
    thickness,radius,angle,elastic,yield_stress=map(float,values)
    if thickness<=0 or radius<=0 or elastic<=0 or yield_stress<0 or not 0<=angle<180:
        raise ValueError('Springback needs positive t/R/E, nonnegative yield, and a bend rotation from 0 to below 180 degrees.')
    x=radius*yield_stress/(elastic*thickness)
    ratio=1-3*x+4*x**3
    if not 0<=x<0.5 or not 0<ratio<=1:
        raise ValueError('The report springback formula is outside its positive-radius elastic-plastic domain.')
    final_radius=radius/ratio
    tool_angle=angle*(final_radius+thickness/2)/(radius+thickness/2)
    return {'status':'PROVISIONAL_ESTIMATE','method':'report_gardiner',
            'overbend_deg':tool_angle-angle,'proposed_tool_rotation_deg':tool_angle,
            'tool_inside_radius_mm':radius,'predicted_final_inside_radius_mm':final_radius,
            'radius_ratio':ratio,'dimensionless_radius_yield':x,
            'inputs':{'thickness_mm':thickness,'inside_radius_mm':radius,'bend_angle_deg':angle,
                      'elastic_modulus_MPa':elastic,'yield_stress_MPa':yield_stress},
            'formula':'x=R_tool*Sy/(E*t); R_tool/R_final=1-3*x+4*x^3; theta_tool=theta_final*(R_final+t/2)/(R_tool+t/2)',
            'source':REPORT_SPRINGBACK_SOURCE,
            'warnings':['Progress-report compatibility estimate; the CAD inside radius is assumed to be the tool radius.',
                        'Uses specified minimum yield and elastic unloading; no hardening, anisotropy, tooling/contact or thinning.',
                        'Actual tool angle and final radius require material and shop bend-trial calibration.']}


def springback_estimate(*, thickness_mm: float, inside_radius_mm: float,
                       bend_angle_deg: float, elastic_modulus_mpa: float,
                       yield_stress_mpa: float) -> dict:
    """Estimate tool overbend for a desired final inside radius and rotation.

    For unit width, I=t^3/12, a=t/2, c=Sy/(E*k). In the partially
    plastic regime M=Sy*(a^2-c^2/3); in the elastic regime M=E*I*k.
    Elastic unloading removes M/(E*I) from curvature. Solve for the
    loaded curvature whose unloaded curvature equals 1/(R+t/2), then
    preserve neutral-line length to get the loaded rotation.
    """
    values = (thickness_mm, inside_radius_mm, bend_angle_deg, elastic_modulus_mpa, yield_stress_mpa)
    if not all(math.isfinite(v) for v in values):
        raise ValueError('Springback inputs must be finite.')
    t, radius, angle, elastic, yield_stress = map(float, values)
    if t <= 0 or radius <= 0 or elastic <= 0 or yield_stress < 0 or not 0 <= angle < 180:
        raise ValueError('Springback needs positive t/R/E, nonnegative yield, and a bend rotation from 0 to below 180 degrees.')
    if yield_stress / elastic >= 0.1:
        raise ValueError('Yield strain is outside the small-strain elastic-plastic strip model.')
    target_curvature = 1.0 / (radius + t/2)
    inertia = t**3/12
    yield_curvature = 2*yield_stress/(elastic*t)

    def moment(curvature):
        if curvature <= yield_curvature:
            return elastic*inertia*curvature
        core = yield_stress/(elastic*curvature)
        return yield_stress*((t/2)**2-core**2/3)

    lower = target_curvature
    upper = target_curvature + 3*yield_stress/(elastic*t)
    for _ in range(64):
        middle = (lower+upper)/2
        remaining = middle-moment(middle)/(elastic*inertia)
        if remaining < target_curvature:
            lower = middle
        else:
            upper = middle
    loaded_curvature = (lower+upper)/2
    tool_rotation = angle*loaded_curvature/target_curvature
    overbend = tool_rotation-angle
    warnings = [
        'Elastic-perfectly-plastic pure bending, mid-thickness neutral line, no membrane tension, strain hardening, Bauschinger effect, tooling/contact or thickness thinning.',
        'Use reviewed material data and a shop bend trial to calibrate this estimate before production.'
    ]
    if radius/t < 5:
        warnings.append('R/t is below 5: tight-bend neutral-axis shift and finite strain can materially change this thin-strip estimate.')
    if tool_rotation >= 180:
        warnings.append('The calculated tool rotation reaches 180 degrees; a different forming process/model is required.')
    return {
        'status': 'PROVISIONAL_ESTIMATE', 'method': 'elastic_perfectly_plastic_rectangular_strip',
        'overbend_deg': max(0.0, overbend), 'proposed_tool_rotation_deg': tool_rotation,
        'loaded_neutral_radius_mm': 1/loaded_curvature,
        'final_neutral_radius_mm': 1/target_curvature,
        'loaded_curvature_per_mm': loaded_curvature,
        'elastic_recovery_curvature_per_mm': loaded_curvature-target_curvature,
        'moment_per_unit_width_N': moment(loaded_curvature),
        'inputs': {'thickness_mm': t, 'inside_radius_mm': radius, 'bend_angle_deg': angle,
                   'elastic_modulus_MPa': elastic, 'yield_stress_MPa': yield_stress},
        'formula': 'I=t^3/12; c=Sy/(E*k); M=Sy*((t/2)^2-c^2/3); k_final=k_loaded-M/(E*I); theta_loaded=theta_final*k_loaded/k_final',
        'source': SPRINGBACK_SOURCE, 'warnings': warnings,
    }


def search_parameter_fixes(base: dict[str, float], bounds: dict[str, tuple[float, float, float]],
                           evaluate: Callable[[dict[str, float]], dict], *, budget: int = 24) -> dict:
    """Find the smallest successful correction among evaluated bounded trials.

    ``evaluate`` returns failures, unknown (stable check identifiers) and passed.
    A candidate is never accepted with a new failure/unknown check. The search
    tries one dimension at a time, then uses partial improvements as seeds for
    coupled corrections. It does not claim a global minimum or apply a fix.
    """
    if budget < 1:
        raise ValueError('Fix-search budget must be positive.')
    baseline = evaluate(dict(base))
    failures = set(baseline.get('failures', []))
    unknown = set(baseline.get('unknown', []))
    if not failures:
        return {'status': 'NO_FAILED_RULES', 'evaluations': 0, 'proposals': [], 'trials': [],
                'note': 'Open unmeasured checks cannot be repaired by changing an arbitrary dimension.'}
    valid_bounds = {}
    for name, (low, high, step) in bounds.items():
        if name not in base or not all(math.isfinite(v) for v in (low,high,step,base[name])) or low >= high or step <= 0:
            raise ValueError('Invalid bounded fix-search parameter: '+name)
        if not low <= base[name] <= high:
            raise ValueError('Base parameter is outside the fix-search range: '+name)
        valid_bounds[name] = (float(low),float(high),float(step))
    trials, accepted, frontier = [], [], [(dict(base),len(failures))]
    seen = {tuple((k, float(base[k])) for k in valid_bounds)}

    def distance(values):
        return sum(abs(values[name]-base[name])/(high-low) for name,(low,high,_) in valid_bounds.items())

    def test(values):
        key = tuple((name,round(float(values[name]),9)) for name in valid_bounds)
        if key in seen or len(trials) >= budget:
            return None
        seen.add(key)
        changes = {name: float(values[name]) for name in valid_bounds if not math.isclose(values[name],base[name],abs_tol=1e-9)}
        try:
            result = evaluate(dict(values))
            new_failures, new_unknown = set(result.get('failures', [])),set(result.get('unknown', []))
            regressions = sorted((new_failures-failures) | (new_unknown-unknown))
            good = bool(result.get('passed')) and not new_failures and not new_unknown and not regressions
            trial = {'changes': changes, 'status': 'PROPOSED' if good else 'REJECTED_REGRESSION' if regressions else 'STILL_FAILING',
                     'remaining_failures': sorted(new_failures), 'remaining_unknown': sorted(new_unknown),
                     'new_failing_or_unknown_checks': regressions, 'normalised_change': distance(values)}
            if result.get('measurements') is not None:
                trial['measurements'] = result['measurements']
            if result.get('cad_artifacts'):
                trial['cad_artifacts'] = result['cad_artifacts']
            if good:
                accepted.append(trial)
            elif not regressions and len(new_failures)<len(failures):
                frontier.append((dict(values),len(new_failures)))
        except (ValueError,RuntimeError) as exc:
            trial = {'changes': changes, 'status': 'INVALID_GEOMETRY', 'error': str(exc), 'normalised_change': distance(values)}
        trials.append(trial)
        return trial

    # Spend enough on the first, rule-targeted dimension to reach a nearby
    # threshold, while reserving trials for other dimensions/coupled changes.
    seeds_checked = 0
    while frontier and len(trials)<budget:
        frontier.sort(key=lambda item:(item[1],distance(item[0])))
        seed,remaining = frontier.pop(0)
        seeds_checked += 1
        per_dimension = max(2, min(12, budget))
        for name,(low,high,step) in valid_bounds.items():
            for index in range(1,per_dimension//2+1):
                for direction in (1,-1):
                    value = seed[name]+direction*index*step
                    if low-1e-9 <= value <= high+1e-9:
                        candidate = {**seed,name:min(high,max(low,value))}
                        test(candidate)
                    if len(trials)>=budget:break
                if len(trials)>=budget:break
            if len(trials)>=budget:break
        if seeds_checked>=max(1,len(valid_bounds)+1):break
    accepted.sort(key=lambda trial:(trial['normalised_change'],sorted(trial['changes'].items())))
    return {'status': 'PROPOSAL_FOUND' if accepted else 'NO_VERIFIED_FIX_WITHIN_BUDGET',
            'evaluations': len(trials), 'budget': budget, 'baseline_failures': sorted(failures),
            'proposals': accepted[:3], 'trials': trials,
            'note': 'Smallest verified corrections among evaluated candidates, not a global optimum. No change is applied until an engineer supplies approved_parameter_changes and a review reference.'}
