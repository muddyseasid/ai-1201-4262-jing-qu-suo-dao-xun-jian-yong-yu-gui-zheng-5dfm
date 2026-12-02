from dataclasses import dataclass

from ..schema import ContractError, active, boolean, choices, instant, integer, key, number, phrase, strings, temporal, text


@dataclass(frozen=True, slots=True)
class FaultScope:
    ref: str
    lane: str
    weight: float
    starts: int
    ends: int | None
    values: dict

    @classmethod
    def parse(cls, row):
        unknown = row.keys() - {'ref', 'lane', 'weight', 'starts', 'ends'} - FIELDS.keys()
        if unknown:
            raise ContractError('unknown_policy_field', min(unknown))
        values = {field: check(row[field], field) for field, check in FIELDS.items() if field in row}
        for missing in sorted(REQUIRED - values.keys()):
            raise ContractError('missing_policy_field', missing)
        begin, end = temporal(row)
        return cls(key(row.get('ref'), 'ref'), key(row.get('lane', 'global'), 'lane'),
                   number(row.get('weight', 1), 'weight', -10, 10), begin, end, values)

    def dump(self):
        return dict(ref=self.ref, lane=self.lane, weight=self.weight, starts=self.starts, ends=self.ends, **self.values)


def applicable(frame, rows):
    lanes = {'global', frame.demand.scope}
    check_cards = [row for row in rows if active(row, frame.demand.at) and row.lane in lanes]
    return sorted(check_cards, key=lambda row: (row.lane != frame.demand.scope, -row.starts, row.ref))


def string_tags(value, name):
    return strings(value, name, lambda part, field: phrase(text(part, field, 72)))

FIELDS = {
    'negative': string_tags,
    'aliases': string_tags,
    'lookahead': lambda value, name: integer(value, name, 1, 20),
}

REQUIRED = frozenset(('negative', 'aliases', 'lookahead'))

def verify(row, existing):
    values = row.values
    if set(values['negative']) & set(values['aliases']):
        raise ContractError('negation_overlap', 'markers cannot be fault labels')
    for ref, prior_findings in existing.items():
        if ref == row.ref or prior_findings['lane'] != row.lane:
            continue
        past_end = prior_findings.get('ends')
        if (past_end is None or row.starts < past_end) and (row.ends is None or prior_findings['starts'] < row.ends):
            raise ContractError('overlapping_policy', ref)
