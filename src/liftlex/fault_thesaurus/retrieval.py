from collections import Counter, defaultdict
from math import log1p
import re

from ..schema import InspectionCard, active, instant, number, phrase, terms

class Shelf:
    def __init__(self, listings):
        self.listings = tuple(listings)

    def lexical(self, frame, eligible):
        coverage = set(frame.fault_terms)
        matched_docs = eligible.keys() if frame.indexed is None else frame.indexed.intersection(eligible)
        expected = phrase(frame.demand.query)
        for identifier in matched_docs:
            document = eligible[identifier]
            title = set(terms(document.label))
            heading = coverage & title
            aliases = coverage & {term for alias in document.keywords for term in terms(alias)}
            source = coverage & set(terms(document.field))
            matches = heading | aliases | source
            if not matches:
                continue
            overlap = len(matches)/max(1,len(coverage))
            title_value = 2*len(heading)/max(1,len(title)+len(coverage))
            phrase_value = .8 if expected and expected in phrase(document.label) else 0.
            density = (len(heading) + .5*len(aliases)) / max(1,len(matches))
            relevance = overlap * (1 + document.quality/3) + title_value + phrase_value + density
            yield document, relevance, {term: 2 if term in heading else 1 if term in aliases else .25 for term in matches}


def lexical_candidates(frame, rows):
    shelf = Shelf(rows)
    visible = {}
    for row in shelf.listings:
        if row.ref in frame.withdrawn or not active(row, frame.demand.at):
            continue
        if permitted(frame, row):
            visible[row.ref] = row
    scores = list(shelf.lexical(frame, visible))
    for row, weight, hits in scores:
        inspection_facts = row.inspection_facts | {'starts': row.starts, 'ends': row.ends, 'field': row.field,
                             'keywords': row.keywords, 'matched': sorted(hits)}
        frame.candidate_cards[row.ref] = InspectionCard(row.ref, row.label, row.group, inspection_facts).vote('lexical', weight)
    augment(frame, visible)
    operational_constraints(frame)


def permitted(frame, row):
    return True
RRF_OFFSET = 22
LEXICAL_WEIGHT = 1.2
DOMAIN_WEIGHT = 0.3
DOMAIN_LABEL = 'inspection_cards'

def domain_lane(frame, inventory):
    query = frame.inspection_trace['rewritten']
    named = [row for row in inventory.values() if row.inspection_facts.get('location_code', '') in frame.demand.inspection_facts.get('tower_codes', ())]
    if not named:
        return ()
    return ordered((sum(len(word) for word in row.inspection_facts.get('deviations', ()) if word in query) + 1, row.ref) for row in named)


def ordered(scored):
    above_zero = (pair for pair in scored if pair[0] > 0)
    return tuple(ref for _, ref in sorted(above_zero, key=lambda pair: (-pair[0], pair[1]))[:120])


def reciprocal(lanes):
    sums = defaultdict(float)
    for weight, ranking in lanes:
        for position, ref in enumerate(dict.fromkeys(ranking), 1):
            sums[ref] += weight / (RRF_OFFSET + position)
    return dict(sums)


def augment(frame, visible):
    rank_based = tuple(item.ref for item in frame.ordered())
    policy_based = domain_lane(frame, visible)
    fused = reciprocal(((LEXICAL_WEIGHT, rank_based), (DOMAIN_WEIGHT, policy_based)))
    for ref, normal in fused.items():
        previous = frame.candidate_cards.get(ref)
        listing = visible[ref]
        if previous is None:
            inspection_facts = listing.inspection_facts | {'starts': listing.starts, 'ends': listing.ends, 'field': listing.field,
                                     'keywords': listing.keywords, 'matched': []}
        else:
            inspection_facts = previous.inspection_facts
        methods = tuple(method for method, ordering in (('term', rank_based), (DOMAIN_LABEL, policy_based)) if ref in ordering)
        frame.candidate_cards[ref] = InspectionCard(ref, listing.label, listing.group, inspection_facts | {'recall': methods}).vote('rank_fusion', normal * RRF_OFFSET)
    frame.inspection_trace['recall'] = {'terms': len(rank_based), DOMAIN_LABEL: len(policy_based)}


def check_track_length(record, minimum):
    measured = record.inspection_facts.get('track_length')
    if measured is None:
        return None
    minimum = number(minimum, 'minimum_run', 0, 1_000_000)

    if measured < minimum:
        return None
    clearance = measured - minimum
    ratio = clearance / (70.0 + clearance)
    return 0.32 * ratio, {'units': 'm', 'observed': measured,
                               'request': minimum, 'constraint': 'min'}



def check_grade_angle(record, target):
    measured = record.inspection_facts.get('grade_angle')
    if measured is None:
        return None
    target = number(target, 'route_grade', 0, 1_000_000)

    gap = abs(measured - target)
    if gap > 11.0:
        return None
    ratio = 1 - gap / 11.0
    return 0.3 * ratio, {'units': 'deg', 'observed': measured,
                               'request': target, 'constraint': 'near'}



def check_last_overhaul(record, maximum):
    measured = record.inspection_facts.get('last_overhaul')
    if measured is None:
        return None
    maximum = number(maximum, 'max_overhaul_delay', 0, 1_000_000)

    if measured > maximum:
        return None
    clearance = maximum - measured
    ratio = clearance / (25.0 + clearance)
    return 0.4 * ratio, {'units': 'days', 'observed': measured,
                               'request': maximum, 'constraint': 'max'}


def operational_constraints(frame):
    checks = (
        ('minimum_run', check_track_length, 'track_length'),
        ('route_grade', check_grade_angle, 'grade_angle'),
        ('max_overhaul_delay', check_last_overhaul, 'last_overhaul'),
    )
    filtered = [(field, evaluator, metric, frame.demand.inspection_facts[field]) for field, evaluator, metric in checks
                if field in frame.demand.inspection_facts]
    if not filtered:
        return
    for ref, entry in list(frame.candidate_cards.items()):
        explanations = dict(entry.inspection_facts.get('criteria', {}))
        credibility = []
        for field, verify, metric, value in filtered:
            admissible = verify(entry, value)
            if admissible is None:
                frame.reject(ref, metric + '_constraint')
                break
            weight, proof = admissible
            explanations[field] = proof | {'field': metric, 'stage': 'fault_thesaurus'}
            credibility.append(weight)
        else:
            frame.candidate_cards[ref] = entry.vote('fault_thesaurus_measurements', sum(credibility), criteria=explanations)
