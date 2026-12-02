# 规则和回归索引

## 功能模块

| 模块 | 使用者动作 | 入口 | 核心文件 | 回归测试 |
|---|---|---|---|---|
| M1 lift_segments | 组合词条按业务域和有效期解析，再沿别名展开。 | `lift_segments.service` | `src/liftlex/lift_segments/rewrite.py` `src/liftlex/lift_segments/contracts.py` | `tests/test_lift_segments.py` |
| M2 fault_thesaurus | 维护倒排索引，并把业务域的独立召回与词语召回做秩融合。 | `fault_thesaurus.service` | `src/liftlex/fault_thesaurus/retrieval.py` `src/liftlex/fault_thesaurus/contracts.py` | `tests/test_fault_thesaurus.py` |
| M3 inspection_cards | 按否定词作用域排除相反的故障标签 | `inspection_cards.service` | `src/liftlex/inspection_cards/decisions.py` `src/liftlex/inspection_cards/contracts.py` | `tests/test_inspection_cards.py` |
| M4 negation_scope | 限定巡检卡适用的承载索或托索区段 | `negation_scope.service` | `src/liftlex/negation_scope/decisions.py` `src/liftlex/negation_scope/contracts.py` | `tests/test_negation_scope.py` |
| M5 maintenance_zone | 只保留已签发且年款最新的巡检卡 | `maintenance_zone.service` | `src/liftlex/maintenance_zone/decisions.py` `src/liftlex/maintenance_zone/contracts.py` | `tests/test_maintenance_zone.py` |
| M6 edition_control | 按症状位置与故障检查项的覆盖关系评分 | `edition_control.service` | `src/liftlex/edition_control/decisions.py` `src/liftlex/edition_control/contracts.py` | `tests/test_edition_control.py` |
| M7 inspection_digest | 按交付门槛生成业务动作，附参考数据和诊断。 | `inspection_digest.service` | `src/liftlex/inspection_digest/publication.py` `src/liftlex/inspection_digest/contracts.py` | `tests/test_inspection_digest.py` |

## 边界回归

| 编号 | 业务边界 | 处理位置 | 测试 |
|---|---|---|---|
| TRAP-54 | 更新词条后下一次检索使用新展开。 | `src/liftlex/lift_segments/rewrite.py` | `tests/test_lift_segments.py::TestBusinessRules::test_replacement_drops_previous_expansion` |
| TRAP-50 | 两个召回通道用名次合并，重复候选未重复占位。 | `src/liftlex/fault_thesaurus/retrieval.py` | `tests/test_fault_thesaurus.py::TestBusinessRules::test_reciprocal_ranking` |
| TRAP-42 | 未来版本及撤回记录被排除。 | `src/liftlex/fault_thesaurus/retrieval.py` | `tests/test_fault_thesaurus.py::TestBusinessRules::test_visibility_clock` |
| TRAP-43 | 没有可交付候选时给出空动作和原因。 | `src/liftlex/inspection_digest/publication.py` | `tests/test_inspection_digest.py::TestBusinessRules::test_empty_decision` |
| TRAP-53 | 同条业务记录重放时其他写请求不会改写结果；重排在预期版本中确定。 | `src/liftlex/desk.py` | `tests/test_release_lifecycle.py::TestReleaseLifecycle::test_request_does_not_inherit_previous_candidates` |
| TRAP-26 | 两个调用方不能用同一旧版本各自推进发布。 | `src/liftlex/desk.py` | `tests/test_release_lifecycle.py::TestReleaseLifecycle::test_stale_revision_does_not_publish` |
| TRAP-14 | 同一批内重复业务键被一并隔离。 | `src/liftlex/lift_segments/service.py` | `tests/test_lift_segments.py::TestBusinessRules::test_reject_duplicate_references` |
| TRAP-45 | 归一后的否定词保持在原有句组范围；无标点的转折词同样切断作用域。 | `src/liftlex/inspection_cards/scope.py` | `tests/test_inspection_cards.py::TestBusinessRules::test_clause_boundaries` `tests/test_negation_scope_text.py` |
| TRAP-46 | 被否故障词在召回前从检索词元剥离，不进入倒排匹配与秩融合，幸存卡片位次不随否定改变。 | `src/liftlex/fault_thesaurus/service.py` `src/liftlex/inspection_cards/scope.py` | `tests/test_fault_thesaurus.py::TestBusinessRules::test_negated_term_is_stripped_before_recall` `tests/test_release_lifecycle.py::TestReleaseLifecycle::test_negated_fault_neutralizes_recall_and_rank` |
| TRAP-47 | 否定是纯过滤器：命中被否症状的卡片淘汰，幸存者不获得否定相关加减分。 | `src/liftlex/inspection_cards/decisions.py` | `tests/test_inspection_cards.py::TestBusinessRules::test_negation_is_a_pure_filter_with_no_rank_vote` |
