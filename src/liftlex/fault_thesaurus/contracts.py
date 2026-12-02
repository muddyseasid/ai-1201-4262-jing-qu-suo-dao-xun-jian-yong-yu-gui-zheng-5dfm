from collections import defaultdict
from dataclasses import dataclass
from math import log1p

from ..schema import ContractError, amount, extract_measurements, instant, integer, key, number, phrase, strings, temporal, terms, text


@dataclass(frozen=True, slots=True)
class FaultSheet:
    ref: str
    label: str
    group: str
    field: str
    keywords: tuple[str, ...]
    starts: int
    ends: int | None
    quality: float
    inspection_facts: dict

    @classmethod
    def parse(cls, row):
        row = append_supplier_record(row)
        unexpected = row.keys() - {'ref', 'label', 'group', 'field', 'keywords', 'starts', 'ends', 'quality'} - ROW_FIELDS.keys()
        if unexpected:
            raise ContractError('unknown_listing_field', min(unexpected))
        starts, ends = temporal(row)
        label = text(row.get('label'), 'label', 160)
        field = text(row.get('field', label), 'field', 700)
        keywords = strings(row.get('keywords', []), 'keywords', lambda v, n: phrase(text(v, n)))
        inspection_facts = {name: check(row[name], name) for name, check in ROW_FIELDS.items() if name in row}
        inspection_facts.update(extract_measurements(row))
        missing = REQUIRED - inspection_facts.keys()
        if missing:
            raise ContractError('missing_listing_field', min(missing))
        return cls(key(row.get('ref'), 'ref'), label, key(row.get('group'), 'group'), field, keywords,
                   starts, ends, number(row.get('quality', .5), 'quality', 0, 1), inspection_facts)

    def dump(self):
        return dict(ref=self.ref, label=self.label, group=self.group, field=self.field, keywords=list(self.keywords),
                    starts=self.starts, ends=self.ends, quality=self.quality, **self.inspection_facts)

    def token_weights(self):
        exact = terms(self.label)
        alias = {token for field in self.keywords for token in terms(field)}
        notes = set(terms(self.field))
        weighted = {token: .35 for token in notes}
        weighted.update({token: 1.15 for token in alias})
        weighted.update({token: 2.0 for token in exact})
        return weighted


def string_tags(value, name):
    return strings(value, name, lambda part, field: phrase(text(part, field, 72)))

ROW_FIELDS = {
    'source_trace': lambda value, name: validate_supplier_trace(value, name),
    'search_hint': string_tags,
    'location_code': key,
    'display_note': key,
    'queue_depth': lambda value, name: integer(value, name, 0, 86_400),
    'available_units': lambda value, name: integer(value, name, 0, 86_400),
    'received_at': instant,
    'source_marker': key,
    'secondary_aliases': string_tags,
    'symptoms': string_tags,
    'segments': string_tags,
    'family': key,
    'issued_at': instant,
    'deviations': string_tags,
    'track_length': lambda value, name: number(value, name, 0, 1_000_000),
    'grade_angle': lambda value, name: number(value, name, 0, 1_000_000),
    'last_overhaul': lambda value, name: number(value, name, 0, 1_000_000),
    'wear_width': lambda value, name: number(value, name, 0, 1_000_000),
    'fault_depth': lambda value, name: number(value, name, 0, 1_000_000),
    'pulse_range': lambda value, name: number(value, name, 0, 1_000_000),
    'evidence_count': lambda value, name: number(value, name, 0, 1_000_000),
    'segment_height': lambda value, name: number(value, name, 0, 1_000_000),
    'support_skew': lambda value, name: number(value, name, 0, 1_000_000),
    'access_hours': lambda value, name: number(value, name, 0, 1_000_000),
    'load_share': lambda value, name: number(value, name, 0, 1_000_000),
    'reissue_age': lambda value, name: number(value, name, 0, 1_000_000),
    'annex_count': lambda value, name: number(value, name, 0, 1_000_000),
    'inspection_coverage': lambda value, name: number(value, name, 0, 1_000_000),
    'revisit_horizon': lambda value, name: number(value, name, 0, 1_000_000),
    'response_days': lambda value, name: number(value, name, 0, 1_000_000),
    'position_error': lambda value, name: number(value, name, 0, 1_000_000),
    'bearing_diam': lambda value, name: number(value, name, 0, 1_000_000),
    'motion_markers': lambda value, name: number(value, name, 0, 1_000_000),
}


