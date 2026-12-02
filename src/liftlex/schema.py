from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field, replace
import hashlib
import json
import math
import re
import time
import unicodedata


class ContractError(ValueError):
    def __init__(self, code: str, detail: str):
        super().__init__(detail)
        self.code = code


def encode(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)


def checksum(value):
    return hashlib.sha256(encode(value).encode('utf-8')).hexdigest()


def phrase(value):
    normalized = unicodedata.normalize('NFKC', value).casefold()
    return ' '.join(normalized.split())


def terms(value):
    return tuple(dict.fromkeys(re.findall(r'[^\W_]+', phrase(value))))


def text(value, field, limit=200):
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise ContractError('invalid_text', field)
    if any(0xD800 <= ord(char) <= 0xDFFF for char in value):
        raise ContractError('invalid_text', field)
    return value.strip()


def key(value, name='key'):
    value = text(value, name, 96)
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._:-]{0,95}', value):
        raise ContractError('invalid_key', name)
    return value


def integer(value, name, lower, upper):
    if type(value) is not int or not lower <= value <= upper:
        raise ContractError('invalid_integer', name)
    return value


def number(value, name, lower, upper):
    if type(value) not in (float, int) or not lower <= value <= upper:
        raise ContractError('invalid_number', name)
    return float(value)


def choices(value, name, allowed):
    if not isinstance(value, str) or value not in allowed:
        raise ContractError('invalid_choice', name)
    return value


def boolean(value, name):
    if type(value) is not bool:
        raise ContractError('invalid_boolean', name)
    return value


def strings(value, name, normalizer=text):
    if not isinstance(value, (list, tuple)) or len(value) > 32:
        raise ContractError('invalid_list', name)
    return tuple(dict.fromkeys(normalizer(item, name) for item in value))


def instant(value, name):
    return integer(value, name, 0, 32_503_680_000)


def temporal(row):
    begin = instant(row.get('starts', 0), 'starts')
    end = row.get('ends')
    if end is not None and instant(end, 'ends') <= begin:
        raise ContractError('invalid_window', 'ends must be strictly later than starts')
    return begin, end


@dataclass(frozen=True, slots=True)
class InspectionQuery:
    query: str
    at: int
    actor: str
    scope: str
    limit: int
    inspection_facts: dict
    thread: str | None

    @classmethod
    def parse(cls, raw, actor=None):
        unknown = raw.keys() - {'query', 'at', 'actor', 'scope', 'limit', 'facts', 'thread'}
        if unknown:
            raise ContractError('unknown_request_field', min(unknown))
        inspection_facts = raw.get('facts', {})
        if not isinstance(inspection_facts, dict) or len(inspection_facts) > 24:
            raise ContractError('invalid_facts', 'facts must be an object with at most 24 fields')
        claimed_actor = raw.get('actor', actor or 'operator')
        if actor is not None and claimed_actor != actor:
            raise ContractError('actor_mismatch', 'the request actor is determined by the gateway')
        return cls(
            text(raw.get('query'), 'query', 480),
            instant(raw.get('at', int(time.time())), 'at'),
            key(claimed_actor, 'actor'),
            key(raw.get('scope', 'desk'), 'scope'),
            integer(raw.get('limit', 5), 'limit', 1, 20),
            validate_request_filters(inspection_facts),
            key(raw['thread'], 'thread') if raw.get('thread') is not None else None,
        )


@dataclass(frozen=True, slots=True)
class InspectionCard:
    ref: str
    label: str
    group: str
    inspection_facts: dict
    votes: tuple[tuple[str, float], ...] = ()

    @property
    def score(self):
        return math.fsum(weight for _, weight in self.votes)

    def vote(self, name, amount, **updates):
        return replace(self, votes=(*self.votes, (name, amount)), inspection_facts=self.inspection_facts | updates)

    def deliver(self, fields):
        result = {'ref': self.ref, 'label': self.label, 'group': self.group, 'score': round(self.score, 8),
                  'signals': {key: round(weight, 8) for key, weight in self.votes}}
        result.update({name: self.inspection_facts[name] for name in fields if name in self.inspection_facts})
        return result


@dataclass(slots=True)
class FaultReview:
    demand: InspectionQuery
    fault_terms: tuple[str, ...] = ()
    candidate_cards: dict[str, InspectionCard] = field(default_factory=dict)
    check_issues: Counter = field(default_factory=Counter)
    card_editions: dict = field(default_factory=dict)
    prior_findings: dict = field(default_factory=dict)
    feedback: dict = field(default_factory=dict)
    internal: dict = field(default_factory=dict)
    indexed: set[str] | None = None
    withdrawn: set[str] = field(default_factory=set)
    inspection_trace: dict = field(default_factory=dict)
    check_cards: list[dict] = field(default_factory=list)

    def __post_init__(self):
        self.fault_terms = self.fault_terms or terms(self.demand.query)

    def reject(self, reference, reason):
        if self.candidate_cards.pop(reference, None) is not None:
            self.check_issues[reason] += 1

    def ordered(self):
        return sorted(self.candidate_cards.values(), key=lambda entry: (-entry.score, entry.ref))


