from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase

from liftlex.cli import SAMPLES, trace_case
from liftlex.desk import LiftDesk
from liftlex.schema import ContractError


class TestReleaseLifecycle(TestCase):
    def setUp(self):
        root = TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.filename = Path(root.name) / 'counter.sqlite'
        self.engine = LiftDesk(self.filename)
        self.sample = json.loads(SAMPLES.read_text(encoding='utf-8'))

    def test_store_is_wal(self):
        with self.engine.journal.transaction() as db:
            self.assertEqual(db.execute('PRAGMA journal_mode').fetchone()[0], 'wal')

    def test_stale_revision_does_not_publish(self):
        # TRAP-26: the second publisher observes a changed base and must reload.
        self.engine.publish(self.sample['seed'])
        losing = dict(self.sample['seed'], command='old-base')
        with self.assertRaises(ContractError) as seen:
            self.engine.publish(losing)
        self.assertEqual(seen.exception.code, 'revision_conflict')
        self.assertEqual(self.engine.status()['revision'], 1)

    def test_same_command_can_be_replayed_after_restart(self):
        first = self.engine.publish(self.sample['seed'])
        reopened = LiftDesk(self.filename)
        replay = reopened.publish(self.sample['seed'])
        self.assertTrue(replay['replayed'])
        self.assertEqual(replay['profiles'], first['profiles'])
        changed = dict(self.sample['seed'], reason='changed description')
        with self.assertRaises(ContractError) as seen:
            reopened.publish(changed)
        self.assertEqual(seen.exception.code, 'command_conflict')

    def test_request_does_not_inherit_previous_candidates(self):
        # TRAP-53: a different query evaluated next must not share a prior candidate frame.
        self.engine.publish(self.sample['seed'])
        original = self.sample['demand']
        first = self.engine.lookup(original)
        changed = original | {'query':'unrecognized phrase for this desk', 'scope':'unknown-desk', 'thread':None}
        self.engine.lookup(changed)
        again = self.engine.lookup(original)
        self.assertTrue(first['result'])
        self.assertEqual(first['result'], again['result'])
        self.assertEqual(first['profiles'], again['profiles'])

    def test_release_is_atomic_for_concurrent_publishers(self):
        self.engine.publish(self.sample['seed'])
        later = self.sample['change']
        def publish(item):
            try:
                return LiftDesk(self.filename).publish(item)['revision']
            except ContractError as error:
                return error.code
        revisions = [dict(later, command=f'publisher-{n}') for n in (0, 1)]
        with ThreadPoolExecutor(max_workers=2) as pool:
            observed = list(pool.map(publish, revisions))
        self.assertCountEqual(observed, [2, 'revision_conflict'])
        self.assertEqual(self.engine.lookup(self.sample['degraded'])['revision'], 2)

    def test_whole_release_carries_versions_to_receipt(self):
        record = trace_case(self.engine, self.sample)
        self.assertEqual([record[part]['revision'] for part in ('normal','degraded','recheck')], [1,2,3])
        self.assertTrue(record['normal']['result'])
        changed = record['change']['profiles']
        explained = {key: row['version'] for key, row in record['degraded']['profiles'].items()}
        self.assertEqual(changed, explained)
        self.assertGreaterEqual(sum(revision == 2 for revision in changed.values()), 3)
        rows = record['change']['rejected']['fault_thesaurus']
        self.assertEqual([row['code'] for row in rows], ['invalid_window','unmapped_supplier_unit'])
        self.assertEqual(record['restore']['restored_from'], 1)
        self.assertEqual(record['recheck']['profiles']['fault_thesaurus']['version'], 1)
        withdrawn = self.sample['change']['withdrawals']
        self.assertTrue(set(withdrawn).isdisjoint(item['ref'] for item in record['recheck']['result']))

    def test_cli_demo_uses_same_service_and_leaves_database_untouched(self):
        source = Path(__file__).resolve().parents[1] / 'src'
        result = subprocess.run([sys.executable, '-m', 'liftlex', '--db', str(self.filename), 'demo'],
                                cwd=source, check=True, capture_output=True, text=True, timeout=8)
        snapshot = json.loads(result.stdout)
        self.assertEqual(snapshot['degraded']['revision'], 2)
        self.assertEqual(self.engine.status()['revision'], 0)

    def test_incremental_postings_match_full_scan_for_active_profile(self):
        first = self.engine.publish(self.sample['seed'])
        changed = self.engine.publish(self.sample['change'])
        from liftlex.fault_thesaurus.service import index_rows
        with self.engine.journal.transaction() as db:
            active = self.engine.journal.read_profiles(db, changed['revision'])['fault_thesaurus']
            actual = {(row[0],row[1]) for row in db.execute(
                      'SELECT ref, token FROM postings WHERE stage=? AND profile=?', ('fault_thesaurus', active[0]))}
            self.assertSetEqual(actual, set(index_rows(active[2])))
            self.assertGreater(db.execute('SELECT count(*) FROM postings WHERE stage=? AND profile=?',
                                          ('fault_thesaurus', first['revision'])).fetchone()[0], 0)

    def test_negated_fault_neutralizes_recall_and_rank(self):
        # 被否故障词不进召回、不改位次：同一真实故障带不带否定从句，交付卡片与得分一致。
        self.engine.publish(self.sample['seed'])
        spoken = self.engine.lookup(self.sample['demand'])
        plain_request = dict(self.sample['demand'], query='上站 托索 磨耗')
        plain = self.engine.lookup(plain_request)
        self.assertEqual(spoken['context']['negated'], ['振动'])
        self.assertNotIn('无振动', spoken['context']['recall_terms'])
        self.assertEqual(
            [(card['check_card'], card['score']) for card in spoken['result']],
            [(card['check_card'], card['score']) for card in plain['result']],
        )
        for card in spoken['result']:
            self.assertNotIn('振动', card['symptoms'])

    def test_transition_without_comma_keeps_negation_scope(self):
        # 没有标点的转折词同样切断否定：否定仍被识别，转折后的真实故障正常交付。
        self.engine.publish(self.sample['seed'])
        request = dict(self.sample['demand'], query='无振动但是托索磨耗明显')
        outcome = self.engine.lookup(request)
        self.assertEqual(outcome['context']['negated'], ['振动'])
        self.assertTrue(outcome['result'])
        for card in outcome['result']:
            self.assertNotIn('振动', card['symptoms'])