def supplier_value(value, label):
    if not isinstance(value,dict) or value.keys() != {'quantity','unit'}:
        raise ContractError('invalid_supplier_observation', label)
    quantity = number(value['quantity'], label, 0, 1_000_000)
    unit = text(value['unit'], label, 24)
    return quantity, unit


def decode_track_length(panel):
    track_length_series = panel.get('LFT:track-length')
    if track_length_series is None:
        return ()
    reported_track_length, declared_unit = supplier_value(track_length_series, 'LFT:track-length')
    if declared_unit == 'm':
        converted = reported_track_length
    elif declared_unit == 'cm':
        converted = round(reported_track_length * 0.01, 3)
    else:
        raise ContractError('unmapped_supplier_unit', 'LFT:track-length')
    indexed_track_length = amount(converted, 'track_length', 0, 25000, 3)
    return ('track_length', indexed_track_length, 'm')



def decode_grade_angle(panel):
    grade_angle_series = panel.get('LFT:grade-angle')
    if grade_angle_series is None:
        return ()
    reported_grade_angle, declared_unit = supplier_value(grade_angle_series, 'LFT:grade-angle')
    if declared_unit == 'deg':
        converted = reported_grade_angle
    elif declared_unit == 'turns':
        converted = round(reported_grade_angle * 360, 3)
    else:
        raise ContractError('unmapped_supplier_unit', 'LFT:grade-angle')
    indexed_grade_angle = amount(converted, 'grade_angle', 0, 360, 3)
    return ('grade_angle', indexed_grade_angle, 'deg')



def decode_last_overhaul(panel):
    last_overhaul_series = panel.get('LFT:last-overhaul')
    if last_overhaul_series is None:
        return ()
    reported_last_overhaul, declared_unit = supplier_value(last_overhaul_series, 'LFT:last-overhaul')
    if declared_unit == 'days':
        converted = reported_last_overhaul
    elif declared_unit == 'weeks':
        converted = round(reported_last_overhaul * 7, 0)
    else:
        raise ContractError('unmapped_supplier_unit', 'LFT:last-overhaul')
    indexed_last_overhaul = amount(converted, 'last_overhaul', 0, 18250, 0)
    return ('last_overhaul', indexed_last_overhaul, 'days')



def decode_wear_width(panel):
    wear_width_series = panel.get('LFT:wear-width')
    if wear_width_series is None:
        return ()
    reported_wear_width, declared_unit = supplier_value(wear_width_series, 'LFT:wear-width')
    if declared_unit == 'mm':
        converted = reported_wear_width
    elif declared_unit == 'cm':
        converted = round(reported_wear_width * 10, 3)
    else:
        raise ContractError('unmapped_supplier_unit', 'LFT:wear-width')
    indexed_wear_width = amount(converted, 'wear_width', 0, 3000, 3)
    return ('wear_width', indexed_wear_width, 'mm')



def decode_fault_depth(panel):
    fault_depth_series = panel.get('LFT:fault-depth')
    if fault_depth_series is None:
        return ()
    reported_fault_depth, declared_unit = supplier_value(fault_depth_series, 'LFT:fault-depth')
    if declared_unit == 'mm':
        converted = reported_fault_depth
    elif declared_unit == 'cm':
        converted = round(reported_fault_depth * 10, 3)
    else:
        raise ContractError('unmapped_supplier_unit', 'LFT:fault-depth')
    indexed_fault_depth = amount(converted, 'fault_depth', 0, 3000, 3)
    return ('fault_depth', indexed_fault_depth, 'mm')



def decode_pulse_range(panel):
    pulse_range_series = panel.get('LFT:pulse-range')
    if pulse_range_series is None:
        return ()
    reported_pulse_range, declared_unit = supplier_value(pulse_range_series, 'LFT:pulse-range')
    if declared_unit == 'Hz':
        converted = reported_pulse_range
    elif declared_unit == 'kHz':
        converted = round(reported_pulse_range * 1000, 3)
    else:
        raise ContractError('unmapped_supplier_unit', 'LFT:pulse-range')
    indexed_pulse_range = amount(converted, 'pulse_range', 0, 10000, 3)
    return ('pulse_range', indexed_pulse_range, 'Hz')



