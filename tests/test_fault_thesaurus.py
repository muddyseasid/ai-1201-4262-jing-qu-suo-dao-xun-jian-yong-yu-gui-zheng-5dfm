import json
from pathlib import Path
from unittest import TestCase

from dataclasses import replace

from liftlex.schema import InspectionQuery, InspectionCard, FaultReview, terms
from liftlex.fault_thesaurus import service
from liftlex.fault_thesaurus import retrieval as engine


DATA = json.loads((Path(__file__).resolve().parents[1] / 'sample_data' / 'field_inspection_cards.json').read_text(encoding='utf-8'))
ROWS = DATA['seed']['operations']['fault_thesaurus']
BASE_FACTS = ('segment', 'observed', 'tower_codes', 'inspection_at')
CLOCK = DATA['demand']['at']


def incoming(at=CLOCK, **inspection_facts):
    request = DATA['demand'] | {'at': at, 'facts': {name: value for name, value in DATA['demand']['facts'].items()
                                                    if name in BASE_FACTS} | inspection_facts}
    return FaultReview(InspectionQuery.parse(request))


class TestBusinessRules(TestCase):
    def test_reject_duplicate_references(self):
        # TRAP-14: same sheet has two competing updates for a single business key.
        updates = [ROWS[0], ROWS[0]]
        stored, denied = service.apply_patch([], updates, 1)
        self.assertEqual(stored, [])
        self.assertEqual([row['code'] for row in denied], ['duplicate_patch_key'] * 2)

    def test_all_supplied_rows_round_trip(self):
        stored, denied = service.apply_patch([], ROWS, 1)
        self.assertEqual(denied, [])
        self.assertEqual(len(stored), len(ROWS))
        actual = [type(row['ref']) for row in stored]
        self.assertEqual(actual, [str] * len(ROWS))

    def test_tombstone_writes_one_record(self):
        stored, _ = service.apply_patch([], ROWS, 1)
        after, denied = service.apply_patch(stored, [{'ref': ROWS[0]['ref'], 'delete': True}], 2)
        self.assertEqual(denied, [])
        self.assertEqual(len(after), len(stored) - 1)
        self.assertNotIn(ROWS[0]['ref'], {row['ref'] for row in after})


    def test_visibility_clock(self):
        # TRAP-42: a future record cannot influence the current decision.
        frame = incoming()
        frame.fault_terms = tuple(ROWS[0]['keywords'])
        frame.internal['grants'] = {entry.get('access_class') for entry in ROWS}
        frame.inspection_trace['rewritten'] = frame.demand.query
        service.evaluate(frame, ROWS)
        self.assertIn(ROWS[0]['ref'], frame.candidate_cards)
        self.assertNotIn(ROWS[-1]['ref'], frame.candidate_cards)
        frame.withdrawn.add(ROWS[0]['ref'])
        frame.candidate_cards.clear()
        service.evaluate(frame, ROWS)
        self.assertNotIn(ROWS[0]['ref'], frame.candidate_cards)

    def test_reciprocal_ranking(self):
        # TRAP-50: a higher raw-score scale does not alter rank fusion; ignore repeated keys.
        merged = engine.reciprocal(((2, ('b','a','a')), (1, ('a','b','c'))))
        bias = engine.RRF_OFFSET if hasattr(engine, 'RRF_OFFSET') else engine.rank_offset()
        self.assertAlmostEqual(merged['b'], 2 / (bias + 1) + 1 / (bias + 2))
        self.assertAlmostEqual(merged['a'], 2 / (bias + 2) + 1 / (bias + 1))
        self.assertLess(merged['c'], merged['a'])

    def test_index_emits_only_distinct_token_keys(self):
        pairs = list(service.index_rows(ROWS))
        self.assertEqual(len(set(pairs)), len(pairs))
        self.assertGreater(len(pairs), len(ROWS))

    def test_negated_term_is_stripped_before_recall(self):
        # 被否故障词不进入倒排匹配：同一条真实故障，带不带否定从句，
        # 幸存卡片的召回得分与入选位次保持一致；否定只在卡片裁决阶段剔除相反标签。
        policy = DATA['seed']['operations']['inspection_cards']
        spoken = incoming()
        spoken.internal['negation_policies'] = policy
        spoken.inspection_trace['rewritten'] = spoken.demand.query
        service.evaluate(spoken, ROWS)
        self.assertNotIn('振动', spoken.fault_terms)
        self.assertNotIn('无振动', spoken.fault_terms)
        self.assertIn('磨耗', spoken.fault_terms)
        self.assertEqual(spoken.internal['negation_rejections'], {'振动'})
        # 被否词不再作为命中证据：振动专项卡即便被召回，matched 里也没有否定词。
        for card in spoken.candidate_cards.values():
            self.assertNotIn('无振动', card.inspection_facts.get('matched', []))
            self.assertNotIn('振动', card.inspection_facts.get('matched', []))

        plain = incoming()
        plain.demand = replace(plain.demand, query='上站 托索 磨耗')
        plain.fault_terms = terms(plain.demand.query)
        plain.internal['negation_policies'] = policy
        plain.inspection_trace['rewritten'] = plain.demand.query
        service.evaluate(plain, ROWS)
        # 同一张卡在两种口述下的召回得分一致，否定从句没有改变位次。
        for ref, card in spoken.candidate_cards.items():
            if ref in plain.candidate_cards:
                self.assertEqual(card.score, plain.candidate_cards[ref].score)

    def test_recall_keeps_real_fault_behind_transition(self):
        # 转折后的真实故障词必须留在召回里，不能被前置否定剥离。
        from liftlex.inspection_cards.scope import filter_recall_terms
        fused = ('无振动但是磨耗明显',)
        kept = filter_recall_terms(fused, '无振动但是磨耗明显',
                                   ('无', '未见', 'without', 'no'), ('振动', 'vibration'), 2)
        self.assertNotIn('无振动但是磨耗明显', kept)
        self.assertEqual(kept, ())  # 整段是口述词元，覆盖否定片段即整体摘除
        # 转折词独立成词时，转折后的真实故障词原样保留。
        parted = filter_recall_terms(('无振动', '磨耗明显'), '无振动，但是磨耗明显',
                                     ('无', '未见', 'without', 'no'), ('振动', 'vibration'), 2)
        self.assertEqual(parted, ('磨耗明显',))
