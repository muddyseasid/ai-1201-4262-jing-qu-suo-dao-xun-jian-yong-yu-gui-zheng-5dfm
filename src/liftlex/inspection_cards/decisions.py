import re

from ..schema import phrase, strings
from ..schema import number
from .contracts import applicable


def scoped_negations(query, markers, labels, distance):
    normalized = phrase(query)
    atoms = re.findall(r'[^\W_]+|[，,。;；:：!?！？]', normalized)
    position = None
    negatives = set()
    for offset, atom in enumerate(atoms):
        if atom in '，,。;；:：!?！？':
            position = None
        elif atom in markers:
            position = offset
        elif position is not None and offset - position <= distance and atom in labels:
            negatives.add(atom)
        elif any(atom == prefix + label for prefix in markers for label in labels):
            negatives.update(label for label in labels if any(atom == prefix + label for prefix in markers))
    return negatives


def evaluate_negations(frame, policies):
    settings = applicable(frame, policies)
    if not settings:
        return
    active_rule = settings[0]
    marks = active_rule.values
    declarations = strings(frame.demand.inspection_facts.get('negated', []), 'negated')
    rejections = scoped_negations(frame.demand.query, marks['negative'], marks['aliases'], marks['lookahead'])
    rejections.update(phrase(value) for value in declarations)
    for reference, option in list(frame.candidate_cards.items()):
        unwanted = set(option.inspection_facts.get('symptoms', ())) & rejections
        if unwanted:
            frame.reject(reference, 'negated_fault')
        else:
            frame.candidate_cards[reference] = option.vote('fault_alignment', active_rule.weight if rejections else 0.)
    frame.inspection_trace['negated'] = sorted(rejections)




def check_wear_width(record, maximum):
    measured = record.inspection_facts.get('wear_width')
    if measured is None:
        return None
    maximum = number(maximum, 'maximum_wear', 0, 1_000_000)

    if measured > maximum:
        return None
    clearance = maximum - measured
    ratio = clearance / (4.0 + clearance)
    return 0.4 * ratio, {'units': 'mm', 'observed': measured,
                               'request': maximum, 'constraint': 'max'}



def check_fault_depth(record, minimum):
    measured = record.inspection_facts.get('fault_depth')
    if measured is None:
        return None
    minimum = number(minimum, 'minimum_depth', 0, 1_000_000)

    if measured < minimum:
        return None
    clearance = measured - minimum
    ratio = clearance / (1.0 + clearance)
    return 0.32 * ratio, {'units': 'mm', 'observed': measured,
                               'request': minimum, 'constraint': 'min'}



def check_pulse_range(record, target):
    measured = record.inspection_facts.get('pulse_range')
    if measured is None:
        return None
    target = number(target, 'reference_pulse', 0, 1_000_000)

    gap = abs(measured - target)
    if gap > 9.0:
        return None
    ratio = 1 - gap / 9.0
    return 0.25 * ratio, {'units': 'Hz', 'observed': measured,
                               'request': target, 'constraint': 'near'}



def check_evidence_count(record, minimum):
    measured = record.inspection_facts.get('evidence_count')
    if measured is None:
        return None
    minimum = number(minimum, 'min_hits', 0, 1_000_000)

    if measured < minimum:
        return None
    clearance = measured - minimum
    ratio = clearance / (2.0 + clearance)
    return 0.35 * ratio, {'units': 'records', 'observed': measured,
                               'request': minimum, 'constraint': 'min'}


def operational_constraints(frame):
    checks = (
        ('maximum_wear', check_wear_width, 'wear_width'),
        ('minimum_depth', check_fault_depth, 'fault_depth'),
        ('reference_pulse', check_pulse_range, 'pulse_range'),
        ('min_hits', check_evidence_count, 'evidence_count'),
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
            explanations[field] = proof | {'field': metric, 'stage': 'inspection_cards'}
            credibility.append(weight)
        else:
            frame.candidate_cards[ref] = entry.vote('inspection_cards_measurements', sum(credibility), criteria=explanations)


def assess(frame, policies):
    operational_constraints(frame)
    evaluate_negations(frame, policies)
