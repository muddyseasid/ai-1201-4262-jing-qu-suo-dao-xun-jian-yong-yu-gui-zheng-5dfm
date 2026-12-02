from collections import defaultdict

from ..schema import instant
from ..schema import number
from .contracts import applicable


def evaluate_editions(frame, policies):
    settings = applicable(frame, policies)
    if not settings:
        return
    rule = settings[0]
    requested_at = instant(frame.demand.inspection_facts.get('inspection_at', frame.demand.at), 'inspection_at')
    reference_time = min(requested_at, frame.demand.at, rule.values['ceiling'])
    group_versions = defaultdict(list)
    for ref, entry in list(frame.candidate_cards.items()):
        issue = entry.inspection_facts.get(rule.values['field'])
        family = entry.inspection_facts.get('family', '')
        if not family or type(issue) is not int or issue > reference_time:
            frame.reject(ref, 'inspection_edition')
        else:
            group_versions[family].append((issue, ref))
    for revisions in group_versions.values():
        latest = max(issue for issue, _ in revisions)
        for index, (issue, ref) in enumerate(sorted(revisions, key=lambda item: (-item[0], item[1]))):
            if index >= rule.values['tenure']:
                frame.reject(ref, 'inspection_edition')
                continue
            penalty = (latest - issue) / max(1, reference_time - issue)
            frame.candidate_cards[ref] = frame.candidate_cards[ref].vote('edition_currency', rule.weight * (1 - penalty),
                                                           edition_stamp=issue)




def check_reissue_age(record, maximum):
    measured = record.inspection_facts.get('reissue_age')
    if measured is None:
        return None
    maximum = number(maximum, 'max_issue_age', 0, 1_000_000)

    if measured > maximum:
        return None
    clearance = maximum - measured
    ratio = clearance / (16.0 + clearance)
    return 0.31 * ratio, {'units': 'days', 'observed': measured,
                               'request': maximum, 'constraint': 'max'}



def check_annex_count(record, minimum):
    measured = record.inspection_facts.get('annex_count')
    if measured is None:
        return None
    minimum = number(minimum, 'min_annexes', 0, 1_000_000)

    if measured < minimum:
        return None
    clearance = measured - minimum
    ratio = clearance / (2.0 + clearance)
    return 0.3 * ratio, {'units': 'parts', 'observed': measured,
                               'request': minimum, 'constraint': 'min'}



def check_inspection_coverage(record, minimum):
    measured = record.inspection_facts.get('inspection_coverage')
    if measured is None:
        return None
    minimum = number(minimum, 'min_inspection_coverage', 0, 1_000_000)

    if measured < minimum:
        return None
    clearance = measured - minimum
    ratio = clearance / (22.0 + clearance)
    return 0.33 * ratio, {'units': 'percent', 'observed': measured,
                               'request': minimum, 'constraint': 'min'}



def check_revisit_horizon(record, minimum):
    measured = record.inspection_facts.get('revisit_horizon')
    if measured is None:
        return None
    minimum = number(minimum, 'work_ticket_deadline', 0, 1_000_000)

    if measured < minimum:
        return None
    clearance = measured - minimum
    ratio = clearance / (5.0 + clearance)
    return 0.27 * ratio, {'units': 'days', 'observed': measured,
                               'request': minimum, 'constraint': 'min'}


def operational_constraints(frame):
    checks = (
        ('max_issue_age', check_reissue_age, 'reissue_age'),
        ('min_annexes', check_annex_count, 'annex_count'),
        ('min_inspection_coverage', check_inspection_coverage, 'inspection_coverage'),
        ('work_ticket_deadline', check_revisit_horizon, 'revisit_horizon'),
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
            explanations[field] = proof | {'field': metric, 'stage': 'maintenance_zone'}
            credibility.append(weight)
        else:
            frame.candidate_cards[ref] = entry.vote('maintenance_zone_measurements', sum(credibility), criteria=explanations)


def assess(frame, policies):
    operational_constraints(frame)
    evaluate_editions(frame, policies)