def active(row, at):
    return row.starts <= at and (row.ends is None or at < row.ends)



def amount(raw, label, minimum, maximum, precision):
    measurement = number(raw, label, minimum, maximum)
    quantized = round(measurement, precision)
    if abs(quantized - measurement) > 1e-9:
        raise ContractError('invalid_precision', label)
    return quantized


def measurements(raw, name):
    if not isinstance(raw, (list,tuple)) or len(raw) != 3:
        raise ContractError('invalid_dimensions', name)
    return tuple(amount(edge, name, .1, 2000, 2) for edge in raw)


def validate_request_filters(submitted):
    checked = {}
    if 'segment' in submitted:
        segment = submitted['segment']
        checked['segment'] = (text(segment, 'segment', 96) if isinstance(segment, str) else strings(segment, 'segment'))
    if 'observed' in submitted:
        observed = submitted['observed']
        checked['observed'] = strings(observed, 'observed')
    if 'tower_codes' in submitted:
        tower_codes = submitted['tower_codes']
        checked['tower_codes'] = strings(tower_codes, 'tower_codes')
    if 'inspection_at' in submitted:
        inspection_at = submitted['inspection_at']
        checked['inspection_at'] = instant(inspection_at, 'inspection_at')
    if 'negated' in submitted:
        negated = submitted['negated']
        checked['negated'] = strings(negated, 'negated')
    if 'service_scope' in submitted:
        service_scope = submitted['service_scope']
        checked['service_scope'] = text(service_scope, 'service_scope', 120)
    if 'minimum_run' in submitted:
        minimum_run = submitted['minimum_run']
        checked['minimum_run'] = amount(minimum_run, 'minimum_run', 0, 25000, 3)
    if 'route_grade' in submitted:
        route_grade = submitted['route_grade']
        checked['route_grade'] = amount(route_grade, 'route_grade', 0, 360, 3)
    if 'max_overhaul_delay' in submitted:
        max_overhaul_delay = submitted['max_overhaul_delay']
        checked['max_overhaul_delay'] = amount(max_overhaul_delay, 'max_overhaul_delay', 0, 18250, 0)
    if 'maximum_wear' in submitted:
        maximum_wear = submitted['maximum_wear']
        checked['maximum_wear'] = amount(maximum_wear, 'maximum_wear', 0, 3000, 3)
    if 'minimum_depth' in submitted:
        minimum_depth = submitted['minimum_depth']
        checked['minimum_depth'] = amount(minimum_depth, 'minimum_depth', 0, 3000, 3)
    if 'reference_pulse' in submitted:
        reference_pulse = submitted['reference_pulse']
        checked['reference_pulse'] = amount(reference_pulse, 'reference_pulse', 0, 10000, 3)
    if 'min_hits' in submitted:
        min_hits = submitted['min_hits']
        checked['min_hits'] = amount(min_hits, 'min_hits', 0, 10000, 0)
    if 'target_support_height' in submitted:
        target_support_height = submitted['target_support_height']
        checked['target_support_height'] = amount(target_support_height, 'target_support_height', 0, 25000, 3)
    if 'max_skew' in submitted:
        max_skew = submitted['max_skew']
        checked['max_skew'] = amount(max_skew, 'max_skew', 0, 360, 3)
    if 'required_visit_hours' in submitted:
        required_visit_hours = submitted['required_visit_hours']
        checked['required_visit_hours'] = amount(required_visit_hours, 'required_visit_hours', 0, 3000, 3)
    if 'expected_share' in submitted:
        expected_share = submitted['expected_share']
        checked['expected_share'] = amount(expected_share, 'expected_share', 0, 100, 3)
    if 'max_issue_age' in submitted:
        max_issue_age = submitted['max_issue_age']
        checked['max_issue_age'] = amount(max_issue_age, 'max_issue_age', 0, 18250, 0)
    if 'min_annexes' in submitted:
        min_annexes = submitted['min_annexes']
        checked['min_annexes'] = amount(min_annexes, 'min_annexes', 0, 10000, 0)
    if 'min_inspection_coverage' in submitted:
        min_inspection_coverage = submitted['min_inspection_coverage']
        checked['min_inspection_coverage'] = amount(min_inspection_coverage, 'min_inspection_coverage', 0, 100, 3)
    if 'work_ticket_deadline' in submitted:
        work_ticket_deadline = submitted['work_ticket_deadline']
        checked['work_ticket_deadline'] = amount(work_ticket_deadline, 'work_ticket_deadline', 0, 18250, 0)
    if 'max_response_days' in submitted:
        max_response_days = submitted['max_response_days']
        checked['max_response_days'] = amount(max_response_days, 'max_response_days', 0, 18250, 0)
    if 'max_location_error' in submitted:
        max_location_error = submitted['max_location_error']
        checked['max_location_error'] = amount(max_location_error, 'max_location_error', 0, 3000, 3)
    if 'spare_diam' in submitted:
        spare_diam = submitted['spare_diam']
        checked['spare_diam'] = amount(spare_diam, 'spare_diam', 0, 3000, 3)
    if 'min_motion_markers' in submitted:
        min_motion_markers = submitted['min_motion_markers']
        checked['min_motion_markers'] = amount(min_motion_markers, 'min_motion_markers', 0, 10000, 0)
    extras = submitted.keys() - checked.keys()
    if extras:
        raise ContractError('unknown_business_field', min(extras))
    return checked