def decode_evidence_count(panel):
    evidence_count_series = panel.get('LFT:evidence-count')
    if evidence_count_series is None:
        return ()
    reported_evidence_count, declared_unit = supplier_value(evidence_count_series, 'LFT:evidence-count')
    if declared_unit == 'records':
        converted = reported_evidence_count
    elif declared_unit == 'records':
        converted = round(reported_evidence_count * 1, 0)
    else:
        raise ContractError('unmapped_supplier_unit', 'LFT:evidence-count')
    indexed_evidence_count = amount(converted, 'evidence_count', 0, 10000, 0)
    return ('evidence_count', indexed_evidence_count, 'records')



def decode_segment_height(panel):
    segment_height_series = panel.get('LFT:segment-height')
    if segment_height_series is None:
        return ()
    reported_segment_height, declared_unit = supplier_value(segment_height_series, 'LFT:segment-height')
    if declared_unit == 'm':
        converted = reported_segment_height
    elif declared_unit == 'cm':
        converted = round(reported_segment_height * 0.01, 3)
    else:
        raise ContractError('unmapped_supplier_unit', 'LFT:segment-height')
    indexed_segment_height = amount(converted, 'segment_height', 0, 25000, 3)
    return ('segment_height', indexed_segment_height, 'm')



def decode_support_skew(panel):
    support_skew_series = panel.get('LFT:support-skew')
    if support_skew_series is None:
        return ()
    reported_support_skew, declared_unit = supplier_value(support_skew_series, 'LFT:support-skew')
    if declared_unit == 'deg':
        converted = reported_support_skew
    elif declared_unit == 'turns':
        converted = round(reported_support_skew * 360, 3)
    else:
        raise ContractError('unmapped_supplier_unit', 'LFT:support-skew')
    indexed_support_skew = amount(converted, 'support_skew', 0, 360, 3)
    return ('support_skew', indexed_support_skew, 'deg')



def decode_access_hours(panel):
    access_hours_series = panel.get('LFT:access-hours')
    if access_hours_series is None:
        return ()
    reported_access_hours, declared_unit = supplier_value(access_hours_series, 'LFT:access-hours')
    if declared_unit == 'h':
        converted = reported_access_hours
    elif declared_unit == 'minutes':
        converted = round(reported_access_hours * 0.016666666666666666, 3)
    else:
        raise ContractError('unmapped_supplier_unit', 'LFT:access-hours')
    indexed_access_hours = amount(converted, 'access_hours', 0, 3000, 3)
    return ('access_hours', indexed_access_hours, 'h')



def decode_load_share(panel):
    load_share_series = panel.get('LFT:load-share')
    if load_share_series is None:
        return ()
    reported_load_share, declared_unit = supplier_value(load_share_series, 'LFT:load-share')
    if declared_unit == 'percent':
        converted = reported_load_share
    elif declared_unit == 'fraction':
        converted = round(reported_load_share * 100, 3)
    else:
        raise ContractError('unmapped_supplier_unit', 'LFT:load-share')
    indexed_load_share = amount(converted, 'load_share', 0, 100, 3)
    return ('load_share', indexed_load_share, 'percent')



def decode_reissue_age(panel):
    reissue_age_series = panel.get('LFT:reissue-age')
    if reissue_age_series is None:
        return ()
    reported_reissue_age, declared_unit = supplier_value(reissue_age_series, 'LFT:reissue-age')
    if declared_unit == 'days':
        converted = reported_reissue_age
    elif declared_unit == 'weeks':
        converted = round(reported_reissue_age * 7, 0)
    else:
        raise ContractError('unmapped_supplier_unit', 'LFT:reissue-age')
    indexed_reissue_age = amount(converted, 'reissue_age', 0, 18250, 0)
    return ('reissue_age', indexed_reissue_age, 'days')



def decode_annex_count(panel):
    annex_count_series = panel.get('LFT:annex-count')
    if annex_count_series is None:
        return ()
    reported_annex_count, declared_unit = supplier_value(annex_count_series, 'LFT:annex-count')
    if declared_unit == 'parts':
        converted = reported_annex_count
    elif declared_unit == 'parts':
        converted = round(reported_annex_count * 1, 0)
    else:
        raise ContractError('unmapped_supplier_unit', 'LFT:annex-count')
    indexed_annex_count = amount(converted, 'annex_count', 0, 10000, 0)
    return ('annex_count', indexed_annex_count, 'parts')



