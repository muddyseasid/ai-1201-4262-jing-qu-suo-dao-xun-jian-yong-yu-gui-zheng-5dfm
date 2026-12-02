from ..schema import phrase, strings, text
from ..schema import number
from .contracts import applicable


def evaluate_eligibility(frame, policies):
    settings = applicable(frame, policies)
    if not settings:
        return
    check_cards = settings[0]
    for reference, entry in list(frame.candidate_cards.items()):
        offered = set(check_cards.values['offers'])
        defaults = check_cards.values['requires']
        requested = frame.demand.inspection_facts.get('segment', defaults)
        if isinstance(requested, str):
            requested = (requested,)
        needed = set(strings(requested, 'segment', lambda value, name: phrase(text(value, name))))
        supported = set(entry.inspection_facts.get('segments', ())) & offered
        absent = sorted(needed - supported)
        if absent:
            if supported or not check_cards.values['unknown']:
                frame.reject(reference, 'wrong_segment')
                continue
            frame.check_issues['unverified_capability'] += 1
        points = len(needed & supported) / max(1, len(needed))
        frame.candidate_cards[reference] = entry.vote('segment_match', points * check_cards.weight,
                                              eligibility=sorted(needed & supported))




def check_segment_height(record, target):
    measured = record.inspection_facts.get('segment_height')
    if measured is None:
        return None
    target = number(target, 'target_support_height', 0, 1_000_000)

    gap = abs(measured - target)
    if gap > 5.0:
        return None
    ratio = 1 - gap / 5.0
    return 0.36 * ratio, {'units': 'm', 'observed': measured,
                               'request': target, 'constraint': 'near'}



def check_support_skew(record, maximum):
    measured = record.inspection_facts.get('support_skew')
    if measured is None:
        return None
    maximum = number(maximum, 'max_skew', 0, 1_000_000)

    if measured > maximum:
        return None
    clearance = maximum - measured
    ratio = clearance / (4.0 + clearance)
    return 0.4 * ratio, {'units': 'deg', 'observed': measured,
                               'request': maximum, 'constraint': 'max'}



def check_access_hours(record, minimum):
    measured = record.inspection_facts.get('access_hours')
    if measured is None:
        return None
    minimum = number(minimum, 'required_visit_hours', 0, 1_000_000)

    if measured < minimum:
        return None
    clearance = measured - minimum
    ratio = clearance / (2.0 + clearance)
    return 0.23 * ratio, {'units': 'h', 'observed': measured,
                               'request': minimum, 'constraint': 'min'}



def check_load_share(record, target):
    measured = record.inspection_facts.get('load_share')
    if measured is None:
        return None
    target = number(target, 'expected_share', 0, 1_000_000)

    gap = abs(measured - target)
    if gap > 12.0:
        return None
    ratio = 1 - gap / 12.0
    return 0.31 * ratio, {'units': 'percent', 'observed': measured,
                               'request': target, 'constraint': 'near'}


def operational_constraints(frame):
    checks = (
        ('target_support_height', check_segment_height, 'segment_height'),
        ('max_skew', check_support_skew, 'support_skew'),
        ('required_visit_hours', check_access_hours, 'access_hours'),
        ('expected_share', check_load_share, 'load_share'),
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
            explanations[field] = proof | {'field': metric, 'stage': 'negation_scope'}
            credibility.append(weight)
        else:
            frame.candidate_cards[ref] = entry.vote('negation_scope_measurements', sum(credibility), criteria=explanations)


def assess(frame, policies):
    operational_constraints(frame)
    evaluate_eligibility(frame, policies)
