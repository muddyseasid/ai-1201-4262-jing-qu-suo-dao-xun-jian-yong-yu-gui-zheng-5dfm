from ..schema import phrase, strings
from ..schema import number
from .contracts import FaultScope, applicable
from .scope import detect_negations


def scoped_negations(query, markers, labels, distance):
    negatives, _ = detect_negations(query, markers, labels, distance)
    return negatives


def _as_scopes(policies):
    """台账快照是原始 dict，卡片裁决阶段拿到的已是 FaultScope，统一归一化。"""
    return tuple(row if isinstance(row, FaultScope) else FaultScope.parse(row) for row in policies)


def negation_view(frame, policies):
    """按当前生效策略计算一次否定作用域，召回与卡片裁决共用同一结论。

    返回 (否定标记配置, 被否定故障词集合)；无生效策略时返回 None，
    调用方据此跳过否定处理。
    """
    settings = applicable(frame, _as_scopes(policies))
    if not settings:
        return None
    marks = settings[0].values
    query = phrase(frame.demand.query)
    negatives, _ = detect_negations(query, marks['negative'], marks['aliases'], marks['lookahead'])
    declarations = strings(frame.demand.inspection_facts.get('negated', []), 'negated')
    negatives.update(declarations)
    return marks, negatives


def evaluate_negations(frame, policies):
    view = negation_view(frame, policies)
    if view is None:
        return
    _, rejections = view
    # 否定只做剔除：被点名故障词命中卡片症状即淘汰，幸存者不因此增减分，
    # 保证被否词不改变入选位次。实际用于召回的词元由故障词典阶段写入 recall_terms。
    for reference, option in list(frame.candidate_cards.items()):
        if set(option.inspection_facts.get('symptoms', ())) & rejections:
            frame.reject(reference, 'negated_fault')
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