def extract_measurements(row):
    resolved = {}
    if 'track_length' in row:
        track_length = row['track_length']
        resolved['track_length'] = amount(track_length, 'track_length', 0, 25000, 3)
    if 'grade_angle' in row:
        grade_angle = row['grade_angle']
        resolved['grade_angle'] = amount(grade_angle, 'grade_angle', 0, 360, 3)
    if 'last_overhaul' in row:
        last_overhaul = row['last_overhaul']
        resolved['last_overhaul'] = amount(last_overhaul, 'last_overhaul', 0, 18250, 0)
    if 'wear_width' in row:
        wear_width = row['wear_width']
        resolved['wear_width'] = amount(wear_width, 'wear_width', 0, 3000, 3)
    if 'fault_depth' in row:
        fault_depth = row['fault_depth']
        resolved['fault_depth'] = amount(fault_depth, 'fault_depth', 0, 3000, 3)
    if 'pulse_range' in row:
        pulse_range = row['pulse_range']
        resolved['pulse_range'] = amount(pulse_range, 'pulse_range', 0, 10000, 3)
    if 'evidence_count' in row:
        evidence_count = row['evidence_count']
        resolved['evidence_count'] = amount(evidence_count, 'evidence_count', 0, 10000, 0)
    if 'segment_height' in row:
        segment_height = row['segment_height']
        resolved['segment_height'] = amount(segment_height, 'segment_height', 0, 25000, 3)
    if 'support_skew' in row:
        support_skew = row['support_skew']
        resolved['support_skew'] = amount(support_skew, 'support_skew', 0, 360, 3)
    if 'access_hours' in row:
        access_hours = row['access_hours']
        resolved['access_hours'] = amount(access_hours, 'access_hours', 0, 3000, 3)
    if 'load_share' in row:
        load_share = row['load_share']
        resolved['load_share'] = amount(load_share, 'load_share', 0, 100, 3)
    if 'reissue_age' in row:
        reissue_age = row['reissue_age']
        resolved['reissue_age'] = amount(reissue_age, 'reissue_age', 0, 18250, 0)
    if 'annex_count' in row:
        annex_count = row['annex_count']
        resolved['annex_count'] = amount(annex_count, 'annex_count', 0, 10000, 0)
    if 'inspection_coverage' in row:
        inspection_coverage = row['inspection_coverage']
        resolved['inspection_coverage'] = amount(inspection_coverage, 'inspection_coverage', 0, 100, 3)
    if 'revisit_horizon' in row:
        revisit_horizon = row['revisit_horizon']
        resolved['revisit_horizon'] = amount(revisit_horizon, 'revisit_horizon', 0, 18250, 0)
    if 'response_days' in row:
        response_days = row['response_days']
        resolved['response_days'] = amount(response_days, 'response_days', 0, 18250, 0)
    if 'position_error' in row:
        position_error = row['position_error']
        resolved['position_error'] = amount(position_error, 'position_error', 0, 3000, 3)
    if 'bearing_diam' in row:
        bearing_diam = row['bearing_diam']
        resolved['bearing_diam'] = amount(bearing_diam, 'bearing_diam', 0, 3000, 3)
    if 'motion_markers' in row:
        motion_markers = row['motion_markers']
        resolved['motion_markers'] = amount(motion_markers, 'motion_markers', 0, 10000, 0)
    return resolved
