from collections import Counter, defaultdict
from heapq import heappop, heappush
from .contracts import outlet

def select_representatives(frame, versions):
    settings = outlet(frame,versions)
    by_group = defaultdict(list)
    for ref, model in tuple(frame.candidate_cards.items()):
        if model.score < settings.min_score:
            frame.reject(ref, 'below_evidence_floor')
            continue
        evidence = result_record(model,frame)
        if validate_proof(evidence,frame):
            by_group[model.group].append((model,evidence))
        else:
            frame.reject(ref,'publication_evidence_missing')
    candidates = []
    for group, packets in by_group.items():
        packets.sort(key=lambda pair: operational_priority(pair[0],frame))
        extras = packets[settings.group_cap:]
        for model,_ in extras:
            frame.reject(model.ref,'publication_group_limit')
        candidates.extend(packets[:settings.group_cap])
    primary = settings.fields.get('mandatory_group')
    candidates.sort(key=lambda pair: (primary is not None and pair[0].group!=primary, operational_priority(pair[0],frame)))
    delivered = [packet for _,packet in candidates[:frame.demand.limit]]
    if len(delivered) < settings.fields.get('minimum_choices',0) or (primary and not any(x['group']==primary for x in delivered)):
        frame.check_issues['coverage_below_publication_minimum'] += 1
    return finalize(frame,settings,delivered)


def operational_priority(option, frame):
    at = frame.demand.at
    request = frame.demand.inspection_facts
    return (-len(option.inspection_facts.get('eligibility', ())), -option.inspection_facts.get('edition_stamp', 0), -option.score, option.ref)


def finalize(frame, proof, delivered):
    frame.check_cards = delivered
    frame.inspection_trace['decision'] = 'locate-check_ready' if delivered else 'locate-check_no_action'
    frame.inspection_trace['publication'] = proof.ref
    attach_bundle(frame)
    publication_record(frame)


RESULT_KEYS = ('symptoms', 'segments', 'edition_stamp', 'recall', 'criteria', 'source_trace')


def result_record(entry, frame):
    record = entry.deliver(RESULT_KEYS)
    record['check_card'] = entry.ref
    record['inspection_guard'] = {'negated_symptoms': frame.inspection_trace.get('negated', []), 'stamp': entry.inspection_facts.get('edition_stamp')}
    return record


KNOWN_CRITERIA = ('minimum_run', 'route_grade', 'max_overhaul_delay', 'maximum_wear', 'minimum_depth', 'reference_pulse', 'min_hits', 'target_support_height', 'max_skew', 'required_visit_hours', 'expected_share', 'max_issue_age', 'min_annexes', 'min_inspection_coverage', 'work_ticket_deadline', 'max_response_days', 'max_location_error', 'spare_diam', 'min_motion_markers')

def attach_bundle(frame):
    status = {'missing': [], 'applied': {}, 'active_release_profiles': len(frame.card_editions)}
    requested = [field for field in KNOWN_CRITERIA if field in frame.demand.inspection_facts]
    for field in requested:
        values = [item['criteria'][field] for item in frame.check_cards if field in item.get('criteria', {})]
        if not values:
            status['missing'].append(field)
            continue
        readings = [proof['observed'] for proof in values]
        status['applied'][field] = {'stage': values[0]['stage'], 'min': min(readings), 'max': max(readings),
                                    'coverage': len(values), 'units': values[0]['units']}
    if requested:
        frame.inspection_trace['evidence'] = status


def validate_proof(packet, frame):
    guard = packet['inspection_guard']
    excluded = set(guard['negated_symptoms'])
    symptoms = tuple(packet.get('symptoms', ()))
    if excluded.intersection(symptoms):
        return False
    stamp = guard['stamp']
    if stamp is not None and stamp > frame.demand.at:
        return False
    packet['card_dispatch'] = {'route': frame.demand.inspection_facts.get('segment'), 'tested_faults': list(symptoms),
                               'dated_revision': stamp}
    return True


from ..schema import checksum


def publication_record(frame):
    if not frame.check_cards:
        return
    proof = [value['check_card'] for value in frame.check_cards if 'check_card' in value]
    origin = {name: frame.card_editions[name] for name in ('lift_segments', 'fault_thesaurus', 'edition_control', 'inspection_digest') if name in frame.card_editions}
    packet = {'records': proof, 'catalogue': origin, 'scope': frame.demand.scope, 'time': frame.demand.at}
    if proof:
        frame.inspection_trace['inspection_digest_receipt'] = {'count': len(proof), 'digest': checksum(packet),
                                                         'versions': {key: value['version'] for key, value in origin.items()}}
