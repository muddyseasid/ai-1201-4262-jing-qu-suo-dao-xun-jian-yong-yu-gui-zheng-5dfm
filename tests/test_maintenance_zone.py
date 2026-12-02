import json
from pathlib import Path
from unittest import TestCase

from liftlex.schema import InspectionQuery, InspectionCard, FaultReview
from liftlex.maintenance_zone import service
from liftlex.maintenance_zone import decisions as engine


DATA = json.loads((Path(__file__).resolve().parents[1] / 'sample_data' / 'field_inspection_cards.json').read_text(encoding='utf-8'))
ROWS = DATA['seed']['operations']['maintenance_zone']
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


    def test_blocks_future_edition(self):
        field = ROWS[0]['field']
        future = ready({'family': 'series', field: CLOCK+1})
        service.evaluate(future, ROWS)
        self.assertEqual(future.check_issues['inspection_edition'], 1)

    def test_selects_newest_for_family(self):
        field = ROWS[0]['field']
        trial = ready({'family': 'series', field: CLOCK-1})
        for ref in ('old', 'earlier'):
            trial.candidate_cards[ref] = InspectionCard(ref, 'old', 'north', {'family':'series', field:CLOCK-30})
        service.evaluate(trial, ROWS)
        self.assertEqual(trial.candidate_cards['option'].inspection_facts['edition_stamp'], CLOCK-1)
        self.assertEqual(len(trial.candidate_cards), ROWS[0]['tenure'])

    def test_plain_query_cannot_read_ahead(self):
        field = ROWS[0]['field']
        too_soon = ready({'family':'series', field:CLOCK+2}, **{'inspection_at': CLOCK+300})
        service.evaluate(too_soon, ROWS)
        self.assertNotIn('option', too_soon.candidate_cards)
