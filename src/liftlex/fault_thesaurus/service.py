from collections import Counter
import json

from ..schema import ContractError, encode, key
from ..inspection_cards.decisions import negation_view
from ..inspection_cards.scope import filter_recall_terms
from .contracts import FaultSheet, verify
from .retrieval import lexical_candidates

STAGE = 'fault_thesaurus'


def apply_patch(previous, changes, revision):
    stored = {row['ref']: row for row in previous}
    failed = []
    refs = Counter(row.get('ref') for row in changes if isinstance(row, dict) and isinstance(row.get('ref'), str))
    for position, change in enumerate(changes, 1):
        try:
            if not isinstance(change, dict):
                raise ContractError('invalid_row', 'expected an object')
            reference = key(change.get('ref'), 'ref')
            if refs[reference] > 1:
                raise ContractError('duplicate_patch_key', reference)
            if change.get('delete') is True:
                if change.keys() != {'ref', 'delete'}:
                    raise ContractError('ambiguous_tombstone', reference)
                if reference not in stored:
                    raise ContractError('missing_tombstone', reference)
                del stored[reference]
                continue
            record = FaultSheet.parse(change)
            verify(record, stored)
            stored[reference] = json.loads(encode(record.dump()))
        except ContractError as rejected:
            failed.append({'row': position, 'code': rejected.code, 'detail': str(rejected)})
    return [stored[ref] for ref in sorted(stored)], failed


def evaluate(frame, source):
    decoded = [FaultSheet.parse(row) for row in source]
    neutralize_recall(frame)
    lexical_candidates(frame, decoded)


def neutralize_recall(frame):
    """召回前剥离否定片段，被否故障词不得进入倒排匹配与秩融合排位。

    否定策略尚未发布时保持原检索词元，无策略场景行为不变；显式声明的
    ``negated`` 故障词与查询内否定片段一并摘除，转折后的真实故障词保留，
    词条别名扩展不受否定作用域影响。
    """
    policies = frame.internal.get('negation_policies')
    if not policies:
        return
    view = negation_view(frame, policies)
    if view is None:
        return
    marks, rejections = view
    original = frame.fault_terms
    surviving = filter_recall_terms(original, frame.demand.query,
                                    marks['negative'], marks['aliases'], marks['lookahead'])
    surviving = tuple(term for term in surviving if term not in rejections)
    frame.internal['negation_rejections'] = set(rejections)
    if surviving != original:
        frame.internal['recall_terms_before_negation'] = original
        frame.fault_terms = surviving
        frame.inspection_trace['recall_terms'] = list(surviving)


def index_rows(records):
    for record in records:
        item = FaultSheet.parse(record)
        for token in sorted(item.token_weights()):
            yield item.ref, token
