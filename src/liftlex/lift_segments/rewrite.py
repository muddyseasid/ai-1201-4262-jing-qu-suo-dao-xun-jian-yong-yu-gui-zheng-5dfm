from heapq import heappop, heappush
import re

from ..schema import ContractError, active, number, phrase, terms, validate_request_filters

def resolve_glossary(rows, scope, at):
    applicable = [row for row in rows if active(row, at) and row.scope in ('global', scope)]
    applicable.sort(key=lambda row: (-(row.scope == scope), -row.priority, -row.starts, row.ref))
    references = {}
    for row in applicable:
        references.setdefault(row.form, row)
    return references


def resolve_terms(query, glossary, matches, expansion_limit=18):
    # For fault descriptions, retain separate first-level alias evidence for each matched phrase.
    roots = [rule for rule in glossary.values() if matches(query,rule.form)]
    roots.sort(key=lambda item:(-len(item.form),-item.priority,item.ref))
    output, rule_ids, cycles = {}, {}, set()
    for initial in roots:
        from collections import deque
        pending = deque([(initial.form, frozenset({initial.form}), 0)])
        reached = set()
        while pending and len(output)<expansion_limit:
            called, route, distance = pending.popleft()
            if called in reached:
                continue
            reached.add(called)
            alias = glossary[called]
            rule_ids[alias.ref] = None
            for equivalent in alias.expansions:
                if equivalent in route:
                    cycles.add(equivalent)
                    continue
                output.setdefault(equivalent,None)
                if equivalent in glossary and distance<5:
                    pending.append((equivalent,route | {equivalent},distance+1))
                if len(output)>=expansion_limit:
                    break
    return list(output),list(rule_ids),cycles


def bounded_phrase(query, form):
    return re.search(r'(?<!\w)' + re.escape(form) + r'(?!\w)', query) is not None


def rewrite(frame, rows):
    normalized = normalize(frame.demand)
    cleaned = normalized
    cleaned = strip_facets(frame, cleaned)
    dictionary = resolve_glossary(rows, frame.demand.scope, frame.demand.at)
    expansions, triggered, cycles = resolve_terms(cleaned, dictionary, matcher)
    clue_tokens = (token for form in (cleaned, *expansions) for token in terms(form))
    frame.fault_terms = tuple(dict.fromkeys(clue_tokens))[:40]
    frame.inspection_trace['rewritten'] = cleaned
    frame.inspection_trace['glossary_rules'] = triggered
    if cycles:
        frame.check_issues['alias_cycle_stopped'] += len(cycles)
    annotate(frame, normalized, expansions)


def normalize(demand):
    return phrase(demand.query.replace('－', ' ').replace('—', ' ').replace('＃', ' '))


def matcher(query, form):
    return bounded_phrase(query, form) or (len(form) >= 2 and any(ord(c) > 0x2fff for c in form) and form in query)


def annotate(frame, cleaned, expansions):
    if triggered := frame.inspection_trace.get('glossary_rules'):
        frame.inspection_trace['expansion_count'] = len(expansions)


UNIT_TOKENS = {'件': ('件','units'), 'count': ('count','pcs'), 'h': ('h','小时'), 'mm': ('mm','毫米'),
               'Nm3/h': ('nm3/h','标方每小时'), 'kPa': ('kpa','千帕'), 'percent': ('%','％'),
               'Nm': ('nm','牛米'), 'grade': ('grade','级'), 'legs': ('legs','段'), 'days': ('d','天'),
               'records': ('records','条'), 'm': ('m','米'), 'deg': ('°','度'), 'Hz': ('hz','赫兹'),
               'parts': ('parts','份'), 'ratio': ('ratio','倍'), '册': ('册',), 'km': ('km','千米'),
               '张': ('张',), 'kW': ('kw','千瓦'), 'm/s': ('m/s','米每秒'), 'min': ('min','分钟'),
               'C': ('c','℃','摄氏度'), 'cm': ('cm','厘米'), 'kg': ('kg','千克'), 'kg/m3': ('kg/m3','千克每立方米'),
               '元': ('元',), '千元': ('千元',), '百人': ('百人',), '行': ('行',), '个': ('个',),
               '人': ('人',), '处': ('处',), 's': ('s','秒'), 'lph': ('l/h','升每小时'), 'years': ('y','年'),
               'months': ('months','月'), 'N': ('n','牛'), 'ms': ('ms','毫秒'), 'minutes': ('min','分钟'),
               'dB': ('db','分贝'), 'chars': ('chars','字符'), '晚': ('晚','夜')}


def decode_quantity(raw, unit):
    source = phrase(raw)
    accepted = sorted(UNIT_TOKENS[unit], key=len, reverse=True)
    for suffix in accepted:
        if source.endswith(suffix):
            source = source[:-len(suffix)].strip()
            break
    if not re.fullmatch(r'(?:[0-9]{1,7})(?:\.[0-9]{1,4})?', source):
        raise ContractError('invalid_query_measurement', raw)
    return number(float(source), unit, 0, 1_000_000)


MEASUREMENT_FIELDS = {
    'minimum_run': 'm',
    'route_grade': 'deg',
    'max_overhaul_delay': 'days',
    'maximum_wear': 'mm',
    'minimum_depth': 'mm',
    'reference_pulse': 'Hz',
    'min_hits': 'records',
    'target_support_height': 'm',
    'max_skew': 'deg',
    'required_visit_hours': 'h',
    'expected_share': 'percent',
    'max_issue_age': 'days',
    'min_annexes': 'parts',
    'min_inspection_coverage': 'percent',
    'work_ticket_deadline': 'days',
    'max_response_days': 'days',
    'max_location_error': 'mm',
    'spare_diam': 'mm',
    'min_motion_markers': 'count',
}


def strip_facets(frame, normalized):
    markers = re.compile(r'(?<!\w)([a-z][a-z0-9_]{2,63})\s*[=:]\s*([^ \t,;，；]+)')
    configured = {}
    parts = []
    previous = 0
    for marker in markers.finditer(normalized):
        name, raw = marker.group(1, 2)
        if name not in MEASUREMENT_FIELDS:
            continue
        if name in configured:
            raise ContractError('duplicate_query_measurement', name)
        configured[name] = decode_quantity(raw, MEASUREMENT_FIELDS[name])
        parts.append(normalized[previous:marker.start()])
        previous = marker.end()
    parts.append(normalized[previous:])
    for name, inferred in configured.items():
        if name in frame.demand.inspection_facts and frame.demand.inspection_facts[name] != inferred:
            raise ContractError('conflicting_query_measurement', name)
    if configured:
        from dataclasses import replace
        effective = validate_request_filters(configured | frame.demand.inspection_facts)
        frame.demand = replace(frame.demand, inspection_facts=effective)
        frame.inspection_trace['quantities'] = configured
    return phrase(' '.join(parts))