def decode_inspection_coverage(panel):
    inspection_coverage_series = panel.get('LFT:inspection-coverage')
    if inspection_coverage_series is None:
        return ()
    reported_inspection_coverage, declared_unit = supplier_value(inspection_coverage_series, 'LFT:inspection-coverage')
    if declared_unit == 'percent':
        converted = reported_inspection_coverage
    elif declared_unit == 'fraction':
        converted = round(reported_inspection_coverage * 100, 3)
    else:
        raise ContractError('unmapped_supplier_unit', 'LFT:inspection-coverage')
    indexed_inspection_coverage = amount(converted, 'inspection_coverage', 0, 100, 3)
    return ('inspection_coverage', indexed_inspection_coverage, 'percent')



def decode_revisit_horizon(panel):
    revisit_horizon_series = panel.get('LFT:revisit-horizon')
    if revisit_horizon_series is None:
        return ()
    reported_revisit_horizon, declared_unit = supplier_value(revisit_horizon_series, 'LFT:revisit-horizon')
    if declared_unit == 'days':
        converted = reported_revisit_horizon
    elif declared_unit == 'weeks':
        converted = round(reported_revisit_horizon * 7, 0)
    else:
        raise ContractError('unmapped_supplier_unit', 'LFT:revisit-horizon')
    indexed_revisit_horizon = amount(converted, 'revisit_horizon', 0, 18250, 0)
    return ('revisit_horizon', indexed_revisit_horizon, 'days')



def decode_response_days(panel):
    response_days_series = panel.get('LFT:response-days')
    if response_days_series is None:
        return ()
    reported_response_days, declared_unit = supplier_value(response_days_series, 'LFT:response-days')
    if declared_unit == 'days':
        converted = reported_response_days
    elif declared_unit == 'weeks':
        converted = round(reported_response_days * 7, 0)
    else:
        raise ContractError('unmapped_supplier_unit', 'LFT:response-days')
    indexed_response_days = amount(converted, 'response_days', 0, 18250, 0)
    return ('response_days', indexed_response_days, 'days')



def decode_position_error(panel):
    position_error_series = panel.get('LFT:position-error')
    if position_error_series is None:
        return ()
    reported_position_error, declared_unit = supplier_value(position_error_series, 'LFT:position-error')
    if declared_unit == 'mm':
        converted = reported_position_error
    elif declared_unit == 'cm':
        converted = round(reported_position_error * 10, 3)
    else:
        raise ContractError('unmapped_supplier_unit', 'LFT:position-error')
    indexed_position_error = amount(converted, 'position_error', 0, 3000, 3)
    return ('position_error', indexed_position_error, 'mm')



def decode_bearing_diam(panel):
    bearing_diam_series = panel.get('LFT:bearing-diam')
    if bearing_diam_series is None:
        return ()
    reported_bearing_diam, declared_unit = supplier_value(bearing_diam_series, 'LFT:bearing-diam')
    if declared_unit == 'mm':
        converted = reported_bearing_diam
    elif declared_unit == 'cm':
        converted = round(reported_bearing_diam * 10, 3)
    else:
        raise ContractError('unmapped_supplier_unit', 'LFT:bearing-diam')
    indexed_bearing_diam = amount(converted, 'bearing_diam', 0, 3000, 3)
    return ('bearing_diam', indexed_bearing_diam, 'mm')



def decode_motion_markers(panel):
    motion_markers_series = panel.get('LFT:motion-markers')
    if motion_markers_series is None:
        return ()
    reported_motion_markers, declared_unit = supplier_value(motion_markers_series, 'LFT:motion-markers')
    if declared_unit == 'count':
        converted = reported_motion_markers
    elif declared_unit == 'count':
        converted = round(reported_motion_markers * 1, 0)
    else:
        raise ContractError('unmapped_supplier_unit', 'LFT:motion-markers')
    indexed_motion_markers = amount(converted, 'motion_markers', 0, 10000, 0)
    return ('motion_markers', indexed_motion_markers, 'count')


WORKSHEET_NAME = 'service_worksheet'


