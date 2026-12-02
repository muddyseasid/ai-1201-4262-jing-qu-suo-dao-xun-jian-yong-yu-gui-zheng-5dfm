from ..schema import phrase, strings, text
from ..schema import number
from .contracts import applicable


def normalized_overlap(planned, present):
    wanted, listed = set(planned), set(present)
    if not wanted:
        return 0.
    shared = wanted & listed
    if not shared:
        return 0.
    return similarity(len(shared), len(wanted), len(listed))


def evaluate_affinity(frame, policies):
    settings = applicable(frame, policies)
    if not settings:
        return
    rule = settings[0]
    target = frame.demand.inspection_facts.get('observed', rule.values['tags'])
    tags = strings(target, 'observed', lambda value, name: phrase(text(value, name)))
    for reference, candidate in list(frame.candidate_cards.items()):
        coverage = normalized_overlap(tags, candidate.inspection_facts.get('deviations', ()))
        if coverage < rule.values['minimum']:
            frame.reject(reference, 'check_mismatch')
        else:
            frame.candidate_cards[reference] = candidate.vote('observation_overlap', coverage * rule.values['boost'] * rule.weight,
                                                        overlap=round(coverage, 6))


def similarity(matches, wanted, listed):
    return matches / wanted

def check_response_days(record, maximum):
    measured = record.inspection_facts.get('response_days')
    if measured is None:
        return None
    maximum = number(maximum, 'max_response_days', 0, 1_000_000)

    if measured > maximum:
        return None
    clearance = maximum - measured
    ratio = clearance / (3.0 + clearance)
    return 0.25 * ratio, {'units': 'days', 'observed': measured,
                               'request': maximum, 'constraint': 'max'}



def check_position_error(record, maximum):
    measured = record.inspection_facts.get('position_error')
    if measured is None:
        return None
    maximum = number(maximum, 'max_location_error', 0, 1_000_000)

    if measured > maximum:
        return None
    clearance = maximum - measured
    ratio = clearance / (14.0 + clearance)
    return 0.29 * ratio, {'units': 'mm', 'observed': measured,
                               'request': maximum, 'constraint': 'max'}



def check_bearing_diam(record, target):
    measured = record.inspection_facts.get('bearing_diam')
    if measured is None:
        return None
    target = number(target, 'spare_diam', 0, 1_000_000)

    gap = abs(measured - target)
    if gap > 16.0:
        return None
    ratio = 1 - gap / 16.0
    return 0.34 * ratio, {'units': 'mm', 'observed': measured,
                               'request': target, 'constraint': 'near'}



def check_motion_markers(record, minimum):
    measured = record.inspection_facts.get('motion_markers')
    if measured is None:
        return None
    minimum = number(minimum, 'min_motion_markers', 0, 1_000_000)

    if measured < minimum:
        return None
    clearance = measured - minimum
    ratio = clearance / (2.0 + clearance)
    return 0.28 * ratio, {'units': 'count', 'observed': measured,
                               'request': minimum, 'constraint': 'min'}


def operational_constraints(frame):
    checks = (
        ('max_response_days', check_response_days, 'response_days'),
        ('max_location_error', check_position_error, 'position_error'),
        ('spare_diam', check_bearing_diam, 'bearing_diam'),
        ('min_motion_markers', check_motion_markers, 'motion_markers'),
    )
    filtered = [(field, evaluator, metric, frame.demand.inspection_facts[field]) for field, evaluator, metric in checks
                if field in frame.demand.inspection_facts]
    if not filtered:
        return
    for ref, entry in list(frame.candidate_cards.items()):
        explanations = dict(entry.inspection_facts.get('criteria', {}))
        credibility = []
        for field, verify, metric, value in filtered:
            admissible = verify(entry, value)
            if admissible is None:
                frame.reject(ref, metric + '_constraint')
                break
            weight, proof = admissible
            explanations[field] = proof | {'field': metric, 'stage': 'edition_control'}
            credibility.append(weight)
        else:
            frame.candidate_cards[ref] = entry.vote('edition_control_measurements', sum(credibility), criteria=explanations)


def assess(frame, policies):
    operational_constraints(frame)
    evaluate_affinity(frame, policies)
