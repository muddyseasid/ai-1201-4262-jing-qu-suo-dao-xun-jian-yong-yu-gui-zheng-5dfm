import json
from pathlib import Path
from unittest import TestCase

from liftlex.schema import InspectionQuery, InspectionCard, FaultReview
from liftlex.inspection_cards import service
from liftlex.inspection_cards import decisions as engine


DATA = json.loads((Path(__file__).resolve().parents[1] / 'sample_data' / 'field_inspection_cards.json').read_text(encoding='utf-8'))
ROWS = DATA['seed']['operations']['inspection_cards']
BASE_FACTS = ('segment', 'observed', 'tower_codes', 'inspection_at')
CLOCK = DATA['demand']['at']


def incoming(at=CLOCK, **inspection_facts):
    request = DATA['demand'] | {'at': at, 'facts': {name: value for name, value in DATA['demand']['facts'].items()
                                                    if name in BASE_FACTS} | inspection_facts}
    return FaultReview(InspectionQuery.parse(request))



def ready(values, **request):
    frame = incoming(**request)
    frame.candidate_cards['option'] = InspectionCard('option','candidate','north',values)
    return frame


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


    def test_clause_boundaries(self):
        # TRAP-45: normalized punctuation preserves the span of a negation.
        result = engine.scoped_negations('无　振动，振动 正常', ['无'], ['振动'], 2)
        self.assertEqual(result, {'振动'})
        self.assertEqual(engine.scoped_negations('无 温差，振动', ['无'], ['振动'], 3), set())

    def test_transition_without_punctuation_ends_scope(self):
        # 没有句中标点时，转折词同样切断否定，转折后的真实故障不被误删。
        self.assertEqual(engine.scoped_negations('无振动但是磨耗明显', ['无'], ['振动'], 2), {'振动'})
        self.assertEqual(engine.scoped_negations('磨耗明显，但无振动', ['无'], ['振动'], 2), {'振动'})

    def test_negation_is_a_pure_filter_with_no_rank_vote(self):
        # 被否词只淘汰命中卡片，幸存者不获得 fault_alignment 之类的额外分。
        data = ready({'symptoms': ['wear']})
        service.evaluate(data, ROWS)
        card = data.candidate_cards['option']
        self.assertIn('option', data.candidate_cards)
        self.assertEqual([name for name, _ in card.votes], [])
        self.assertEqual(data.inspection_trace['negated'], ['振动'])

    def test_given_negation_removes_wrong_card(self):
        data = ready({'symptoms': ['vibration']}, **{'negated':['vibration']})
        service.evaluate(data, ROWS)
        self.assertEqual(data.check_issues['negated_fault'], 1)

    def test_nonnegative_fault_survives(self):
        data = ready({'symptoms': ['wear']})
        service.evaluate(data, ROWS)
        self.assertIn('option', data.candidate_cards)