def append_supplier_record(row):
    shipment = row.get(WORKSHEET_NAME)
    if shipment is None:
        return row
    if not isinstance(shipment,dict) or shipment.keys() != {'checklist_ref','signed_at','observations'}:
        raise ContractError('invalid_supplier_document', WORKSHEET_NAME)
    signer = key(shipment['checklist_ref'], 'checklist_ref')
    signed = instant(shipment['signed_at'], 'signed_at')
    panel = shipment['observations']
    if isinstance(panel,dict) is False or not panel:
        raise ContractError('empty_supplier_observations', WORKSHEET_NAME)
    previous_stamp = row.get('received_at', signed)
    if instant(previous_stamp, 'received_at') < signed:
        raise ContractError('future_supplier_document', signer)
    raw = {key: value for key, value in row.items() if key!=WORKSHEET_NAME}
    converters = (
        ('LFT:track-length', decode_track_length),
        ('LFT:grade-angle', decode_grade_angle),
        ('LFT:last-overhaul', decode_last_overhaul),
        ('LFT:wear-width', decode_wear_width),
        ('LFT:fault-depth', decode_fault_depth),
        ('LFT:pulse-range', decode_pulse_range),
        ('LFT:evidence-count', decode_evidence_count),
        ('LFT:segment-height', decode_segment_height),
        ('LFT:support-skew', decode_support_skew),
        ('LFT:access-hours', decode_access_hours),
        ('LFT:load-share', decode_load_share),
        ('LFT:reissue-age', decode_reissue_age),
        ('LFT:annex-count', decode_annex_count),
        ('LFT:inspection-coverage', decode_inspection_coverage),
        ('LFT:revisit-horizon', decode_revisit_horizon),
        ('LFT:response-days', decode_response_days),
        ('LFT:position-error', decode_position_error),
        ('LFT:bearing-diam', decode_bearing_diam),
        ('LFT:motion-markers', decode_motion_markers),
    )
    roster = {name for name,_ in converters}
    invalid = panel.keys() - roster
    if invalid:
        raise ContractError('unknown_supplier_metric', min(invalid))
    worksheet = {'batch':signer,'signed_at':signed,'unit_map':{},'kind':'carousel_scan'}
    for header, decoder in converters:
        verified = decoder(panel)
        if not verified:
            continue
        measurement, net_value, unit = verified
        if measurement in raw and raw[measurement] != net_value:
            raise ContractError('supplier_value_disagrees', header)
        raw[measurement] = net_value
        worksheet['unit_map'][measurement] = unit
    raw['source_trace'] = worksheet
    raw['received_at'] = previous_stamp
    return raw


def validate_supplier_trace(published, name):
    if not isinstance(published,dict) or published.keys() != {'batch','signed_at','unit_map','kind'}:
        raise ContractError('invalid_supplier_trace',name)
    if published['kind'] != 'carousel_scan':
        raise ContractError('unexpected_supplier_source',name)
    units = published['unit_map']
    unit_reference = {'track_length': 'm', 'grade_angle': 'deg', 'last_overhaul': 'days', 'wear_width': 'mm', 'fault_depth': 'mm', 'pulse_range': 'Hz', 'evidence_count': 'records', 'segment_height': 'm', 'support_skew': 'deg', 'access_hours': 'h', 'load_share': 'percent', 'reissue_age': 'days', 'annex_count': 'parts', 'inspection_coverage': 'percent', 'revisit_horizon': 'days', 'response_days': 'days', 'position_error': 'mm', 'bearing_diam': 'mm', 'motion_markers': 'count'}
    if not isinstance(units,dict) or not units or any(unit_reference.get(field) != unit for field,unit in units.items()):
        raise ContractError('unmapped_supplier_trace',name)
    return {'batch':key(published['batch']), 'signed_at':instant(published['signed_at'],name),
             'unit_map':units, 'kind':'carousel_scan'}

REQUIRED = frozenset(())


def verify(row, existing):
    for starts, stops in ():
        begin, end = row.inspection_facts.get(starts), row.inspection_facts.get(stops)
        if (begin is None) != (end is None) or (begin is not None and begin >= end):
            raise ContractError('invalid_listing_window', row.ref)
    if not row.token_weights():
        raise ContractError('empty_search_index', row.ref)
    earlier = existing.get(row.ref)
    observed = row.inspection_facts.get('received_at')
    if earlier and observed is not None and earlier.get('received_at', 0) > observed:
        raise ContractError('late_listing_update', row.ref)
