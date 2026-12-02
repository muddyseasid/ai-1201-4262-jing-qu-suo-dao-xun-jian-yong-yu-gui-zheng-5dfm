from unittest import TestCase

from liftlex.inspection_cards import scope


MARKS = ('无', '未见', 'without', 'no')
LABELS = ('振动', 'vibration')


class TestNegationScope(TestCase):
    def test_punctuation_closes_scope(self):
        # TRAP-45: 归一后的否定词保持在原有句组范围。
        self.assertEqual(scope.scoped_negations('无　振动，振动 正常', MARKS, LABELS, 2), {'振动'})
        self.assertEqual(scope.scoped_negations('无 温差，振动', MARKS, LABELS, 3), set())
        self.assertEqual(scope.scoped_negations('无振动；振动超标', MARKS, LABELS, 2), {'振动'})

    def test_transition_without_punctuation_closes_scope(self):
        # 转折词即使没有句中标点也切断否定，转折后的真实故障不被误删。
        self.assertEqual(scope.scoped_negations('无振动但是磨耗明显', MARKS, LABELS, 2), {'振动'})
        self.assertEqual(scope.scoped_negations('磨耗明显，但无振动', MARKS, LABELS, 2), {'振动'})
        self.assertEqual(scope.scoped_negations('无振动，但是磨耗明显', MARKS, LABELS, 2), {'振动'})
        self.assertEqual(scope.scoped_negations('no vibration but wear', MARKS, LABELS, 2), {'vibration'})

    def test_reasserted_fault_after_boundary_keeps_positive(self):
        # 同名故障在转折/标点后重新出现时保持肯定，不被前一个否定带走。
        result = scope.scoped_negations('无振动，振动又出现', MARKS, LABELS, 2)
        self.assertEqual(result, {'振动'})
        self.assertIn('振动又出现', scope.neutral_terms('无振动，振动又出现', MARKS, LABELS, 2))

    def test_attached_marker_label_forms(self):
        self.assertEqual(scope.scoped_negations('未见振动', MARKS, LABELS, 2), {'振动'})
        self.assertEqual(scope.scoped_negations('线路无振动，但轴承有振动', MARKS, LABELS, 2), {'振动'})
        # 否定标记与故障词之间隔着其他文字时不算粘连，也不跨词作用。
        self.assertEqual(scope.scoped_negations('未见异常，轴承振动', MARKS, LABELS, 2), set())

    def test_lookahead_does_not_cross_clause(self):
        self.assertEqual(scope.scoped_negations('无温差，振动', MARKS, LABELS, 3), set())

    def test_neutral_terms_drops_negated_fragment_only(self):
        self.assertEqual(scope.neutral_terms('no vibration, but wear', MARKS, LABELS, 2), ('wear',))
        self.assertEqual(scope.neutral_terms('无振动；磨耗明显', MARKS, LABELS, 2), ('磨耗明显',))
        # 转折后的肯定词保留，否定片段与转折词都不进召回。
        self.assertEqual(scope.neutral_terms('无振动但是磨耗明显', MARKS, LABELS, 2), ('磨耗明显',))

    def test_filter_recall_terms_handles_fused_cjk_runs(self):
        # 中文整段粘连成一个检索词元时，覆盖否定片段的词元被整体摘除。
        terms = ('无振动但是磨耗明显', 'running', 'line')
        kept = scope.filter_recall_terms(terms, '无振动但是磨耗明显', MARKS, LABELS, 2)
        self.assertEqual(kept, ('running', 'line'))

    def test_filter_recall_terms_keeps_glossary_expansions(self):
        # 词典别名扩展不在口述原文中，否定作用域不应误伤。
        terms = ('无振动', '索道巡查', 'running-line')
        kept = scope.filter_recall_terms(terms, '磨耗，无振动', MARKS, LABELS, 2)
        self.assertEqual(kept, ('索道巡查', 'running-line'))

    def test_bare_marker_uses_equality_only(self):
        # 单字否定标记只精确匹配，不能因为包含「无」就删掉「无条件」这类正常词。
        terms = ('无条件', '磨耗')
        kept = scope.filter_recall_terms(terms, '无条件开机，磨耗', MARKS, LABELS, 2)
        self.assertEqual(kept, ('无条件', '磨耗'))

    def test_filter_recall_terms_keeps_positive_token(self):
        terms = ('无振动', '振动又出现', '磨耗')
        kept = scope.filter_recall_terms(terms, '无振动，振动又出现，磨耗', MARKS, LABELS, 2)
        self.assertEqual(kept, ('振动又出现', '磨耗'))
