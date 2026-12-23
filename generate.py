#!/usr/bin/env python3
"""Generate clinician-facing views (overview, data table, mind map, form, exchange) of an IG's profiles.

Reads any FHIR IG publisher output folder. Every resource profile gets a view with no configuration;
views.json adds curated views and per-profile wording (see README.md).

Usage: generate.py [--output-dir output] [--config views.json] [-o clinical-views.html] [--only id,id] [--no-auto]
"""
import argparse
import base64
import hashlib
from html import escape, unescape
import json
import re
import sys
import unicodedata
from pathlib import Path

HERE = Path(__file__).resolve().parent

ROOT_TECH = {'meta', 'implicitRules', 'language', 'text', 'contained'}
ANY_TECH = {'id', 'extension', 'modifierExtension'}
DOC_KEYS = {'short', 'definition', 'comment', 'requirements', 'alias'}
LEAF_TYPES = {
    'Identifier', 'CodeableConcept', 'Coding', 'Quantity', 'SimpleQuantity', 'Duration', 'Age', 'Distance', 'Count',
    'Period', 'Reference', 'CodeableReference', 'Ratio', 'RatioRange', 'Range', 'Annotation', 'ContactPoint', 'Money',
    'Attachment', 'Signature', 'Extension', 'Narrative',
}
TYPE_MAP = {
    'string': 'text', 'markdown': 'text', 'Annotation': 'text', 'uri': 'text', 'url': 'text', 'canonical': 'text',
    'Attachment': 'text', 'ContactPoint': 'text', 'HumanName': 'text', 'Address': 'text', 'base64Binary': 'text',
    'code': 'coded', 'Coding': 'coded', 'CodeableConcept': 'coded',
    # the id primitives are plain text: the identifier field is for the Identifier datatype
    'Identifier': 'id', 'oid': 'text', 'uuid': 'text', 'id': 'text',
    'Quantity': 'quantity', 'SimpleQuantity': 'quantity', 'Duration': 'quantity', 'Age': 'quantity',
    'Distance': 'quantity', 'Count': 'quantity', 'Money': 'quantity', 'Range': 'range',
    'integer': 'count', 'positiveInt': 'count', 'unsignedInt': 'count', 'integer64': 'count', 'decimal': 'decimal',
    'Ratio': 'ratio', 'RatioRange': 'ratio',
    'date': 'date', 'dateTime': 'datetime', 'instant': 'datetime', 'time': 'time', 'Period': 'period',
    'boolean': 'bool', 'Reference': 'link',
}
CONFORMANCE = {
    'StructureDefinition', 'ValueSet', 'CodeSystem', 'ConceptMap', 'NamingSystem', 'ImplementationGuide',
    'CapabilityStatement', 'SearchParameter', 'OperationDefinition', 'StructureMap', 'package', 'expansions', 'qa',
}
# datatypes of several parts with no field of their own, drawn as a group of their parts
STRUCTURED = {'Dosage', 'ContactDetail', 'ExtendedContactDetail', 'RelatedArtifact', 'UsageContext', 'DataRequirement', 'TriggerDefinition',
              'ParameterDefinition', 'Contributor'}
PRIMITIVES = {'instant', 'markdown', 'canonical', 'uri', 'url', 'string', 'code', 'id', 'oid', 'uuid', 'base64Binary'}
DESCRIBE_KEYS = ('code', 'vaccineCode', 'recommendation.vaccineCode', 'medication', 'suppliedItem.item', 'item.concept', 'itemCodeableConcept', 'substance.code',
                 'administrableDoseForm', 'event', 'description', 'relationship', 'type', 'class', 'category', 'diagnosis.condition', 'instantiatesCanonical',
                 'protocol', 'productCode', 'ingredient.item', 'payor',
                 'practitioner', 'organization', 'agent.who', 'patient', 'subject', 'telecom')
WHAT_KEYS = 21
NO_BUNDLE = {}
CONTACT_SYSTEMS = {'phone', 'fax', 'email', 'pager', 'url', 'sms', 'other'}
ADDRESS_KEYS = {'id', 'extension', 'use', 'type', 'text', 'line', 'city', 'district', 'state', 'postalCode', 'country', 'period'}
KIND_WORDS = {'link': 'reference', 'coded': 'code', 'text': 'text', 'date': 'date', 'datetime': 'date and time', 'quantity': 'amount',
              'count': 'number', 'decimal': 'number', 'bool': 'flag', 'id': 'identifier', 'range': 'range'}
UNIT_WORDS = {'s': 'second', 'min': 'minute', 'h': 'hour', 'd': 'day', 'wk': 'week', 'mo': 'month', 'a': 'year'}
PART_BINDING = {'Coding': 'code', 'Ratio': 'numerator.code', 'Quantity': 'code', 'SimpleQuantity': 'code', 'Duration': 'code', 'Age': 'code',
                'Distance': 'code', 'Count': 'code', 'Money': 'currency'}
MAX_VALUES = 12
# between example values of different repetitions, so that values holding commas stay apart
SEP = ' · '
MAX_OPTIONS = 500
# every option of a value set too long to list in the page, by the name of the file the form loads them from
CODE_LISTS = {}
SYSTEM_NAMES = {'http://loinc.org': 'LOINC', 'http://snomed.info/sct': 'SNOMED CT', 'http://unitsofmeasure.org': 'UCUM',
                'http://hl7.org/fhir/sid/icd-10': 'ICD-10', 'http://hl7.org/fhir/sid/icd-10-cm': 'ICD-10-CM', 'http://hl7.org/fhir/sid/icd-9-cm': 'ICD-9-CM',
                'http://www.whocc.no/atc': 'ATC', 'http://www.nlm.nih.gov/research/umls/rxnorm': 'RxNorm', 'http://hl7.org/fhir/sid/ndc': 'NDC',
                'http://hl7.org/fhir/sid/cvx': 'CVX', 'http://www.ama-assn.org/go/cpt': 'CPT', 'http://dicom.nema.org/resources/ontology/DCM': 'DICOM',
                'urn:iso:std:iso:3166': 'ISO 3166', 'urn:ietf:bcp:47': 'BCP 47', 'urn:iso:std:iso:11073:10101': 'ISO/IEEE 11073', 'http://www.orpha.net': 'Orphanet'}
# short words a web address writes in lower case that stand for initials, as in icd-10-gm or local-drug-catalog
SLUG_WORDS = {'a', 'an', 'and', 'by', 'for', 'in', 'of', 'on', 'or', 'the', 'to', 'not', 'per', 'via', 'cs', 'vs', 'cat', 'day', 'way', 'use', 'new', 'old', 'all',
              'end', 'key', 'age', 'sex', 'job', 'law', 'ear', 'eye', 'arm', 'leg', 'man', 'son', 'med', 'lab'}
STRICT = ('required', 'extensible', 'preferred', 'example')
# a code that is only an identifier, a UUID or an OID
OPAQUE_CODE = re.compile(r'[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}|(?:urn:oid:)?[0-2](?:\.\d+){3,}')
CYRILLIC = re.compile('[\u0400-\u04ff]')
CYRILLIC_LANGS = {'ru', 'uk', 'be', 'bg', 'sr', 'mk', 'kk', 'ky', 'tg', 'mn'}
TRANSLATION = 'http://hl7.org/fhir/StructureDefinition/translation'
# the language the views are written in, and the guide's own language; resources are translated on load when they differ
LANG, DEFAULT_LANG = 'en', 'en'


def load(path):
    text = Path(path).read_text(encoding='utf-8-sig')
    r = json.loads(text)
    if PLACEHOLDER.search(text) and isinstance(r, dict) and r.get('resourceType'):
        unfilled(r)
    if LANG != DEFAULT_LANG and isinstance(r, dict) and r.get('resourceType') and not same_lang(r.get('language') or DEFAULT_LANG, LANG):
        localise(r)
    if isinstance(r, dict) and 'snomed.info/sct' in text:
        untag(r, r.get('resourceType') == 'CodeSystem' and str(r.get('url') or r.get('supplements') or '').startswith(SNOMED))
    return r


# a template variable left unfilled when the package was made, such as {{title}} or ${DATE, T, D, -413}
PLACEHOLDER = re.compile(r'\{\{[^{}]*\}\}|\$\{[^{}]*\}')


def unfilled(v):
    """Drops every text of a resource that holds an unfilled template variable, so that it reaches no reader, and a part left
    without its value or with nothing, such as an identifier, extension or parameter whose value was one. True when v itself is to be dropped."""
    items = list(v.items()) if isinstance(v, dict) else list(enumerate(v)) if isinstance(v, list) else []
    dropped = []
    for k, x in reversed(items):
        if isinstance(x, str) and PLACEHOLDER.search(x) or unfilled(x):
            del v[k]
            dropped.append(k)
    # an identifier without its value, an extension or parameter without its value[x]; a component keeps its code
    return isinstance(v, dict) and bool(dropped) and (not v or 'value' in dropped or set(v) <= {'id', 'url', 'name'}
                                                      and any(re.match(r'value[A-Z]', str(k)) for k in dropped))


SNOMED = 'http://snomed.info/sct'
LOINC_NAME = re.compile(r'^([^:]+):[^:]*:[^:]*:[^:]*:[^:]*(?::[^:]*)?$')
SEMANTIC_TAG = re.compile(r'\s+\(([^()\d]+)\)$')


def untag(v, snomed=False):
    """Drops the semantic tag, such as (procedure) or (bevinding), from SNOMED CT displays: readers want the term, not the
    fully specified name. Concepts and designations inherit SNOMED CT from the system of the include or code system holding them."""
    if isinstance(v, list):
        for x in v:
            untag(x, snomed)
    elif isinstance(v, dict):
        sct = snomed or str(v.get('system') or '').startswith(SNOMED)
        for k, x in v.items():
            if isinstance(x, str) and sct and k in ('display', 'value') and (k == 'display' or 'language' in v or 'use' in v):
                m = SEMANTIC_TAG.search(x)
                if m and m.group(1) == m.group(1).lower() and m.start() > 0:
                    v[k] = x[:m.start()]
            elif isinstance(x, (dict, list)):
                untag(x, sct and k in ('concept', 'contains', 'designation'))


WARNED = set()


def warn(msg):
    """Print a warning once, though Build runs again for each language."""
    if msg not in WARNED:
        WARNED.add(msg)
        print(f'warning: {msg}', file=sys.stderr)


def same_lang(a, b):
    return (a or 'en').split('-')[0].lower() == (b or 'en').split('-')[0].lower()


def translation(v):
    """The text of a translation extension on a primitive's _field in the views' language: the exact tag first, then the bare language."""
    found = {}
    for ext in v.get('extension', []) if isinstance(v, dict) else []:
        if isinstance(ext, dict) and ext.get('url') == TRANSLATION:
            parts = {x.get('url'): x for x in ext.get('extension', []) if isinstance(x, dict)}
            code, content = (parts.get('lang') or {}).get('valueCode'), parts.get('content') or {}
            text = content.get('valueString') or content.get('valueMarkdown')
            if isinstance(code, str) and isinstance(text, str) and text.strip():
                found.setdefault(code.lower(), text)
    return found.get(LANG.lower()) or next((x for c, x in found.items() if same_lang(c, LANG)), None)


def designated(c):
    """A concept's designation in the views' language."""
    return next((x['value'] for x in as_list(c.get('designation')) if isinstance(x, dict) and x.get('language') and same_lang(x['language'], LANG)
                 and isinstance(x.get('value'), str) and x['value']), None)


def localise(v):
    """Puts the translations of a resource's text into the views' language in place of the text."""
    if isinstance(v, list):
        for x in v:
            localise(x)
    elif isinstance(v, dict):
        for k in [k for k in v if k.startswith('_') and k[1:] in v]:
            base, ext = v[k[1:]], v[k]
            if isinstance(base, str) and translation(ext):
                v[k[1:]] = translation(ext)
                # a translated short name of an element stands in for the English label made from its path
                if k == '_short' and 'path' in v and 'label' not in v and v['short'] != base and len(v['short']) <= 60 and ' | ' not in v['short']:
                    v['label'] = v['short']
            elif isinstance(base, list) and isinstance(ext, list):
                for i, (b, e) in enumerate(zip(base, ext)):
                    if isinstance(b, str) and translation(e):
                        base[i] = translation(e)
        for k, x in v.items():
            if not k.startswith('_'):
                localise(x)


def foreign_script(text):
    """Whether text is in Cyrillic while the views' language is not written in it."""
    return bool(CYRILLIC.search(text)) and LANG.split('-')[0].lower() not in CYRILLIC_LANGS


def guide_languages(ig):
    """The guide's own language followed by the languages it is translated into, from its ImplementationGuide."""
    default, others = None, []
    for prm in as_list((ig.get('definition') or {}).get('parameter')):
        code = prm.get('code')
        code = code.get('code') if isinstance(code, dict) else code
        if code == 'i18n-default-lang' and isinstance(prm.get('value'), str):
            default = prm['value']
        elif code == 'i18n-lang' and isinstance(prm.get('value'), str):
            others.append(prm['value'])
    default = default or ig.get('language') or 'en'
    return [default] + [x for x in dict.fromkeys(others) if x != default]


def in_language(v, langs):
    """Configuration with text given per language, {"en": "...", "sv": "..."}, reduced to the views' language."""
    if isinstance(v, list):
        return [in_language(x, langs) for x in v]
    if isinstance(v, dict):
        if v and all(isinstance(x, str) for x in v.values()) and set(v) <= set(langs) | {'en'}:
            return v.get(LANG) or next((x for k, x in v.items() if same_lang(k, LANG)), None) or v.get(langs[0]) or next(iter(v.values()))
        return {k: in_language(x, langs) for k, x in v.items()}
    return v


def plain(md):
    """Markdown from the IG as readable plain text: link text kept, emphasis, code marks, escapes and tables dropped, list items as bullets."""
    if not isinstance(md, str):
        return md
    # mathematical bold and italic letters, used as emphasis in plain text, as the letters they are
    md = re.sub('[\U0001D400-\U0001D7FF]', lambda m: unicodedata.normalize('NFKC', m.group()), md)
    md = re.sub(r'!\[[^\]]*\]\([^)]*\)', '', md)
    md = re.sub(r'\[\[([^\]|]+?)\s*(?:\|[^\]]*)?\]\]', r'\1', md)
    md = re.sub(r'\[([^\]]+)\]\([^)]*\)', r'\1', md)
    md = re.sub(r'(?m)^\s*\[[^\]]+\]:\s*\S+.*$', '', md)
    md = re.sub(r'\[([^\]]+)\]\[[^\]]*\]', r'\1', md)
    md = re.sub(r'(?m)^\s*\|.*\|\s*$', '', md)
    md = re.sub(r'(\*\*|__)(.+?)\1', r'\2', md)
    md = re.sub(r'(?<![\w*\\])([*_])(?=[^\s*_])([^*_\n]*?[^\s*_\\])\1(?![\w*])', r'\2', md)
    md = re.sub(r'`([^`]+)`', r'\1', md)
    md = re.sub(r'(?m)^(\s*)[*+-]\s+', r'\1• ', md)
    md = re.sub(r'\\([\\`*_{}\[\]()#+.!|<>-])', r'\1', md)
    md = re.sub(r'</?(?:br|p|li|div|tr|td|th|h\d|ul|ol|table|blockquote|hr|pre|center|figure|figcaption|caption|thead|tbody|tfoot|dl|dt|dd)\b[^<>]*>', ' ', md, flags=re.I)
    md = re.sub(r'</?(?:a|abbr|b|code|em|i|mark|span|strong|sub|sup|u|small|img|font|s|del|ins|q|cite|kbd|var|tt|big|wbr)\b[^<>]*>', '', md, flags=re.I)
    md = re.sub(r'(?m)^#+\s+', '', md)
    # a character reference to a line break or tab, as in 'as &#xA; in FHIR XML', is written about, so stays as written
    return ''.join(x if re.fullmatch(r'&#(?:x0*[9aAdD]|0*(?:9|10|13));', x) else unescape(x) for x in re.split(r'(&#(?:x0*[9aAdD]|0*(?:9|10|13));)', md))


ABBREVIATION = re.compile(r'(?:\b[A-Za-z]|(?:^|[\s"\'(„“‘])\d{1,2}|\b(?:vs|cf|approx|incl|bzw|ca|nr|no|dr|ggf|evtl|bijv|bv|zgn|resp|eg|ie|abs|art|ziff|lit|bzgl|vgl|usw|inkl))$', re.I)

LIST_ITEM = re.compile(r'^(?:[*+•-]|\d+[.)])\s+')


# and authoring tools' defaults, as 'Short description' or 'No description'
PLACEHOLDER_TEXTS = {'todo', 'tbd', 'tba', 'tbc', 'to do', 'to be done', 'to be defined', 'no description', 'no description available',
                     'short description', 'no definition', 'description', 'definition', 'none'}
LANG_TAG = re.compile(r'^\[([a-z]{2,3}(?:-[a-z]{2,4})?)\]\s*', re.I)
FHIR_PATH = re.compile(r'[A-Z][A-Za-z]+(?:\.[a-z][A-Za-z]*(?:\[x\])?)+')


def tidy(text):
    """An element's text as read: plain, without the US Core USCDI marker or a closing pointer to a web page or the comment; nothing for a bare element path, or a cross-version
    extension's text about one, such as 'R5: Immunization.basedOn (new:Reference(...))'."""
    t = re.sub(r'^(?:\(USCDI\)|ADDITIONAL USCDI:)\s*', '', plain(text or '').strip())
    xver = re.match(r'R\d[A-Z]?:\s*', t)
    t = re.sub(r'\s*\(new\)$', '', t[xver.end():]) if xver else t
    # a pointer to a web page, as Bundle.link.relation's '... - see http://www.iana.org/assignments/link-relations/...', goes
    t = re.sub(r'(?:^|\s*[,;(–-]\s*|(?<=[.!?])\s+)see:?\s+<?\w+://[^\s<>]+>?\)?\.?$', '', t, flags=re.I)
    # and so does one to the element's comment, which the views do not show
    t = re.sub(r'(?:^|\s*[,;(–-]\s*|(?<=[.!?])\s+)see\s+(?:the\s+)?comments?\)?\.?$', '', t, flags=re.I)
    return '' if FHIR_PATH.fullmatch(t.rstrip('.')) or xver and FHIR_PATH.match(t) else t


# codes between pipes, also full-width ones, as 'male ｜ female ｜ other ｜ unknown', or three or more displays, or displays between bare
# pipes, as 'Hispanic or Latino|Not Hispanic or Latino', unlike 'Regional Registry ID | Identifiant régional' in two languages
CODE_ITEM = r"[\w.'/()]+(?:-[\w.'/()]+)*"
DISPLAY_ITEM = r"[\w'/]+(?:-[\w'/]+)*(?: [\w'/]+(?:-[\w'/]+)*){0,5}"
CODE_LIST = re.compile(rf'^(?:{CODE_ITEM}(?:\s*[|｜]\s*{CODE_ITEM})+|{DISPLAY_ITEM}(?:\s*[|｜]\s*{DISPLAY_ITEM}){{2,}}|{DISPLAY_ITEM}(?:[|｜]{DISPLAY_ITEM})+)\s*\+?\s*\.?$')
# and three or more codes before or after the words of a text, as in 'home ｜ work ｜ temp ｜ old ｜ billing － 此地址的用途'
CODE_LIST_AROUND = re.compile(rf'^{CODE_ITEM}(?:\s*[|｜]\s*{CODE_ITEM}){{2,}}(?:\s*[|｜])?\s*\+?\s*[-－–。.,，:：]?\s*(?=\S)|\s*[,，:：]\s*{CODE_ITEM}(?:\s*[|｜]\s*{CODE_ITEM}){{2,}}\s*\+?$')
IDENTIFIER = re.compile(r'^(?:[A-Za-z][a-z]+(?:[A-Z][a-z]+)+|\S*\[x\])\.?$')
# base texts of every extension, also those SUSHI and Forge give a slice
GENERIC = {'extension', 'an extension', 'optional extensions element', 'optional extension element - found in all resources', 'value of extension',
           'additional content defined by implementations', 'extensions that cannot be ignored',
           'may be used to represent additional information that is not part of the basic definition of the element',
           'may be used to represent additional information that is not part of the basic definition of the resource',
           'value of extension - must be one of a constrained set of the data types (see extensibility for a list)',
           'value of extension - may be a resource or one of a constrained set of the data types (see extensibility in the spec for list)'}


def echoed_name(text):
    """Whether a text of a few words is a word and a camelCase name that starts with it, as 'Interpretationsbeeinflussende
    interpretationsbeeinflussendeEigenschaft', left by a search and replace."""
    words = text.rstrip('.').split()
    return len(words) <= 3 and any(re.fullmatch(r'[a-z]{2,}[A-Z]\w*', w) and any(j != i and fold(w).startswith(fold(v)) for j, v in enumerate(words))
                                   for i, w in enumerate(words))

# datatype parts whose base text only names the datatype they have
DATATYPE_PARTS = {'Coding': ('CodeableConcept.coding',), 'CodeableConcept': ('CodeableReference.concept',), 'Reference': ('CodeableReference.reference',)}


ANY_RESOURCE = {'http://hl7.org/fhir/StructureDefinition/Resource', 'http://hl7.org/fhir/StructureDefinition/DomainResource'}
TYPE_TEXT = {'boolean': 'yes / no', 'string': 'text', 'markdown': 'text', 'code': 'code', 'Coding': 'code', 'CodeableConcept': 'code',
             'integer': 'number', 'integer64': 'number', 'positiveInt': 'number', 'unsignedInt': 'number', 'decimal': 'number',
             'date': 'date', 'dateTime': 'date and time', 'instant': 'date and time', 'time': 'time', 'Period': 'period',
             'Quantity': 'amount', 'SimpleQuantity': 'amount', 'Count': 'amount', 'Distance': 'amount', 'Age': 'age', 'Duration': 'duration',
             'Range': 'range', 'Ratio': 'ratio', 'RatioRange': 'range', 'Reference': 'reference', 'CodeableReference': 'code or reference',
             'canonical': 'web address', 'uri': 'web address', 'url': 'web address', 'Identifier': 'identifier', 'id': 'identifier',
             'oid': 'identifier', 'uuid': 'identifier', 'Attachment': 'attachment', 'base64Binary': 'attachment', 'Annotation': 'note',
             'Timing': 'schedule', 'Signature': 'signature', 'HumanName': 'name', 'Address': 'address', 'ContactPoint': 'contact details',
             'Money': 'money', 'SampledData': 'measurement series', 'Dosage': 'dosage', 'Expression': 'expression'}


def type_text(types):
    """'date and time or period' for the datatypes an element allows; an open choice of every datatype is 'any type'."""
    if len(types) > 20:
        return 'any type'
    return ' or '.join(dict.fromkeys(w for t in types for w in TYPE_TEXT.get(t, humanize(t).lower()).split(' or ')))


UCUM_ATOMS = {'Cel': '°C', '[degF]': '°F', 'deg': '°', '[pi]': 'π', '[in_i]': 'in', '[ft_i]': 'ft', '[lb_av]': 'lb', '[oz_av]': 'oz',
              '[iU]': 'IU', '[IU]': 'IU', 'meq': 'mEq', 'ueq': 'µEq', 'eq': 'Eq', 'mo': 'month', 'wk': 'week', 'a': 'year', 'd': 'day'}
SUPERSCRIPT = str.maketrans('0123456789-', '⁰¹²³⁴⁵⁶⁷⁸⁹⁻')


def unit_text(unit):
    """A UCUM unit as read: mmHg for mm[Hg], °C for Cel, µg for ug, m² for m2, 10⁹/L for 10*9/L, L/day for L/d, annotations
    without braces, nothing for the unit 1. A unit already written for people passes unchanged."""
    if unit.strip() == '1':
        return ''
    if not re.search(r'[\[*.]|\b(?:Cel|meq|10\d|[a-zA-Z]+\d|u(?:g|L|l|mol|m|s|kat|IU|U|eq))\b|^(?:d|wk|mo|a)$|/(?:d|a|wk|mo)\b', unit):
        return re.sub(r'\{([^{}]*)\}', r'\1', unit).strip()

    def atom(m, part):
        a = m.group(0)
        if a in UCUM_ATOMS:
            # day, week, month and year read as words alone or after a slash, as in L/day
            return UCUM_ATOMS[a] if a not in ('d', 'wk', 'mo', 'a') or part.strip() == a or m.start() and part[m.start() - 1] == '/' else a
        if a.startswith('['):
            return a[1:-1].split('_')[0]
        # the UCUM prefix u is micro
        return 'µ' + a[1:] if re.fullmatch(r'u(?:g|L|l|mol|m|s|kat|IU|U|eq)', a) else a

    def readable(part):
        part = re.sub(r'\[[^\]]*\]|[A-Za-z]+', lambda m: atom(m, part), part)
        part = re.sub(r'10[*^](-?\d+)', lambda m: '10' + m.group(1).translate(SUPERSCRIPT), part)
        part = re.sub(r'(?<=[A-Za-zµ])(-?\d+)\b', lambda m: m.group(1).translate(SUPERSCRIPT), part)
        return re.sub(r'(?<=[^\d\s])\.(?=[^\d\s])', '·', part)
    # annotations in braces are words, kept as written
    return ''.join(x[1:-1] if x.startswith('{') else readable(x) for x in re.split(r'(\{[^{}]*\})', unit) if x).strip()


def vs_name(url, binding):
    """A name for a value set that is not in the guide or its packages, never its URI or OID: the words of its canonical,
    else the binding's own name or description, else 'Value set'."""
    tail = url.rstrip('/').split('/')[-1]
    answers = re.fullmatch(r'https?://loinc\.org/vs/(LL\d+-\d)', url)
    if answers:
        return f"LOINC answer list {answers.group(1)}"
    # a web page, an OID or a bare 'vs' says nothing about the codes; the binding may
    page = (re.search(r'[.](?:html?|aspx?|php)\b|[?#]', tail) or re.fullmatch(r'(?:urn:oid:)?[0-9.]+(?:--\d+)?', tail)
            or tail.lower() in ('vs', 'valueset', 'value-set'))
    words = '' if page else address_words(url, version=True)
    named = next((x.get('valueString') for x in binding.get('extension', []) if isinstance(x, dict)
                  and x.get('url') == 'http://hl7.org/fhir/StructureDefinition/elementdefinition-bindingName' and isinstance(x.get('valueString'), str)), None)
    about = plain(first_sentence(binding.get('description') or binding.get('documentation') or '')).rstrip('.')
    return words or (humanize(named) if named else about if 0 < len(about) <= 120 else 'Value set')


def implicit_system(url):
    """The code system an implicit value set holds every code of: http://loinc.org for http://loinc.org/vs,
    http://snomed.info/sct for http://snomed.info/sct?fhir_vs; None for any other value set."""
    m = re.fullmatch(r'(.+?)(?:/vs|\?(?:fhir_)?vs)', url)
    return m.group(1) if m else None


def tidy_title(title):
    """A value set title with letters spelled out apart joined again, as HTTP Verb for 'H T T P Verb'."""
    return re.sub(r'\b[A-Z](?: [A-Z]\b){2,}', lambda m: m.group().replace(' ', ''), title.strip())


def property_text(prop):
    """A code system concept property's value as filter values write it, as 'true' or a code."""
    for k, v in prop.items():
        if k.startswith('value'):
            v = v.get('code') if isinstance(v, dict) else v
            return str(v).lower() if isinstance(v, bool) else str(v)
    return None


def any_code(title):
    """The allowed values of a coded element open to a whole code system."""
    return f"Any code from {title}" if title else 'Any code'


def canonical_key(url):
    """A URI with http and https, and a trailing slash, made alike for matching."""
    return re.sub(r'^https:', 'http:', str(url).strip().rstrip('/'))


def address_words(url, version=False):
    """The words of a code system's web address, as 'Local drug catalog' for http://fhir.example.org/cs/local-drug-catalog;
    '' for an OID or an address without a readable last part. With version, a value set's trailing version number
    and ValueSet marker go, as 'Body site' for .../ValueSet/body-site-1 or .../BodySiteVS."""
    if re.fullmatch(r'(?:urn:oid:)?[0-9.]+', url) or not re.match(r'https?://', url):
        return ''
    tail = url.rstrip('/').split('?')[0].split('#')[0].split('/')[-1]
    if '/' not in url.split('//', 1)[-1].rstrip('/') or not re.search(r'[A-Za-z]{2}', tail) or re.fullmatch(r'[0-9.]+', tail):
        return ''
    tail = re.sub(r'\.\w+$', '', tail)
    if version:
        tail = re.sub(r'(?<=[A-Za-z])[-_]\d+$', '', tail)
        tail = re.sub(r'(?i)(?<=[a-z])[-_]?(?:vs|valueset)$|(?<=[a-z])VS$|(?<=_)VS_|^VS[-_]', '', tail) or tail
    if re.fullmatch(r'[a-z0-9_-]+', tail):
        words = [w.upper() if w.isalpha() and len(w) <= 3 and w not in SLUG_WORDS else w for w in re.split(r'[-_]+', tail) if w]
    else:
        # a lower-case letter before capitals is part of the name, as in eHDSI or eReC
        words = [x for w in re.split(r'[-_]+', tail) for x in ([w] if re.match(r'[a-z][A-Z]{2}|[a-z][A-Z][a-z][A-Z]', w) else split_name(w))]
    return cased(words) if words else ''


def text_key(text):
    return ' '.join(re.sub(r'[\W_]', ' ', plain(first_sentence(text or '')).lower()).split())


def wrapped(line, after):
    """Whether a line goes on in the next one: the next goes on in lower case, or the line ends at a comma, a number or a short word such as 'zur';
    not after the lead-in to a list."""
    return bool(after) and not line.endswith(':') and not LIST_ITEM.match(after) and bool(re.match(r'[a-z0-9(]', after) or re.search(r'(?:[,;§]|(?:^|\s)(?:[a-zäöüß]{1,3}|\d+))$', line))


def first_sentence(text):
    lines = [' '.join(x.split()) for x in re.split(r'\r\n?|\n', (text or '').strip())]
    # the first line, with any lines it is hard-wrapped onto
    end = next((k for k, x in enumerate(lines) if k and not wrapped(lines[k - 1], x)), len(lines))
    para = '\n'.join(lines[:end])
    for m in re.finditer(r'[.!?](?=\s|$)', para):
        head, rest = para[:m.end()], para[m.end():]
        # not at e.g., z.B., a list number, inside brackets or quotes, or before a number such as Abs. 2; always at the end of a line
        if rest[:1] == '\n' or not (m.group() == '.' and ABBREVIATION.search(para[:m.start()]) or head.count('(') > head.count(')')
                                       or head.count('"') % 2 or rest.lstrip()[:1].isdigit()):
            return head.replace('\n', ' ')
    line = para.replace('\n', ' ')
    if line.endswith(':'):
        # a lead-in to a list goes with the list
        items = [LIST_ITEM.sub('', x) for x in lines[end:] if x]
        return ' '.join([line] + [x if k == len(items) - 1 or re.search(r'[.!?;:,]$', x) else x + ';' for k, x in enumerate(items)])
    return line


PART_ORDER = ('type', 'system', 'version', 'code', 'value', 'contentType', 'currency', 'use', 'targetFormat', 'sigFormat')
FIXED_PARTS = {'Identifier': ('type', 'use', 'assigner.display', 'assigner.reference', 'assigner.identifier.value'), 'ContactPoint': ('system', 'use'), 'Attachment': ('contentType',),
               'CodeableConcept': ('text',), 'Money': ('currency',), 'Ratio': ('numerator', 'denominator'), 'Reference': ('type', 'identifier.type'),
               'HumanName': ('use',), 'Address': ('use', 'type'), 'Signature': ('type',)}
# the part that is the field's value, shown as 'Fixed: ...' when the profile fixes it
VALUE_PARTS = {'Identifier': ('value',), 'ContactPoint': ('value',), 'Annotation': ('text',), 'Reference': ('display', 'reference', 'identifier.value'),
               'HumanName': ('text',), 'Address': ('text',)}
# the part a field drawn as one is entered in, which a note that the profile requires or supports it would only repeat
CARRIER_PARTS = {'Reference': ('reference',), 'CodeableConcept': ('coding',), 'CodeableReference': ('concept', 'reference'), 'Coding': ('system', 'code'),
                 'Identifier': ('value',), 'ContactPoint': ('value',), 'Annotation': ('text',), 'Money': ('value',), 'Quantity': ('value',),
                 'SimpleQuantity': ('value',), 'Duration': ('value',), 'Age': ('value',), 'Distance': ('value',), 'Count': ('value',)}
QUANTITY_TYPES = {'Quantity', 'SimpleQuantity', 'Duration', 'Age', 'Distance', 'Count', 'Money'}
CODE_SYSTEMS = {('Identifier', 'use'): 'http://hl7.org/fhir/identifier-use', ('ContactPoint', 'system'): 'http://hl7.org/fhir/contact-point-system',
                ('ContactPoint', 'use'): 'http://hl7.org/fhir/contact-point-use', ('HumanName', 'use'): 'http://hl7.org/fhir/name-use',
                ('Address', 'use'): 'http://hl7.org/fhir/address-use', ('Address', 'type'): 'http://hl7.org/fhir/address-type'}


ACRONYMS = {'id': 'ID', 'url': 'URL', 'uri': 'URI', 'uuid': 'UUID', 'oid': 'OID', 'fhir': 'FHIR', 'html': 'HTML', 'xhtml': 'XHTML',
            'udi': 'UDI', 'etag': 'ETag', 'snomed': 'SNOMED', 'loinc': 'LOINC', 'icd': 'ICD', 'ucum': 'UCUM'}
# abbreviations ids use for a word, as in preAuthRef or sectionProceduresHx
ABBREVIATIONS = {'auth': 'authorization', 'ref': 'reference', 'refs': 'references', 'desc': 'description', 'param': 'parameter',
                 'params': 'parameters', 'hx': 'history', 'lic': 'license', 'num': 'number', 'prac': 'practitioner', 'org': 'organization',
                 'hosp': 'hospital', 'loc': 'location', 'cat': 'category', 'mgmt': 'management', 'qty': 'quantity', 'dx': 'diagnosis',
                 'addr': 'address', 'msg': 'message', 'req': 'request', 'emp': 'employee', 'ctrl': 'control', 'cert': 'certification',
                 'img': 'imaging', 'enctr': 'encounter', 'doc': 'document', 'obs': 'observation', 'proc': 'procedure'}
LATIN = '0-9A-Za-z\u00c0-\u024f'
GERMAN = re.compile(r'[äöüßÄÖÜ]|\b(?:der|das|dem|und|oder|für|eines?|einer|nicht|wird|zur|zum|bei|mit|von|ist|im|auf|aller?)\b|\w{3,}(?:ung|ungen|keit|heit|schaft)\b')
# text in another language than English: German, or function words and accents of Romance languages
ROMANCE = re.compile(r'\b(?:del|las|los|el|que|para|por|con|une|des|du|les|della|nel|una|uno|dos)\b', re.I)
FOREIGN = re.compile(GERMAN.pattern + '|' + ROMANCE.pattern + r'|[áéíóúñãõçàèìò]', re.I)
# words a slice name leaves out of the phrase it stands for, as in lieuDepart for 'Lieu de départ'
LINKS = {'d', 'l', 'de', 'du', 'des', 'la', 'le', 'da', 'do', 'dos', 'das', 'di', 'del', 'van', 'der', 'den', 'von', 'zu', 'zur', 'zum'}
# realms that profile ids start with, as us in us-core-patient
REALMS = {'us', 'uv', 'au', 'ca', 'ch', 'eu', 'uk', 'nz', 'dk', 'se', 'no', 'fi', 'nl', 'de', 'fr', 'be', 'at', 'il', 'ips'}
# short words that join others into a phrase rather than a name
LINK_WORDS = {'of', 'to', 'as', 'at', 'in', 'on', 'by', 'or', 'and', 'for', 'is'}
# two consonants that can start a word, as in IClaim or hRDrzava
ONSETS = {'bl', 'br', 'ch', 'cl', 'cr', 'dr', 'fl', 'fr', 'gl', 'gn', 'gr', 'kl', 'kn', 'kr', 'kv', 'ph', 'pf', 'pl', 'pr', 'ps', 'qu', 'sc', 'sh', 'sk', 'sl',
          'sm', 'sn', 'sp', 'st', 'sv', 'sw', 'th', 'tr', 'tw', 'vl', 'wh', 'wr', 'zw'}


def starts_word(m):
    """Of two capitals before lower case, the second starts a word, as in KAdministration or IClaim, unless that leaves no word to start,
    as in IDnumber or EPvisit, where the two are an acronym."""
    a, b, c = m.group(1), m.group(2), m.group(3)
    return f'{a} ' if (a + b).lower() not in ACRONYMS and (b in 'AEIOUY' or c in 'aeiouy' or (b + c).lower() in ONSETS) else a


def split_name(name):
    """Words of an id such as VSCat, memberID, e-mail or ergaenzende_Angaben, in their original case."""
    name = re.sub(r'(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z]{2})(?=[A-Z][a-z]{2})|(?<=[A-Za-z][a-z]{3})(?=[0-9]+(?:$|[^0-9A-Z]))|(?<=[0-9])(?=[a-z]{3})', ' ', name.replace('[x]', ''))
    name = re.sub(r'\b([A-Z])(?=([A-Z])([a-z])[a-z])', starts_word, name)
    name = re.sub(r'\b([A-Z]{2,})(?=[a-z]{4,}\b)', r'\1 ', name)
    # a hyphen next to a single letter joins (E-mail, INS-C), any other one separates
    return re.sub(r'(?<=[^\W_]{2})-(?=[^\W_]{2})|(?<=[^\W_])-(?=[0-9])|(?<=[0-9])-(?=[^\W_])|_', ' ', name).split()


def humanize(name):
    words = split_name(name)
    return cased(words) if words else name


def cased(words):
    out = []
    for i, w in enumerate(words):
        if len(w) > 1 and w.isupper() or sum(ch.isupper() for ch in w) > 1:
            pass
        elif w.lower() in ACRONYMS:
            w = ACRONYMS[w.lower()]
        elif w.lower() in ABBREVIATIONS:
            w = ABBREVIATIONS[w.lower()]
            if out and out[-1].lower() == w:
                continue
            w = w.capitalize() if i == 0 else w
        elif re.fullmatch('[A-Za-z]{1,3}[0-9]+', w) or len(w) > 2 and w.isalpha() and not re.search('[aeiouyAEIOUY]', w):
            w = w.upper()
        else:
            w = w.capitalize() if i == 0 else w.lower()
        out.append(w)
    # a prefix written as a word of its own, as in preAuthRef
    return re.sub(r'\b(Pre|pre) (?=[a-z]{3})', r'\1-', ' '.join(out))


# the template translates these words where they end a label, as it does TYPE_TEXT
TYPE_WORDS = {'dateTime': 'date and time', 'boolean': 'yes / no', 'CodeableConcept': 'coded', 'Coding': 'coded',
              'string': 'text', 'markdown': 'text', 'Timing': 'schedule', 'integer': 'number', 'positiveInt': 'number', 'unsignedInt': 'number',
              'integer64': 'number', 'decimal': 'number', 'Reference': 'reference', 'instant': 'date and time', 'canonical': 'reference',
              'uri': 'web address', 'url': 'web address', 'Quantity': 'quantity', 'SimpleQuantity': 'quantity'}


def type_word(code):
    return TYPE_WORDS.get(code) or TYPE_TEXT.get(code) or humanize(code).lower()


def type_slice_words(last, e):
    """'date and time' for a value[x] type slice such as deceased[x]:deceasedDateTime."""
    head, _, name = last.partition(':')
    codes = [t.get('code') for t in e.get('type', [])]
    if head.endswith('[x]') and len(codes) == 1 and name == head[:-3] + codes[0][:1].upper() + codes[0][1:]:
        return type_word(codes[0])
    return None


def typed_choice(last, e):
    """'value' for a choice an STU3 snapshot names by its one type, as valueQuantity for value[x]; None for any other element."""
    base = ((e.get('base') or {}).get('path') or '').rpartition('.')[2]
    codes = [t.get('code') or '' for t in e.get('type', [])]
    if base.endswith('[x]') and len(codes) == 1 and last == base[:-3] + codes[0][:1].upper() + codes[0][1:]:
        return base[:-3]
    return None


def type_slice_label(last, e):
    """'Deceased (date and time)' for a value[x] type slice such as deceased[x]:deceasedDateTime."""
    words = type_slice_words(last, e)
    return f"{humanize(last.partition(':')[0])} ({words})" if words else None


def fold(w, umlauts=False):
    """A word's letters and digits in lower case without accents, to match ids to text (ae for ä with umlauts)."""
    w = w.lower().replace('ß', 'ss')
    if umlauts:
        w = w.replace('ä', 'ae').replace('ö', 'oe').replace('ü', 'ue')
    return re.sub('[^0-9a-z]', '', unicodedata.normalize('NFKD', w))


def acronym_part(w):
    return any(re.fullmatch('[A-Z][A-Z0-9]*', p) for p in w.split('-'))


def acronyms(label, text, spelling=False):
    """Take the casing of acronyms such as ABO or ICD-10 from the element's short text; with spelling, also its accents and German nouns."""
    upper = lambda w: sum(ch.isupper() for ch in w)
    found = {}
    for t in re.findall(f'[{LATIN}]+(?:-[{LATIN}]+)*', text or ''):
        for w in ([t] if acronym_part(t) else []) + t.split('-') if '-' in t else [t]:
            for k in (fold(w), fold(w, True)):
                if k not in found or upper(found[k]) < 2 and upper(w) > upper(found[k]):
                    found[k] = w
    words, out = label.split(), []
    # German capitals only for a label all in the text's words, not an English one in a German guide
    german = bool(GERMAN.search(text or '')) and all(fold(w) in found for w in words[1:] if w.isalpha())
    while words:
        n = next((n for n in (3, 2) if len(words) >= n and all(w.isalnum() for w in words[:n])
                  and '-' in found.get(fold(''.join(words[:n])), '')), 1)
        lead, seg, tail = re.fullmatch(r'(\W*)(.*?)(\W*)', ' '.join(words[:n])).groups()
        t = found.get(fold(seg))
        if not t or len(seg) > 1 and seg.isupper() and upper(t) < 2 or n == 1 and '-' in t and not acronym_part(t) or upper(t) < 2 and not spelling:
            t = seg
        elif upper(t) < 2:
            t = t if german and t[:1].isupper() else t.lower()
            t = t[:1].upper() + t[1:] if not out or seg[:1].isupper() else t
        out.append(lead + t + tail)
        words = words[n:]
    return ' '.join(out)


def spelled(words, text, abbrev=False, initials=False):
    """The part of a text that spells out an id's words, e.g. 'Member ID' for memberid or 'Lieu de départ' for lieuDepart.
    It can also take abbreviations (prac lic for practitioner license) or initials (VS for Vital Signs)."""
    spans = [(m.start() + a, m.start() + b) for m in re.finditer(f'[{LATIN}]+', text or '')
             for cuts in [[0] + [x.start() for x in re.finditer(r'(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])', m.group())] + [len(m.group())]]
             for a, b in zip(cuts, cuts[1:])]
    for umlauts in (False, True):
        found = spelled_in([(a, b, fold(text[a:b], umlauts)) for a, b in spans], [fold(w) for w in words], text, abbrev, initials)
        if found:
            return found
    return None


def spelled_in(pieces, keys, text, abbrev, initials):
    full, ends = ''.join(keys), sorted({sum(map(len, keys[:i])) for i in range(len(keys) + 1)})

    def go(j, i, skips):
        if i == len(full):
            return j
        if j == len(pieces):
            return None
        k = pieces[j][2]
        # a word of the text may split a word of the id (memberid, Member ID) but not join two (carePlan, Careplan)
        if k and full.startswith(k, i) and not any(i < b < i + len(k) for b in ends):
            found = go(j + 1, i + len(k), skips)
            if found:
                return found
        e = next((x for x in ends if x > i), i) if i in ends else i
        if abbrev and 2 <= e - i <= 4 and full[i:e] not in ACRONYMS and len(k) >= e - i + 3 and k.startswith(full[i:e]):
            found = go(j + 1, e, skips)
            if found:
                return found
        if initials and len(keys) == 1 and 2 <= e - i <= 5 and j + e - i <= len(pieces) and all(
                pieces[j + t][2][:1] == full[i + t] and pieces[j + t][2].isalpha() for t in range(e - i)):
            found = go(j + e - i, e, skips)
            if found:
                return found
        if i and skips < 2 and text[pieces[j][0]:pieces[j][1]] in LINKS:
            return go(j + 1, i, skips + 1)
        return None

    for j in range(len(pieces)):
        end = go(j, 0, 0) if full else None
        if end and re.fullmatch(f"(?:[{LATIN} -]|'(?=s\\b)|(?<=\\b[dl])')+", text[pieces[j][0]:pieces[end - 1][1]]):
            return text[pieces[j][0]:pieces[end - 1][1]]
    return None


def abbreviates(w, text):
    """Whether a folded word of an id shortens a word of the text (img for imaging, il for Israeli), gives the initials of some (mrn)
    or shortens a run of words, each giving a letter, as ppn for Passport Number."""
    keys = [fold(x) for x in re.findall(f'[{LATIN}]+', text)]
    sub = lambda a, b: a[:1] == b[:1] and re.fullmatch('.*?'.join(map(re.escape, a)) + '.*', b) is not None
    run = lambda ks: len(ks) > 1 and sub(w, ''.join(ks)) and all(k[:1] in w for k in ks)
    return (any(sub(w, k) for k in keys if len(k) > len(w)) or any(''.join(k[:1] for k in keys[i:i + len(w)]) == w for i in range(len(keys)))
            or any(run(keys[i:j]) for i in range(len(keys)) for j in range(i + 2, min(i + len(w), len(keys)) + 1)))


def package_words(name, text):
    """A guide's name from its package id, for a package without a title: the last part of the id that is not a FHIR version or a country or
    region code, as the package's description spells it (PS-AB for psab, OLIS for Ontario Laboratory Information System) or in words (Colonoscopy report)."""
    parts = [x for x in str(name or '').split('.') if not re.fullmatch(r'r\d+b?|stu\d|fhir', x)]
    name = next((x for x in reversed(parts) if len(x) > 2), parts[-1] if parts else '')
    found = spelled([name], text) if name else None
    if found:
        return found[:1].upper() + found[1:]
    words = re.findall(f'[{LATIN}]+(?:-[{LATIN}]+)*', text or '')
    for i in range(len(words) - len(name) + 1):
        if len(name) > 1 and fold(''.join(w[0] for w in words[i:i + len(name)])) == fold(name) and all(w[0].isupper() for w in words[i:i + len(name)]):
            return name.upper()
    # a name run together from a word of the description and another, as colonoscopyreport
    said = {fold(w) for w in words}
    k = next((k for k in range(len(name) - 3, 3, -1) if name[:k].isalpha() and name[:k].islower() and fold(name[:k]) in said), None)
    return humanize(f'{name[:k]} {name[k:]}' if k else name) if name else ''


def label_like(text):
    """Whether an authored label or a code's display reads as a field's name: one short line, not a sentence or a note."""
    text = (text or '').strip() if isinstance(text, str) else ''
    return bool(text) and '\n' not in text and len(text) <= 60 and len(text.split()) <= 8 and not (text.endswith('.') and len(text.split()) > 3)


def label_key(text):
    """A label's letters in lower case, in any script, so that Care team and Careteam compare equal."""
    return re.sub(r'[\W_]', '', text.lower())


def name_text(text):
    """A short text or title as a label: no leading article or Extension word (The priority of a message, FR conclusion extension)."""
    text = re.sub(r'^(?:the|an?|extension)\s+|\s+extension$', '', plain(text).strip(), flags=re.I)
    return sentence(text, bool(GERMAN.search(text)))


def sentence(text, german=False):
    """A phrase from a short text or title as a label: in sentence case unless German, with ids in it (valueBoolean, face-to-face) split."""
    words = []
    for t in text.split(' '):
        for w in t.split('-') if '-' in t and not acronym_part(t) and not re.search('[0-9]', t) else [t]:
            if re.fullmatch('[a-z]{3,}(?:[A-Z][a-z]+)+|[A-Z][a-z]{5,}(?:[A-Z][a-z]+)+', w) or fold(w) in ('datetime', 'codeableconcept'):
                words += split_name(w)
            else:
                words.append(w)
    if not german:
        words = [w if i == 0 or not re.fullmatch('[A-Z][a-z]+', w) else w.lower() for i, w in enumerate(words)]
    out = ' '.join(ACRONYMS.get(w.lower(), w) for w in words if w)
    return out[:1].upper() + out[1:]


def parent_id(eid):
    head, _, last = eid.rpartition('.')
    if ':' in last:
        return head + '.' + last.split(':')[0] if head else last.split(':')[0]
    return head


def is_slice(eid):
    return ':' in eid.rpartition('.')[2]


def choice_kind(types, bound):
    """The one kind of field that holds every type of a choice, or None when they need different fields."""
    coded = any(TYPE_MAP.get(t) == 'coded' for t in types)
    # a coded concept has text of its own, so it takes plain text as well
    kinds = {TYPE_MAP.get(t, 'text') for t in types if not (coded and t in ('string', 'markdown'))}
    if kinds == {'count', 'decimal'}:
        return 'decimal'
    if kinds == {'date', 'datetime'}:
        return 'datetime'
    # a date and time is a period with a start
    if 'period' in kinds and kinds <= {'date', 'datetime', 'period'}:
        return 'period'
    if kinds == {'coded', 'link'}:
        return 'coded' if bound else 'link'
    return next(iter(kinds)) if len(kinds) == 1 else None


def bindable(types):
    return any(TYPE_MAP.get(t) in ('coded', 'quantity') or t in ('CodeableReference', 'string', 'uri') for t in types)


def is_tech(e):
    last = e['path'].split('.')[-1]
    return not is_slice(e['id']) and (last in ANY_TECH or (last in ROOT_TECH and e['path'].count('.') == 1))


def is_technical(e):
    """An element only systems use, with all its parts: the resource's id, meta, implicitRules, language, text, contained, and a Bundle entry's fullUrl."""
    segs = e['path'].split('.')
    return len(segs) > 1 and (segs[1] in ROOT_TECH or segs[1:] == ['id']) or e['path'] == 'Bundle.entry.fullUrl'


OBLIGATION = 'http://hl7.org/fhir/StructureDefinition/obligation'
# obligations that do not make a system use the element: only not failing on it, ignoring it, keeping it out of the narrative, or validating it
NOT_SUPPORTING = {'no-error', 'ignore', 'exclude-narrative', 'reject-invalid', 'accept-invalid'}


def obligations(sd):
    """Element id -> the obligation codes (SHALL:populate ...) on it, from the element and from the profile's ones that name it with elementId."""
    out = {}
    for e in sd.get('snapshot', {}).get('element', []):
        for x in e.get('extension', []):
            if isinstance(x, dict) and x.get('url') == OBLIGATION:
                out.setdefault(e.get('id'), []).extend(s.get('valueCode') for s in x.get('extension', []) if s.get('url') == 'code')
    for x in sd.get('extension', []):
        if isinstance(x, dict) and x.get('url') == OBLIGATION:
            codes = [s.get('valueCode') for s in x.get('extension', []) if s.get('url') == 'code']
            for s in x.get('extension', []):
                if s.get('url') == 'elementId' and isinstance(s.get('valueString'), str):
                    out.setdefault(s['valueString'], []).extend(codes)
    return {k: list(dict.fromkeys(c for c in v if isinstance(c, str))) for k, v in out.items()}


def supporting(code):
    """True for an obligation that makes the element supported, as Must Support does: SHALL or SHOULD do something with it."""
    verb, _, act = code.partition(':')
    return verb in ('SHALL', 'SHOULD') and act not in NOT_SUPPORTING


def is_type_marker(by_id, eid):
    """The cross-version _datatype sub-extension, which only names the datatype the extension stands for."""
    marker = 'http://hl7.org/fhir/StructureDefinition/_datatype'
    e = by_id.get(eid) or {}
    # named by its fixed url, or by its slice name and the profile it is typed with when the url is left open
    return fixed_value(by_id.get(eid + '.url')) == marker or e.get('sliceName') == '_datatype' and any(
        p.split('|')[0] == marker for t in e.get('type', []) for p in t.get('profile') or [])


def combine(inner, outer):
    lo, hi = inner.split('..')
    olo, ohi = outer.split('..')
    return f"{0 if olo == '0' else lo}..{'*' if ohi != '1' else hi}"


def contains(actual, pattern):
    if isinstance(actual, list):
        return any(contains(a, pattern) for a in actual)
    if isinstance(pattern, dict):
        return isinstance(actual, dict) and all(k in actual and (
            all(contains(actual[k], x) for x in pv) if isinstance(pv, list) else contains(actual[k], pv))
            for k, pv in pattern.items())
    return actual == pattern


def ordinal(c):
    """The score a value set or code system gives a concept (R4 ordinalValue, R5 itemWeight)."""
    for x in (c or {}).get('extension', []):
        if isinstance(x, dict) and str(x.get('url', '')).endswith(('ordinalValue', 'itemWeight')) and isinstance(x.get('valueDecimal'), (int, float)):
            return x['valueDecimal']
    for p in (c or {}).get('property', []):
        if isinstance(p, dict) and p.get('code') in ('itemWeight', 'ordinalValue', 'weight') and isinstance(p.get('valueDecimal'), (int, float)):
            return p['valueDecimal']
    return None


def example_files(pkg):
    """(resourceType, id, file) of the examples in a package's example folders, such as example/ or examples/,
    from a folder's .index.json or, without one, from its files."""
    out = []
    for d in sorted(x for x in pkg.glob('example*') if x.is_dir()):
        idx = d / '.index.json'
        if idx.exists():
            out += [(e['resourceType'], e['id'], d / e['filename']) for e in load(idx).get('files', [])
                    if e.get('resourceType') and e.get('id') and e.get('filename')]
            continue
        for f in sorted(d.glob('*.json')):
            try:
                r = load(f)
            except (ValueError, UnicodeDecodeError, OSError):
                continue
            if isinstance(r, dict) and isinstance(r.get('resourceType'), str) and isinstance(r.get('id'), str):
                out.append((r['resourceType'], r['id'], f))
    return out


def fixed_value(e):
    return next((v for k, v in (e or {}).items() if k.startswith(('fixed', 'pattern'))), None)


def dig(v, segs):
    """The values at a path inside a fixed or pattern value, through every repetition."""
    vals = [v]
    for s in segs:
        vals = [x.get(s) for y in vals for x in (y if isinstance(y, list) else [y]) if isinstance(x, dict) and x.get(s) is not None]
    return [x for y in vals for x in (y if isinstance(y, list) else [y]) if x is not None]


def part_values(els, base, rel):
    """Values fixed for a part of element base: on the part itself or in a pattern on an element between."""
    segs = rel.split('.') if rel else []
    for i in range(len(segs), -1, -1):
        v = dig(fixed_value(els.get('.'.join([base] + segs[:i]))), segs[i:])
        if v:
            return v
    return []


def unsliced_fixes(els, diff):
    """The snapshot with each part of a slice given the fixed or pattern value the differential sets on the same part
    of the unsliced element, which binds every repetition, unless the part has its own."""
    by_id = {e['id']: e for e in els}
    rules = []
    for d in diff:
        e = by_id.get(d.get('id'))
        k = next((k for k in (e or {}) if k.startswith(('fixed', 'pattern'))), None)
        if k:
            rules.append((e['id'].split('.'), k, e[k]))
    out = []
    for e in els:
        if rules and fixed_value(e) is None:
            segs = e['id'].split('.')
            codes = {t.get('code') for t in e.get('type', [])}
            for ds, k, v in rules:
                # e.g. patternCode on a part of type code
                t = k[5:] if k.startswith('fixed') else k[7:]
                if len(ds) == len(segs) and ds != segs and all(a == b or ':' not in b and a.split(':')[0] == b or a.startswith(b + '/')
                                                              for a, b in zip(segs, ds)) and (not codes or {t, t[:1].lower() + t[1:]} & codes):
                    e = dict(e, **{k: v})
                    break
        out.append(e)
    return out


def no_system(v):
    """A fixed part without its code or identifier system, which shows on its own line; the UCUM unity unit '1' says nothing."""
    if isinstance(v, dict):
        v = {k: no_system(x) for k, x in v.items() if k != 'system' and not (k == 'code' and x == '1' and v.get('system') == 'http://unitsofmeasure.org')}
        return {k: x for k, x in v.items() if x not in ({}, None)}
    return v


def normalize(sd):
    """Bring STU3 shapes (string profile/targetProfile, valueSetReference) to the R4+ form."""
    for e in sd.get('snapshot', {}).get('element', []) + sd.get('differential', {}).get('element', []):
        if any('code' not in t for t in e.get('type', [])):
            # a primitive's value element can have a type with only an extended _code (STU3)
            e['type'] = [t for t in e['type'] if 'code' in t]
            if not e['type']:
                del e['type']
        for t in e.get('type', []):
            for k in ('profile', 'targetProfile'):
                if isinstance(t.get(k), str):
                    t[k] = [t[k]]
            if re.match(r'https?://', t['code']) and not t['code'].startswith('http://hl7.org/fhirpath/'):
                # a logical model's element typed as another logical model: read as a reference to it
                t['targetProfile'] = [t['code']]
                t['code'] = 'Reference'
        b = e.get('binding')
        if b and 'valueSet' not in b:
            ref = (b.get('valueSetReference') or {}).get('reference') or b.get('valueSetUri')
            if ref:
                b['valueSet'] = ref
    dedupe_elements(sd)
    slice_profiled_extensions(sd)
    fold_orphan_slices(sd)
    return sd


def dedupe_elements(sd):
    """A malformed snapshot can repeat an element id (the base Bundle.identifier, then the profile's own constraint on it without a
    type): read one element, in the first one's place, with what the later copies say over what the earlier one says."""
    els = sd.get('snapshot', {}).get('element', [])
    first, out = {}, []
    for e in els:
        eid = e.get('id')
        if not isinstance(eid, str) or eid not in first:
            first.setdefault(eid, e)
            out.append(e)
            continue
        first[eid].update(e)
    if len(out) < len(els):
        warn(f"{sd.get('id')}: its snapshot repeats {len(els) - len(out)} element ids; merged each into one")
        sd['snapshot']['element'] = out


def slice_profiled_extensions(sd):
    """An extension element typed with one extension profile but not sliced (Condition.note.extension as hr-annotation-type) holds that
    extension as a slice would: read it as a slice named after the profile, under a bare extension element, so it shows as one."""
    els = sd.get('snapshot', {}).get('element', [])
    ids = {e.get('id') for e in els}
    named = {}
    for e in els:
        eid = e.get('id')
        profs = [p for t in e.get('type', []) for p in t.get('profile') or []]
        if (isinstance(eid, str) and '.' in eid and eid.rpartition('.')[2] in ('extension', 'modifierExtension') and e.get('max') != '0'
                and [t.get('code') for t in e.get('type', [])] == ['Extension'] and len(profs) == 1 and not any(str(i).startswith(eid + ':') for i in ids)):
            named[eid] = re.split('[/#]', profs[0].split('|')[0])[-1]
    if not named:
        return
    for key in ('snapshot', 'differential'):
        out = []
        for e in sd.get(key, {}).get('element', []):
            eid = str(e.get('id', ''))
            base = next((b for b in named if eid == b or eid.startswith(b + '.')), None)
            if base is None:
                out.append(e)
                continue
            new = base + ':' + named[base] + eid[len(base):]
            if eid == base:
                if key == 'snapshot':
                    out.append({k: v for k, v in dict(e, min=0, max='*', type=[{'code': 'Extension'}]).items() if k not in ('mustSupport', 'sliceName')})
                e = {k: v for k, v in dict(e, sliceName=named[base]).items() if k != 'slicing'}
            out.append(dict(e, id=new))
        if out:
            sd[key]['element'] = out


def fold_orphan_slices(sd):
    """Older snapshots hold a lone slice with no base element (FamilyMemberHistory.relationship:Relationship,
    STU3 Observation.valueQuantity:valueQuantity beside Observation.value[x]:valueQuantity.value): read it as the element."""
    els = [e for e in sd.get('snapshot', {}).get('element', []) if isinstance(e.get('id'), str)]
    by_id = {e['id']: e for e in els}

    def choice(prefix, seg, eid):
        # STU3 names a type slice after its type (valueQuantity:valueQuantity) where others use value[x]:valueQuantity
        name, _, sl = seg.partition(':')
        stems = [name[:i] for i in range(1, len(name)) if name[i].isupper() and name[0].islower()]
        if not sl or not stems:
            return seg
        codes = [t.get('code', '') for t in (by_id.get(eid) or {}).get('type', [])]
        cap = codes[0][:1].upper() + codes[0][1:] if len(codes) == 1 else ''
        typed = name[:-len(cap)] if cap and name.endswith(cap) else ''
        path = (by_id.get(eid) or {}).get('path', '').rpartition('.')[2]
        for stem in reversed(stems):
            x = stem + '[x]'
            if stem == typed and eid.rpartition(':')[0] not in by_id or path == x or any(
                    i == f"{prefix}.{x}" or i.startswith((f"{prefix}.{x}:", f"{prefix}.{x}.")) for i in by_id):
                return f"{x}:{sl}"
        return seg

    def rename(eid):
        segs, out = eid.split('.'), []
        for i, seg in enumerate(segs):
            out.append(choice('.'.join(out), seg, '.'.join(segs[:i + 1])) if ':' in seg else seg)
        return out

    first = [rename(e['id']) for e in els]
    ids = {'.'.join(x) for x in first}
    slices = {}
    for x in first:
        for i, seg in enumerate(x):
            if ':' in seg:
                slices.setdefault('.'.join(x[:i] + [seg.split(':')[0]]), set()).add(seg.split(':')[1])
    orphan = {b for b, names in slices.items() if b not in ids and len(names) == 1}

    def fold(x):
        return [seg.split(':')[0] if ':' in seg and '.'.join(x[:i] + [seg.split(':')[0]]) in orphan else seg
                for i, seg in enumerate(x)]

    for e, x in zip(els, first):
        y = fold(x)
        if ':' not in y[-1]:
            e.pop('sliceName', None)
        e['id'] = '.'.join(y)
    final = {e['id'] for e in els}

    def expand(x):
        # a differential may write a choice type in short form (Observation.valueQuantity for value[x]:valueQuantity)
        out = []
        for seg in x:
            if ':' not in seg and '.'.join(out + [seg]) not in final and seg[:1].islower():
                for stem in [seg[:i] for i in range(len(seg) - 1, 0, -1) if seg[i].isupper()]:
                    alt = next((a for a in (f"{stem}[x]:{seg}", f"{stem}[x]") if '.'.join(out + [a]) in final), None)
                    if alt:
                        seg = alt
                        break
            out.append(seg)
        return out

    for d in sd.get('differential', {}).get('element', []):
        if isinstance(d.get('id'), str):
            d['id'] = '.'.join(expand(fold(rename(d['id']))))


class Build:
    def __init__(self, out_dir, prefix='', package_dirs=None):
        self.out = Path(out_dir)
        self.package_dirs = [Path(d).expanduser() for d in package_dirs or ['~/.fhir/packages']]
        self.prefix = prefix
        self.sds, self.by_url, self.cache, self._pkg, self._examples, self._canon = {}, {}, {}, None, None, None
        self._internals = {}
        self._dep_pkgs, self._dep_examples = [], None
        self._ref_of, self._claimed = {}, {}
        self.copies = {}  # id of a working copy of an example -> the example, for Bundle lookups
        self.missing = set()  # extension definitions not found, warned about once
        self._describing = set()
        igs = [load(f) for f in sorted(self.out.glob('ImplementationGuide-*.json'))]
        self.pkg = next((load(f) for f in (self.out / 'package.manifest.json', self.out / 'package.json') if f.exists()), {})
        # a package folder can hold other guides' IGs as examples: take the one the package is
        name = self.pkg.get('name') or ''
        base = re.sub(r'\.r\d+b?$', '', name)
        canon = str(self.pkg.get('canonical') or '').rstrip('/')
        own = ([g for g in igs if g.get('packageId') == name] or [g for g in igs if base and str(g.get('packageId', '')).startswith(base)]
               or [g for g in igs if canon and str(g.get('url', '')).startswith(canon + '/')])
        # one IG published under another package name is still the guide's own, unless its canonical says otherwise
        self.ig = (own or [g for g in igs if not self.pkg or len(igs) == 1 and ('packageId' not in g or not canon)] or [{}])[0]
        # the Type/id of the resources the IG lists, which hold a canonical URL several of the guide's resources share
        self._listed = {'/'.join(str(ref).split('/')[-2:]) for res in self.ig.get('definition', {}).get('resource', [])
                        + [x for pk in self.ig.get('package', []) for x in pk.get('resource', [])] if isinstance(res, dict)
                        for ref in [(res.get('reference') or res.get('sourceReference') or {}).get('reference')] if ref}
        for f in sorted(self.out.glob('StructureDefinition-*.json')):
            sd = load(f)
            if sd.get('resourceType') != 'StructureDefinition':
                continue
            normalize(sd)
            if any('id' not in e for e in sd.get('snapshot', {}).get('element', [])):
                warn(f"skipped {f.name}: its elements have no ids (FHIR DSTU2 or older)")
                continue
            self.sds[sd['id']] = sd
            if self.canon_wins(sd, self.by_url.get(sd['url'])):
                self.by_url[sd['url']] = sd
        self.local_vs, held, self._lost_vs = {}, {}, set()
        for f in sorted(self.out.glob('ValueSet-*.json')):
            vs = load(f)
            url = vs.get('url')
            if self.canon_wins(vs, held.get(url, (None,))[0]):
                if url in held:
                    self._lost_vs.add(held[url][1])
                held[url], self.local_vs[url] = (vs, f.name), vs['id']
            else:
                self._lost_vs.add(f.name)
        self._local_cs, self._vs_concepts, self._more = None, None, None
        self.expansions, self.known, self.known_rank, self.seen, self.seen_other = {}, {}, {}, {}, {}
        known_rank = self.known_rank
        exp = self.out / 'expansions.json'
        if exp.exists():
            for entry in load(exp).get('entry', []):
                vs = entry['resource']
                lang = next((p.get('valueCode') or p.get('valueString') for p in vs.get('expansion', {}).get('parameter', [])
                             if p['name'] == 'displayLanguage'), None)
                here = bool(lang) and same_lang(lang, LANG)
                rank = 0 if here else 1 if lang is None else 2
                for c in flatten_contains(vs.get('expansion', {}).get('contains', [])):
                    key = (c.get('system'), c.get('code'))
                    d = (not here and LANG != DEFAULT_LANG and designated(c)) or c.get('display')
                    r = 0 if d != c.get('display') else rank
                    if d and d != c.get('code') and r < known_rank.get(key, 3):
                        self.known[key], known_rank[key] = d, r
                if vs['url'] not in self.expansions or here:
                    self.expansions[vs['url']] = vs
        else:
            warn(f'{exp} missing, coded values will list codes only for value sets that are plain lists from HL7 packages')

    def canon_wins(self, r, held):
        """Whether resource r takes a canonical URL from `held`, the guide's resource already holding it: always when none does, never
        from one of another type (the index's own order decides), else when r ranks first by being listed in the IG's resources, then
        by the highest version, then by an id equal to the URL's last segment, then by the lower id."""
        if held is None:
            return True
        if r.get('resourceType') != held.get('resourceType'):
            return False
        a, b = (f"{x.get('resourceType')}/{x.get('id')}" in self._listed for x in (r, held))
        if a != b:
            return a
        a, b = (semver_key(str(x.get('version') or '')) for x in (r, held))
        if a != b:
            return a > b
        a, b = (str(x.get('id')) == str(x.get('url') or '').rstrip('/').rpartition('/')[2] for x in (r, held))
        if a != b:
            return a
        return str(r.get('id')) < str(held.get('id'))

    def sd(self, pid):
        if pid not in self.sds:
            sys.exit(f'error: StructureDefinition-{pid}.json not found in {self.out}')
        return self.sds[pid]

    def find_instance(self, ref, within=None):
        """An example instance by Type/id: the entry of the Bundle holding `within`, its own file, or else an entry of any example Bundle;
        a fullUrl (urn:uuid:...) resolves only in the Bundle that holds `within`."""
        if ref.startswith('urn:'):
            return self.bundle_for(within).get(ref)
        self.example_for('')
        ref = re.sub(r'/_history/[^/]+$', '', ref)
        home = self.bundle_for(within) if within is not None else NO_BUNDLE
        hit = home.get(ref) or next((x for u, x in home.items() if u.endswith('/' + ref)), None)
        if hit is not None:
            return hit
        # an absolute RESTful URL names the record by its last Type/id, on whatever server
        rest = re.fullmatch(r'https?://\S+/([A-Z][A-Za-z]+/[A-Za-z0-9.-]{1,64})', ref)
        if rest and self.is_resource(rest[1].partition('/')[0]):
            ref = rest[1]
            hit = home.get(ref) or next((x for u, x in home.items() if u.endswith('/' + ref)), None)
            if hit is not None:
                return hit
        f = self.out / f'{ref.replace("/", "-")}.json'
        if re.fullmatch(r'[A-Za-z]+/[A-Za-z0-9.-]{1,64}', ref) and f.exists():
            return load(f)
        return self._bundled.get(ref) or self.dep_example(ref)

    def find_identified(self, ident, rtype=None, within=None):
        """The example instance with an identifier, of rtype when given: in the Bundle holding `within`, else anywhere in the guide."""
        value, system = ident.get('value'), ident.get('system')
        if not isinstance(value, str):
            return None
        if 'identified' not in self.cache:
            index = self.cache['identified'] = {}
            self.example_for('')
            for f in sorted(self.out.glob('*-*.json')):
                if f.name.split('-')[0] in CONFORMANCE:
                    continue
                try:
                    r = load(f)
                except (ValueError, UnicodeDecodeError):
                    continue
                for x in [r] + [e['resource'] for e in as_list(r.get('entry')) if isinstance(r, dict) and r.get('resourceType') == 'Bundle'
                                and isinstance(e, dict) and isinstance(e.get('resource'), dict)] if isinstance(r, dict) else []:
                    for i in as_list(x.get('identifier')):
                        if isinstance(i, dict) and isinstance(i.get('value'), str):
                            index.setdefault(i['value'], []).append((i.get('system'), x))
        hits = [x for sy, x in self.cache['identified'].get(value, []) if (not system or not sy or sy == system)
                and (not rtype or x.get('resourceType') == rtype)]
        home = list(self.bundle_for(within).values()) if within is not None else []
        return next((x for x in hits if any(x == y for y in home)), None) or (hits[0] if hits else None)

    def dep_example(self, ref):
        """An example instance by Type/id from a dependency package's example folder."""
        if self._dep_examples is None:
            self.packages()
            self._dep_examples = {}
            for pkg in self._dep_pkgs:
                for rtype, rid, f in example_files(pkg):
                    self._dep_examples.setdefault(f'{rtype}/{rid}', f)
        f = self._dep_examples.get(ref)
        return load(f) if f else None

    def bundle_for(self, r):
        """fullUrl -> entry of the example Bundle holding `r`; the one holding this very copy when several hold its Type/id."""
        self.example_for('')
        while id(r) in self.copies:
            r = self.copies[id(r)]
        homes = self._bundle_of.get(self.ref_of(r), []) if isinstance(r, dict) else []
        return (next((full for x, full in homes if x is r), None) or next((full for x, full in homes if x == r), None)
                or next((full for _, full in homes), NO_BUNDLE))

    def ref_of(self, x):
        """Type/id of an example instance; a Bundle entry without an id goes by the last part of its fullUrl."""
        return self._ref_of.get(id(x)) or f"{x.get('resourceType')}/{x.get('id')}"

    def instance(self, ref):
        r = self.find_instance(ref)
        if r is None:
            warn(f'example {ref} not found')
        return r

    def sd_by_url(self, url):
        url, _, ver = (url or '').partition('|')
        if url in self.by_url and (not ver or self.by_url[url].get('version') == ver):
            return self.by_url[url]
        if ver and f'{url}|{ver}' in self.packages():
            url = f'{url}|{ver}'
        elif url in self.by_url:
            return self.by_url[url]
        f = self.packages().get(url)
        if f and ('sd', url) not in self.cache:
            sd = load(f)
            self.cache[('sd', url)] = normalize(sd) if sd.get('resourceType') == 'StructureDefinition' else None
        return self.cache.get(('sd', url))

    def base_of(self, sd):
        """The profile a profile derives from, with its page in the guide or the package that defines it; None for a base resource."""
        url = sd.get('baseDefinition') or ''
        if not url or url == f"http://hl7.org/fhir/StructureDefinition/{sd.get('type')}" or sd.get('kind') == 'logical' and url in (
                'http://hl7.org/fhir/StructureDefinition/Base', 'http://hl7.org/fhir/StructureDefinition/Element'):
            return None
        own = self.by_url.get(url.split('|')[0])
        if own:
            # one of the guide's own profiles: its page in the guide
            return {'title': self.title_for(url), 'page': f"StructureDefinition-{own['id']}.html"}
        base = self.sd_by_url(url) or {}
        return {'title': self.title_for(url), 'href': self.web_page(url, base.get('version'))}

    def web_page(self, url, version=None):
        """The published page of a resource from a dependency package, from its spec.internals; None when unknown.
        With a version, the page of that version's release when the package cache holds it."""
        f = self.packages().get(url)
        if not f:
            return None
        home = self.release_of(f.parent, url, version) if version else f.parent
        if home not in self._internals:
            internals = home / 'other' / 'spec.internals'
            spec = json.loads(internals.read_text(encoding='utf-8-sig')) if internals.exists() else {}
            pkg = home / 'package.json'
            web = (json.loads(pkg.read_text(encoding='utf-8-sig')).get('url') if pkg.exists() else None) or spec.get('webUrl', '')
            self._internals[home] = (spec.get('paths', {}), web.rstrip('/'))
        paths, web = self._internals[home]
        page = paths.get(url) or paths.get(f"{url}|{version}")
        return f"{web}/{page}" if page and web else None

    def release_of(self, pkg, url, version):
        """The cached release of a package that holds a resource at the given version, as US Core 7.0.0 for a binding to
        one of its value sets with |7.0.0 when the guide depends on 6.1.0; the package itself when there is none."""
        cache = self.__dict__.setdefault('_releases', {})
        if (pkg, url, version) not in cache:
            meta = pkg / 'package.json'
            name = json.loads(meta.read_text(encoding='utf-8-sig')).get('name') if meta.exists() else None
            found = pkg
            for d in self.package_dirs if name else []:
                other = d / f'{name}#{version}' / 'package'
                idx = other / '.index.json'
                if other != pkg and idx.exists() and any(e.get('url') == url and e.get('version') == version for e in load(idx).get('files', [])):
                    found = other
                    break
            cache[(pkg, url, version)] = found
        return cache[(pkg, url, version)]

    def system_title(self, url):
        """A code system's name for readers, never its URI or OID: its title, a known name, the title of a NamingSystem for it,
        the words of its address, or for an OID the name of the coding slice a profile of the guide gives it; '' when there are none."""
        cs = load(self.packages()[url]) if url in self.packages() else {}
        return (cs.get('title') or cs.get('name') or SYSTEM_NAMES.get(url) or SYSTEM_NAMES.get(url.rstrip('/').replace('https:', 'http:'))
                or self.naming_title(url) or address_words(url) or self.slice_title(url))

    def implicit_title(self, url):
        """'Any code from' the code system of an implicit value set, named by its title or, for a .../vs with none,
        by its web address's host, as NZMT for http://nzmt.org.nz/vs; '' for any other value set."""
        system = implicit_system(url)
        name = self.system_title(system) if system else ''
        if system and not name and url.endswith('/vs'):
            host = re.sub(r'^(?:www|fhir|terminology|tx)\.', '', re.sub(r'^\w+://', '', system).split('/')[0]).split('.')[0]
            name = (host.upper() if len(host) <= 5 else host.capitalize()) if host.isalpha() else ''
        return any_code(name) if name else ''

    def naming_title(self, url):
        """The title of a NamingSystem of the guide or its packages that has the URI or OID as an identifier."""
        if getattr(self, '_naming', None) is None:
            self._naming = {}
            self.packages()
            files = sorted(self.out.glob('NamingSystem-*.json'))
            for pkg in [getattr(self, '_core_pkg', None)] + self._dep_pkgs:
                idx = pkg / '.index.json' if pkg else None
                files += [pkg / e['filename'] for e in (load(idx).get('files', []) if idx and idx.exists() else [])
                          if e.get('resourceType') == 'NamingSystem' and e.get('filename')]
            for f in files:
                try:
                    ns = load(f)
                except (ValueError, OSError):
                    continue
                about = plain(first_sentence(ns.get('description') or '')).rstrip('.')
                title = ns.get('title') or (about if 0 < len(about) <= 80 else humanize(ns['name']) if isinstance(ns.get('name'), str) else None)
                for u in ns.get('uniqueId', []) if title else []:
                    v = str(u.get('value') or '')
                    key = f'urn:oid:{v}' if u.get('type') == 'oid' and not v.startswith('urn:') else v
                    self._naming.setdefault(canonical_key(key), title)
        return self._naming.get(canonical_key(url))

    def slice_title(self, url):
        """The name of a coding slice that a profile of the guide fixes to this system, as SKS for urn:oid:1.2.208.176.2.4."""
        if getattr(self, '_slice_names', None) is None:
            self._slice_names = {}
            for sd in self.sds.values():
                for e in sd.get('snapshot', {}).get('element', []):
                    m = re.search(r'\.coding:([^.:]+)(\.system)?$', e.get('id', ''))
                    fixed = next((v for k, v in e.items() if k.startswith(('fixed', 'pattern'))), None) if m else None
                    system = fixed if m and m.group(2) else fixed.get('system') if isinstance(fixed, dict) else None
                    if isinstance(system, str) and not re.fullmatch(r'(?:coding|code)?\d*', m.group(1), re.I):
                        self._slice_names.setdefault(system, humanize(m.group(1)))
        return self._slice_names.get(url)

    def title_for(self, url):
        sd = self.sd_by_url(url)
        if sd:
            return self.sd_title(sd)
        # a profile outside the packages: its id in words
        return self.name_words(url.split('|')[0].rstrip('/').split('/')[-1])

    def target_text(self, names):
        """Reference target names joined, a FHIR type's name in words when the titles beside it write type names so
        (NutritionOrder / Care Plan as Nutrition Order / Care Plan), not when they run them together (PractitionerRole (EU core))."""
        names, types = list(names), self.type_names()
        titles = [x for x in names if types.get(fold(x)) != x]
        spaced = any(re.search(rf"\b{' '.join(split_name(t))}\b", x, re.I) for x in titles for t in types.values()) and not any(
            re.search(rf'\b{t}\b', x) for x in titles for t in types.values())
        return ' / '.join(' '.join(split_name(x)) if spaced and types.get(fold(x)) == x else x for x in names)

    def short(self, title):
        """A title without the guide's titlePrefix, unless that leaves a single word, as WEST-A Patient would read as Patient."""
        rest = title[len(self.prefix):] if self.prefix and title.startswith(self.prefix) else title
        return rest if len(rest.split()) > 1 else title

    def brands(self):
        """Folded name -> the run-together, mixed-case way the guide writes it, as MedCom, eHealth or DigiDOT."""
        if ('brands',) not in self.cache:
            texts = [self.ig.get('title'), self.ig.get('name'), self.ig.get('publisher'), self.ig.get('description')]
            texts += [sd.get(k) for sd in self.sds.values() for k in ('title', 'description', 'publisher')]
            found = {}
            for w in re.findall(r'\b[A-Za-z]*[a-z][A-Z][A-Za-z]*\b', ' '.join(t for t in texts if isinstance(t, str))):
                # a name of two parts, one of them short, rather than an id such as MedComCorePatient or QuestionnaireLinkage
                if len(w) > 8 or len(split_name(w)) != 2 or min(len(x) for x in split_name(w)) > 3:
                    continue
                # nor a phrase run together, as partOf or MotherOf
                if any(x.lower() in LINK_WORDS for x in split_name(w)):
                    continue
                found.setdefault(fold(w), {}).setdefault(w, 0)
                found[fold(w)][w] += 1
            # but not FHIR's own names, as MedicationRequest
            found = {k: v for k, v in found.items() if k not in self.type_names()}
            self.cache[('brands',)] = {k: max(v, key=v.get) for k, v in found.items()}
        return self.cache[('brands',)]

    def name_words(self, name):
        """An id or code name in words (KT2_Patient as KT2 Patient), keeping names the guide writes run together (MedCom)
        and acronyms it writes in capitals (PHD)."""
        words, brands, case = split_name(name), self.brands(), self.acronym_case()
        # a realm an id starts with, as us in us-core-patient
        if len(words) > 1 and words[0].lower() in REALMS:
            words[0] = words[0].upper()
        out, i = [], 0
        while i < len(words):
            j = next((j for j in range(len(words), i, -1) if fold(''.join(words[i:j])) in brands), None)
            if j:
                out.append(brands[fold(''.join(words[i:j]))])
                i = j
                continue
            w = words[i]
            if w.isalpha() and sum(ch.isupper() for ch in w) <= 1:
                # a run-together type name in words (activitydefinition, Careteam)
                full = self.type_names().get(fold(w))
                w = case.get(fold(w)) or (' '.join(split_name(full)) if full and w.istitle() else humanize(full).lower() if full else w)
            out.append(w)
            i += 1
        text = ' '.join(out)
        return text[:1].upper() + text[1:] if text[:1].islower() and not re.match('[a-z]+[A-Z]', text) else text

    def generic(self, types):
        """Texts that say nothing about an element: base extension texts and a datatype's own description."""
        key = ('generic', tuple(types))
        if key not in self.cache:
            out = {text_key(x) for x in GENERIC}
            for t in types:
                sd = self.sd_by_url(f'http://hl7.org/fhir/StructureDefinition/{t}') or {}
                root = (sd.get('snapshot', {}).get('element') or [{}])[0] if sd.get('kind') != 'resource' else {}
                out |= {text_key(root.get('short')), text_key(root.get('definition'))} - {''}
                # and the base text of the part of another datatype it is, as CodeableConcept.coding's 'Code defined by a terminology system'
                for path in DATATYPE_PARTS.get(t, ()):
                    owner = self.sd_by_url(f"http://hl7.org/fhir/StructureDefinition/{path.split('.')[0]}") or {}
                    part = next((x for x in owner.get('snapshot', {}).get('element', []) if x.get('path') == path), {})
                    out |= {text_key(part.get('short')), text_key(part.get('definition'))} - {''}
            self.cache[key] = out
        return self.cache[key]

    def id_prefixes(self):
        """Leading words most of the guide's profile ids share, such as krcore or usdf, folded."""
        if ('prefixes',) not in self.cache:
            ids = [split_name(i) for i in self.sds]
            count = {}
            for words in ids:
                for k in (1, 2):
                    if len(words) > k:
                        count[fold(''.join(words[:k]))] = count.get(fold(''.join(words[:k])), 0) + 1
            self.cache[('prefixes',)] = {p for p, c in count.items() if p and c >= max(2, 0.4 * len(ids))}
        return self.cache[('prefixes',)]

    def type_names(self):
        """The base resource and datatype names of two or more words, folded, e.g. careteam -> CareTeam."""
        if ('types',) not in self.cache:
            self.packages()
            core = getattr(self, '_core_pkg', None)
            idx = load(core / '.index.json').get('files', []) if core and (core / '.index.json').exists() else []
            self.cache[('types',)] = {fold(f['id']): f['id'] for f in idx if f.get('resourceType') == 'StructureDefinition'
                                      and f.get('kind') in ('resource', 'complex-type') and f.get('id') == f.get('type')
                                      and len(split_name(f['id'])) > 1}
        return self.cache[('types',)]

    def acronym_case(self):
        """Folded word -> its casing where the guide's profiles write it only as an acronym, e.g. gfe -> GFE or moh -> MoH."""
        if ('acronyms',) not in self.cache:
            acr, words = {}, {}
            for sd in self.sds.values():
                texts = [sd.get('title'), sd.get('description')] + [e.get(k) for e in sd.get('snapshot', {}).get('element', [])
                                                                     for k in ('short', 'definition', 'comment')]
                for w in re.findall(r'[A-Za-z][A-Za-z0-9]*', ' '.join(t for t in texts if isinstance(t, str))):
                    # HTTP methods, listed in every Bundle's request.method short, are no acronyms (Injection patch site)
                    if w in ('GET', 'HEAD', 'POST', 'PUT', 'DELETE', 'PATCH'):
                        continue
                    if len(w) <= 6 and sum(ch.isupper() for ch in w) > 1 and not w[1:].isdigit():
                        acr.setdefault(fold(w), {}).setdefault(w, 0)
                        acr[fold(w)][w] += 1
                    elif w.islower() or w[1:].islower():
                        words[fold(w)] = words.get(fold(w), 0) + 1
            self.cache[('acronyms',)] = {k: max(v, key=v.get) for k, v in acr.items() if sum(v.values()) > 3 * words.get(k, 0)}
        return self.cache[('acronyms',)]

    def sd_title(self, sd):
        title = sd.get('title') or sd.get('name') or sd['id']
        # a title that is an id or code name, such as KT2_Patient, ehealth-patient, or a profile with only a name, such as MedComCorePatient
        if re.fullmatch('[A-Za-z0-9]+(?:[_.-][A-Za-z0-9]+)+', title) or (
                sd.get('derivation') == 'constraint' and re.fullmatch('[A-Za-z0-9]+', title) and re.search('[a-z][A-Z]', title)):
            # a prefix most of the guide's ids share, as bc- in bc-VitaminKAdministration, in capitals when short, as slice labels have it, else dropped
            head = re.match(r'([a-z]+)[_.-](?=[A-Za-z0-9])', title)
            if head and head.group(1) in self.id_prefixes():
                rest = title[head.end():]
                title = head.group(1).upper() + ' ' + rest if len(head.group(1)) <= 3 else rest if len(split_name(rest)) > 1 else title
            title = self.name_words(title)
        return self.short(title)

    def example_page(self, ref, within=None):
        """The guide page showing an example: its own, or that of the Bundle holding it (the one holding `within` first)."""
        if not ref:
            return None
        self.example_for('')
        name = ref.replace('/', '-')
        own = (self.out / f'{name}.json').exists()
        if within is not None and not (own and f"{within.get('resourceType')}/{within.get('id')}" == ref):
            home = self.bundle_for(within)
            if any(isinstance(x, dict) and self.ref_of(x) == ref for x in home.values()):
                return self._full_page.get(id(home))
        return name if own else self._bundle_page.get(ref)

    def example_for(self, url):
        """The largest example instance that claims the profile in meta.profile, or that the IG lists as its example,
        passing over one that fills far fewer fields than another, as when long text makes it large."""
        if self._examples is None:
            self._examples, self._claims, self._bundled, self._bundle_of, self._bundle_page, self._full_page = {}, {}, {}, {}, {}, {}
            best, declared, bundled = {}, {}, []
            for res in self.ig.get('definition', {}).get('resource', []) + [x for pk in self.ig.get('package', []) for x in pk.get('resource', [])]:
                ref = (res.get('reference') or {}).get('reference') if isinstance(res, dict) else None
                for prof in as_list(res.get('exampleCanonical') or (res.get('profile') if res.get('isExample') else None)) if ref else []:
                    declared.setdefault(ref, []).append(prof)
                example_for = ((res.get('exampleFor') or {}).get('reference') or '').partition('/')[2] if ref else ''
                if example_for in self.sds:
                    declared.setdefault(ref, []).append(self.sds[example_for]['url'])

            def claim(found, entry):
                for x, size, ref, *own in found:
                    # the IG may list a Bundle as an example of a profile on one of its entries
                    listed = [p for p in declared.get(ref, []) if (self.by_url.get(p) or {}).get('type', x.get('resourceType')) == x.get('resourceType')]
                    for prof in dict.fromkeys(p.split('|')[0] for p in x.get('meta', {}).get('profile', []) + listed if isinstance(p, str)):
                        self._claims.setdefault(prof, []).append((size, ref, fields(own[0] if own else x), x if entry else None))
            for f in sorted(self.out.glob('*-*.json')):
                kind = f.name.split('-')[0]
                if kind in ('package', 'expansions', 'qa'):
                    continue
                try:
                    r = load(f)
                except (ValueError, UnicodeDecodeError):
                    continue
                if not isinstance(r, dict) or 'id' not in r:
                    continue
                # conformance resources only claim profiles; their codings are not example data
                for c, lang in lang_codings(r) if kind not in CONFORMANCE else ():
                    if c.get('display'):
                        # a display in another language than the views' only names a code that nothing else names, unless translated
                        d = translation(c.get('_display'))
                        mine = d or same_lang(lang or DEFAULT_LANG, LANG)
                        (self.seen if mine else self.seen_other).setdefault((c['system'], c['code']), d or c['display'])
                found = [(r, f.stat().st_size, f"{r.get('resourceType')}/{r['id']}")]
                entries = [e for e in r.get('entry', []) if r.get('resourceType') == 'Bundle' and isinstance(e, dict)
                           and isinstance(e.get('resource'), dict) and ('id' in e['resource'] or isinstance(e.get('fullUrl'), str))]
                full = {e['fullUrl']: e['resource'] for e in entries if isinstance(e.get('fullUrl'), str)}
                for e in entries:
                    x = e['resource']
                    if 'id' not in x:
                        self._ref_of[id(x)] = f"{x.get('resourceType')}/{re.split('[/:]', e['fullUrl'])[-1]}"
                    ref = self.ref_of(x)
                    self._bundle_of.setdefault(ref, []).append((x, full))
                    # one copy per Type/id across Bundles: one that claims a profile, then the largest
                    key = (bool(x.get('meta', {}).get('profile')), len(json.dumps(x, indent=2)))
                    if not (self.out / f"{ref.replace('/', '-')}.json").exists():
                        if key > best.get(ref, (False, 0)):
                            self._bundled[ref] = x
                            self._bundle_page[ref] = f.stem
                            best[ref] = key
                        # each copy claims its own profiles, so Bundles reusing an id each keep their example
                        found.append((x, key[1], ref))
                    self._full_page[id(full)] = f.stem
                # a contained resource claiming a profile reads its #refs and language from its container
                for holder, _, href in list(found):
                    for c in as_list(holder.get('contained')):
                        if isinstance(c, dict) and isinstance(c.get('id'), str) and c.get('meta', {}).get('profile'):
                            x = dict(c, contained=holder['contained'], language=c.get('language') or holder.get('language'))
                            self.copies[id(x)] = holder
                            ref = f"{href}#{c['id']}"
                            self._bundle_page.setdefault(ref, f.stem)
                            found.append((x, len(json.dumps(c, indent=2)), ref, c))
                claim(found[:1], False)
                bundled.extend(found[1:])
            claim(bundled, True)
            for prof, cs in self._claims.items():
                most = max(c[2] for c in cs)
                size, ref, _, x = max((c for c in cs if c[2] * 3 >= most * 2), key=lambda c: c[0])
                self._examples[prof], self._claimed[prof] = (size, ref), x
        return self._examples.get(url, (0, None))[1]

    def claimed(self, url):
        """The very Bundle entry picked as the profile's example, when Bundles hold other copies of its Type/id."""
        self.example_for(url)
        return self._claimed.get(url)

    def instances_of(self, url):
        """Refs of every instance claiming the profile, largest first."""
        self.example_for(url)
        return list(dict.fromkeys(c[1] for c in sorted(self._claims.get(url, []), key=lambda c: -c[0])))

    def describe(self, ref, within=None):
        """What a reference points to, for readers: a summary of the resource, else its type in plain words, else ''."""
        found, text = self.summary_of(ref, within)
        if text:
            return text
        # Type/id, with any version, operation ($accept) or query after it, or a search (Type?...)
        m = re.search(r'(?:^|/)([A-Z][A-Za-z]+)(?:/[^/?#$]+(?:/_history/[^/?]+)?(?:/\$[\w-]+)?(?:\?.*)?|\?.*)$', ref)
        rtype = found.get('resourceType') if isinstance(found, dict) else m.group(1) if m and self.is_resource(m.group(1)) else None
        return humanize(rtype) if isinstance(rtype, str) else ''

    def is_resource(self, name):
        return (self.sd_by_url(f'http://hl7.org/fhir/StructureDefinition/{name}') or {}).get('kind') == 'resource'

    def summary_of(self, ref, within=None):
        """(resource, summary) of a reference: "#id" refers to a resource contained in `within`; either may be None."""
        if ref.startswith('#'):
            r = next((c for c in as_list((within or {}).get('contained')) if isinstance(c, dict) and c.get('id') == ref[1:]), None)
            if r is None or id(r) in self._describing:
                return r, None
            self._describing.add(id(r))
            try:
                return r, self.summarize(r, within)
            finally:
                self._describing.discard(id(r))
        key = ('summary', ref, id(self.bundle_for(within)))
        if key in self.cache:
            return self.cache[key]
        self.cache[key] = (None, None)
        r = self.find_instance(ref, within) if '/' in ref or ref.startswith('urn:') else None
        self.cache[key] = (r, self.summarize(r) if r else None)
        return self.cache[key]

    def summarize(self, r, within=None):
        container = within or r
        lang = r.get('language') or (container.get('language') if isinstance(container, dict) else None)
        codes = {c['code']: d for c in all_codings(r) if not own_display(c, lang) for d in [self.display(c.get('system'), c['code'])] if d}
        name = lang_text(r, 'name')
        if name is None and isinstance(r.get('deviceName'), list):
            name = next((d['name'] for d in r['deviceName'] if isinstance(d, dict) and isinstance(d.get('name'), str)), None)
        def part(v):
            v = v[0] if isinstance(v, list) and v and isinstance(v[0], dict) and 'reference' in v[0] else v
            if as_list(v) and all(isinstance(x, str) for x in as_list(v)):
                # a canonical names what it points to; a text or code is said as is
                local = self.canonical(as_list(v)[0])
                return (self.summary_of(local)[1] or '') if local else '' if '://' in as_list(v)[0] else clip(fmt(v, codes))
            ref = v.get('reference') if isinstance(v, dict) else None
            ref = ref.get('reference') if isinstance(ref, dict) else ref
            if isinstance(ref, str):
                inner = v['reference'] if isinstance(v.get('reference'), dict) else v
                # a reference to nothing in the guide says nothing about this resource; nor does a display that is the record's id
                own = inner.get('display') if isinstance(inner.get('display'), str) and inner['display'] not in (
                    ref.rpartition('/')[2], (self.find_instance(ref, container) or {}).get('id')) else None
                return own or self.summary_of(ref, container)[1] or ''
            # a code without a display or text says nothing to a reader
            cs = list(codings_in(v))
            if cs and not any(isinstance(x, dict) and isinstance(x.get('text'), str) for x in as_list(v)) and not any(
                    c.get('display') or codes.get(c['code']) for c in cs):
                return ''
            return fmt(v, codes)
        def first(k):
            v = r
            for seg in k.split('.'):
                v = choice(v, seg) if isinstance(v, dict) else None
                v = v[0] if isinstance(v, list) and v and '.' in k else v
            return v
        what = lambda keys: next(filter(None, (part(first(k)) for k in keys if isinstance(first(k), (dict, list)) or k == 'description' and isinstance(first(k), str))), '')
        title = next((c['attachment']['title'] for c in as_list(r.get('content')) if isinstance(c, dict)
                      and isinstance(c.get('attachment'), dict) and c['attachment'].get('title')), None)
        if isinstance(r.get('title'), str):
            return lang_text(r, 'title')
        if isinstance(name, str):
            return name
        if isinstance(name, list) and name:
            label = next((name[0][k] for k in ('productName', 'name') if isinstance(name[0], dict) and isinstance(name[0].get(k), str)), None)
            if label or fmt(name[0]):
                return label or fmt(name[0])
        if title:
            return title
        if r.get('resourceType') == 'Binary':
            return attachment_text(r) or None
        keys = (('device',) if r.get('resourceType') in ('DeviceUseStatement', 'DeviceUsage', 'DeviceDispense', 'DeviceAssociation') else ()) + DESCRIBE_KEYS[:WHAT_KEYS]
        kind = humanize(r['resourceType']) if isinstance(r.get('resourceType'), str) else ''
        bare = None
        for k in keys:
            v = first(k)
            if not (isinstance(v, (dict, list)) or k == 'description' and isinstance(v, str)):
                continue
            if bare and k in ('type', 'class', 'category'):
                # a code without a display tells records apart better than a category they all share: named by the profile that pins it, else as is
                return self.code_profile(r, bare[0], bare[1]) or f"{kind} {bare[1]['code']}".strip()
            if part(v):
                return part(v)
            if not bare and k in keys[:keys.index('description')]:
                bare = next(((k, c) for c in codings_in(v)), None)
        ident = next((x['value'] for x in as_list(r.get('identifier')) if isinstance(x, dict) and isinstance(x.get('value'), str)
                      and not re.match(r'urn:|[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-|[0-9a-fA-F]{32,}$', x['value'])), None)
        if ident:
            return f"{kind} {ident}".strip()
        # described by who it is about or who holds it, so say what it is too
        if what(DESCRIBE_KEYS[WHAT_KEYS:]):
            return f"{kind} ({what(DESCRIBE_KEYS[WHAT_KEYS:])})" if kind else what(DESCRIBE_KEYS[WHAT_KEYS:])
        return None

    def code_profile(self, r, key, c):
        """The title of a profile the resource claims, or the guide lists it as an example of, that pins its code at key to c,
        as one made for that code names it."""
        self.example_for('')
        ref = self.ref_of(r)
        listed = [p for p, cs in self._claims.items() if any(x[1] == ref for x in cs)]
        for url in as_list((r.get('meta') or {}).get('profile')) + listed:
            sd = self.sd_by_url(url.split('|')[0]) if isinstance(url, str) else None
            at = f"{(sd or {}).get('type')}.{key}"
            for e in (sd or {}).get('snapshot', {}).get('element', []):
                fv = fixed_value(e) if e['path'] == at or e['path'].startswith(at + '.') else None
                if fv == c['code'] and e['path'].endswith('.code') or any(x['code'] == c['code'] and x['system'] == c['system'] for x in codings_in(fv)):
                    return self.sd_title(sd)
        return None

    def canonical(self, url):
        """The local "Type/id" of a canonical URL, ignoring any |version."""
        if self._canon is None:
            self._canon, held = {}, {}
            for f in sorted(self.out.glob('*-*.json')):
                try:
                    r = load(f)
                except (ValueError, UnicodeDecodeError):
                    continue
                if isinstance(r, dict) and isinstance(r.get('url'), str) and 'id' in r and 'resourceType' in r and self.canon_wins(r, held.get(r['url'])):
                    held[r['url']], self._canon[r['url']] = r, f"{r['resourceType']}/{r['id']}"
        return self._canon.get(url.split('|')[0]) if isinstance(url, str) else None

    def packages(self):
        if self._pkg is None:
            self._pkg, self._in_pkg, self._copies = {}, {}, {}
            fv = as_list(self.ig.get('fhirVersion') or self.pkg.get('fhirVersions') or self.pkg.get('fhirVersion') or '5.0.0')[0]
            core = {'3.0': 'r3', '4.0': 'r4', '4.3': 'r4b', '5.0': 'r5', '6.0': 'r6'}.get(fv[:3], 'r5')
            held = {}
            for f in sorted(self.out.glob('ValueSet-*.json')) + sorted(self.out.glob('CodeSystem-*.json')):
                try:
                    r = load(f)
                except ValueError:
                    continue
                if r.get('url') and self.canon_wins(r, held.get(r['url'])):
                    held[r['url']], self._pkg[r['url']] = r, f
            self._own = dict(self._pkg)
            # the IG's dependsOn, then package.json's (a package may have no IG resource, or a stale one), then theirs in turn
            direct = {}
            for d in self.ig.get('dependsOn', []):
                if d.get('packageId'):
                    direct.setdefault(d['packageId'], []).append(d.get('version') or '')
            for pid, ver in (self.pkg.get('dependencies') or {}).items():
                direct.setdefault(pid, []).append(ver or '')
            dep_ids, own = set(), self.pkg.get('name')
            core_pkg = self.find_package(f'hl7.fhir.{core}.core', [fv], near=False)
            if not core_pkg:
                # the exact core release may not be published (STU3 profiles say 3.0.1, the package is 3.0.2)
                near = sorted((x for d in self.package_dirs for x in d.glob(f'hl7.fhir.{core}.core#{fv[:3]}.*') if (x / 'package').is_dir()),
                              key=lambda x: semver_key(x.name.split('#')[1]))
                core_pkg = near[-1] / 'package' if near else None
            if core_pkg:
                self._core_pkg = core_pkg
            else:
                warn(f"package hl7.fhir.{core}.core#{fv} not found in {', '.join(map(str, self.package_dirs))}; "
                     'its value sets show by name only (add --packages)')
            queue = [(pid, vers, True) for pid, vers in direct.items() if pid != own]
            seen, found, missing = {(pid, vers[0]) for pid, vers, _ in queue}, [core_pkg] if core_pkg else [], []
            while queue:
                pid, vers, top = queue.pop(0)
                if re.fullmatch(r'hl7\.fhir\.r\d+b?\.(core|examples)', pid):
                    continue
                pkg = self.find_package(pid, vers, near=pid not in dep_ids)
                if not pkg and top:
                    warn(f"package {pid}#{vers[0] or 'any version'} not found in {', '.join(map(str, self.package_dirs))}; "
                         'its value sets show by name only (add --packages)')
                elif not pkg and pid not in dep_ids:
                    missing.append(f'{pid}#{vers[0]}')
                if not pkg or pkg in found:
                    continue
                meta = load(pkg / 'package.json') if (pkg / 'package.json').exists() else {}
                if not top and not any(str(v)[:3] == fv[:3] for v in as_list(meta.get('fhirVersions') or fv)):
                    continue
                found.append(pkg)
                self._dep_pkgs.append(pkg)
                dep_ids.add(pid)
                for sub, ver in (meta.get('dependencies') or {}).items():
                    if sub != own and (sub, ver) not in seen:
                        seen.add((sub, ver))
                        queue.append((sub, [ver], False))
            if missing:
                warn(f"{len(missing)} indirect dependencies not found, their value sets show by name only: {', '.join(missing)}")
            for pkg in found:
                idx = pkg / '.index.json'
                if idx.exists():
                    files = [(e.get('resourceType'), e.get('url'), e.get('filename'), e.get('version')) for e in load(idx).get('files', [])]
                else:
                    files = []
                    for f in sorted(pkg.glob('*.json')):
                        try:
                            r = load(f)
                        except ValueError:
                            continue
                        files.append((r.get('resourceType'), r.get('url'), f.name, r.get('version')))
                for rtype, url, name, ver in files:
                    if rtype in ('ValueSet', 'CodeSystem', 'StructureDefinition') and url:
                        self._pkg.setdefault(url, pkg / name)
                        self._in_pkg.setdefault(pkg, {}).setdefault(url, pkg / name)
                        self._copies.setdefault(url, []).append(pkg / name)
                        if ver:
                            self._pkg.setdefault(f'{url}|{ver}', pkg / name)
        return self._pkg

    def find_package(self, pid, versions, near=True):
        """The folder of package pid at the first of `versions` that is cached; else at the newest version matching a .x
        wildcard, or with `near` at the cached version nearest the first one asked for."""
        for ver in versions:
            pkg = next((d / f'{pid}#{ver}' / 'package' for d in self.package_dirs if ver and (d / f'{pid}#{ver}' / 'package').is_dir()), None)
            if pkg:
                return pkg
        cached = sorted({x.name.split('#', 1)[1]: x / 'package' for d in self.package_dirs for x in d.glob(f'{pid}#*')
                         if (x / 'package').is_dir()}.items(), key=lambda v: semver_key(v[0]))
        ver = versions[0] if versions else ''
        wild = [pkg for v, pkg in cached if ver.endswith('.x') and v.startswith(ver[:-1])]
        if wild or not cached:
            return wild[-1] if wild else None
        if not re.match(r'\d', ver):
            return cached[-1][1]
        if not near:
            return None
        v, pkg = next(((v, pkg) for v, pkg in cached if semver_key(v) >= semver_key(ver)), cached[-1])
        warn(f'package {pid}#{ver} not found, using {pid}#{v} instead')
        return pkg

    def display(self, system, code):
        """Display of a code from a local or package code system, if one is available."""
        key = ('cs', system)
        if key not in self.cache:
            self.cache[key] = {}
            if self._local_cs is None:
                self._local_cs, self._supplements, held = {}, {}, {}
                for f in sorted(self.out.glob('CodeSystem-*.json')):
                    cs = load(f)
                    if cs.get('content') == 'supplement' and isinstance(cs.get('supplements'), str):
                        if same_lang(cs.get('language', 'en'), LANG):
                            self._supplements.setdefault(cs['supplements'].split('|')[0], []).append(cs)
                    elif self.canon_wins(cs, held.get(cs.get('url'))):
                        held[cs.get('url')], self._local_cs[cs.get('url')] = cs, f
            f = self._local_cs.get(system) or self.cs_file({'system': system}) or self.packages().get(system)
            if f:
                cs = load(Path(f))
                self.cache[key] = {c['code']: lang_display(c, cs) for c in flatten_concepts(cs.get('concept', [])) if 'code' in c}
                if cs.get('content') == 'complete':
                    self.cache[('complete', system)] = sum(1 for c in flatten_concepts(cs.get('concept', []))
                                                           if 'code' in c and not unusable(c))
                if not same_lang(cs.get('language') or 'en', LANG):
                    self.cache[('lang', system)] = {c['code'] for c in flatten_concepts(cs.get('concept', [])) if 'code' in c
                                                  and lang_display(c, cs) != c.get('display')}
                for other in self._copies.get(system, []) if system not in self._local_cs else []:
                    if other != f:
                        oc = load(other)
                        if same_lang(oc.get('language') or 'en', LANG):
                            for c in flatten_concepts(oc.get('concept', [])):
                                if 'code' in c:
                                    self.cache[key].setdefault(c['code'], lang_display(c, oc))
            elif system == 'urn:ietf:bcp:47' and self.packages().get('http://hl7.org/fhir/ValueSet/languages'):
                vs = load(Path(self.packages()['http://hl7.org/fhir/ValueSet/languages']))
                self.cache[key] = {c['code']: lang_display(c, vs) for i in vs.get('compose', {}).get('include', []) for c in i.get('concept', [])}
            for cs in self._supplements.get(system, []):
                for c in flatten_concepts(cs.get('concept', [])):
                    if c.get('code') and c.get('display') and not self.cache[key].get(c['code']):
                        self.cache[key][c['code']] = c['display']
        if self._examples is None:
            self.example_for('')
        if self.known_rank.get((system, code), 3) <= 1 and not self.has_lang(system, code):
            return self.known[(system, code)]
        return (self.cache[key].get(code) or self.known.get((system, code)) or self.seen.get((system, code)) or self.vs_display(system, code)
                or self.more_display(system, code) or self.seen_other.get((system, code)))

    def parent_code(self, system, code):
        """The code of a concept's parent in its code system, nested or named by a parent or subsumedBy property; None when unknown."""
        cache = self.__dict__.setdefault('_parents', {})
        if system not in cache:
            f = self.cs_file({'system': system}) if system else None
            concepts = load(Path(f)).get('concept', []) if f else []
            up = {}

            def nest(cs, parent):
                for c in cs:
                    if parent and 'code' in c:
                        up.setdefault(c['code'], parent)
                    nest(c.get('concept', []), c.get('code'))
            nest(concepts, None)
            for c in flatten_concepts(concepts):
                for pr in c.get('property', []):
                    if pr.get('code') in ('parent', 'subsumedBy') and pr.get('valueCode') and 'code' in c:
                        up.setdefault(c['code'], pr['valueCode'])
            cache[system] = up
        return cache[system].get(code)

    def more_display(self, system, code):
        """Display of a code that no code system or value set of the guide's packages gives, from other local sources: the codings
        the guide's and its dependencies' profiles fix, the dependencies' examples, the same value sets in the other cached versions
        of their packages, and the base specification's own expansions. No terminology server is asked."""
        if system == 'http://unitsofmeasure.org' and isinstance(code, str):
            return unit_text(code) if unit_text(code) not in ('', code) else None
        if not system or not code:
            return None
        if self._more is None:
            self._more = {}
            self.packages()

            def add(c, res):
                d = lang_display(c, res) or designated(c)
                if isinstance(d, str) and d.strip() and d != c.get('code') and not foreign_script(d):
                    self._more.setdefault((str(c['system']).split('|')[0], c['code']), d)

            def profile(sd):
                els = sd.get('snapshot', {}).get('element') or sd.get('differential', {}).get('element') or []
                parts = {e.get('id'): v for e in els for k, v in e.items() if k.startswith(('fixed', 'pattern'))}
                for e in els:
                    for k, v in e.items():
                        if k.startswith(('fixed', 'pattern')):
                            for c in all_codings(v):
                                add(c, sd)
                    # a Coding fixed part by part: .system, .code and .display
                    eid = str(e.get('id') or '')
                    if eid.endswith('.code') and isinstance(parts.get(eid), str) and isinstance(parts.get(eid[:-5] + '.system'), str):
                        add({'system': parts[eid[:-5] + '.system'], 'code': parts[eid], 'display': parts.get(eid[:-5] + '.display')}, sd)

            for sd in self.sds.values():
                profile(sd)
            untagged = []
            for pkg in self._dep_pkgs:
                idx = pkg / '.index.json'
                files = [e for e in (load(idx).get('files', []) if idx.exists() else []) if e.get('resourceType') == 'StructureDefinition']
                for e in files:
                    try:
                        profile(load(pkg / e['filename']))
                    except (ValueError, OSError):
                        continue
                for _, _, f in example_files(pkg):
                    try:
                        r = load(f)
                    except (ValueError, OSError):
                        continue
                    for c in all_codings(r):
                        # an example that does not say its language may well be in its package's own: its displays come last
                        if own_display(c, r.get('language')) and r.get('language'):
                            add(c, {})
                        elif own_display(c, r.get('language')):
                            untagged.append(c)
            # the value sets that list codes without displays, in the versions of their packages other than the one used
            self.vs_display('', '')
            used = {p.resolve() for p in self._dep_pkgs}
            for pid, urls in self._bare_vs.items():
                others = sorted((x / 'package' for d in self.package_dirs for x in d.glob(f'{pid}#*') if (x / 'package').is_dir()
                                 and (x / 'package').resolve() not in used), key=lambda x: semver_key(x.parent.name.split('#', 1)[1]), reverse=True)
                for pkg in others:
                    idx = pkg / '.index.json'
                    for e in load(idx).get('files', []) if idx.exists() else []:
                        if e.get('resourceType') != 'ValueSet' or e.get('url') not in urls:
                            continue
                        try:
                            r = load(pkg / e['filename'])
                        except (ValueError, OSError):
                            continue
                        for inc in r.get('compose', {}).get('include', []):
                            for c in inc.get('concept', []):
                                if 'code' in c and inc.get('system'):
                                    add(dict(c, system=inc['system']), r)
            # the expansions of the base specification's value sets, published in its examples package; the guide's FHIR release first
            core = getattr(self, '_core_pkg', None)
            rel = core.parent.name.split('#')[0].split('.')[2] if core else ''
            found = sorted((x / 'package' / 'Bundle-valueset-expansions.json' for d in self.package_dirs for x in d.glob('hl7.fhir.r*.examples#*')
                            if (x / 'package' / 'Bundle-valueset-expansions.json').is_file()),
                           key=lambda f: (f.parent.parent.name.split('#')[0].split('.')[2] == rel, semver_key(f.parent.parent.name.split('#', 1)[1])), reverse=True)
            for f in found:
                try:
                    bundle = load(f)
                except (ValueError, OSError):
                    continue
                for e in bundle.get('entry', []):
                    vs = e.get('resource') or {}
                    for c in flatten_contains(vs.get('expansion', {}).get('contains', [])):
                        if c.get('code') and c.get('system'):
                            add(c, vs)
            # the codes the base specification's own value sets list, such as device types from ISO/IEEE 11073
            for f in sorted(core.glob('ValueSet-*.json')) if core else []:
                try:
                    vs = load(f)
                except (ValueError, UnicodeDecodeError):
                    continue
                for inc in vs.get('compose', {}).get('include', []):
                    for c in inc.get('concept', []):
                        if 'code' in c and isinstance(inc.get('system'), str):
                            add(dict(c, system=inc['system']), vs)
            for c in untagged:
                add(c, {})
        return self._more.get((system.split('|')[0], code))

    def vs_display(self, system, code):
        """Display a value set of the guide or its dependencies gives a code it lists, for code systems no package holds."""
        if self._vs_concepts is None:
            self._vs_concepts = {}
            self.packages()
            self._bare_vs = {}
            # a value set that lost its canonical URL to another of the guide's (canon_wins) gives displays after the others
            local = sorted(sorted(self.out.glob('ValueSet-*.json')), key=lambda f: f.name in self._lost_vs)
            for f in local + [f for pkg in self._dep_pkgs for f in sorted(pkg.glob('ValueSet-*.json'))]:
                try:
                    vs = load(f)
                except (ValueError, UnicodeDecodeError):
                    continue
                listed = [(inc.get('system'), c) for inc in vs.get('compose', {}).get('include', []) for c in inc.get('concept', [])]
                if vs.get('url') and any('code' in c and not c.get('display') for _, c in listed):
                    pid = self.pkg.get('name') if f.parent == self.out else f.parent.parent.name.split('#')[0]
                    if pid:
                        self._bare_vs.setdefault(pid, set()).add(vs['url'])
                for sys_, c in listed + [(c.get('system'), c) for c in flatten_contains(vs.get('expansion', {}).get('contains', []))]:
                    d = 'code' in c and (lang_display(c, vs) or designated(c))
                    if d and sys_ == 'http://loinc.org' and LOINC_NAME.match(d):
                        # a LOINC fully specified name, Component:Property:Time:System:Scale:Method: its component reads best
                        self._vs_concepts.setdefault(('loinc-name', c['code']), LOINC_NAME.match(d).group(1))
                    elif d:
                        self._vs_concepts.setdefault((sys_, c['code']), d)
        if system == 'http://unitsofmeasure.org':
            return None
        return self._vs_concepts.get((system, code)) or (self._vs_concepts.get(('loinc-name', code)) if system == 'http://loinc.org' else None)

    def has_lang(self, system, code):
        """Whether a code system in another language gives this code an explicit designation in the views' language."""
        return code in self.cache.get(('lang', system), ())

    def address_vs(self, part):
        if not hasattr(self, '_address_vs'):
            self._address_vs = {}
            for sd in self.sds.values():
                for e in (sd.get('snapshot') or {}).get('element', []):
                    vs = (e.get('binding') or {}).get('valueSet')
                    head, _, k = e.get('path', '').rpartition('.')
                    if vs and head.lower().endswith('address') and k in ('city', 'district', 'state', 'country'):
                        self._address_vs.setdefault(k, vs)
        return self._address_vs.get(part)

    def units_only(self, binding):
        """True when a binding's value set holds only UCUM units."""
        vs = (binding or {}).get('valueSet')
        return bool(vs) and set(self.vs_systems(vs.split('|')[0])) == {'http://unitsofmeasure.org'}

    def system_codes(self, system):
        """The usable codes, with their displays, of a complete code system the guide itself defines; None for any other."""
        self.display(system, '')
        f = self._local_cs.get(system)
        cs = load(f) if f else {}
        if cs.get('content') != 'complete':
            return None
        return {c['code']: self.display(system, c['code']) or c['code'] for c in flatten_concepts(cs.get('concept', [])) if 'code' in c and not unusable(c)}

    def vs_systems(self, url):
        """Code systems a value set draws from, for codes its (possibly truncated) expansion lacks."""
        f = self.out / f"ValueSet-{self.local_vs[url]}.json" if url in self.local_vs else self.packages().get(url)
        if not f or not Path(f).exists():
            return []
        return [i['system'] for i in load(Path(f)).get('compose', {}).get('include', []) if 'system' in i]

    def cs_file(self, inc, near=None):
        """A value set include's code system: the pinned version, else the IG's own, else the copy beside the value set,
        else a dependency's copy. The core package's copy of a code system that core does not define (THO, DICOM) is
        an old snapshot, so it comes last; for core's own code systems it comes first."""
        system, _, ver = str(inc.get('system') or '').partition('|')
        ver = inc.get('version') or ver
        pkgs = self.packages()
        core = None if system.startswith('http://hl7.org/fhir/') else getattr(self, '_core_pkg', None)
        beside = near and Path(near).parent != core and self._in_pkg.get(Path(near).parent, {}).get(system)
        dep = next((c for c in self._copies.get(system, []) if c.parent != core), None) if core else None
        return (ver and pkgs.get(f'{system}|{ver}')) or self._own.get(system) or beside or dep or pkgs.get(system)

    def filter_codes(self, inc, near=None):
        """Codes picked by concept is-a / descendent-of / is-not-a / = / in filters, or property = / in filters, on a complete
        package code system; None when that cannot be worked out."""
        cs_file = self.cs_file(inc, near)
        hierarchy = ('is-a', 'descendent-of', 'is-not-a', '=', 'in')
        if not cs_file or any(f.get('op') not in (hierarchy if f.get('property') in ('concept', 'code') else ('=', 'in')) for f in inc['filter']):
            return None
        cs = load(cs_file)
        if cs.get('content', 'complete') != 'complete':
            return None
        kids = {}
        def nest(concepts, parent):
            for c in concepts:
                if parent:
                    kids.setdefault(parent, []).append(c['code'])
                nest(c.get('concept', []), c['code'])
        nest(cs.get('concept', []), None)
        concepts = flatten_concepts(cs.get('concept', []))
        codes = {c['code'] for c in concepts}
        for c in concepts:
            for pr in c.get('property', []):
                if pr.get('code') in ('subsumedBy', 'parent') and pr.get('valueCode'):
                    kids.setdefault(pr['valueCode'], []).append(c['code'])
        out = None
        for f in inc['filter']:
            values = [v.strip() for v in str(f.get('value', '')).split(',')] if f['op'] == 'in' else [str(f.get('value', ''))]
            if f.get('property') not in ('concept', 'code'):
                picked = [c['code'] for c in concepts if any(pr.get('code') == f['property'] and property_text(pr) in values for pr in c.get('property', []))]
            elif f['op'] == 'in':
                if any(v not in codes for v in values):
                    return None
                picked = values
            else:
                top = values[0]
                if top not in codes:
                    return None
                below, todo = [], list(kids.get(top, []))
                while todo:
                    c = todo.pop(0)
                    if c not in below:
                        below.append(c)
                        todo += kids.get(c, [])
                picked = ([top] if f['op'] != 'descendent-of' else []) + (below if f['op'] != '=' else [])
                if f['op'] == 'is-not-a':
                    picked = [c['code'] for c in concepts if c['code'] != top and c['code'] not in below]
            out = picked if out is None else [c for c in out if c in picked]
        return out or None

    def core_keys(self):
        """(key, expression) of the invariants the base specification defines on its resources, datatypes and datatype profiles."""
        if getattr(self, '_core_keys', None) is None:
            self.packages()
            self._core_keys = set()
            for f in sorted(getattr(self, '_core_pkg', None).glob('StructureDefinition-*.json')) if getattr(self, '_core_pkg', None) else []:
                try:
                    sd = load(f)
                except ValueError:
                    continue
                if sd.get('derivation') != 'constraint' or sd.get('kind') != 'resource':
                    self._core_keys |= {(c.get('key'), ' '.join(str(c.get('expression') or '').split()))
                                        for x in sd.get('snapshot', sd.get('differential', {})).get('element', []) for c in x.get('constraint', [])}
        return self._core_keys

    def release_keys(self, rtype):
        """(key, expression, severity) of the invariants every core release in the package cache defines on a resource type, since IGs restate later releases' rules."""
        cache = self.__dict__.setdefault('_release_keys', {})
        if rtype not in cache:
            cache[rtype] = set()
            for rel in ('r3', 'r4', 'r4b', 'r5', 'r6'):
                found = sorted((x for d in self.package_dirs for x in d.glob(f'hl7.fhir.{rel}.core#*') if (x / 'package' / f'StructureDefinition-{rtype}.json').is_file()),
                               key=lambda x: semver_key(x.name.split('#')[1]))
                if found:
                    try:
                        sd = load(found[-1] / 'package' / f'StructureDefinition-{rtype}.json')
                    except ValueError:
                        continue
                    cache[rtype] |= {(c.get('key'), ' '.join(str(c.get('expression') or '').split()), c.get('severity'))
                                     for x in sd.get('snapshot', {}).get('element', []) for c in x.get('constraint', [])}
        return cache[rtype]

    def package_expansion(self, url, within=()):
        """Expand an HL7 value set that the publisher did not, when it only lists whole code systems, codes, filters
        this can work out, or other such value sets. An include this cannot work out leaves the expansion partial
        (marked unclosed) with the codes of the others; one with none of them has no expansion."""
        f = self.packages().get(url)
        if not f or url in within:
            return None
        vs = load(f)
        contains, excluded, partial = [], set(), False
        for exc in vs.get('compose', {}).get('exclude', []):
            codes = self.filter_codes(exc, f) if exc.get('filter') and not exc.get('concept') else [c['code'] for c in exc.get('concept', [])]
            if codes is None or exc.get('valueSet') or 'system' not in exc or not codes:
                return {'title': vs.get('title'), 'name': vs.get('name')}
            excluded.update((exc['system'], c) for c in codes)
        for inc in vs.get('compose', {}).get('include', []):
            if inc.get('valueSet') and 'system' not in inc:
                # the codes all the named value sets share
                parts = [self.package_expansion(v, within + (url,)) for v in inc['valueSet']]
                if not all(x and 'expansion' in x for x in parts):
                    partial = True
                    continue
                partial = partial or any(truncated(x) for x in parts)
                shared = set.intersection(*({(c['system'], c['code']) for c in x['expansion']['contains']} for x in parts))
                contains += [c for c in parts[0]['expansion']['contains'] if (c['system'], c['code']) in shared]
                continue
            picked = self.filter_codes(inc, f) if inc.get('filter') and not inc.get('concept') else None
            if (inc.get('filter') and picked is None) or inc.get('valueSet') or 'system' not in inc:
                partial = True
                continue
            cs_file = self.cs_file(inc, f)
            cs = load(cs_file) if cs_file else {}
            if not inc.get('concept') and not inc.get('filter') and (not cs or cs.get('content') == 'not-present'):
                # the whole of a code system the packages do not hold
                partial = True
                continue
            concepts = {c['code']: c for c in flatten_concepts(cs.get('concept', []))}
            for c in inc.get('concept') or ([concepts[x] for x in picked if x in concepts] if picked is not None else concepts.values()):
                full, key = concepts.get(c['code'], c), (inc['system'], c['code'])
                abstract = unusable(full)
                contains.append({'code': c['code'], 'system': inc['system'], 'abstract': abstract, 'ordinal': ordinal(c) if ordinal(c) is not None else ordinal(full),
                                 'display': (self.known_rank.get(key, 3) <= 1 and self.known[key]) or lang_display(c, vs)
                                 or lang_display(full, cs) or self.known.get(key)})
        seen = set(excluded)
        contains = [c for c in contains if (c['system'], c['code']) not in seen and not seen.add((c['system'], c['code']))]
        if partial and not contains:
            return {'title': vs.get('title'), 'name': vs.get('name')}
        if partial:
            return {'title': vs.get('title'), 'name': vs.get('name'), 'expansion': {
                'extension': [{'url': 'http://hl7.org/fhir/StructureDefinition/valueset-unclosed', 'valueBoolean': True}], 'contains': contains}}
        return {'title': vs.get('title'), 'name': vs.get('name'), 'expansion': {'total': len(contains), 'contains': contains}}


class Profile:
    """Turns one profile's snapshot into clinician-facing nodes."""

    def __init__(self, build, pid, cfg, sd=None, everything=False):
        self.b, self.pid, self.cfg = build, pid, cfg
        self.everything = everything
        sd = sd or build.sd(pid)
        self.sd = sd
        # an element with a SHALL or SHOULD obligation is supported as a Must Support one is
        self.obligations = obligations(sd)
        self.els = [dict(e, mustSupport=True) if i and not e.get('mustSupport') and any(supporting(c) for c in self.obligations.get(e.get('id'), [])) else e
                    for i, e in enumerate(unsliced_fixes(sd['snapshot']['element'], sd.get('differential', {}).get('element', [])))]
        self.by_id = {e['id']: e for e in self.els}
        self.diff = {e['id'] for e in sd.get('differential', {}).get('element', [])}
        # elements the profile itself binds
        self.diff_bound = {e['id'] for e in sd.get('differential', {}).get('element', []) if (e.get('binding') or {}).get('valueSet')}
        # and those it fixes itself, not by a pattern on the element they slice (unsliced_fixes)
        self.diff_fixed = {e['id'] for e in sd.get('differential', {}).get('element', []) if any(k.startswith(('fixed', 'pattern')) for k in e)}
        btype = self.by_id.get('Bundle.type') or {}
        self.document = sd.get('type') == 'Bundle' and (btype.get('fixedCode') or btype.get('patternCode')) in ('document', 'collection')
        self.kids = {}
        # in a profile without Must Support, what it constrains: not an element whose only change is its documentation
        self.constrained = {e['id'] for e in sd.get('differential', {}).get('element', [])
                            if set(e) - DOC_KEYS - {'_' + k for k in DOC_KEYS} - {'id', 'path', 'sliceName'}}
        for e in self.els[1:]:
            self.kids.setdefault(parent_id(e['id']), []).append(e)
        self.labels = cfg.get('labels', {})
        self.descs = cfg.get('descriptions', {})
        self.show = set(cfg.get('show', []))
        self.hide = set(cfg.get('hide', []))
        self.expand = set(cfg.get('expand', []))
        for k, v in cfg.get('types', {}).items():
            if v not in TYPE_MAP.values() and not everything:
                print(f"warning: {pid}: types {k} = {v!r} ignored; use one of {', '.join(sorted(set(TYPE_MAP.values())))}", file=sys.stderr)
        self.flatten = set(cfg.get('flatten', []))
        self.collapsed = set(cfg.get('collapsed', []))
        self.used = set()
        self.ext_stack = ()
        self._visible = {}
        self._frames = {}
        self.no_ms = not any(e.get('mustSupport') for e in self.els)
        self.ms_under = set()
        for e in self.els:
            if not (e.get('mustSupport') or e['id'] in self.show):
                continue
            chain, cur = [], e['id']
            while cur:
                chain.append(cur)
                cur = parent_id(cur)
            if all(self.by_id.get(a, {}).get('max') != '0' for a in chain):
                self.ms_under.update(chain[1:])
        ex = cfg.get('example') or build.example_for(sd['url'])
        self.example = (not cfg.get('example') and build.claimed(sd['url'])) or (build.instance(ex) if ex else None)
        self.example_ref = ex if self.example else None

    # ---------- selection ----------
    def children(self, eid):
        """Child elements, with the extension and modifierExtension elements replaced by their slices, the extensions after the element's own
        parts but before its first part of parts (a backbone), so that they stay next to the fields of the element they belong to."""
        later, done = [], set()
        for c in self.kids.get(eid, []):
            if is_slice(c['id']):
                continue
            if c['id'] in (eid + '.extension', eid + '.modifierExtension'):
                found = [x for x in self.kids.get(c['id'], []) if is_slice(x['id'])]
                if c['id'] == eid + '.extension':
                    # a snapshot may list the extension element twice: its slices once
                    later += [x for x in found if x['id'] not in done]
                    done.update(x['id'] for x in found)
                else:
                    yield from found
            else:
                if later and not is_tech(c) and self.types(c) in ([], ['BackboneElement'], ['Element']):
                    yield from later
                    later = []
                yield c
        yield from later

    def visible(self, e):
        if e['id'] not in self._visible:
            self._visible[e['id']] = self._is_visible(e)
        return self._visible[e['id']]

    def technical(self, e):
        """An element only systems use (is_technical), and in a document or collection Bundle an entry's link, search, request and response."""
        return is_technical(e) or self.document and e['path'].split('.')[:2] == ['Bundle', 'entry'] and e['path'].split('.')[2:3] in (['link'], ['search'], ['request'], ['response'])

    def _is_visible(self, e):
        eid = e['id']
        if self.prohibited(e):
            return False
        if eid in self.hide or is_type_marker(self.by_id, eid):
            return False
        if eid in self.show:
            return True
        # Key elements leave out what only systems use, even when supported or mandatory
        if not self.everything and self.technical(e) and not any(x == eid or x.startswith((eid + '.', eid + ':')) for x in self.show):
            return False
        if (e.get('mustSupport') or eid in self.ms_under) and eid.rpartition('.')[2] not in ('extension', 'modifierExtension'):
            return True
        # and All elements leave it out unless mandatory, as a Bundle entry's optional full URL
        if self.everything and self.technical(e) and not is_tech(e) and e.get('min', 0) < 1 and eid not in self.show:
            return False
        if is_tech(e) and not (e.get('min', 0) >= 1 and e['path'].count('.') == 1 and e['path'].split('.')[-1] in ROOT_TECH):
            return False
        # the parts of a technical element (meta, text) shown for being mandatory are shown as in the key view
        if self.everything and not (eid.count('.') > 1 and eid.split('.')[1].split(':')[0] in ROOT_TECH):
            return True
        if self.no_ms and any(d == eid or d.startswith(eid + '.') or d.startswith(eid + ':') for d in self.constrained):
            return True
        root = self.els[0]['id']
        if e.get('min', 0) < 1:
            return False
        par = self.by_id.get(parent_id(eid))
        if is_slice(eid) and par is not None and par is not self.els[0] and self.visible(par):
            return True
        # an extension slice's parent is the hidden extension element: what counts is the element it extends
        owner = self.by_id.get(parent_id(par['id'])) if par is not None and is_tech(par) and par['path'].endswith(('.extension', '.modifierExtension')) else None
        if is_slice(eid) and owner is not None and owner is not self.els[0] and self.visible(owner):
            return True
        if not is_slice(eid) and par is not None and par is not self.els[0] and self.types(par) in ([], ['BackboneElement'], ['Element']):
            return self.visible(par)
        # a datatype's mandatory parts show once the datatype itself is drawn as a group
        if (not is_slice(eid) and par is not None and par is not self.els[0] and self.visible(par)
                and (any(c is not e and (c['id'] in self.show or c.get('mustSupport') or c['id'] in self.ms_under
                             or self.no_ms and any(d == c['id'] or d.startswith(c['id'] + '.') for d in self.constrained))
                         for c in self.children(par['id']))
                     or any(is_slice(c['id']) and self.visible(c) for c in self.kids.get(par['id'], [])))):
            return True
        return parent_id(eid) in (root, root + '.extension', root + '.modifierExtension')

    def effective_card(self, eid, stop=None):
        e = self.by_id[eid]
        card = f"{e['min']}..{e['max']}"
        root, cur = self.els[0]['id'], eid
        while True:
            par = parent_id(cur)
            if not par or par == root or par == stop:
                return card
            if not is_slice(cur) and par in self.by_id:
                pe = self.by_id[par]
                card = combine(card, f"{pe['min']}..{pe['max']}")
            cur = par

    def types(self, e):
        """The element's datatypes, less those a choice bars with a max-0 type slice."""
        barred = {(k.get('type') or [{}])[0].get('code') for k in self.kids.get(e.get('id'), [])
                  if is_slice(k['id']) and k.get('max') == '0'} if str(e.get('id', '')).endswith('[x]') else set()
        return [t for t in dict.fromkeys(t['code'] for t in e.get('type', []) if 'code' in t) if t not in barred]

    def prohibited(self, e):
        if e.get('max') == '0' or bool(e.get('type')) and not self.types(e):
            return True
        # a type slice kept from the base profile for a type the profile no longer allows
        eid = str(e.get('id', ''))
        choice = self.by_id.get(parent_id(eid)) if is_slice(eid) and parent_id(eid).endswith('[x]') else None
        return bool(choice and e.get('type') and choice.get('type')
                    and not {t.get('code') for t in e['type']} & {t.get('code') for t in choice['type']})

    def example_type(self, eid):
        """The datatype a choice element has in the example, e.g. valueString -> string."""
        parent, _, last = eid.rpartition('.')
        stem = last.split(':')[0][:-3]
        if self.example and last.split(':')[0] in ('extension', 'modifierExtension'):
            parent, stem = eid, 'value'
        elif not self.example or not last.split(':')[0].endswith('[x]'):
            return None
        objs = self.resolve([self.example], parent.split('.')[1:], parent.split('.')[0]) if '.' in parent else [self.example]
        for o in objs:
            for k in (o if isinstance(o, dict) else {}):
                if k.startswith(stem) and k[len(stem):][:1].isupper():
                    t = k[len(stem):]
                    low = t[0].lower() + t[1:]
                    return low if low in TYPE_MAP or low in PRIMITIVES else t
        return None

    # ---------- node building ----------
    def node(self, eid):
        e = self.by_id.get(eid)
        if e is None:
            sys.exit(f'error: {eid} is not an element of {self.pid}')
        self.used.add(eid)
        anc = parent_id(eid)
        while anc:
            self.used.add(anc)
            anc = parent_id(anc)
        self.datatype_parts(e)
        # a drawn element shows its mandatory slices too
        slices = [c for c in self.kids.get(eid, []) if is_slice(c['id']) and (self.visible(c) or c.get('min', 0) >= 1 and not self.prohibited(c) and c['id'] not in self.hide)]
        rest = []
        if eid.endswith('[x]'):
            # a drawn choice shows the type slices the profile itself constrains, such as one with a pattern
            slices = [c for c in self.kids.get(eid, []) if is_slice(c['id']) and (c in slices or not self.prohibited(c) and c['id'] not in self.hide
                      and any(d == c['id'] or d.startswith((c['id'] + '.', c['id'] + ':')) for d in self.diff)) and not self.plain_type_slice(c, e)]
            taken = {k['code'] for c in slices for k in c.get('type', [])}
            # the types no slice takes, in All elements only unless the choice itself is supported with no type singled out, or the type is;
            # none when the slicing is closed (but those of hidden type slices) or a required type slice fills a choice of one
            own = [c for c in self.kids.get(eid, []) if is_slice(c['id']) and not self.prohibited(c)]
            closed = (e.get('slicing') or {}).get('rules') == 'closed'
            full = e.get('max') == '1' and any(c.get('min', 0) >= 1 for c in own)
            flagged = {t['code'] for t in e.get('type', []) if any(x.get('url') == 'http://hl7.org/fhir/StructureDefinition/elementdefinition-type-must-support'
                                                                    for x in t.get('extension', []))}
            supported = {t['code'] for t in e.get('type', []) if any(x.get('url') == 'http://hl7.org/fhir/StructureDefinition/elementdefinition-type-must-support'
                                                                      and x.get('valueBoolean') for x in t.get('extension', []))}
            allowed = [t for t in self.types(e) if not closed or any(t == k.get('code') for c in own for k in c.get('type', []))]
            rest = [t for t in allowed if slices and t not in taken and not full and (self.everything or e.get('mustSupport') and (not flagged or t in supported))]
            # a type listed with them that has a type slice of its own, such as one narrowing the targets, is that slice
            typed = [c for c in self.kids.get(eid, []) if is_slice(c['id']) and c not in slices and not self.prohibited(c) and c['id'] not in self.hide
                   and len(self.types(c)) == 1 and self.types(c)[0] in rest and not self.plain_type_slice(c, e)]
            if typed:
                slices = [c for c in self.kids.get(eid, []) if c in slices or c in typed]
                rest = [t for t in rest if t not in {self.types(c)[0] for c in typed}]
            rest_ms = bool(e.get('mustSupport')) and (not flagged or bool(set(rest) & supported))
        if eid.endswith('[x]') and len(slices) == 1 and not rest:
            one = slices[0]
            n = self.node(one['id'])
            # a required type slice makes the choice required
            n['card'] = f"{max(e['min'], one.get('min', 0))}..{e['max']}"
            if e.get('mustSupport'):
                n['ms'] = True
                if self.obligations.get(eid) and not n.get('obl'):
                    n['obl'] = list(self.obligations[eid])
            # the field is the choice: its own name, and in All elements the other types it allows when the slice does not rule them out
            # (Key elements shows only the supported type, so it names that type alone)
            if one['id'] not in self.labels and not label_like(one.get('label')) and type_slice_label(one['id'].rpartition('.')[2], one):
                n['label'] = self.label(e)
            if self.everything and one.get('min', 0) < 1 and any(t not in taken for t in allowed):
                n['typeText'] = type_text(allowed)
            if eid in self.labels:
                n['label'] = self.labels[eid]
            return n
        if e.get('contentReference') and not slices:
            # a shown element with no shown parts lists all of them; a contentReference's own parts are its slices
            slices = [c for c in self.kids.get(eid, []) if is_slice(c['id']) and c.get('max') != '0' and c['id'] not in self.hide]
        if (e.get('contentReference') and not slices and not any(self.visible(c) for c in self.children(eid))
                and not any(True for _ in self.children(eid)) and not self.content_parts(e)):
            n = self.base(e, 'text')
            target = e['contentReference'].split('#')[-1]
            n['typeText'] = f"Same structure as {self.labels.get(target) or humanize(target.rpartition('.')[2])}"
            vals = self.resolve([self.example], eid.split('.')[1:], eid.split('.')[0]) if self.example else []
            # a part without its own text is summarised only when that stays short, not as a dump of its whole subtree
            ex = [next((lang_text(v, k) for k in ('text', 'name', 'title', 'display') if isinstance(v.get(k), str)), None) or (fmt(v) if len(fmt(v)) <= 60 else None)
                  if isinstance(v, dict) else fmt(v) for v in vals]
            if any(ex):
                n['ex'] = listing(list(dict.fromkeys(filter(None, ex))))
            return n
        types = self.types(e)
        if eid.endswith('[x]') or is_slice(eid) and parent_id(eid).endswith('[x]'):
            # a choice or type slice whose types hold no code has no binding, and a type slice carries the choice's binding when it has none
            if not bindable(types):
                e = dict(e, binding=None)
            elif is_slice(eid):
                e = dict(e, binding=self.type_binding(self.by_id.get(parent_id(eid), {}), e))
        sub = self.complex_extension(e) if types == ['Extension'] and not slices else None
        inline = [x for x in self.kids.get(eid + '.extension', []) if is_slice(x['id']) and x.get('max') != '0']
        vx = self.by_id.get(eid + '.value[x]')
        # a required sub-extension rules out a value (ext-1), even when value[x] is left unconstrained
        open_value = (vx is not None and len(vx.get('type', [])) > 10 and not any(x['id'].startswith(eid + '.value[x]:') for x in self.els)
                      and any(x.get('min', 0) >= 1 for x in inline))
        if types == ['Extension'] and not sub and inline and (open_value or self.ext_value(self.els, eid) is None):
            sub = [self.node(x['id']) for x in inline if not is_type_marker(self.by_id, x['id'])]
        cslices = [c for c in self.kids.get(eid + '.coding', []) if is_slice(c['id']) and c.get('max') != '0']
        bound = {(c.get('binding') or self.by_id.get(c['id'] + '.code', {}).get('binding') or {}).get('valueSet') for c in cslices}
        required = [c for c in cslices if c.get('min', 0) >= 1]
        coded = {c['id'] for c in cslices if isinstance((fixed_value(c) or {}).get('code') if isinstance(fixed_value(c), dict) else fixed_value(self.by_id.get(c['id'] + '.code')), str)}
        open_codes = [c for c in required if c['id'] not in coded]
        optional_codes = [c for c in cslices if c['id'] in coded and c.get('mustSupport') and c.get('min', 0) < 1]
        # split when the codings differ in binding, two or more must be given without a fixed code, or a supported fixed code is optional
        if not sub and types[:1] in (['CodeableConcept'], ['CodeableReference']) and len(cslices) > 1 and eid not in self.expand and (
                len(bound) > 1 or len(required) > 1 and open_codes or optional_codes):
            sub = [self.node(c['id']) for c in cslices if self.visible(c) or c.get('min', 0) >= 1 and c['id'] not in self.hide]
            coding = self.by_id[eid + '.coding']
            if self.everything and (coding.get('slicing') or {}).get('rules') != 'closed':
                # in All elements, the codings no slice takes are one field after the slices
                sub.append(self.other_part(coding if (coding.get('binding') or {}).get('valueSet') else dict(coding, binding=e.get('binding'))))
            # the concept's own supported parts, such as its text, stay beside the codings, and all of them in All elements
            for c in self.children(eid):
                if c['id'] != eid + '.coding' and self.visible(c) and (self.everything or self.supported(c)) and not self.ext_only_ms(c):
                    cn = self.node(c['id'])
                    sub.append(cn)
                    if not cn.get('children'):
                        sub.extend(self.leaf_extensions(c['id']))
        if sub:
            n = self.base(e, 'group')
            n['children'] = sub
            whole = (e.get('binding') or {}).get('valueSet', '').split('|')[0]
            # a value set a coding slice binds as firmly already says it
            said = whole and any((b.get('valueSet') or '').split('|')[0] == whole and STRICT.index(b.get('strength', 'example')) <= STRICT.index(e['binding'].get('strength', 'example'))
                       for c in cslices for b in [c.get('binding') or self.by_id.get(c['id'] + '.code', {}).get('binding') or {}])
            if cslices and whole and not said:
                # the codings are split out, but the concept as a whole keeps its own binding
                t = {}
                self.add_binding(t, e['binding'])
                n['vs'] = t['vs']
            coding = self.by_id.get(eid + '.coding') if cslices else None
            if coding and coding.get('min', 0) >= 1 and (coding.get('base') or {}).get('min', 0) < 1:
                # the codings split out are each optional, but one must be given
                n.setdefault('values', []).append(f"Requires: {self.label(coding)}")
        elif slices:
            n = self.base(e, 'group')
            # the slices that must be given make the element itself required, whatever its own minimum says
            need, most = sum(c.get('min', 0) for c in self.kids.get(eid, []) if is_slice(c['id']) and c.get('max') != '0'), e.get('max', '*')
            if need > e.get('min', 0) and (most == '*' or need <= int(most)):
                n['card'] = f"{need}..{most}"
            if not eid.endswith('[x]'):
                self.sliced_info(n, e)
            datatype = types and (types[0] in LEAF_TYPES or types[0][0].islower() or types[0] in ('HumanName', 'Address'))
            # the parts of the repetitions no slice takes are for All elements, and there are none under closed slicing
            rest_parts = eid.endswith('[x]') or self.everything and (e.get('slicing') or {}).get('rules') != 'closed'
            # a sliced datatype keeps only the parts the profile supports, makes mandatory or (in All elements) constrains,
            # not one shown only for a supported extension listed on its own
            kids = []
            for c in self.children(eid):
                kept = (self.supported(c) or c.get('min', 0) >= 1
                        or self.everything and any(d == c['id'] or d.startswith((c['id'] + '.', c['id'] + ':')) for d in self.diff))
                if self.visible(c) and not (datatype and (is_slice(c['id']) or self.ext_only_ms(c) or not kept)):
                    cn = self.node(c['id'])
                    kids.append(cn)
                    if not datatype and not cn.get('children'):
                        kids.extend(self.leaf_extensions(c['id']))
            parts = {k['label'] for k in kids}
            if not rest_parts:
                kids = [k for k in kids if k.get('path') in self.show]
            other = None
            if rest_parts and datatype and not eid.endswith('[x]'):
                # the repetitions no slice takes are one field of their own after the slices, not loose parts such as a lone assigner
                kids, other = [], self.other_part(e)
                n.pop('vs', None)
                n.pop('target', None)
            for s in slices:
                sn = self.node(s['id'])
                # a slice named like one of the element's parts takes the element's name too, e.g. Query entity beside Query
                if sn['label'] in parts and s['id'] not in self.labels:
                    sn['label'] = f"{sn['label']} {n['label'][0].lower()}{n['label'][1:]}"
                one = sn.get('children') or []
                if (len(one) == 1 and not one[0].get('children') and any(v.startswith('Fixed: ') for v in one[0].get('values', []))
                        and self.types(s) in ([], ['BackboneElement'], ['Element'])):
                    held = self.slice_content(s, one[0]['path'])
                    if held:
                        # a slice shown by its fixed code alone also shows what it holds, such as its value or person
                        sn['children'] = []
                        for c in self.children(s['id']):
                            if c['id'] == one[0]['path']:
                                sn['children'].append(one[0])
                            elif c in held:
                                cn = self.node(c['id'])
                                sn['children'].append(cn)
                                if not cn.get('children'):
                                    sn['children'].extend(self.leaf_extensions(c['id']))
                    else:
                        # a slice of parts whose one part is its fixed code is one row
                        sn = dict({k: v for k, v in one[0].items() if k not in ('def', 'ms', 'collapsed')},
                                  **{k: sn[k] for k in ('label', 'card', 'path', 'desc', 'def', 'ms', 'collapsed') if k in sn})
                        kids.append(sn)
                        continue
                if len(one) == 1 and not one[0].get('children') and one[0].get('path') == s['id'] + '.resource' and self.types(s) in ([], ['BackboneElement'], ['Element']):
                    # a slice whose one part shown is the resource it holds, as a Bundle entry's, is one row: a link to that resource,
                    # described by the slice's own text, not the base text of every entry
                    core = self.core_element(s)
                    entry = {text_key(core.get('short')), text_key(core.get('definition'))}
                    own = {k: sn[k] for k in ('desc', 'def') if sn.get(k) and text_key(sn[k]) not in entry}
                    held = one[0]
                    sn = dict({k: v for k, v in held.items() if k not in ('label', 'card', 'path', 'desc', 'def', 'ms', 'collapsed')},
                              **{k: sn[k] for k in ('label', 'card', 'path', 'ms', 'collapsed') if k in sn})
                    texts = own if own.get('desc') else {'desc': held.get('desc', ''), 'def': held.get('def') or own.get('def')}
                    sn.update({k: v for k, v in texts.items() if v or k == 'desc'})
                    if held.get('ms'):
                        sn['ms'] = True
                kids.append(sn)
                if not sn.get('children'):
                    kids.extend(self.leaf_extensions(s['id']))
            n['children'] = kids + ([other] if other else []) + (self.leaf_extensions(eid, inside=True) if datatype and rest_parts else [])
            if rest:
                # the choice's types that no slice takes
                n['children'].append(self.other_types(e, rest, taken, rest_ms))
        elif types and (types[0] in LEAF_TYPES or types[0][0].islower() or self.resource_types(types)
                        or types[0] in ('HumanName', 'Address') and not self.parts_supported(eid, own=True)) and eid not in self.expand:
            n = self.leaf(e)
            self.part_notes(n, e)
        else:
            kids = [c for c in self.children(eid) if self.visible(c)]
            plain_kids = [c for c in self.children(eid) if not self.prohibited(c) and not is_tech(c) and not is_slice(c['id'])
                          and c['id'] not in self.hide and (self.everything or not self.technical(c))]
            if not kids:
                # an element shown without visible parts: show what it must contain, or the resource it holds (a Bundle entry),
                # or else everything it can; a Bundle entry shown for its technical full URL alone shows the resource it holds
                tech = not self.everything and any(self.technical(c) and (c.get('mustSupport') or c['id'] in self.ms_under or c.get('min', 0) >= 1) for c in self.children(eid))
                kids = ([c for c in plain_kids if c.get('min', 0) >= 1] or [c for c in plain_kids if self.resource_types(self.types(c))]
                        or [c for c in plain_kids if not tech or c['path'] == 'Bundle.entry.resource'])
            built = []
            for c in kids:
                cn = self.node(c['id'])
                extra = self.leaf_extensions(c['id']) if not cn.get('children') else []
                if c['id'] in self.flatten and cn.get('children'):
                    for g in cn['children']:
                        g['card'] = combine(g['card'], cn['card'])
                    built.extend(cn['children'])
                else:
                    built.append(cn)
                built.extend(extra)
            if not built:
                return self.leaf(e)
            n = self.base(e, 'group')
            n['children'] = built
        fv = fixed_value(e)
        if n.get('children') and n['type'] == 'group' and types[:1] == ['CodeableConcept'] and isinstance(fv, dict):
            cs = [c for c in fv.get('coding', []) if isinstance(c, dict) and isinstance(c.get('code'), str)]
            if cs:
                shown = ', '.join(c.get('display') or self.b.display(c.get('system'), c['code']) or c['code'] for c in cs)
                n['values'] = ['Fixed: ' + shown]
                # the pattern binds every repetition, slices included
                for k in n['children']:
                    if k.get('path', '').startswith(eid + ':') and k.get('type') == 'coded' and not any(v.startswith('Fixed: ') for v in k.get('values', [])):
                        k['values'], k['options'] = ['Fixed: ' + shown], [shown]
                        k.pop('more', None)
        for extra in self.cfg.get('attach', {}).get(eid, []):
            n.setdefault('children', []).append(self.node(extra))
        self.finish_labels(n, e)
        whole = None
        if n.get('children') and self.example and (types[:1] in (['Timing'], ['Dosage']) or eid.endswith('.repeat')):
            vals = self.resolve([self.example], eid.split('.')[1:], eid.split('.')[0])
            # each repetition's summary, e.g. each dosage of a dose that changes over time
            whole = SEP.join(dict.fromkeys(filter(None, (fmt({'repeat': v} if eid.endswith('.repeat') else v) for v in vals[:MAX_VALUES]))))
        if n.get('children'):
            reps = self.resolve([self.example], eid.split('.')[1:], eid.split('.')[0]) if self.example and '.' in eid else []
            full, used, fill, parts, sep = self.example, self.used, [], [], SEP
            for r in reps[:MAX_VALUES] if not slices and len(reps) > 1 else ():
                one = prune(full, {id(x) for x in reps if x is not r})
                if one is full or len(self.resolve([one], eid.split('.')[1:], eid.split('.')[0])) >= len(reps):
                    fill, parts = [], []
                    break
                # each repetition on its own, so values of different ones are not combined
                # parts are placed again, so forget they were (leaf extensions skip placed ids)
                self.example, self.used = one, {u for u in used if not u.startswith((eid + '.', eid + ':'))}
                self.b.copies[id(one)] = full
                try:
                    rep = self.node(eid)
                finally:
                    self.b.copies.pop(id(one))
                    self.example, self.used = full, used
                fill.append(rep_values(rep))
                if rep.get('ex'):
                    parts.append(rep['ex'])
            if fill:
                # the form fills the group once for each repetition
                n['fill'] = fill
                walk_leaves(n, lambda c: c.pop('fx', None))
            elif whole:
                parts = [whole]
            else:
                parts, seen, sep = [], set(), ', '
                kids = [c for c in n['children'] if not c.get('path', '').endswith('extension:translation')]
                # a sliced element: one value per slice, and one of the repetitions no slice takes beside them; else the element's values as a whole
                per_slice = [c for c in kids if c.get('path', '').startswith(eid + ':') and c.get('ex')]
                others = [c for c in kids if c.get('path') == eid and c.get('labelType') == 'other']
                kids = per_slice + [c for c in others if c.get('ex')] if per_slice else [c for c in kids if not any(c is o for o in others)]
                given, named = 0, []
                for c in kids:
                    first = (c.get('exs') or [c.get('ex')])[0]
                    fixed_code = [x[len('Fixed: '):] for x in c.get('values', []) if x.startswith('Fixed: ')]
                    if not first and c.get('type') == 'coded' and len(fixed_code) == 1 and c.get('path', '').endswith(('.code', '.type')) and (
                            re.fullmatch(r'[A-Z][a-z]+|\S+\s.*', fixed_code[0]) and not re.fullmatch(r'[\d\s]+', fixed_code[0])):
                        # a code the profile fixes names what the values beside it are (systolic, 117 mmHg)
                        first = fixed_code[0]
                        given += 1
                        named.append(first)
                    # the address of a record, such as a Bundle entry's full URL, says nothing about it
                    address = re.fullmatch(r'https?://\S+/([A-Z][A-Za-z]+)/[A-Za-z0-9.-]{1,64}', first or '')
                    ts = self.types(self.by_id.get(c.get('path', '')) or {})
                    if first and ts and set(ts) <= {'uri', 'url'} and (
                            first.startswith(('urn:uuid:', 'urn:oid:')) or address and self.b.is_resource(address[1])):
                        continue
                    # nor does where a picture is, a generated identifier (urn:uuid), or a questionnaire item's link id and kind of answer;
                    # a related artifact's document is what it points to, so its address stays (Device described in GUDID:, https://...)
                    if first and (('Attachment' in ts or c.get('typeText') == 'attachment') and re.fullmatch(r'https?://\S+', first)
                                  and not c.get('path', '').endswith('.relatedArtifact.document')
                                  or re.fullmatch(r'urn:(?:uuid|oid):\S+', first)
                                  or eid + '.linkId' in self.by_id and c.get('path') in (eid + '.linkId', eid + '.type')):
                        continue
                    base = c.get('path', '').rpartition('.')[2].split(':')[0]
                    # a yes / no, also as the value of a choice that holds other types
                    if first and (c.get('type') == 'bool' or base.endswith('[x]') and first in ('true', 'false')):
                        first = f"{c['label'] if base in ('extension', 'modifierExtension') else humanize(base)}: {first}"
                    if first and not all(x in seen for x in first.split(', ')):
                        parts.append(first)
                        seen.update(first.split(', '))
                if len(parts) <= given:
                    parts = []  # fixed codes alone say nothing of the example
                # nor does a code's name that a value beside it starts with (Blood pressure cuff, adult size)
                parts = [p for p in parts if p not in named or not any(q is not p and re.match(rf'{re.escape(p)}(?!\w)', q, re.I) for q in parts)]
                listed = {t['code'] for s in slices for t in s.get('type', [])}
                if not parts and (slices or any(is_slice(c.get('path', '')) for c in n['children'])) and not (
                        eid.endswith('[x]') and self.example_type(eid) not in listed):
                    parts, sep = self.example_values(eid), SEP
            texts = [lang_text(r, 'text') for r in reps if isinstance(r, dict) and isinstance(r.get('text'), str)]
            if types[:1] == ['CodeableConcept'] and len(parts) == len(texts) == 1 and texts[0].casefold() not in parts[0].casefold() and not any(
                    c.get('path') == eid + '.text' for c in n['children']):
                # a concept's own wording, when no part of the group shows it
                parts = [f"{parts[0]} ({texts[0]})"]
            if parts:
                n['ex'] = listing(parts, sep=sep)
            else:
                n.pop('ex', None)
        if eid in self.collapsed:
            n['collapsed'] = True
        return n

    def content_parts(self, e):
        """Gives an element that has the same structure as another (a contentReference) a copy of that element's parts
        from the base definition, so it is drawn as the group it is. One that repeats an element it sits in, as a sub-section,
        gets them once, not for the copy of itself among them, and in Key elements shows the parts that element shows."""
        url, _, target = e['contentReference'].partition('#')
        if e.get('copied') or e['path'] == target:
            return False
        base = self.b.sd_by_url(url or 'http://hl7.org/fhir/StructureDefinition/' + target.split('.')[0]) or self.sd
        parts = [x for x in base.get('snapshot', {}).get('element', []) if str(x.get('id', '')).startswith(target + '.')
                 and not is_slice(x['id']) and x['path'].startswith(target + '.')]
        if not parts:
            return False
        copies = [dict({k: v for k, v in x.items() if k != 'mustSupport'}, id=e['id'] + x['id'][len(target):],
                       path=e['path'] + x['path'][len(target):], copied=True) for x in parts]
        self.els = self.els + copies
        for c in copies:
            self.by_id[c['id']] = c
            self.kids.setdefault(parent_id(c['id']), []).append(c)
        if e['path'].startswith(target + '.') and not self.everything:
            outer = e['id'][:len(target)] if e['id'].startswith(target + '.') else None
            for c in copies:
                own = self.by_id.get(outer + c['id'][len(e['id']):]) if outer else None
                if own is not None and not own.get('copied') and self.visible(own):
                    self.show.add(c['id'])
        return True

    def datatype_parts(self, e, depth=0):
        """Gives an element whose snapshot leaves out its datatype's parts a copy of them: those of the datatype profile its type
        names, whose constraints and Must Support apply to it, or for a structured datatype such as Dosage, drawn as a group, those
        of the datatype. The same for its parts that name a datatype profile, such as a link's identifier."""
        eid, types = e['id'], self.types(e)
        if len(types) != 1 or types[0] == 'Extension' or e.get('contentReference') or self.resource_types(types):
            return
        if eid in self.kids:
            for c in list(self.kids[eid]) if depth < 2 else ():
                self.datatype_parts(c, depth + 1)
            return
        if types[0] == 'Reference':
            return
        profs = list(dict.fromkeys(p.split('|')[0] for t in e.get('type', []) for p in t.get('profile', []) if not p.startswith('http://hl7.org/fhir/StructureDefinition/')))
        own = len(profs) == 1 and self.b.sd_by_url(profs[0])
        sd = own or (self.b.sd_by_url('http://hl7.org/fhir/StructureDefinition/' + types[0]) if types[0] in STRUCTURED and not profs else None)
        els = (sd or {}).get('snapshot', {}).get('element') or []
        if not els or (not own and depth):
            return
        root = els[0]['id']
        # a value the element's own pattern gives a part stands over the datatype profile's
        mine = lambda x: bool(dig(fixed_value(e), x['path'][len(els[0]['path']) + 1:].replace('[x]', '').split('.')))
        copies = [dict({k: v for k, v in x.items() if (own or k != 'mustSupport') and not (k.startswith(('fixed', 'pattern')) and mine(x))},
                       id=eid + x['id'][len(root):], path=e['path'] + x['path'][len(root):], copied=True)
                  for x in els[1:] if x['id'].startswith((root + '.', root + ':'))]
        self.els = self.els + copies
        for c in copies:
            self.by_id[c['id']] = c
            self.kids.setdefault(parent_id(c['id']), []).append(c)
        if own:
            # the profile's supported parts and their containers, below the element itself
            for c in copies:
                cur = parent_id(c['id'])
                while c.get('mustSupport') and cur.startswith((eid + '.', eid + ':')):
                    self.ms_under.add(cur)
                    cur = parent_id(cur)

    def finish_labels(self, n, e):
        """Marks the type words a type slice's label ends in, and tidies the labels of its parts."""
        words = type_slice_words(e['id'].rpartition('.')[2], e)
        if words and n['label'].endswith(f' ({words})'):
            n['labelType'] = words
        self.sibling_labels(n.get('children') or [])

    def sibling_labels(self, kids):
        """Labels a reader can tell apart: a group whose one part has its name gives way to that part (Location > Location),
        and siblings of one name are told apart by their own titles or names (an extension usage beside the element usage)."""
        for i, c in enumerate(kids):
            one = (c.get('children') or [None, None]) if c.get('type') == 'group' else [None, None]
            if len(one) == 1 and label_key(one[0]['label']) == label_key(c['label']) and not is_slice(one[0].get('path', '')) and c.get('path') not in self.labels:
                one = one[0]
                one['card'] = combine(one['card'], c['card'])
                for k, v in c.items():
                    if k not in ('children', 'path', 'card', 'label', 'type', 'collapsed') and k not in one:
                        one[k] = v
                kids[i] = one
        same = {}
        for c in kids:
            same.setdefault(label_key(c['label']), []).append(c)
        ext_title = lambda x: (self.ext_sd(x) or {}).get('title') if x and self.types(x) == ['Extension'] else None
        for group in (g for g in same.values() if len(g) > 1):
            # the base element keeps the name, the extensions and slices beside it take their own
            group = sorted(group, key=lambda c: is_slice(c.get('path', '')))
            taken = {label_key(c['label']) for c in kids}
            for c in group[1:]:
                x = self.by_id.get(c.get('path'))
                if x is None or c['path'] in self.labels or label_like(x.get('label')):
                    continue
                title = ext_title(x)
                last = x['id'].rpartition('.')[2]
                # the profile's own short first; a text the others of the name share, as the same extension on two fields, tells nothing apart
                own = x.get('short') if text_key(x.get('short')) not in {text_key(t) for t in [title] + self.ext_texts(x) if t} else None
                shared = {text_key(t) for o in group if o is not c for y in [self.by_id.get(o.get('path'), {})] for t in (y.get('short'), ext_title(y)) if t}
                for cand in (own, title, x.get('short'), humanize(last.partition(':')[2] or last)):
                    if self.name_like(cand, x) and label_key(name_text(cand)) not in taken and text_key(cand) not in shared:
                        c['label'] = self.words(name_text(cand), x)
                        taken.add(label_key(c['label']))
                        break
            # those no text of their own tells apart are told apart by where they hang
            still = [c for c in group if label_key(c['label']) == label_key(group[0]['label'])]
            for c in still if len(still) > 1 else []:
                tail = self.hung_on(c, still)
                if tail and c.get('path') not in self.labels and label_key(f"{c['label']} ({tail})") not in taken:
                    c['label'] = f"{c['label']} ({tail})"
                    taken.add(label_key(c['label']))

    def hung_on(self, c, group):
        """What tells a node apart from others of its name by where it hangs: the slice or element it is drawn from (view type in
        orderDetail:viewType.extension:orderDetailType), or being an extension beside an element of the name; None when nothing does."""
        own = (c.get('path') or '').split('.')
        others = [o['path'].split('.') for o in group if o is not c and o.get('path')]
        if not others or len(own) < 2:
            return None
        k = next((k for k in range(len(own)) if any(len(p) <= k or p[k] != own[k] for p in others)), len(own))
        if k >= len(own):
            return None
        seg = own[k]
        if k == len(own) - 1:
            ext = lambda segs: segs[-1].split(':')[0] in ('extension', 'modifierExtension')
            return 'extension' if ext(own) and not all(ext(p) for p in others) else None
        # a remainder of the slices beside it is the element itself
        if ':' not in seg and any(len(p) > k and p[k].split(':')[0] == seg for p in others):
            return None
        e = self.by_id.get('.'.join(own[:k + 1]))
        label = self.label(e) if e else humanize(seg.partition(':')[2] or seg)
        # a choice's type slice named by its type is told by the type alone: Value uncertainty (range), not (value (range))
        words = type_slice_words(seg, e) if e else None
        if words and label_key(label) == label_key(type_slice_label(seg, e)):
            return words
        return label[:1].lower() + label[1:] if label[1:2].islower() else label

    def plain_type_slice(self, c, e):
        """A type slice of a choice that only restates one of its types, as snapshot generators add one per type."""
        implied = any(str(x.get('url', '')).endswith('implied-type-slice') for x in c.get('extension', []) if isinstance(x, dict))
        if not implied and (c.get('mustSupport') or c.get('min', 0) >= 1 or c['id'] in self.diff):
            return False
        if len(c.get('type', [])) != 1 or c['id'] in self.show or c['id'] in self.labels or c['id'] in self.descs:
            return False
        own = next((t for t in e.get('type', []) if t.get('code') == c['type'][0].get('code')), {})
        if any(c['type'][0].get(k) != own.get(k) for k in ('profile', 'targetProfile')):
            return False
        mine, whole = c.get('binding') or {}, e.get('binding') or {}
        if mine.get('valueSet') and (mine['valueSet'], mine.get('strength')) != (whole.get('valueSet'), whole.get('strength')):
            return False
        under = [x for x in self.els if x['id'].startswith(c['id'] + '.')]
        return not any(k.startswith(('fixed', 'pattern', 'minValue', 'maxValue')) for x in [c] + under for k in x) and not any(
            x.get('mustSupport') or x['id'] in self.diff or x['id'] in self.show or is_slice(x['id']) and x.get('max') != '0' for x in under)

    def fits(self, binding, types):
        """True when a binding binds one of these types: a units value set a quantity, any other a coded or text type."""
        units = self.b.units_only(binding)
        return any(TYPE_MAP.get(t) == 'quantity' and t != 'Money' if units else bindable([t]) and TYPE_MAP.get(t) != 'quantity' for t in types)

    def type_binding(self, choice, ts):
        """The binding of a choice's type slice: the profile's own, on the slice or else on the choice, wins over one it inherits,
        and a type slice without one carries the choice's."""
        whole, mine = choice.get('binding') or {}, ts.get('binding') or {}
        if whole.get('valueSet') and not self.fits(whole, [t['code'] for t in ts.get('type', [])]):
            whole = {}
        if not whole.get('valueSet') or ts['id'] in self.diff_bound or mine.get('valueSet') and choice.get('id') not in self.diff_bound:
            return mine if mine.get('valueSet') else whole or None
        return whole

    def other_types(self, e, rest, taken=(), ms=False):
        """One field for the types of a choice that no type slice takes, e.g. Deceased (yes / no) beside a dateTime slice,
        supported only when the choice is supported for them."""
        held = self.example
        if self.example_type(e['id']) not in rest:
            self.example = None
        n = self.leaf(dict(e, type=[t for t in e.get('type', []) if t.get('code') in rest], binding=e.get('binding') if self.fits(e.get('binding'), rest) else None))
        self.example = held
        if not ms:
            n.pop('ms', None)
        # a type that reads as one a type slice takes, such as an instant beside a dateTime slice, is entered there
        said = {type_word(t) for t in taken}
        words = [w for w in dict.fromkeys(type_word(t) for t in rest) if w not in said] or list(dict.fromkeys(type_word(t) for t in rest))
        if n.get('typeText') and n['typeText'] != 'any type':
            said = set(type_text(list(taken)).split(' or ')) if taken else set()
            n['typeText'] = ' or '.join([w for w in n['typeText'].split(' or ') if w not in said] or n['typeText'].split(' or '))
        n['labelType'] = words[0] if len(words) == 1 else ' or '.join(words) if len(words) <= 3 else 'other types'
        n['label'] = f"{n['label']} ({n['labelType']})"
        n['card'] = f"0..{e.get('max', '*')}"
        return n

    def other_part(self, e):
        """One field for the repetitions of an open-sliced datatype that no slice takes, e.g. Identifier (other), with the example's ones."""
        held, eid = self.example, e['id']
        if held:
            # the example's repetitions a slice takes are that slice's: what is left in each object holding them is this field's
            owners, key = [], eid.rpartition('.')[2].partition(':')[0]
            self.resolve([held], eid.split('.')[1:], eid.split('.')[0], owners=owners)
            taken = [v for s in self.kids.get(eid, []) if is_slice(s['id']) for v in self.resolve([held], s['id'].split('.')[1:], s['id'].split('.')[0])]
            cut = {id(o): {k: [x for x in as_list(v) if not any(x is t for t in taken)] if k == key else v for k, v in o.items()}
                   for o in owners if isinstance(o, dict) and any(x is t for x in as_list(o.get(key)) for t in taken)}
            self.example = replace(held, cut) if cut else held
            if self.example is not held:
                self.b.copies[id(self.example)] = held
        try:
            n = self.leaf(e)
        finally:
            if self.example is not held:
                self.b.copies.pop(id(self.example), None)
            self.example = held
        self.part_notes(n, e)
        n['labelType'] = 'other'
        n['label'] = f"{n['label']} (other)"
        n['card'] = f"0..{e.get('max', '*')}"
        return n

    def part_notes(self, n, e):
        """The parts of an element drawn as one field that the profile makes mandatory or supports, e.g. 'Requires: Start, End' on a period.
        A field holding supported parts is itself supported. Of a resource held inline, as a Bundle entry's, only the parts this profile
        itself constrains count: the rest are the held resource's own profile's."""
        eid, types = e['id'], self.types(e)
        if types == ['Narrative']:
            return
        if types == ['Extension']:
            # an extension's value is the field: the parts of that value
            eid = next((x for x in [eid + '.value[x]'] + [k['id'] for k in self.kids.get(eid + '.value[x]', []) if is_slice(k['id']) and k.get('max') != '0']
                        if self.kids.get(x) and x in self.by_id), None)
            if eid is None:
                return
            types = self.types(self.by_id[eid])
        held = self.resource_types(types)
        parts = [c for c in self.kids.get(eid, []) if not is_slice(c['id']) and not is_tech(c) and not self.prohibited(c) and c['id'] not in self.hide
                 and (not held or c['id'] in self.diff)]
        # (not from a datatype profile, which supports parts of the field only where the field is)
        if any(c.get('mustSupport') and not c.get('copied') for c in parts):
            n['ms'] = True
        values = n.get('values', [])
        if any(v.startswith('Fixed: ') for v in values):
            # nothing is left to enter in a field whose value is fixed
            return
        code = types[0] if len(types) == 1 else None
        last = lambda c: c['path'].rpartition('.')[2]
        # the part that is the field's value itself, as a link's reference, and the parts a value shown on the field fills, as its type or unit
        # (a part's value set lists what it may hold, not that it is given)
        bound = {v.get('on') for v in [n.get('vs') or {}] + (n.get('vs') or {}).get('also', [])}
        filled = set(CARRIER_PARTS.get(code, ())) | {last(c) for c in parts if humanize(last(c)) not in bound and any(v.startswith(humanize(last(c)) + ': ') for v in values)}
        if code in QUANTITY_TYPES and any(v.startswith(('Unit: ', 'Currency: ')) for v in values):
            filled |= {'unit', 'code', 'system'}
        parts = [c for c in parts if fixed_value(c) is None and self.fixed_part(eid, last(c)) is None and last(c) not in filled]
        coding = self.by_id.get(eid + '.coding')
        if code == 'CodeableConcept' and coding and not self.prohibited(coding):
            # the parts of a concept's codings, such as their display, past what picking a code fills in
            parts += [c for c in self.kids.get(coding['id'], []) if not is_slice(c['id']) and not is_tech(c) and not self.prohibited(c)
                      and c['id'] not in self.hide and fixed_value(c) is None and last(c) not in CARRIER_PARTS['Coding']]
        need = [c for c in parts if c.get('min', 0) >= 1 and (c.get('base') or {}).get('min', 0) < 1]
        for word, cs in (('Requires', need), ('Must support', [c for c in parts if c.get('mustSupport') and c not in need])):
            # a quantity's unit is one part to a reader, its code and system included
            names = list(dict.fromkeys('Unit' if code in QUANTITY_TYPES and last(c) in ('unit', 'code', 'system') else self.label(c) for c in cs))
            if names:
                n.setdefault('values', []).append(f"{word}: {', '.join(names)}")

    def resource_types(self, types):
        """True when an element holds a resource inline (Bundle entry, contained, parameter) rather than a datatype."""
        return bool(types) and all(t not in TYPE_MAP and (self.b.sd_by_url(f'http://hl7.org/fhir/StructureDefinition/{t}') or {}).get('kind') == 'resource'
                                   for t in types)

    def held_texts(self, e):
        """The texts of the resources and profiles an element holding a resource inline may hold: they say what that resource is, not what the element is for."""
        types = self.types(e)
        if not self.resource_types(types):
            return set()
        out = set()
        for t in e.get('type', []):
            for url in ([f"http://hl7.org/fhir/StructureDefinition/{t['code']}"] + list(t.get('profile') or [])) if t.get('code') in types else []:
                sd = self.b.sd_by_url(url) or {}
                root = (sd.get('snapshot', {}).get('element') or [{}])[0]
                out |= {text_key(x) for x in (sd.get('title'), sd.get('name'), sd.get('description'), root.get('short'), root.get('definition'), self.b.title_for(url))
                        if isinstance(x, str)}
        return out - {''}

    def parts_supported(self, eid, own=False):
        """True when the profile supports parts of an element, or constrains them in a profile without Must Support;
        with own, not counting extensions, which are listed beside an element drawn as one field."""
        if not own:
            return eid in self.ms_under or self.no_ms and any(d.startswith((eid + '.', eid + ':')) for d in self.constrained)
        under = [d['id'] for d in self.els if d['id'].startswith((eid + '.', eid + ':')) and (d.get('mustSupport') or d['id'] in self.show)] if eid in self.ms_under else []
        under += [d for d in self.constrained if d.startswith((eid + '.', eid + ':'))] if self.no_ms else []
        return any(not any(seg.split(':')[0] in ('extension', 'modifierExtension') for seg in d[len(eid) + 1:].split('.')) for d in under)

    def supported(self, c):
        """A part the profile marks itself: Must Support (or holding such parts), configured to show, or constrained by a profile without Must Support."""
        return bool(c.get('mustSupport') or c['id'] in self.show or self.parts_supported(c['id']) or self.no_ms and c['id'] in self.constrained)

    def slice_content(self, s, shown):
        """The parts of slice s beside its fixed code (element shown): those the profile constrains, on this slice, on the
        sliced element or on its other slices, or else the mandatory ones, or else all it can hold."""
        plain = [c for c in self.children(s['id']) if c['id'] != shown and not is_slice(c['id']) and not self.prohibited(c)
                 and not is_tech(c) and c['id'] not in self.hide and (self.everything or not self.technical(c))]
        whole = parent_id(s['id'])
        owners = [whole] + [k['id'] for k in self.kids.get(whole, []) if is_slice(k['id'])]

        def constrained(c):
            rel = c['id'][len(s['id']):]
            return any(d == o + rel or d.startswith((o + rel + '.', o + rel + ':')) for o in owners for d in self.constrained)
        return [c for c in plain if constrained(c)] or [c for c in plain if c.get('min', 0) >= 1] or plain

    def sliced_info(self, n, e):
        """What a sliced element drawn as a group says of the values no slice takes: its binding and reference targets."""
        types = self.types(e)
        if (e.get('binding') or {}).get('valueSet') and bindable(types):
            t = {}
            self.add_binding(t, e['binding'])
            n['vs'] = t['vs']
        # under closed slicing no value is left to the element itself, so its slices give the targets
        closed = (e.get('slicing') or {}).get('rules') == 'closed'
        targets = [p for t in e.get('type', []) if t.get('code') in types for p in t.get('targetProfile', [])]
        if targets and not closed:
            n['target'] = self.b.target_text(dict.fromkeys(self.b.title_for(t) for t in targets))
        if types and all(t == 'Reference' for t in types):
            n['type'] = 'link'
            if not closed:
                n.setdefault('target', 'Any resource')

    def ext_only_ms(self, c):
        """True when a part is shown only for the supported extensions under it, which are listed on their own."""
        if c.get('mustSupport') or c['id'] in self.show or c.get('min', 0) >= 1 or c['id'] not in self.ms_under:
            return False
        under = [d['id'][len(c['id']) + 1:] for d in self.els
                 if d['id'].startswith((c['id'] + '.', c['id'] + ':')) and (d.get('mustSupport') or d['id'] in self.show)]
        return bool(under) and all(any(':' in seg and seg.split(':')[0] in ('extension', 'modifierExtension') for seg in rel.split('.')) for rel in under)

    def leaf_extensions(self, eid, inside=False):
        """Shown extensions inside an element drawn as one field, e.g. gender.extension:gender-other."""
        out = []
        for x in self.els:
            # a choice drawn as its one type slice carries that slice's extensions
            if (x['id'].startswith((eid + '.', eid + ':') if eid.endswith('[x]') else eid + '.') and is_slice(x['id']) and x['path'].endswith(('.extension', '.modifierExtension'))
                    and x['id'] not in self.used and self.visible(x)
                    # not under a type slice of a type the choice no longer allows
                    and all(self.by_id.get(a, {}).get('max') != '0' and not self.prohibited(self.by_id.get(a, {})) for a in self.ancestors(x['id'], eid))
                    # an extension inside a resource held inline, as a Bundle entry's, is that resource's own, unless this profile adds it
                    and (x['id'] in self.diff or not any(self.resource_types(self.types(self.by_id.get(a) or {})) for a in [eid] + self.ancestors(x['id'], eid)[1:]))
                    and not any(is_slice(a) and a.rpartition('.')[2].split(':')[0] in ('extension', 'modifierExtension')
                                for a in self.ancestors(x['id'], eid)[1:])
                    # the same extension on a choice and on its type slice is one
                    and not (x['id'].startswith(eid + ':') and self.visible(self.by_id.get(eid + x['id'][x['id'].find('.', len(eid)):], {'id': '', 'path': ''})))):
                n = self.node(x['id'])
                # optional when anything from it up to where it is drawn is, and repeating when any of that repeats: inside eid's group, or beside eid
                if n.get('card'):
                    stop = eid if inside else parent_id(eid)
                    n['card'] = self.effective_card(x['id'], stop=stop)
                    # under a repeating part it is also given per repetition, e.g. 1..1 per line, and under an optional one per
                    # occurrence, as a code required whenever a city is given
                    cur = x['id']
                    while parent_id(cur) and parent_id(cur) not in (stop, self.els[0]['id']):
                        par = parent_id(cur)
                        pe = self.by_id.get(par, {})
                        if not is_slice(cur) and (pe.get('max', '1') != '1' or pe.get('min', 1) < 1 and x.get('min', 0) >= 1):
                            each = self.effective_card(x['id'], stop=par)
                            if each != n['card']:
                                per = self.label(pe)
                                # a slice named as a proper noun keeps its case, as per Hebrew
                                keep = not per[1:2].islower() or is_slice(par) and pe.get('sliceName', '')[:1].isupper()
                                n['each'], n['per'] = each, per if keep else per[0].lower() + per[1:]
                            break
                        cur = par
                owner_id = parent_id(parent_id(x['id']))
                # an extension on a datatype's value part, or on another extension's value, belongs to that datatype or extension
                head, _, last = owner_id.rpartition('.')
                last = last.split(':')[0]
                if last == 'value' or last == 'value[x]' and head.rpartition('.')[2].split(':')[0] in ('extension', 'modifierExtension'):
                    owner_id = head
                owner = self.label(self.by_id[owner_id]) if owner_id in self.by_id else self.labels.get(owner_id) or humanize(owner_id.rpartition('.')[2].split(':')[-1])
                # one on a part of a part of a field drawn beside it also names that field, e.g. Category display translation
                if not inside and eid in self.by_id and owner_id.startswith(eid) and re.sub(r'^:[^.]*', '', owner_id[len(eid):]).count('.') > 1:
                    field = re.sub(r' \([^()]*\)$', '', self.label(self.by_id[eid]))
                    owner = f"{field} {owner[0].lower() + owner[1:] if owner[1:2].islower() else owner}"
                if x['id'] not in self.labels:
                    n['label'] = self.owned_label(owner, n, x)
                out.append(n)
        return out

    def owned_label(self, owner, n, x):
        """An extension's label with its owner's in front, e.g. 'Birth date accuracy indicator', unless it already names it."""
        label, owner = n['label'], re.sub(r' \([^()]*\)$', '', owner)
        if owner.lower() == label.lower():
            kind = KIND_WORDS.get(n['type'], 'detail')
            return f"{owner} {'extension' if owner.lower().split()[-1] == kind else kind}"
        ow, lw = owner.lower().split(), label.lower().split()
        own = f"{x.get('short', '')} {x.get('definition', '')}"
        # a German extension names what it holds in full, its owner being implied
        said = {fold(w, True) for w in re.findall(r'\w+', own)}
        german = GERMAN.search(own) and all(fold(w) in said or fold(w, True) in said for w in lw if len(w) > 3)
        if owner.lower() in label.lower() or german or self.native_name(x, ow, lw):
            return label
        overlap = next((k for k in range(min(len(ow), len(lw)), 0, -1) if ow[-k:] == lw[:k]), 0)
        if not overlap and any(len(w) > 3 and w in ow for w in lw):
            return label
        rest = ' '.join(label.split()[overlap:])
        if not rest:
            return label
        return f"{owner} {rest[0].lower() + rest[1:] if rest[1:2].islower() else rest}"

    def native_name(self, x, ow, lw):
        """Whether an extension on an element is named in the guide's own language, not English, so the element's English name
        is not put in front: its texts are in that language, or its profile's in a Romance one, and say its name but not the element's (Comunas on city),
        or the profile is German and neither its texts nor its definition's name say it (Strasse on line, an iso21090-ADXP-streetName)."""
        owner_id = parent_id(parent_id(x['id']))
        if owner_id.rpartition('.')[2].split(':')[0] in ('value', 'value[x]'):
            owner_id = owner_id.rpartition('.')[0]
        if ':' in owner_id.rpartition('.')[2]:
            return False
        texts = ' '.join([x.get('short') or '', x.get('definition') or ''] + self.ext_texts(x))
        said = {fold(w, umlauts) for w in re.findall(r'\w+', texts) for umlauts in (False, True)}
        names = {fold(w) for t in x.get('type', []) for p in t.get('profile', []) for w in split_name(str(p).split('|')[0].rpartition('/')[2])}
        long = [fold(w) for w in lw if len(w) > 3]
        if not long:
            return False
        profile = ' '.join(self.sd.get(k) or '' for k in ('title', 'description'))
        if (FOREIGN.search(texts) or ROMANCE.search(profile)) and all(w in said for w in long) and not any(fold(w) in said for w in ow if len(w) > 3):
            return True
        return bool(GERMAN.search(profile)) and not any(w in said | names for w in long)

    def ancestors(self, eid, stop):
        chain, cur = [], eid
        while cur and cur != stop:
            chain.append(cur)
            cur = parent_id(cur)
        return chain

    def label(self, e):
        eid = e['id']
        last = eid.rpartition('.')[2]
        if self.labels.get(eid) or label_like(e.get('label')):
            return self.labels.get(eid) or e['label'].strip()
        typed = type_slice_label(last, e)
        if typed or ':' not in last:
            return self.words(acronyms(typed or humanize(typed_choice(last, e) or last), e.get('short', '')), e)
        return self.words(self.slice_label(e, last.split(':')[1]), e)

    def words(self, label, e):
        """A label with run-together type names split (Careteam) and acronyms cased as the guide writes them (Gfe as GFE),
        unless the element's own texts write the word plainly (post office box, though POST is an acronym elsewhere)."""
        types, case = self.b.type_names(), self.b.acronym_case()
        texts = ' '.join(x for x in (e.get('short'), e.get('definition'), e.get('comment')) if isinstance(x, str))
        case = {k: v for k, v in case.items() if k not in {fold(w) for w in re.findall(r'[A-Za-z]+', texts) if w.islower() or w[1:].islower()}}
        out, brands, ws = [], self.b.brands(), label.split(' ')
        # a name the guide writes run together after a letter, split by its capitals (IClaim as I claim), as it writes it (iClaim)
        for k in range(len(ws) - 1):
            if len(ws[k]) == 1 and fold(ws[k] + ws[k + 1]) in brands and ws[k].isalpha() and ws[k + 1].isalpha():
                ws[k:k + 2] = [brands[fold(ws[k] + ws[k + 1])], '']
        for i, w in enumerate(w for w in ws if w):
            k = fold(w)
            if w.isalpha() and sum(ch.isupper() for ch in w) <= 1:
                if k in types:
                    w = ' '.join(x if i == 0 and j == 0 and w[:1].isupper() else x.lower() for j, x in enumerate(split_name(types[k])))
                elif k in case:
                    w = case[k]
            out.append(w)
        return ' '.join(out)

    def name_like(self, text, e):
        """A short text or title that reads as the name of a slice: a few words, not a sentence, a code list or the element's base text."""
        text = plain(text or '').strip()
        sliced = self.by_id.get(parent_id(e['id']), {})
        return (bool(text) and len(text.split()) <= 6 and len(text) <= 50 and re.fullmatch(f"[{LATIN} '()/-]+", text) is not None
                and not re.search(r'\b(?:SHALL|SHOULD|MAY|MUST)\b|^\(', text) and not IDENTIFIER.match(text)
                and text_key(text) not in self.b.generic(self.types(e)) | {text_key(sliced.get('short')), text_key(sliced.get('definition'))})

    def slice_label(self, e, name):
        """A slice's label from its name, spelled the way its short text, extension or datatype profile title, or fixed code's display spells it."""
        words = split_name(name)
        # a slice named for the guide's id prefix, as us-core, says nothing of its own
        bare = fold(name) in self.b.id_prefixes()
        if len(words) > 1 and fold(words[-1]) in ('extension', 'ext') and e['path'].endswith(('.extension', '.modifierExtension')):
            words = words[:-1]
        if len(words) > 1 and fold(words[0]) in ('ext', fold(e['path'].rpartition('.')[2])):
            words = words[1:]
        # a prefix most of the guide's ids share is kept in capitals when short (US, NHS), else dropped (krcore, usdf)
        for k in range(len(words) - 1, 0, -1):
            head = fold(''.join(words[:k]))
            if head in self.b.id_prefixes() and head != fold(self.sd.get('type', '')):
                if len(head) <= 3:
                    words = [w.upper() for w in words[:k]] + words[k:]
                elif len(words) - k > 1:
                    words = words[k:]
                break
        short = e.get('short', '')
        fallback = acronyms(humanize(' '.join(words)), short, spelling=True)
        shown = [(c, c.get('display') or self.b.display(c.get('system'), c['code'])) for c in self.fixed_codings(e)]
        for c, d in shown:
            if d and fold(c['code']) == fold(name) and label_like(d):
                return sentence(re.sub(r' \([^()]*\)$', '', d) if c.get('system') == 'http://snomed.info/sct' else d, bool(GERMAN.search(d)))
        own_name = fold(e['path'].rpartition('.')[2])
        # a word that only abbreviates the element's own name, as Cat in category:VSCat, need not be in a code's display
        trimmed = [ws for ws, w in ((words[:-1], words[-1]), (words[1:], words[0]))
                   if len(words) > 1 and 3 <= len(fold(w)) < len(own_name) and own_name.startswith(fold(w))]
        texts = [(short, words, False), ((self.ext_sd(e) or {}).get('title', ''), words, False)] + [(d, ws, True) for c, d in shown if d for ws in [words] + trimmed]
        for abbrev, initials in ((False, False), (True, False), (False, True)):
            for text, ws, display in texts:
                # abbreviations are spelled out only by the element's own texts, an acronym only by a code's display (VS by Vital Signs)
                caps = {fold(w): w for w in ws if len(w) > 1 and w.isupper()}
                if abbrev and (display or caps) or initials and not display and fold(ws[0]) in caps:
                    continue
                found = spelled(ws, text, abbrev, initials)
                if found:
                    if ' ' not in found and '-' not in found and re.search('[a-z][A-Z]|[A-Z]{2}[a-z]', found):
                        label = acronyms(humanize(found), text, spelling=True)
                    else:
                        label = sentence(found, bool(GERMAN.search(text)))
                    label = re.sub(r'[^\W_]+', lambda m: caps.get(fold(m.group()), m.group()), label)
                    if label.lower() == fallback.lower():
                        upper = lambda w: sum(ch.isupper() for ch in w)
                        label = ' '.join(a if upper(a) > 1 else max(a, b, key=upper) for a, b in zip(label.split(), fallback.split()))
                    return label
        # words of the name that none of its texts say, such as Il and Enc in enc-il-id, give way to its own title or short
        title = (self.ext_sd(e) or {}).get('title') if self.types(e) == ['Extension'] else None
        sliced = self.by_id.get(parent_id(e['id']))
        said = ' '.join(x for x in [short, e.get('definition'), e.get('comment'), title, self.label(sliced) if sliced else '']
                        + self.ext_texts(e) + [d for c, d in shown] if isinstance(x, str))
        said = {fold(w) for w in re.findall(f'[{LATIN}]+', said)} | {fold(w) for t in self.b.type_names().values() for w in split_name(t)}
        said |= {w[:-k] for w in said for k in (1, 2) if w.endswith('es'[2 - k:])}
        known = {fold(w) for w in list(ACRONYMS.values()) + list(ABBREVIATIONS.values())}
        # a long word is a word of its own, though a text spells a longer one (Antagonist, Antagonistensituation)
        # and so is one the texts join to part of the next, as Teil in TeilSummen (Teilsumme), unlike max in maxOccurs
        ws = [fold(w) for w in re.findall(f'[{LATIN}]+', humanize(' '.join(words)))]
        odd = [w for i, w in enumerate(ws) if w not in said | known and not w.isdigit() and len(w) <= 5
               and not (i + 1 < len(ws) and any(s.startswith(w + ws[i + 1][:3]) for s in said) and not any(s.startswith(w + ws[i + 1]) for s in said))]
        # and so is an English abbreviation whose word the texts do not say, as proc in docProc for 'País de procedencia del documento'
        odd += [fold(w) for w in words if fold(w) in ABBREVIATIONS and fold(ABBREVIATIONS[fold(w)]) not in said | {fold(w)}]
        # such a slice, or one named for the guide's prefix, takes the display of the one code it fixes (Survey for EscCat)
        # in the slice name's script, its own among its siblings, and saying the name's longer words but the element's and resource's
        lone = [(c, d) for c, d in shown if d]
        if (odd or bare) and len(lone) == 1 and label_like(lone[0][1]) and re.search('[A-Za-z\u00c0-\u024f]', lone[0][1]) and all(
                w in {fold(x) for x in re.findall(f'[{LATIN}]+', lone[0][1])} for w in ws if len(w) > 5 and w not in (own_name, fold(self.sd.get('type', '')))) and not any(
                (x.get('system'), x['code']) == (lone[0][0].get('system'), lone[0][0]['code']) for c in self.kids.get(parent_id(e['id']), [])
                if is_slice(c['id']) and c['id'] != e['id'] for x in self.fixed_codings(c)):
            (c, d), = lone
            return sentence(re.sub(r' \([^()]*\)$', '', d) if c.get('system') == 'http://snomed.info/sct' else d, bool(GERMAN.search(d)))
        if odd:
            others = [c for c in self.kids.get(parent_id(e['id']), []) if is_slice(c['id']) and c['id'] != e['id']]
            taken = {c.get('short') for c in others} | {(self.ext_sd(c) or {}).get('title') for c in others}
            # or the resource type a slice by type holds, as Operation outcome for entry-oo
            disc = [d.get('path') for d in (sliced or {}).get('slicing', {}).get('discriminator', []) if d.get('type') in ('type', 'profile')]
            held = {t.get('code') for p in disc if isinstance(p, str) for t in (self.by_id.get(f"{e['id']}.{p}") or {}).get('type', [])}
            typed = humanize(held.pop()) if len(held) == 1 and None not in held else None
            for text in (typed, title, short):
                if self.name_like(text, e) and text not in taken and all(abbreviates(w, text) for w in odd):
                    return name_text(text)
        return fallback

    def fixed_codings(self, e):
        """Codes a slice fixes, on itself, its codings or its code (a component or section slice)."""
        out = []
        # and on the part its slicing tells slices apart by, as category in adjudication:medicalmanagement
        disc = [d.get('path') for d in (self.by_id.get(parent_id(e['id']), {}).get('slicing') or {}).get('discriminator', [])]
        parts = [e['id'] + '.' + p for p in disc if isinstance(p, str) and re.fullmatch(r'[A-Za-z]+', p) and p not in ('code', 'coding')]
        for eid in [e['id'], e['id'] + '.code'] + parts:
            fv = fixed_value(self.by_id.get(eid))
            if isinstance(fv, dict):
                out += [c for c in ([fv] if 'code' in fv else fv.get('coding', [])) if isinstance(c, dict) and isinstance(c.get('code'), str)]
            out += self.child_fixed(eid)
        return [c for i, c in enumerate(out) if (c.get('system'), c['code']) not in [(x.get('system'), x['code']) for x in out[:i]]]

    def base(self, e, typ):
        eid = e['id']
        short = e.get('short', '')
        label = self.label(e)
        n = {'label': label, 'type': typ, 'card': f"{e.get('min', 0)}..{e.get('max', '*')}",
             'path': eid, 'desc': self.descs.get(eid) or self.description(e, label)}
        if e.get('mustSupport'):
            n['ms'] = True
            # what its obligations ask of systems, which the Must Support mark then explains
            if self.obligations.get(eid):
                n['obl'] = list(self.obligations[eid])
        if e.get('isModifier') and is_slice(eid) and e['path'].endswith('.modifierExtension'):
            # a modifier extension can change what the record means, e.g. a stop that is only a plan
            n['modifier'] = True
        if self.everything and self.technical(e):
            n['tech'] = True
        system = fixed_value(self.by_id.get(eid + '.system'))
        if not isinstance(system, str) and isinstance(fixed_value(e), dict):
            system = fixed_value(e).get('system')
        if typ != 'group':
            system = ', '.join(self.fixed_systems(e)) or system
        if isinstance(system, str) and system:
            n['system'] = system
        definition = next((d for d in [e.get('definition')] + self.ext_texts(e)[1:3] if text_key(d) and text_key(d) not in self.b.generic(self.types(e)) | self.held_texts(e)), None)
        definition = re.sub(r'^(?:ext|extension)\s*:\s*', '', tidy(definition), flags=re.I)
        if definition and definition != short and not CODE_LIST.match(definition) and text_key(definition) not in PLACEHOLDER_TEXTS:
            n['def'] = definition
        if typ == 'group':
            ex = self.example_value(eid)
            if ex:
                n['ex'] = ex
        return n

    def ext_texts(self, e):
        """An extension's short, description and definition from its own definition, then its value's short and definition."""
        if [t.get('code') for t in e.get('type', [])] != ['Extension']:
            return []
        ext = self.ext_sd(e) or {}
        root = (ext.get('snapshot', {}).get('element') or [{}])[0]
        value = self.by_id.get(e['id'] + '.value[x]') or {}
        return [x if isinstance(x, str) else '' for x in (root.get('short'), ext.get('description'), root.get('definition'), value.get('short'), value.get('definition'))]

    def core_element(self, e):
        """The element of the base resource that an element of the profile constrains."""
        path = (e.get('base') or {}).get('path') or e.get('path') or ''
        key = ('core', path.split('.')[0])
        if key not in self.b.cache:
            sd = self.b.sd_by_url(f"http://hl7.org/fhir/StructureDefinition/{path.split('.')[0]}") or {}
            self.b.cache[key] = {x.get('path'): x for x in reversed(sd.get('snapshot', {}).get('element', []))}
        return self.b.cache[key].get(path) or {}

    def desc_texts(self, e, label, said=()):
        """The texts that say more than the label (and `said`, such as a fixed value), best first: not base boilerplate, a bare code list, an identifier, an element path or
        the extension's name, nor text in another language; each with whether it is the element's own rather than its binding's or base's."""
        short, definition = e.get('short') or '', e.get('definition') or ''
        ext = self.ext_sd(e) if [t.get('code') for t in e.get('type', [])] == ['Extension'] else None
        held = self.held_texts(e)
        titles = {text_key(x) for x in (label, (ext or {}).get('title'), (ext or {}).get('name')) if isinstance(x, str)}
        skip = self.b.generic(self.types(e)) | held | titles | {text_key(x) for x in said if isinstance(x, str)}
        # and the extension's name in its address, alone or after a prefix in capitals, as 'MII EX Biobank Einstellung Blutversorgung' for
        # .../EinstellungBlutversorgung (not 'Birth date accuracy indicator' for .../date-accuracy-indicator)
        names = [fold(str(u).split('|')[0].rstrip('/').rpartition('/')[2], True) for t in e.get('type', []) if t.get('code') == 'Extension' for u in t.get('profile') or []]
        named_ext = lambda x: len(x.split()) <= 6 and any(m and (fold(x, True) == m or len(m) >= 8 and fold(x, True).endswith(m) and re.search(r'\b[A-Z]{2,}\b', x))
                                                          for m in names)
        core = self.core_element(e) if self.types(e) != ['Extension'] else {}
        # a short that is a code list or in another script than the definition gives way to the definition,
        # unless the profile wrote the short, naming the element before the list, and left the definition as the base resource has it
        named_list = re.match(r'[^|｜:：]+[:：]\s+(.+)', short)
        own_short = named_list and CODE_LIST.match(named_list.group(1)) and text_key(definition) == text_key(core.get('definition')) and text_key(short) != text_key(core.get('short'))
        order = [definition, short] if re.search(r' \| |｜', short) and not own_short or foreign_script(short) and not foreign_script(definition) else [short, definition]
        # when the profile's own texts say nothing, its binding's description or the base resource's
        # (not for a resource held inline, as a Bundle entry's: its base texts say only that it is a resource)
        rest = [(e.get('binding') or {}).get('description')] + ([] if held else [core.get('short'), core.get('definition')])
        own = order + self.ext_texts(e)
        out = []
        for k, raw in enumerate(own + rest):
            raw = raw if raw is short else self.lead_sentence(raw, titles) if isinstance(raw, str) else ''
            x = tidy(raw)
            tag = LANG_TAG.match(x)
            named = re.match(r'(?:ext|extension)\s*:\s*', x[tag.end():] if tag else x, re.I)
            x = x[(tag.end() if tag else 0) + (named.end() if named else 0):]
            x = x if CODE_LIST.match(x) else CODE_LIST_AROUND.sub('', x)
            # a cross-version extension's title is the other version's short text, so says more than a name
            xver = re.match(r'R\d[A-Z]?:', raw.strip())
            if text_key(x) and not {text_key(x), re.sub(r'^(?:ext|extension) | extension$', '', text_key(x))} & (skip | PLACEHOLDER_TEXTS) and not CODE_LIST.match(x) and not IDENTIFIER.match(x) and not echoed_name(x) and not named_ext(x) \
                    and (xver or text_key(raw) not in skip):
                # text marked as in another language than the views', and an extension's 'Extension: Its Title' or title, come last
                titled = named and all(w[0].isupper() for w in re.findall(r'[^\W\d_]{4,}', x)) or xver and text_key(raw) in skip
                out.append((bool(foreign_script(x) or tag and not same_lang(tag.group(1), LANG)), bool(titled), k >= len(own), x))
        return [(x, not fallback) for _, _, fallback, x in sorted(out, key=lambda c: (c[2], c[0], c[1]))]

    def lead_sentence(self, text, titles):
        """A text's first sentence, or its second when the first only repeats the label or title (`titles`, text_keys), as in 'Long Term
        Condition Indicator. A long term condition can be defined as ...'; not when it is base boilerplate, whose second sentence is too."""
        head = first_sentence(text)
        flat = ' '.join(text.split())
        if text_key(tidy(head)) in titles and flat.startswith(head) and flat[len(head):].strip():
            return first_sentence(flat[len(head):].strip()) or head
        return head

    def description(self, e, label, said=()):
        """The first text that says more than the label (and `said`, such as a fixed value)."""
        return next((x for x, _ in self.desc_texts(e, label, said)), '')

    def leaf(self, e):
        eid = e['id']
        types = self.types(e)
        part = PART_BINDING.get(types[0]) if len(types) == 1 else None
        binding = e.get('binding') or {}
        part_b = self.by_id.get(f'{eid}.{part}', {}).get('binding') if part else None
        if part_b and part_b.get('valueSet') and STRICT.index(part_b.get('strength', 'example')) <= STRICT.index(binding.get('strength', 'example')):
            binding = part_b
        # a code or reference the profile limits to one of them: a code (reference 0..0) or a link (concept 0..0)
        kind = None
        if types == ['CodeableReference']:
            kind = next((k for k, p in (('link', 'concept'), ('coded', 'reference')) if (self.by_id.get(f'{eid}.{p}') or {}).get('max') == '0'), None)
        # the concept of a code or reference is where its codings are
        cc = eid + '.concept' if types == ['CodeableReference'] else eid
        # a binding on CodeableConcept.coding binds every coding, so the concept as a whole
        coding_b = self.by_id.get(cc + '.coding', {}).get('binding') or self.by_id.get(cc + '.coding.code', {}).get('binding') or {}
        if coding_b.get('valueSet') and (not binding.get('valueSet') or STRICT.index(coding_b.get('strength', 'example'))
                                         <= STRICT.index(binding.get('strength', 'example'))):
            # the concept's own value set, if another, binds it still, beside the one every coding is from
            kept = [(binding, None)] if binding.get('strength', 'example') != 'example' and binding.get('valueSet', '').split('|')[0] not in (
                '', coding_b['valueSet'].split('|')[0]) else []
            binding = coding_b
        else:
            kept = []
        if kind == 'link':
            binding, kept = {}, []
        cslices = [c for c in self.kids.get(cc + '.coding', []) if is_slice(c['id']) and c.get('max') != '0'] if kind != 'link' else []
        slice_bs = [(c, b) for c in sorted(cslices, key=lambda c: c.get('min', 0) < 1)
                    for b in [c.get('binding') or self.by_id.get(c['id'] + '.code', {}).get('binding')] if b and b.get('valueSet')]
        # an optional coding slice's binding binds that coding only; a mandatory one's, or any next to an example binding, the concept
        slice_on, slice_parts, replaced = None, kept, False
        for c, b in slice_bs:
            mandatory = c.get('min', 0) >= 1
            if not replaced and (binding.get('strength', 'example') == 'example' or mandatory and STRICT.index(b.get('strength', 'example'))
                                 <= STRICT.index(binding.get('strength', 'example'))):
                binding, slice_on, replaced = b, None if mandatory else self.label(c), True
            elif b['valueSet'].split('|')[0] != binding.get('valueSet', '').split('|')[0]:
                slice_parts.append((b, self.label(c)))
        targets = []
        for t in e.get('type', []):
            if t['code'] in types:
                targets += t.get('targetProfile', [])
        if kind == 'coded':
            targets = []
        elif kind == 'link':
            # the targets the profile narrows the reference part to
            targets = [p for t in (self.by_id.get(eid + '.reference') or {}).get('type', []) for p in t.get('targetProfile', [])] or targets
        vid = eid
        if types == ['Extension']:
            types, xb, targets = self.extension_info(e)
            # a binding on the extension element itself narrows its value
            binding = binding if binding.get('valueSet') else xb
            vid = eid + '.value[x]' if eid + '.value[x]' in self.by_id else eid
            slice_parts, slice_on = [], None
            if binding.get('codingSlices'):
                # one line per coding slice, its codes for that coding only unless it must be given
                (c, b), rest = binding['codingSlices'][0], binding['codingSlices'][1:]
                binding, slice_on = b, None if c.get('min', 0) >= 1 else self.label(c)
                slice_parts = [(b2, self.label(c2)) for c2, b2 in rest if b2['valueSet'].split('|')[0] != b['valueSet'].split('|')[0]]
        if types == ['Reference']:
            # a choice's binding is inherited by its Reference type slice, which it cannot bind
            binding = {}
        # a resource held inline (Bundle entry, contained, parameter) points at the resource or profile it must be
        held_resource = self.resource_types(types)
        if held_resource:
            targets = [p for t in e.get('type', []) if t.get('code') in types for p in t.get('profile') or (
                [] if t['code'] in ('Resource', 'DomainResource') else [f"http://hl7.org/fhir/StructureDefinition/{t['code']}"])]
        on_part = None
        if types != ['Extension'] and not binding.get('valueSet') and len(types) == 1 and types[0][0].isupper() and types[0] not in ('Reference', 'CodeableConcept') and not held_resource:
            on_part = self.part_binding(eid, types[0])
        code = types[0] if types else 'string'
        # the one type the profile marks Must Support is the one to show
        ms = [t['code'] for t in e.get('type', []) if t.get('code') in types and any(
            x.get('url') == 'http://hl7.org/fhir/StructureDefinition/elementdefinition-type-must-support' and x.get('valueBoolean') for x in t.get('extension', []))]
        ms_code = ms[0] if len(types) > 1 and len(ms) == 1 else None
        if len(types) > 1:
            code = ms_code or self.example_type(eid) or (code if len({TYPE_MAP.get(t, 'text') for t in types}) == 1 else None)
        if binding.get('forType') in types and not self.example_type(eid) and not ms_code:
            code = binding['forType']
        if binding.get('forType') and code and code != binding['forType']:
            binding = {}
        # a choice of a quantity and types that need other fields, whose units value set binds the quantity
        mixed = len(types) > 1 and not ms_code and any(TYPE_MAP.get(t) == 'quantity' and t != 'Money' for t in types)
        if ('Quantity' in types or e.get('path', '').endswith('[x]')) and self.b.units_only(binding):
            # a units value set binds the Quantity choice only, not the other types or their type slices
            code = code or ('Quantity' if 'Quantity' in types else None)
            if (TYPE_MAP.get(code) != 'quantity' or code == 'Money') and not mixed:
                binding = {}
        if len(types) > 1 or types and eid.endswith('[x]'):
            # a choice whose binding sits on its (possibly hidden) type slice, the one of the type shown
            typed = [x for x in self.els if x['id'].startswith(eid + ':') and '.' not in x['id'][len(eid):]
                     and x.get('max') != '0' and (x.get('binding') or {}).get('valueSet') and len(x.get('type', [])) == 1
                     and x['type'][0]['code'] in types and bindable([x['type'][0]['code']])
                     and not (TYPE_MAP.get(x['type'][0]['code']) != 'quantity' and self.b.units_only(x['binding']))]
            if not binding.get('valueSet'):
                code = code or (typed[0]['type'][0]['code'] if typed else None)
            pick = next((x for x in typed if x['type'][0]['code'] == code), None)
            if pick:
                binding = self.type_binding(dict(e, binding=binding), pick) or {}
        if ms_code and not (TYPE_MAP.get(ms_code) == 'coded' or TYPE_MAP.get(ms_code) == 'quantity' and self.b.units_only(binding)):
            binding = {}
        if not code:
            coded = [t for t in types if TYPE_MAP.get(t) == 'coded'] if binding.get('valueSet') else []
            if len(types) > 10 and not coded:
                coded = ['string']
            code = next(iter(coded), None) or next((t for t in types if TYPE_MAP.get(t, 'text') not in ('text', 'coded')), types[0])
        typ = 'link' if held_resource or code == 'canonical' and targets else TYPE_MAP.get(code, 'text')
        if code == 'CodeableReference':
            typ = kind or ('coded' if binding.get('valueSet') else 'link')
        if code == 'Timing' and binding.get('valueSet'):
            # a Timing is not bindable: its binding is on its code, the common schedules
            slice_on = 'code'
        # a choice of types that need different fields is entered as text, not in a field that fits one of them
        choice = len(types) > 1 and not held_resource and not ms_code
        if choice:
            typ = choice_kind(types, binding.get('valueSet')) or 'text'
            if typ != 'quantity' and self.b.units_only(binding) and not mixed:
                binding = {}
        conditional = not binding.get('valueSet') and any(a.get('valueSet') for a in additional_bindings(binding))
        slice_systems, open_systems = [], []
        if types[:1] == ['CodeableConcept']:
            for c in cslices if vid == eid else [c for c in self.kids.get(vid + '.coding', []) if is_slice(c['id']) and c.get('max') != '0']:
                cf = fixed_value(c)
                sy = cf.get('system') if isinstance(cf, dict) else fixed_value(self.by_id.get(c['id'] + '.system'))
                bound = (c.get('binding') or self.by_id.get(c['id'] + '.code', {}).get('binding') or {}).get('valueSet')
                if isinstance(sy, str) and sy not in slice_systems and not bound:
                    slice_systems.append(sy)
                    if not isinstance(cf.get('code') if isinstance(cf, dict) else fixed_value(self.by_id.get(c['id'] + '.code')), str):
                        open_systems.append(sy)
        parts = (('system',) if types == ['Coding'] else ()) + ('coding.system', 'concept.coding.system')
        # a system fixed on the part itself narrows the value set; one in a pattern comes with its code
        pinned = next((v for k in parts for els, b in self.frames(eid) for v in [fixed_value(els.get(f'{b}.{k}'))] if isinstance(v, str)), None)
        loose = pinned or next((v for k in parts for v in [self.fixed_part(eid, k)] if isinstance(v, str)), None)
        own = fixed_value(e)
        # a code system pinned without a code: on the part itself, or as a pattern with only a system
        bare = pinned or next((c['system'] for c in (own.get('coding', [own]) if isinstance(own, dict) and types[:1] in (['CodeableConcept'], ['Coding']) else [])
                               if isinstance(c, dict) and isinstance(c.get('system'), str) and 'code' not in c), None)
        if bare and binding.get('valueSet') and binding.get('strength') in ('extensible', 'preferred', 'example'):
            vs_systems = self.b.vs_systems(binding['valueSet'].split('|')[0])
            if vs_systems and bare not in vs_systems:
                # a value set of another code system than the one the profile pins has no code that fits
                binding = {}
        elif slice_systems and binding.get('valueSet') and binding.get('strength') == 'example':
            vs_systems = self.b.vs_systems(binding['valueSet'].split('|')[0])
            if vs_systems and not set(slice_systems) & set(vs_systems):
                # codings the profile slices by other code systems than an example value set's
                binding = {}
        # a concept with neither codes nor a value set to choose from: its text is its value
        free_concept = False
        if typ in ('text', 'coded') and not choice:
            fw = self.fixed_part(eid)
            coded_fixed = (bool(slice_systems) or conditional or bool(loose) or types == ['Coding'] and isinstance(self.fixed_part(eid, 'code'), str)
                           or isinstance(fw, dict) and any('code' in c for c in fw.get('coding', [fw]) if isinstance(c, dict)) or bool(self.child_fixed(vid)))
            free_concept = code == 'CodeableConcept' and not (binding.get('valueSet') or coded_fixed)
            # a binding on a structured type such as Timing binds its code part, not the field; a concept or coding without one is still a code
            # free text such as a string is chosen from a list unless the binding is only an example the profile inherits
            firm = binding.get('strength', 'example') != 'example' or eid in self.diff_bound or is_slice(eid) and parent_id(eid) in self.diff_bound
            typ = 'coded' if (binding.get('valueSet') and (TYPE_MAP.get(code) == 'coded' or code in PRIMITIVES and firm or code == 'CodeableReference') or coded_fixed
                              or code in ('CodeableConcept', 'Coding')) else 'text'
        typ = next((t for t in [self.cfg.get('types', {}).get(eid)] if t in TYPE_MAP.values()), typ)
        n = self.base(e, typ)
        if typ == 'coded' and code == 'code':
            n['option'] = True
        if len(types) > 1 and not (held_resource and targets):
            n['typeText'] = type_text(types)
        elif typ == 'text' and code in ('Timing', 'Attachment', 'Signature', 'Expression') or code == 'CodeableReference' and not kind or code == 'Money':
            n['typeText'] = type_text([code])
        elif self.named_profiles(e):
            n['typeText'] = ' or '.join(dict.fromkeys(self.b.title_for(p) for p in self.named_profiles(e)))
        names = []
        for t in targets:
            # a profile the packages don't have is named by its id, in words
            name = None if t.split('|')[0] in ANY_RESOURCE else self.b.title_for(t) if self.b.sd_by_url(t) else humanize(self.b.title_for(t))
            if name and name not in names:
                names.append(name)
        if names or typ == 'link' or targets:
            n['target'] = self.b.target_text(names + (['Any resource'] if not names or any(t.split('|')[0] in ANY_RESOURCE for t in targets) else []))
        on = slice_on if binding.get('valueSet') else None
        if not on and (typ == 'quantity' or mixed) and self.b.units_only(binding):
            # units are the quantity's, not values of their own
            on = 'Unit'
        extra_parts = []
        if not binding.get('valueSet') and not conditional and on_part:
            (binding, on), extra_parts = on_part[0], on_part[1:]
        if binding.get('valueSet'):
            extra_parts += slice_parts
            if types == ['Coding']:
                # a coding's other bound parts, such as the code system version
                extra_parts += [(b2, on2) for b2, on2 in self.part_binding(eid, 'Coding') if on2 != 'code']
        if bare and 'system' not in n:
            n['system'] = bare
        held = (self.by_id.get(eid.rpartition('.coding:')[0]) or {}).get('binding') or {} if '.coding:' in eid else {}
        if not binding.get('valueSet') and pinned and held.get('valueSet') and pinned in self.b.vs_systems(held['valueSet'].split('|')[0]):
            # a coding slice of the system the whole concept is bound to: that binding applies to it
            binding = held
        codes = self.add_binding(n, binding, on, pinned) if binding.get('valueSet') else {}
        if on == 'Unit' and typ != 'quantity':
            # a text field for a choice offers no units to pick, it only names them
            n.pop('options', None)
            n.pop('more', None)
        picked = [c.strip() for c in re.split('[|｜]', e.get('short', '').rstrip(' .'))] if CODE_LIST.match(e.get('short', '')) and not e['short'].rstrip(' .').endswith('+') else []
        if typ == 'coded' and picked and binding.get('strength') == 'required' and not on and set(picked) < set(codes):
            core = self.b.sd_by_url('http://hl7.org/fhir/StructureDefinition/' + str(self.sd.get('type', ''))) or {}
            if e['short'] != next((x.get('short') for x in core.get('snapshot', {}).get('element', []) if x.get('path') == e.get('path')), None):
                # a short the profile rewrote to list fewer of the value set's codes, as an invariant may enforce
                names = [codes[c] or c for c in codes if c in picked]
                if len(names) <= MAX_VALUES:
                    n['values'] = [f"{x} ({n['scores'][x]:g})" if x in n.get('scores', {}) else x for x in names]
                n['options'] = names
                n.pop('more', None)
        if typ == 'coded' and not binding.get('valueSet') and not conditional and loose:
            own = self.b.system_codes(loose)
            n['values'] = list(own.values()) if own and len(own) <= MAX_VALUES else [any_code(self.b.system_title(loose))]
            if own:
                n['options'] = list(own.values())[:MAX_OPTIONS]
                if len(own) > MAX_OPTIONS:
                    n['more'] = len(own) - MAX_OPTIONS
        elif typ == 'coded' and not binding.get('valueSet') and not conditional and slice_systems:
            n['values'] = [any_code(self.b.system_title(sy)) for sy in slice_systems]
        elif typ == 'coded' and binding.get('valueSet'):
            # codings of other systems the profile pins beside the value set
            vs_systems = self.b.vs_systems(binding['valueSet'].split('|')[0])
            n['values'] = n.get('values', []) + [any_code(self.b.system_title(sy)) for sy in dict.fromkeys(
                ([bare] if bare and vs_systems else []) + open_systems) if sy not in vs_systems or binding.get('strength') == 'example']
        if conditional:
            # no value set of its own: one per condition, from R5 additional bindings
            also = [self.additional_binding(a) for a in additional_bindings(binding) if a.get('valueSet')]
            n['vs'] = dict(also[0], total='', **({'also': also[1:]} if also[1:] else {}))
            n['values'] = [f"When {a['when']}: {a['title']}" if a.get('when') else a['title'] for a in also]
        for b2, on2 in extra_parts:
            t = {}
            codes = {**self.add_binding(t, b2, on2), **codes}
            if t['vs']['url'] == n['vs'].get('url'):
                continue  # a slice or part bound to the value set the field shows already
            n['values'] = n.get('values', []) + t.get('values', [])
            n['vs'].setdefault('also', []).append({k: t['vs'][k] for k in ('title', 'strength', 'page', 'href', 'on') if k in t['vs']})
        systems = self.b.vs_systems(binding['valueSet'].split('|')[0]) if binding.get('valueSet') else []
        opts = {}
        exs = self.example_values(eid, codes, systems, opts=opts)
        if exs:
            n['ex'] = listing(exs)
        if len(exs) > 1:
            n['exs'] = exs[:MAX_VALUES]
        if exs and '.' in eid.partition('.')[2]:
            fx = self.example_values(eid, codes, systems, first=True, opts=opts)[:MAX_VALUES]
            if fx != exs[:MAX_VALUES]:
                n['fx'] = fx
        if opts:
            # the listed option each coded example stands for, where the form names it otherwise
            n['exOpts'] = opts
        suggested = self.child_fixed(eid, optional=True) if typ == 'coded' and code == 'CodeableConcept' and binding.get('valueSet') else []
        if suggested and not self.child_fixed(eid):
            for c in suggested:
                c['display'] = c.get('display') or self.b.display(c.get('system'), c['code']) or self.slice_short(eid, c['code']) or c['code']
                codes.setdefault(c['code'], c['display'])
            names = list(dict.fromkeys(c['display'] for c in suggested))
            n['values'] = names + [x for x in n.get('values', []) if x not in names]
            n['options'] = names + [x for x in n.get('options', []) if x not in names]
        fixed = next(((k, v) for k, v in e.items() if k.startswith(('fixed', 'pattern'))), None)
        if not fixed:
            # an extension's value, the choice element of a type slice, the datatype profile
            fixed = next(((k, v) for els, b in self.frames(eid) for k, v in (els.get(b) or {}).items() if k.startswith(('fixed', 'pattern'))), None)
        own_set = False
        if self.inherited(eid) is not None and (not fixed or fixed[1] == self.inherited(eid) and eid not in self.diff_fixed):
            fixed = fixed or ('pattern', self.inherited(eid))
            # a pattern the enclosing element sets leaves room for more codings, such as one from a value set the slice binds itself
            up = (self.by_id.get(parent_id(eid)) or {}).get('binding') or {}
            own_set = is_slice(eid) and binding.get('valueSet', '').split('|')[0] not in ('', up.get('valueSet', '').split('|')[0])
        whole = fixed[1] if fixed else None
        if (fixed and isinstance(fixed[1], dict) and not any('code' in c for c in fixed[1].get('coding', [fixed[1]]))
                and not (isinstance(fixed[1].get('text'), str) and not fixed[1].get('coding'))
                and not isinstance(fixed[1].get('value'), (int, float)) and not isinstance(fixed[1].get('unit'), str)):
            fixed = None
        if not fixed and code == 'CodeableReference' and isinstance(fixed_value(self.by_id.get(eid + '.concept')), dict):
            fixed = ('pattern', fixed_value(self.by_id[eid + '.concept']))
        if not fixed and typ == 'coded' and self.child_fixed(vid + ('.concept' if code == 'CodeableReference' else '')):
            fixed = ('pattern', {'coding': self.child_fixed(vid + ('.concept' if code == 'CodeableReference' else ''))})
        if not fixed and types == ['Coding'] and isinstance(self.fixed_part(eid, 'code'), str):
            fixed = ('pattern', {k: v for k in ('system', 'code', 'display') for v in [self.fixed_part(eid, k)] if isinstance(v, str)})
        if (types == ['Coding'] and fixed and isinstance(fixed[1], dict) and 'code' in fixed[1] and not fixed[1].get('display')
                and isinstance(self.fixed_part(eid, 'display'), str)):
            fixed = (fixed[0], dict(fixed[1], display=self.fixed_part(eid, 'display')))
        if not fixed and typ == 'quantity' and isinstance(self.fixed_part(eid, 'value'), (int, float)):
            fixed = ('pattern', {k: v for k in ('comparator', 'value', 'unit', 'code', 'system', 'currency') for v in [self.fixed_part(eid, k)] if v is not None})
        main = VALUE_PARTS.get(code, ()) + (('text',) if free_concept else ())
        if not fixed:
            v = next((v for rel in main for v in [self.fixed_part(eid, rel)] if isinstance(v, str)), None)
            fixed = ('fixed', v) if v else None
        unit = self.fixed_part(eid, 'unit') or self.fixed_part(eid, 'code')
        if fixed and typ == 'quantity' and isinstance(fixed[1], dict) and 'value' not in fixed[1]:
            # a pattern that pins the unit only
            unit = unit if isinstance(unit, str) else fixed[1].get('unit') or fixed[1].get('code')
            fixed = None
        if not fixed and typ == 'quantity' and isinstance(unit, str) and unit_text(unit):
            n['values'] = ['Unit: ' + unit_text(unit)]
            n['options'] = [unit_text(unit)]
            n.pop('more', None)
            # a units value set offers a choice that a fixed unit leaves no room for
            n.pop('vs', None)
        if fixed:
            fv = fixed[1]
            codings = fv.get('coding', []) if isinstance(fv, dict) else []
            if isinstance(fv, dict) and 'code' in fv and 'system' in fv:
                codings = [fv]
            for c in codings:
                disp = 'code' in c and (c.get('display') or self.b.display(c.get('system'), c['code']) or self.slice_short(vid, c['code']))
                if disp:
                    codes[c['code']] = disp
            shown = ', '.join(fmt(c, codes) for c in codings) if len(codings) > 1 else fmt(fv, codes)
            if isinstance(fv, str) and code in ('canonical', 'uri', 'url') and eid.rpartition('.')[2] != 'url':
                # a canonical names what it points to, as the example beside it does
                found = self.b.packages().get(fv) or self.b.packages().get(fv.split('|')[0])
                res = load(found) if found and not self.b.sd_by_url(fv) else {}
                shown = (self.b.title_for(fv) if self.b.sd_by_url(fv) else self.b.describe(self.b.canonical(fv)) if self.b.canonical(fv)
                         else res.get('title') or res.get('name') if isinstance(res.get('title') or res.get('name'), str) else shown)
            ref = fv if isinstance(fv, str) else fv.get('reference') if isinstance(fv, dict) and len(fv) == 1 else None
            if code == 'Reference' and isinstance(ref, str) and self.b.find_instance(ref, self.example) is not None:
                # a fixed link names the guide's record it points to
                shown = self.b.describe(ref, self.example) or shown
            if codings and n['type'] == 'coded':
                # every repetition carries the fixed code, so one that reads the same is said once
                ex = listing(list(dict.fromkeys(self.example_values(eid, codes, systems)))) or None
                # the example's own name for the code, commas and all; repetitions are set apart by SEP
                if ex and SEP not in ex and shown == codings[0].get('code'):
                    shown = ex
                lines = [shown]
                if len(codings) > 1:
                    # the codes the concept must carry together, those with a display first, each meaning said once
                    lines, tagged, seen = [], [], set()
                    # each named by its code system, when they come from several
                    several = len({c.get('system') for c in codings}) > 1
                    for c in sorted(codings, key=lambda c: not codes.get(c.get('code'))):
                        sy = c.get('system') if isinstance(c.get('system'), str) else ''
                        name = SYSTEM_NAMES.get(sy) or self.b.system_title(sy) if sy else ''
                        name = '' if re.match(r'(https?|urn):', name) else name
                        x = codes.get(c.get('code')) or (f"{name} {c.get('code')}" if name else fmt(c, codes))
                        # a SNOMED CT display's semantic tag, as in "(observable entity)", does not make it another meaning
                        key = text_key(re.sub(r' \([^()]*\)$', '', x) if sy == 'http://snomed.info/sct' else x)
                        if key not in seen:
                            seen.add(key)
                            lines.append(x)
                            tagged.append(f"{x} ({name})" if several and name and codes.get(c.get('code')) else x)
                    # one value, so that codes required together do not read as alternatives; an example of one of them says no more
                    ex = ' + '.join(tagged) if ex in lines else ex
                    lines = [' + '.join(tagged)]
                    shown = lines[0]
                n['values'] = ['Fixed: ' + x for x in lines]
                n['options'] = [shown]
                n.pop('more', None)
                n.pop('exs', None)
                n.pop('fx', None)
                n.pop('exOpts', None)
                if ex:
                    n['ex'] = ex
                if ex and ex != shown and ',' not in ex:
                    n['exOpts'] = {ex: shown}
            elif (isinstance(fv, str) or not codings and fixed[0].startswith('fixed')) and n['type'] == 'coded':
                n['values'] = ['Fixed: ' + shown]
                n['options'] = [shown]
                n.pop('more', None)
                n.pop('exs', None)
            else:
                n.setdefault('values', []).insert(0, 'Fixed: ' + shown)
            if n['type'] == 'coded' and (codings or isinstance(fv, str) or fixed[0].startswith('fixed')) and not own_set:
                # a value set offers a choice that a fixed code leaves no room for
                n.pop('vs', None)
            elif n.get('vs', {}).get('strength') in ('preferred', 'example') and not n['vs'].get('also'):
                # a suggested value set says nothing once the code is fixed
                n.pop('vs')
            # an example that carries the fixed code says nothing more, whatever its own wording; nor does the fixed canonical as written
            held = [concept_of(v) for v in (self.resolve([self.example], eid.split('.')[1:], eid.split('.')[0]) if self.example and codings else [])]
            agrees = bool(held) and all(x is not None and any(isinstance(c, dict) and any(c.get('code') == f.get('code') and c.get('system', f.get('system')) == f.get('system')
                                                                                          for f in codings) for c in x['coding']) for x in held)
            if n.get('ex') == shown or n.get('ex') and set(exs or [n['ex']]) <= {shown, fv if isinstance(fv, str) else shown} or n.get('ex') and agrees:
                for k in ('ex', 'exs', 'fx', 'exOpts'):
                    n.pop(k, None)
                # the example carries the fixed value: the form fills it in
                n['exfix'] = True
            said = [shown, fv if isinstance(fv, str) else None] + [c.get(k) for c in codings for k in ('code', 'display')] + [codes.get(c.get('code')) for c in codings]
            if eid not in self.descs and text_key(n['desc']) in {text_key(x) for x in said if isinstance(x, str)}:
                # a description that only names the fixed value
                n['desc'] = self.description(e, n['label'], said)
        src = [e] + ([self.by_id[eid + '.value']] if typ == 'quantity' and eid + '.value' in self.by_id else [])
        if [t.get('code') for t in e.get('type', [])] == ['Extension']:
            if eid + '.value[x]' in self.by_id:
                src += [self.by_id[eid + '.value[x]']] + [x for x in self.kids.get(eid + '.value[x]', []) if is_slice(x['id'])]
            else:
                xels = (self.ext_sd(e) or {}).get('snapshot', {}).get('element') or [{'id': ''}]
                vid = xels[0]['id'] + '.value[x]'
                src += [x for x in xels if x['id'] == vid or x['id'].startswith(vid + ':') and '.' not in x['id'][len(vid):]]
        lo, hi = ([v for x in src for k, v in x.items() if k.startswith(m)][:1] for m in ('minValue', 'maxValue'))
        if lo or hi:
            lo_s, hi_s = (fmt(x[0]) if x else '' for x in (lo, hi))
            n.setdefault('values', []).append(f'Range: {lo_s} to {hi_s}' if lo and hi else f'Minimum: {lo_s}' if lo else f'Maximum: {hi_s}')
            if typ in ('count', 'decimal'):
                n['range'] = [x[0] if x and isinstance(x[0], (int, float)) else None for x in (lo, hi)]
        if code in FIXED_PARTS:
            done = set()
            for part in FIXED_PARTS[code]:
                # a link's identifier type is its own part, named so as not to read as the resource type
                key = part.replace('.', '_') if part == 'identifier.type' else part.split('.')[0]
                if key in done or key in main or fixed and isinstance(fixed[1], dict) and key in fixed[1]:
                    continue
                fv = self.fixed_part(eid, part)
                if fv is None and isinstance(whole, dict):
                    fv = next(iter(dig(whole, part.split('.'))), None)
                if fv is None and self.child_fixed(f'{vid}.{part}'):
                    fv = {'coding': self.child_fixed(f'{vid}.{part}')}
                if fv is None:
                    fv = self.fixed_tree(eid, part)
                # a signature's type is a coding
                c = next(iter(fv.get('coding', [fv] if code == 'Signature' else [])), None) if isinstance(fv, dict) else None
                shown = (c.get('display') or self.b.display(c.get('system'), c.get('code')) or c.get('code')) if c else ((self.b.display(CODE_SYSTEMS[(code, part)], fv) or humanize(fv)) if (code, part) in CODE_SYSTEMS else fv) if isinstance(fv, str) else fmt(no_system(fv)) if isinstance(fv, (dict, int, float)) else None
                if shown and part == PART_BINDING.get(code) and 'vs' in n:
                    # the fixed part is the one the field's value set binds, e.g. Money.currency
                    n['values'] = [x for x in n.get('values', []) if not x.startswith(n['vs']['title']) and x.split(' (')[0] not in n.get('options', [])]
                    n['options'] = [shown]
                    n.pop('more', None)
                    # and its value set no choice; the value sets of other parts stay
                    rest = n.pop('vs').get('also', [])
                    if rest:
                        n['vs'] = dict(rest[0], **({'also': rest[1:]} if rest[1:] else {}))
                elif shown and 'vs' in n and humanize(key) in [v.get('on') for v in [n['vs']] + n['vs'].get('also', [])]:
                    # the value set of a part the profile fixes, e.g. an identifier's type, offers no choice
                    rest = [v for v in [n['vs']] + n['vs'].get('also', []) if v.get('on') != humanize(key)]
                    if n['vs'].get('on') == humanize(key):
                        n.pop('options', None)
                        n.pop('more', None)
                    n.pop('vs')
                    if rest:
                        n['vs'] = dict({k: v for k, v in rest[0].items() if k != 'also'}, **({'also': rest[1:]} if rest[1:] else {}))
                if shown and key == 'text' and 'Fixed: ' + shown in n.get('values', []):
                    # a fixed text that only repeats the fixed code's display
                    done.add(key)
                elif shown:
                    done.add(key)
                    n['values'] = [x for x in n.get('values', []) if not x.startswith(humanize(key) + ':')] + [f'{humanize(key)}: {shown}']
        if eid in self.cfg.get('values', {}):
            n['values'] = self.cfg['values'][eid] + n.get('values', [])
        if not n.get('values', True):
            n.pop('values')
        return n

    def rules(self):
        """Invariants the profile (or a profile it derives from) adds, as (element id, text) pairs."""
        core = self.b.sd_by_url('http://hl7.org/fhir/StructureDefinition/' + str(self.sd.get('type', ''))) or {}
        own = {c.get('key') for x in core.get('snapshot', {}).get('element', []) for c in x.get('constraint', [])}
        restated = self.b.release_keys(str(self.sd.get('type', '')))
        out, seen = [], set()
        for x in self.els:
            parts = x['id'].split('.')
            if len(parts) > 1 and parts[1].split(':')[0] in ROOT_TECH or any(
                    self.prohibited(self.by_id.get(pre) or {}) for i in range(2, len(parts) + 1)
                    for pre in {'.'.join(parts[:i]), re.sub(r':[^.]*$', '', '.'.join(parts[:i]))}) or any(
                    # a type slice of a choice that no longer allows its type, e.g. valueQuantity where value[x] is only integer
                    '[x]:' in seg and not {t.get('code') for t in (self.by_id.get('.'.join(parts[:i + 1])) or {}).get('type', [])}
                    & set(self.types(self.by_id.get('.'.join(parts[:i] + [seg.split(':')[0]])) or {})) for i, seg in enumerate(parts)):
                continue
            cons = list(x.get('constraint', []))
            if self.resource_types(self.types(x)):
                # a resource held inline, as a Bundle entry's, keeps only the rules a profile of this one's type adds, not those of the resource's own profile
                cons = [c for c in cons for src in [self.b.sd_by_url(str(c.get('source') or '').split('|')[0]) or {}]
                        if src.get('type') == self.sd.get('type') and src.get('derivation') == 'constraint']
            typed, dt_keys, profiled, prof_keys = self.datatype_rules(x)
            if [t.get('code') for t in x.get('type', [])] == ['Extension'] and x['type'][0].get('profile'):
                xels = (self.ext_sd(x) or {}).get('snapshot', {}).get('element') or [{'id': ''}]
                # a part the profile's snapshot also lists carries its own rules
                cons += [c for y in xels if y.get('max') != '0' and (y is xels[0] or x['id'] + y['id'][len(xels[0]['id']):] not in self.by_id)
                         for c in y.get('constraint', [])]
            for c in cons:
                src = str(c.get('source') or '').split('|')[0]
                base = self.b.sd_by_url(src) if src else None
                if (c.get('key') in own or c.get('key') in ('ele-1', 'ext-1') or (c.get('key'), ' '.join(str(c.get('expression') or '').split()), c.get('severity')) in restated
                        or src in typed or c.get('key') in dt_keys
                        or re.sub(r':[^.]*', '', x['id']) != x['id'] and c.get('key') in {k.get('key') for k in (self.by_id.get(re.sub(r':[^.]*', '', x['id'])) or {}).get('constraint', [])}
                        or (c.get('key'), ' '.join(str(c.get('expression') or '').split())) in self.b.core_keys() or (x['id'], c.get('key')) in seen
                        or not isinstance(c.get('human'), str)
                        or src.startswith('http://hl7.org/fhir/StructureDefinition/') and (base or {}).get('kind') != 'resource'
                        and (not base or c.get('key') in {k.get('key') for y in base.get('snapshot', {}).get('element', []) for k in y.get('constraint', [])})):
                    continue
                # a datatype profile's rule, e.g. a national Address profile's: kept unless it is about a part this field prohibits
                typerule = c in x.get('constraint', []) and (src in profiled or c.get('key') in prof_keys or (base or {}).get('kind') in (
                    'complex-type', 'primitive-type') and base.get('type') != 'Extension')
                if typerule and self.inapplicable(x, c) or self.untyped(x, c):
                    continue
                seen.add((x['id'], c.get('key')))
                out.append((x['id'], ' '.join(re.sub(r'`([^`]+)`', r'\1', c['human']).split()) + (' (recommended)' if c.get('severity') == 'warning' else ''),
                            (x['id'].rpartition(':')[0], c.get('key')) if typerule and ':' in x['id'].rpartition('.')[2] else None))
        # the same datatype profile rule on several slices of a field is shown once, on the field
        many = {}
        for _, t, g in out:
            if g:
                many[(g, t)] = many.get((g, t), 0) + 1
        done = set()
        rules = []
        for eid, text, g in out:
            if g and many[(g, text)] > 1:
                if (g, text) not in done:
                    done.add((g, text))
                    rules.append((g[0], text))
            else:
                rules.append((eid, text))
        return rules

    def inapplicable(self, e, c):
        """Whether a datatype profile's rule is about an extension or part the element prohibits, e.g. a house number rule on a post box address."""
        expr = str(c.get('expression') or '')
        under = [x for x in self.els if x['id'].startswith(e['id'] + '.')]
        for url in re.findall(r"'(https?://[^']+)'", expr):
            exts = [x for x in under if any(url in [p.split('|')[0] for p in t.get('profile', [])] for t in x.get('type', []))]
            if exts and all(x.get('max') == '0' for x in exts):
                return True
        return any(k.get('max') == '0' and ':' not in k['id'].rpartition('.')[2] and k['id'].rpartition('.')[2] not in ('id', 'extension', 'modifierExtension')
                   and re.search(r'\b' + re.escape(k['id'].rpartition('.')[2].replace('[x]', '')) + r'\b', expr) for k in self.kids.get(e['id'], []))

    def untyped(self, e, c):
        """Whether a rule is only about a choice's value of types the choice no longer allows, e.g. a UCUM rule on value.ofType(Quantity)
        where value[x] is only a CodeableConcept: every path in it is a type test, X.ofType(T), X.as(T) or (X as T), and no type the
        choice allows is or derives from a tested one."""
        expr = re.sub(r"'(?:[^'\\]|\\.)*'", "''", str(c.get('expression') or ''))
        test = re.compile(r'(?<![\w.$])(\w+)\.(?:ofType|as)\((\w+)\)((?:\.\w+(?:\([^()]*\))?)*)|\(\s*(\w+)\s+as\s+(\w+)\s*\)((?:\.\w+(?:\([^()]*\))?)*)')
        tests = list(test.finditer(expr))
        if not tests or set(re.findall(r'[A-Za-z_$][\w$]*', test.sub(' ', expr))) - {'or', 'and', 'xor', 'implies', 'not', 'true', 'false'}:
            return False
        for m in tests:
            name, typ = (m.group(1), m.group(2)) if m.group(1) else (m.group(4), m.group(5))
            choice = self.by_id.get(e['id'] + '.' + name + '[x]') or (e if re.sub(r':[^.]*$', '', e['id']).rpartition('.')[2] == name + '[x]' else None)
            allowed = self.types(choice) if choice else []
            if not allowed:
                return False
            for t in allowed:
                url = 'http://hl7.org/fhir/StructureDefinition/' + t
                while url:
                    if url.rpartition('/')[2] == typ:
                        return False
                    url = str((self.b.sd_by_url(url) or {}).get('baseDefinition') or '').split('|')[0]
        return True

    def datatype_rules(self, e):
        """The core datatypes and the datatype profiles of an element, each with the keys of the invariants they define on themselves:
        (core urls, core keys, profile urls, profile keys). Core rules such as ref-1 on a Reference every use of the type carries."""
        urls, keys, purls, pkeys = set(), set(), set(), set()
        todo = [u.split('|')[0] for t in e.get('type', []) if t.get('code') != 'Extension'
                for u in ['http://hl7.org/fhir/StructureDefinition/' + str(t.get('code'))] + t.get('profile', [])]
        while todo:
            url = todo.pop()
            if url in urls or url in purls:
                continue
            core = url.startswith('http://hl7.org/fhir/StructureDefinition/')
            (urls if core else purls).add(url)
            sd = self.b.sd_by_url(url) or {}
            if sd.get('kind') in ('complex-type', 'primitive-type'):
                (keys if core else pkeys).update(c.get('key') for c in ((sd.get('snapshot') or sd.get('differential') or {}).get('element') or [{}])[0].get('constraint', []))
                if sd.get('baseDefinition'):
                    todo.append(sd['baseDefinition'].split('|')[0])
        return urls, keys, purls, pkeys - keys

    def child_fixed(self, eid, optional=False):
        """Codings fixed on an element's parts: coding.code, or the required coding slices of a CodeableConcept."""
        out = []
        for cid in [eid + '.coding'] + [c['id'] for c in self.kids.get(eid + '.coding', []) if is_slice(c['id'])]:
            ce = self.by_id.get(cid)
            if not ce or ce.get('max') == '0' or (cid != eid + '.coding' and (ce.get('min', 0) < 1) != optional) or optional and cid == eid + '.coding':
                continue
            fv = fixed_value(ce)
            code = fv.get('code') if isinstance(fv, dict) else fixed_value(self.by_id.get(cid + '.code'))
            if isinstance(code, str):
                system = fv.get('system') if isinstance(fv, dict) else fixed_value(self.by_id.get(cid + '.system'))
                display = (fv.get('display') if isinstance(fv, dict) else None) or fixed_value(self.by_id.get(cid + '.display'))
                out.append({'system': system, 'code': code, **({'display': display} if isinstance(display, str) and display else {})})
        return out

    def slice_short(self, eid, code):
        """The short of the coding slice that fixes a code, as the code's name when nothing else gives one; not a short that only
        repeats the coding's own, the slice name or the code."""
        for base in (eid, eid + '.concept'):
            plain = (self.by_id.get(base + '.coding') or {}).get('short')
            for ce in self.kids.get(base + '.coding', []):
                if not is_slice(ce['id']) or ce.get('max') == '0':
                    continue
                fv = fixed_value(ce)
                if (fv.get('code') if isinstance(fv, dict) else fixed_value(self.by_id.get(ce['id'] + '.code'))) != code:
                    continue
                short = ce.get('short')
                if isinstance(short, str) and short.strip() and short not in (plain, code, ce.get('sliceName'), 'Code defined by a terminology system'):
                    return short.strip()
        return None

    def type_profiles(self, e):
        """Datatype profiles the element's type names, e.g. an Identifier profile; core ones such as SimpleQuantity add nothing."""
        types = self.types(e)
        if len(types) != 1 or types[0] == 'Extension' or types[0] not in TYPE_MAP:
            return []
        return list(dict.fromkeys(p.split('|')[0] for t in e.get('type', []) for p in t.get('profile', [])
                                  if not p.startswith('http://hl7.org/fhir/StructureDefinition/')))

    def named_profiles(self, e):
        """Datatype profiles worth naming on the field: a choice of several, or one that fixes a part, such as an identifier system."""
        profs = self.type_profiles(e) if self.types(e) != ['Reference'] else []
        if len(profs) == 1 and not any(fixed_value(x) is not None and not x['id'].endswith('.url')
                                       for x in (self.b.sd_by_url(profs[0]) or {}).get('snapshot', {}).get('element', [])[1:]):
            return []
        return profs

    def frames(self, eid):
        """Where a field drawn as one has its parts constrained, as (elements by id, element id) pairs: the element, the choice
        element of a type slice, an extension's value, and the datatype profile of the element's type."""
        if eid in self._frames:
            return self._frames[eid]
        e = self.by_id.get(eid) or {}
        out = []
        if [t.get('code') for t in e.get('type', [])] == ['Extension']:
            vid = eid + '.value[x]'
            if vid in self.by_id:
                out = [(self.by_id, x) for x in [vid] + [k['id'] for k in self.kids.get(vid, []) if is_slice(k['id']) and k.get('max') != '0']]
            els = (self.ext_sd(e) or {}).get('snapshot', {}).get('element') or []
            if els:
                xb = {x['id']: x for x in els}
                vid = els[0]['id'] + '.value[x]'
                out += [(xb, x) for x in xb if (x == vid or x.startswith(vid + ':') and '.' not in x[len(vid):]) and xb[x].get('max') != '0']
        else:
            out = [(self.by_id, eid)]
            head, _, last = eid.rpartition('.')
            if ':' in last and last.split(':')[0].endswith('[x]'):
                out.append((self.by_id, f"{head}.{last.split(':')[0]}"))
            profs = self.type_profiles(e)
            els = (self.b.sd_by_url(profs[0]) or {}).get('snapshot', {}).get('element') if len(profs) == 1 else None
            if els:
                out.append(({x['id']: x for x in els}, els[0]['id']))
        self._frames[eid] = out
        return out

    def fixed_parts(self, eid, rel=''):
        """Values the profile fixes for a part of a field drawn as one (rel such as 'system' or 'identifier.system')."""
        return next((v for els, b in self.frames(eid) for v in [part_values(els, b, rel)] if v), [])

    def fixed_part(self, eid, rel=''):
        return next(iter(self.fixed_parts(eid, rel)), None)

    def fixed_tree(self, eid, rel):
        """A part's fixed value, put together from the values fixed on its own parts when it has none as a whole."""
        v = self.fixed_part(eid, rel)
        if v is not None:
            return v
        out = {}
        for els, b in self.frames(eid):
            pre = f'{b}.{rel}.'
            for k in els:
                sub = k[len(pre):]
                if k.startswith(pre) and sub not in out and '.' not in sub and ':' not in sub and sub not in ('id', 'extension') and els[k].get('max') != '0':
                    x = self.fixed_tree(eid, f'{rel}.{sub}')
                    if x is not None:
                        out[sub] = x if (els[k].get('base') or els[k]).get('max') == '1' or isinstance(x, list) else [x]
        return out or None

    def inherited(self, eid):
        """A value that a pattern on an enclosing element fixes for this one, e.g. the use in a HumanName slice's pattern."""
        segs, cur = [], eid
        while True:
            par = parent_id(cur)
            if not par or par == self.els[0]['id']:
                return None
            if not is_slice(cur):
                name = cur.rpartition('.')[2]
                if name.endswith('[x]'):
                    return None
                segs.insert(0, name)
            fv = fixed_value(self.by_id.get(par))
            if isinstance(fv, dict):
                v = fv
                for s in segs:
                    v = v.get(s) if isinstance(v, dict) else None
                if v is not None:
                    return v
            cur = par

    def fixed_systems(self, e):
        """The code or identifier systems the profile fixes for a field drawn as one, e.g. on Reference.identifier.system."""
        eid = e['id']
        types = self.types(e)
        if types == ['Extension']:
            types = self.extension_info(e)[0]
        code = types[0] if len(types) == 1 else None
        if code in ('CodeableConcept', 'CodeableReference'):
            rel = 'concept.coding' if code == 'CodeableReference' else 'coding'
            out = list(self.fixed_parts(eid, rel + '.system'))
            for els, b in self.frames(eid):
                pre = f'{b}.{rel}:'
                for k, x in els.items():
                    if k.startswith(pre) and '.' not in k[len(pre):] and x.get('max') != '0':
                        out += part_values(els, k, 'system')
        else:
            rel = 'identifier.system' if code == 'Reference' else 'system'
            out = list(self.fixed_parts(eid, rel))
            profs = self.type_profiles(e)
            if not out and len(profs) > 1:
                for p in profs:
                    els = (self.b.sd_by_url(p) or {}).get('snapshot', {}).get('element') or []
                    out += part_values({x['id']: x for x in els}, els[0]['id'], rel) if els else []
        return [x for x in dict.fromkeys(out) if isinstance(x, str)]

    def part_binding(self, eid, typ):
        """A binding the profile puts on a part of a datatype shown as one field, e.g. Identifier.type."""
        base = self.b.sd_by_url('http://hl7.org/fhir/StructureDefinition/' + typ)
        # without the base datatype, only the IG's own value sets are known not to be the default binding
        base_vs = {x['path']: (x.get('binding') or {}).get('valueSet', '').split('|')[0]
                   for x in base.get('snapshot', {}).get('element', [])} if base else None
        out = []
        for c in self.kids.get(eid, []):
            name = c['path'].rpartition('.')[2]
            for x in [c, self.by_id.get(c['id'] + '.coding', {})] + [k for k in self.kids.get(c['id'], []) if is_slice(k['id']) and k.get('min', 0) >= 1]:
                vs = (x.get('binding') or {}).get('valueSet')
                if (vs and name in PART_ORDER and x.get('max') != '0'
                        and (vs.split('|')[0] != base_vs.get(f'{typ}.{name}') if base_vs is not None else vs.split('|')[0] in self.b.local_vs)
                        and name not in [o[1] for o in out]):
                    out.append((x['binding'], name))
        return sorted(out, key=lambda o: PART_ORDER.index(o[1]))

    @staticmethod
    def ext_value(els, base):
        """Types, binding and reference targets of an extension's value; None if it has no value (a complex extension)."""
        vx = next((x for x in els if x['id'] == base + '.value[x]'), None)
        if vx is None:  # STU3 snapshots may name the typed value, e.g. valueCoding
            vx = next((x for x in els if re.fullmatch(re.escape(base) + r'\.value[A-Z]\w*', x['id']) and x.get('type')), None)
        if vx is None or vx.get('max') == '0':
            return None
        slices = [x for x in els if x['id'].startswith(base + '.value[x]:') and '.' not in x['id'][len(base) + 9:] and x.get('type')]
        parts = [x for x in slices if x.get('max') != '0']
        if len(vx.get('type', [])) > 10 and not parts and any(
                x['id'].startswith(base + '.extension:') and '.' not in x['id'][len(base) + 11:] and x.get('max') != '0' for x in els):
            # a value left open beside sub-extensions, as a cross-version extension's is: the parts carry the value
            return None
        barred = {x['type'][0]['code'] for x in slices if x.get('max') == '0'}
        # an unconstrained value[x] lists every datatype; its type slices then say which ones are used
        used = [vx] if vx.get('type') and (len(vx['type']) <= 10 or not parts) else parts
        types = [t for t in dict.fromkeys(t['code'] for x in used for t in x.get('type', [])) if t not in barred]
        if not types and vx.get('type'):
            return None
        within = {x['id'] + s for x in [vx] + parts for s in ('.coding', '.coding.code', '.code')}
        part = next((x for x in parts if x.get('binding')), None)
        binding = (vx.get('binding') or (dict(part['binding'], forType=part['type'][0]['code']) if part else None)
                   or next((x['binding'] for x in els if x['id'] in within and x.get('binding')), {}))
        # coding slices that bind their own codings, the mandatory ones first, when the value as a whole has no binding
        coded = sorted((x for x in els if x['id'].startswith(vx['id'] + '.coding:') and '.' not in x['id'][len(vx['id']) + 8:] and x.get('max') != '0'),
                       key=lambda x: x.get('min', 0) < 1)
        bound = [(x, b) for x in coded for b in [x.get('binding') or next((y['binding'] for y in els if y['id'] == x['id'] + '.code' and y.get('binding')), {})]
                 if b.get('valueSet')]
        if not binding.get('valueSet') and bound:
            binding = dict(bound[0][1], codingSlices=bound)
        by_type = {x['type'][0]['code']: x for x in parts if len(x.get('type', [])) == 1}
        targets = [p for x in used for t in x.get('type', []) if t['code'] not in barred
                   for p in (by_type.get(t['code'], {}).get('type', [t])[0] if used is not parts else t).get('targetProfile', [])]
        return types, binding, targets

    def ext_sd(self, e):
        return self.b.sd_by_url((e.get('type', [{}])[0].get('profile') or [''])[0])

    def extension_info(self, e):
        eid = e['id']
        info = self.ext_value(self.els, eid)
        info = info if info and info[0] else None
        ext = None if info else self.ext_sd(e)
        els = (ext or {}).get('snapshot', {}).get('element')
        if els and not info:
            info = self.ext_value(els, els[0]['id'])
        if not info and not els:
            # an extension whose definition is not loaded takes its type from the example
            url = (e.get('type', [{}])[0].get('profile') or [''])[0]
            if url and url not in self.b.missing:
                self.b.missing.add(url)
                print(f"warning: {self.pid}: extension {url} not found; add the package that defines it", file=sys.stderr)
            seen = self.example_type(eid)
            if seen:
                return [seen], {}, []
        return info or (['string'], {}, [])

    def complex_extension(self, e):
        """Sub-extension nodes of an extension that has parts instead of a value."""
        ext = self.ext_sd(e)
        els = (ext or {}).get('snapshot', {}).get('element')
        if not els or ext.get('url') in self.ext_stack:
            return None
        root = els[0]['id']
        if self.ext_value(els, root) is not None:
            return None
        merged = [dict(self.by_id[e['id'] + x['id'][len(root):]], id=x['id'], path=x['path'])
                  if e['id'] + x['id'][len(root):] in self.by_id else x for x in els]
        # parts the profile constrains below what the extension definition lists, e.g. a sub-extension's value[x].coding.code
        known = {x['id'] for x in els}
        merged += [dict(x, id=root + x['id'][len(e['id']):], path=els[0]['path'] + x['path'][len(e['path']):]) for x in self.els
                   if x['id'].startswith(e['id'] + '.') and root + x['id'][len(e['id']):] not in known]
        sub = Profile(self.b, ext['id'], {}, sd=dict(ext, snapshot={'element': merged}))
        sub.ext_stack = self.ext_stack + (ext.get('url'),)
        sub.everything = self.everything
        objs = self.resolve([self.example], e['id'].split('.')[1:], e['id'].split('.')[0]) if self.example else []
        sub.example = {'extension': [x for o in objs if isinstance(o, dict) for x in o.get('extension', [])],
                       'contained': self.example.get('contained', []), 'language': self.example.get('language')} if objs else None
        if sub.example:
            self.b.copies[id(sub.example)] = self.example
        out = []
        for c in sub.children(root):
            if not is_slice(c['id']) or c.get('max') == '0' or is_type_marker(sub.by_id, c['id']):
                continue
            n = sub.node(c['id'])
            walk(n, lambda x: x.update(path=e['id'] + x['path'][len(root):]) if x.get('path') else None)
            out.append(n)
        self.b.copies.pop(id(sub.example), None)
        return out

    def add_binding(self, n, binding, on=None, system=None):
        url, _, version = binding['valueSet'].partition('|')
        vs = self.b.expansions.get(url) or self.b.package_expansion(binding['valueSet'] if binding['valueSet'] in self.b.packages() else url)
        strength = binding.get('strength', '')
        title = tidy_title((vs or {}).get('title') or (vs or {}).get('name') or self.b.implicit_title(url) or vs_name(url, binding))
        n['vs'] = {'title': title, 'strength': strength, 'url': url}
        if url in self.b.local_vs:
            n['vs']['page'] = f"ValueSet-{self.b.local_vs[url]}.html"
        elif self.b.web_page(url, version) or re.match(r'https?://', url):
            n['vs']['href'] = self.b.web_page(url, version) or url
        # an additional binding to the main value set says nothing more, unless it comes with a condition or a note
        also = [x for a in additional_bindings(binding) if a.get('valueSet') for x in [self.additional_binding(a)]
                if a['valueSet'].partition('|')[0] != url or x.get('when') or x.get('note')]
        if also:
            n['vs']['also'] = also
        # a part's name, or a coding slice's label
        on_text = humanize(on) if on in PART_ORDER else on
        if on:
            n['vs']['on'] = on_text
        contains = [dict(c, display=(LANG != DEFAULT_LANG and designated(c)) or (self.b.display(c.get('system'), c['code']) if c.get('display') is None or self.b.display(c.get('system'), c['code'])
                                     and self.b.has_lang(c.get('system'), c['code']) else c['display'])) if 'code' in c else c
                    for c in flatten_contains((vs or {}).get('expansion', {}).get('contains', []))]
        total = (vs or {}).get('expansion', {}).get('total') or len(contains)
        trunc = truncated(vs)
        if not trunc:
            total -= sum(1 for c in contains if unusable(c))
        if system and any(c.get('system') != system for c in contains if 'code' in c):
            contains = [c for c in contains if c.get('system') == system]
            total = sum(1 for c in contains if not unusable(c))
            self.b.display(system, '')
        elif trunc and total <= len(contains):
            total = sum(1 for c in contains if not unusable(c))
        complete = system and self.b.cache.get(('complete', system)) == total
        dropped = sum(1 for c in contains if unusable(c))
        upto = trunc and dropped and not complete and total > len(contains)
        if upto:
            total -= dropped
        count = (f'up to {total}' if upto else (f'{total}+' if total else '') if trunc and total <= len(contains) and not complete
                 else total)
        # an example value set's codes are suggestions, not allowed values
        listable = isinstance(count, int) and total <= MAX_VALUES and strength != 'example'
        n['vs']['total'] = count
        usable = [c for c in contains if not unusable(c)]
        shown = [c.get('display') or c['code'] for c in usable]
        same = {}
        for i, x in enumerate(shown):
            same.setdefault(x.casefold(), []).append(i)
        names = {}
        labels = {}
        for group in same.values():
            cs = [usable[i] for i in group]
            if len(group) < 2 or len({(c.get('system'), c['code']) for c in cs}) < 2:
                continue
            # options that read the same are told apart by their code, or their code system when the codes match too;
            # codes that mean nothing to a reader, as UUIDs, by their parent concepts when those differ
            ups = [self.b.display(c.get('system'), up) if up else None for c in cs for up in [self.b.parent_code(c.get('system'), c['code'])]]
            ups = ups if all(OPAQUE_CODE.fullmatch(c['code']) for c in cs) and all(ups) and len(set(ups)) == len(ups) else None
            tags = []
            for k, (i, c) in enumerate(zip(group, cs)):
                if shown[i] == c['code'] or len({d['code'] for d in cs}) < len(cs):
                    sy = str(c.get('system') or '')
                    if sy not in names:
                        name = SYSTEM_NAMES.get(sy) or self.b.system_title(sy) if sy else ''
                        names[sy] = name.rstrip('/').rpartition('/')[2] if re.match(r'(https?|urn):', name) else name
                    tags.append(names[sy])
                else:
                    tags.append(ups[k] if ups else c['code'])
            if len(set(tags)) < 2:
                continue  # codes that differ only by case already read apart
            for i, c, tag in zip(group, cs, tags):
                if tag:
                    shown[i] = f"{shown[i]} ({tag})"
                    labels[(c.get('system'), c['code'])] = shown[i]
        vals = n.setdefault('values', [])
        if on == 'system' and all(re.match(r'(https?|urn):', c['code']) for c in contains if 'code' in c):
            pass  # identifier or code system URIs mean nothing to a reader; the value set link says where they come from
        elif on and shown and listable:
            vals.append(f"{on_text}: {', '.join(shown)}")
        elif shown and listable:
            scores = [c.get('ordinal') if 'ordinal' in c else ordinal(c) for c in contains if not unusable(c)]
            vals.extend(f"{x} ({o:g})" if o is not None else x for x, o in zip(shown, scores))
            if any(o is not None for o in scores):
                n['scores'] = {x: o for x, o in zip(shown, scores) if o is not None}
        if not vals:
            # the binding line names the value set and its size
            n.pop('values')
        if shown:
            n['options'] = shown[:MAX_OPTIONS]
            if total > len(n['options']):
                n['more'] = total - len(n['options'])
            if len(shown) > MAX_OPTIONS:
                n['vs']['codes'] = code_list(url, shown)
        codes = {}
        for c in contains:
            if 'code' in c:
                codes.setdefault(c['code'], set()).add(labels.get((c.get('system'), c['code']), c.get('display')))
        # a code two systems of the value set share, with different displays, is left to the example's own system
        return {k: next(iter(v)) for k, v in codes.items() if len(v) == 1}

    def additional_binding(self, a):
        """An R5 binding.additional entry: its value set, purpose and the condition (usage) under which it applies."""
        url, _, version = a['valueSet'].partition('|')
        vs = self.b.expansions.get(url) or self.b.package_expansion(a['valueSet'] if a['valueSet'] in self.b.packages() else url) or {}
        implicit = implicit_system(url)
        title = tidy_title(vs.get('title') or vs.get('name') or self.b.implicit_title(url) or vs_name(url, a))
        out = {'title': title, 'strength': a.get('purpose', '')}
        note = a.get('shortDoco') or (a.get('documentation') if len(a.get('documentation') or '') <= 120 else '')
        if note:
            out['note'] = note
        if url in self.b.local_vs:
            out['page'] = f"ValueSet-{self.b.local_vs[url]}.html"
        elif self.b.web_page(url, version) or (implicit and self.b.web_page(implicit)) or re.match(r'https?://', url):
            out['href'] = self.b.web_page(url, version) or (implicit and self.b.web_page(implicit)) or url
        when = []
        for u in a.get('usage', []):
            path = (u.get('code') or {}).get('code', '')
            el = next((x for x in self.els if x['id'] == path), None)
            label = self.labels.get(path) or (el and label_like(el.get('label')) and el['label'].strip()) or humanize(path.rpartition('.')[2] or path)
            value = choice(u, 'value')
            codes = {c['code']: c.get('display') or self.b.display(c.get('system'), c['code']) or c['code'] for c in all_codings(value) if 'code' in c}
            when.append(f"{label} is {fmt(value, codes)}")
        if when:
            out['when'] = ' or '.join(when)
        return out

    # ---------- example values ----------
    def example_value(self, eid, codes=None, systems=()):
        return listing(self.example_values(eid, codes, systems)) or None

    def example_values(self, eid, codes=None, systems=(), first=False, opts=None):
        """The example's values at eid, as written. With an opts dict, a coded value whose code the form lists
        under another name maps to that name there, so the form selects the listed option."""
        if not self.example:
            return []
        owners = []
        vals = self.resolve([self.example], eid.split('.')[1:], eid.split('.')[0], first, owners)
        head, _, key = eid.rpartition('.')
        if vals and all(isinstance(v, str) for v in vals) and head and ':' not in key and not key.endswith('[x]'):
            parents = self.resolve([self.example], head.split('.')[1:], head.split('.')[0], first) if '.' in head else [self.example]
            if len(parents) == len(vals) and all(isinstance(x, dict) and isinstance(x.get(key), str) for x in parents):
                vals = [lang_text(x, key) for x in parents]
        given = codes or {}
        codes = dict(given)

        def listed(c):
            # the name the value set lists a coding under, when the coding is from that value set
            if not isinstance(c, dict) or systems and c.get('system') and c['system'] not in systems:
                return None
            d = given.get(c.get('code'))
            # a listed code without a display is listed as the code itself
            return d if isinstance(d, str) else c['code'] if c.get('code') in given and d is None else None
        for v in vals:
            for c in codings_in(v):
                # the value set's display, as the form lists it, outranks the example's own, but not that of a code of the same name
                # from another system (NHI department 15 is not service type 15, Aromatherapy)
                if given.get(c['code']) and not (systems and c.get('system') and c['system'] not in systems
                                                 and any(self.b.display(s, c['code']) == given[c['code']] for s in systems)):
                    continue
                if own_display(c, self.example.get('language')):
                    codes[c['code']] = own_display(c, self.example.get('language'))
                elif not codes.get(c['code']):
                    d = self.b.display(c.get('system'), c['code'])
                    if d:
                        codes[c['code']] = d
            for a in addresses(v):
                for k in ('city', 'district', 'state', 'country'):
                    vs = next(((x.get('binding') or {}).get('valueSet') for x in self.els if x['id'].startswith(eid)
                               and x['id'].endswith('.' + k) and (x.get('binding') or {}).get('valueSet')), None) or self.b.address_vs(k)
                    if isinstance(a.get(k), str) and vs and not codes.get(a[k]):
                        d = next(filter(None, (self.b.display(sys_, a[k]) for sys_ in self.b.vs_systems(vs.split('|')[0]))), None)
                        if d:
                            codes[a[k]] = d
            if isinstance(v, dict) and isinstance(v.get('type'), str) and 'amount' in v and not codes.get(v['type']):
                codes[v['type']] = self.b.display('http://hl7.org/fhir/price-component-type', v['type'])
            if isinstance(v, dict) and 'url' in v:
                v = next((v[k] for k in v if k.startswith('value')), v)
            if isinstance(v, str) and not codes.get(v):
                d = next(filter(None, (self.b.display(sys_, v) for sys_ in systems)), None)
                if d:
                    codes[v] = d
        out, keys = [], set()
        types = self.types(self.by_id.get(eid) or {})
        literal = eid.rpartition('.')[2] == 'url' or bool(types) and set(types) <= {'uri', 'url'}
        # an identifier's value is the data itself, even when it reads like a link
        ident = 'Identifier' in types or 'Identifier' in self.types(self.by_id.get(eid.rpartition('.')[0]) or {})
        for v, owner in zip(vals, owners):
            # an extension holding an identifier gives its value as is, like an identifier element (urn:uuid:...)
            held_ident = isinstance(v, dict) and 'url' in v and isinstance(v.get('valueIdentifier'), dict)
            if isinstance(v, dict) and 'url' in v and (isinstance(choice(v, 'value'), str) or isinstance(v.get('valueReference'), dict) or held_ident):
                v = choice(v, 'value')
            if isinstance(v, str) and 'markdown' in types:
                # markdown as the plain text it stands for
                v = ' '.join(plain(v).split())
            res = v if isinstance(v, dict) and isinstance(v.get('resourceType'), str) else (
                v.get('resource') if isinstance(v, dict) and isinstance(v.get('resource'), dict) and isinstance(v['resource'].get('resourceType'), str) else None)
            if res is not None:
                # a contained resource reads its #refs and language from the container; a Bundle entry stands alone
                inside = res is v and any(c is res or c == res for c in as_list((self.example or {}).get('contained')))
                s = self.b.summarize(res, self.example if inside else None) or humanize(res['resourceType'])
            elif isinstance(v, str) and (types == ['base64Binary'] or len(v) >= 100 and re.fullmatch(r'[A-Za-z0-9+/]+={0,2}', v)):
                s = f'{data_size(len(v) * 3 // 4)} of data'
            elif isinstance(v, str) and literal:
                s = v
            elif eid.rpartition('.')[2] != 'url' and self.b.canonical(v):
                s = self.b.describe(self.b.canonical(v))
            elif isinstance(v, str) and re.fullmatch(r'https?://\S+/[A-Z][A-Za-z]+/[A-Za-z0-9.-]{1,64}', v) and self.b.find_instance(v, self.example) is not None:
                # a link written as the record's address (an R4 canonical to an ObservationDefinition without a url)
                s = self.b.describe(v, self.example)
            elif isinstance(v, dict) and isinstance(v.get('reference'), str) and 'expression' not in v and (not v.get('display') or v['display'] in (
                    v['reference'].rpartition('/')[2], (self.b.find_instance(v['reference'], self.example) or {}).get('id'))):
                # a display that only repeats the record's id says nothing about it
                s = self.b.describe(v['reference'], self.example) or self.target_kind(eid, v)
            elif isinstance(v, dict) and isinstance(v.get('reference'), dict) and not v['reference'].get('display') and 'reference' in v['reference']:
                s = self.b.describe(v['reference']['reference'], self.example) or self.target_kind(eid, v['reference'])
                if v.get('concept'):
                    s = f"{fmt(v['concept'], codes)} ({s})" if s else fmt(v['concept'], codes)
            elif isinstance(v, dict) and isinstance(v.get('identifier'), dict) and not v.get('reference') and not v.get('display'):
                # a reference by identifier: the record in the guide that has it, else what kind of record with which identifier
                found = self.b.find_identified(v['identifier'], v.get('type'), self.example)
                s = (self.b.summarize(found) if found else None) or f"{self.target_kind(eid, v)} {fmt(v['identifier'], codes)}".strip()
            elif ident or held_ident:
                s = fmt(v, codes)
            else:
                # references inside a value, but not the ones a search query names (author=Practitioner/1)
                s = re.sub(r'(?<![\w/.:#=?&-])(?:(?:[A-Z][A-Za-z]+/|#)[A-Za-z0-9.-]{1,64}(?:/_history/[A-Za-z0-9.-]{1,64})?|urn:uuid:[0-9a-fA-F-]{36})(?![\w/.-])',
                           lambda m: self.b.describe(m.group(0), self.example) or ('' if m.group(0).startswith(('#', 'urn:')) else m.group(0)), fmt(v, codes))
                # a reference that resolved to nothing leaves no empty item behind
                s = re.sub(r'^(?:, )+|(?:, )+$', '', re.sub(r', (?:, )+', ', ', s))
            s = clip(s)
            # different records that read the same stay apart, as a form holds one link for each; so do links to one record that read differently,
            # and the values of different repetitions of what holds them, so they line up with their siblings' values (ingredient and strength)
            ref = (v.get('reference') if isinstance(v.get('reference'), str) else (v.get('reference') or {}).get('reference')) if isinstance(v, dict) else None
            key = (('record', id(res)) if res is not None else ('ref', ref) if isinstance(ref, str) else ('in', id(owner)), s)
            if s and key not in keys:
                keys.add(key)
                out.append(s)
            opt = concept_of(v) and next(filter(None, map(listed, concept_of(v)['coding'])), None)
            if s and opts is not None and opt and opt != s:
                opts[s] = opt
        return out

    def target_kind(self, eid, ref):
        """The resource type a reference points to, in plain words: its own type, else the element's only target type."""
        t = ref.get('type') if isinstance(ref.get('type'), str) else None
        if not t:
            kinds = {(self.b.sd_by_url(u) or {}).get('type') or u.split('|')[0] for x in (self.by_id.get(eid) or {}).get('type', [])
                     for u in x.get('targetProfile', [])}
            t = kinds.pop() if len(kinds) == 1 else None
        t = t and t.rstrip('/').rpartition('/')[2]
        return humanize(t) if t and t != 'Resource' else ''

    def prune_fx(self, n, shown=frozenset()):
        """Keep a leaf's first-repetition form values only when each repeating parent shows as a group above it."""
        if n.get('children'):
            for c in n['children']:
                self.prune_fx(c, shown | {n.get('path')})
        elif 'fx' in n:
            parts = n['path'].split('.')
            if any(a not in shown and (self.by_id.get(a) or {}).get('max', '1') not in ('0', '1')
                   for a in ('.'.join(parts[:i]) for i in range(2, len(parts)))):
                n.pop('fx')

    def resolve(self, objs, segs, prefix, first=False, owners=None):
        """The values at segs below objs; with an owners list, also the object each value sits in."""
        for i, seg in enumerate(segs):
            if first:
                objs = objs[:1]
            name, _, slc = seg.partition(':')
            ext_next = i + 1 < len(segs) and segs[i + 1].split(':')[0] in ('extension', 'modifierExtension')
            prefix = f'{prefix}.{seg}'
            nxt, held = [], []
            for o in objs:
                if not isinstance(o, dict):
                    continue
                if name.endswith('[x]'):
                    stem = name[:-3]
                    keys = [k for k in o if k.startswith(stem) and k[len(stem):][:1].isupper()]
                    if slc:
                        keys = [k for k in keys if k == slc]
                    vals = [o[k] for k in keys]
                else:
                    v = o.get(name)
                    if ext_next and '_' + name in o and not isinstance(v, dict) and not (isinstance(v, list) and v and isinstance(v[0], dict)):
                        v = o['_' + name]
                    vals = v if isinstance(v, list) else ([v] if v is not None else [])
                if slc and not name.endswith('[x]'):
                    matched = [v for v in vals if self.matches(v, prefix)]
                    disc = (self.by_id.get(parent_id(prefix)) or {}).get('slicing', {}).get('discriminator', [])
                    if not matched and vals and disc and all(d.get('path', '').startswith('extension') for d in disc) and not any(
                            isinstance(x, dict) for x in vals) and not any(self.matches(x, k['id']) for x in vals for k in self.kids.get(parent_id(prefix), []) if is_slice(k['id'])):
                        # plain values without the extensions that tell the slices apart (first and middle given names): the slices take them in order
                        order = [k['id'] for k in self.kids.get(parent_id(prefix), []) if is_slice(k['id'])]
                        at = order.index(prefix) if prefix in order else -1
                        matched = [vals[at]] if 0 <= at < len(vals) else []
                    vals = matched
                elif i + 1 < len(segs) and name not in ('extension', 'modifierExtension') and vals:
                    # the parts of a sliced element's own entry show the repetitions no shown slice holds and shows this part of
                    shown = [k['id'] for k in self.kids.get(prefix, []) for part in [self.by_id.get(f"{k['id']}.{segs[i + 1]}")]
                             if is_slice(k['id']) and self.visible(k) and part is not None and self.visible(part)]
                    vals = [v for v in vals if not any(self.matches(v, k) for k in shown)]
                nxt.extend(vals)
                held.extend([o] * len(vals))
            objs = nxt
        if owners is not None:
            owners.extend(held if segs else [None] * len(objs))
        return objs

    def type_profile_element(self, slice_id, rel):
        """A part of a slice that is not in the snapshot, read from the datatype profile of its nearest listed ancestor."""
        parts = rel.split('.')
        for k in range(len(parts) - 1, -1, -1):
            owner = self.by_id.get('.'.join([slice_id] + parts[:k])) or {}
            rest = '.'.join(parts[k:])
            for t in owner.get('type', []):
                sd = self.b.sd_by_url((t.get('profile') or [''])[0])
                els = {x['id']: x for x in (sd or {}).get('snapshot', {}).get('element', [])}
                hit = els.get(f"{t['code']}.{rest}") or els.get(f"{t['code']}.{rest}[x]")
                if hit:
                    return hit
        return None

    def matches(self, v, slice_id):
        e = self.by_id.get(slice_id)
        if e is None or not isinstance(v, dict):
            return False
        if e['path'].split('.')[-1] in ('extension', 'modifierExtension'):
            prof = (e.get('type', [{}])[0].get('profile') or [''])[0].split('|')[0]
            return v.get('url') == (prof or fixed_value(self.by_id.get(slice_id + '.url')) or e.get('sliceName'))
        disc = (self.by_id.get(parent_id(slice_id)) or {}).get('slicing', {}).get('discriminator', [])
        if not disc:
            return False
        for d in disc:
            if d['type'] == 'exists':
                path = disc_path(d['path'])
                el = self.by_id.get(f"{slice_id}.{self.disc_rel(slice_id, path)}")
                present = bool(self.at(v, [x.replace('[x]', '') for x in path]) if path else [v])
                if el and (el.get('max') == '0' and present or el.get('min', 0) >= 1 and not present):
                    return False
                continue
            if d['type'] in ('type', 'profile'):
                if not self.type_matches(v, slice_id, d):
                    return False
                continue
            if d['type'] not in ('value', 'pattern'):
                return False
            segs = disc_path(d['path'])
            cut = segs.index('resolve()') if 'resolve()' in segs else len(segs)
            rel = self.disc_rel(slice_id, segs[:cut])
            el = e if not rel else (self.by_id.get(f"{slice_id}.{rel}") or self.by_id.get(f"{slice_id}.{rel}[x]") or self.type_profile_element(slice_id, rel))
            got = [v]
            for key in segs:
                if key == 'resolve()':
                    got = [r for r in map(self.resolve_ref, got) if r]
                else:
                    got = [x for g in got if isinstance(g, dict) for x in disc_step(g, key)]
            if cut < len(segs):
                el = self.target_element(el, '.'.join(segs[cut + 1:]))
            want = fixed_value(el)
            # fixed on an ancestor, or on the slices of a sliced element on the way (code.coding:loinc.code)
            wants = [want] if want is not None else self.disc_wants(slice_id, rel.split('.') if rel else []) if cut == len(segs) else []
            if segs[-2:] == ['meta', 'profile'] and cut == len(segs):
                # the profile the resource claims, any version, against the fixed one or else the slice's type profile
                base = rel[:-len('meta.profile')].rstrip('.')
                owner = (self.by_id.get(f'{slice_id}.{base}') if base else e) or {}
                urls = {w.split('|')[0] for w in wants if isinstance(w, str)} or {
                    u.split('|')[0] for t in owner.get('type', []) for u in as_list(t.get('profile'))}
                if urls:
                    if not urls & {g.split('|')[0] for g in got if isinstance(g, str)}:
                        return False
                    continue
            if not wants:
                vs = ((el or {}).get('binding') or {}).get('valueSet', '').split('|')[0]
                if not vs and segs[-1:] == ['system'] and len(segs) == 1:
                    # a coding slice told apart by its system, with no system of its own: the systems of the value set it binds
                    vs = (e.get('binding') or {}).get('valueSet', '').split('|')[0]
                    got = [v]
                if el is not None and (not got and el.get('min', 0) == 0 or not vs):
                    # the slice leaves this path open
                    continue
                exp = (self.b.expansions.get(vs) or self.b.package_expansion(vs) or {}) if vs else {}
                contained = flatten_contains(exp.get('expansion', {}).get('contains', []))
                allowed = {(c.get('system'), c.get('code')) for c in contained}
                partial = not contained or truncated(exp)
                systems = set(self.b.vs_systems(vs)) if vs and partial else set()
                prims = [g for g in got if isinstance(g, str)]
                if not any((c.get('system'), c['code']) in allowed for c in codings_in(got)) and not any(
                        g in {c for _, c in allowed} for g in prims) and not any(
                        c.get('system') in systems and not self.claimed_elsewhere(slice_id, rel, vs, c) for c in codings_in(got)):
                    return False
                continue
            if not any(contains(g, w) for g in got for w in wants):
                return False
        return True

    def disc_rel(self, slice_id, segs):
        """The element id path below a slice for discriminator segments: extension('url') becomes the extension:slice with that url."""
        out, cur = [], slice_id
        for seg in segs:
            m = re.fullmatch(r"(\w+)\('([^']*)'\)", seg)
            if m:
                hit = next((c for c in self.kids.get(f'{cur}.{m[1]}', []) if is_slice(c['id']) and m[2] in (
                    (c.get('type', [{}])[0].get('profile') or [''])[0].split('|')[0], fixed_value(self.by_id.get(c['id'] + '.url')))), None)
                seg = hit['id'].rpartition('.')[2] if hit else m[1]
            elif seg.startswith('ofType(') and out:
                t = seg[7:-1]
                typed = f"{cur}[x]:{out[-1]}{t[:1].upper()}{t[1:]}"
                if typed in self.by_id or cur + '[x]' in self.by_id:
                    out[-1] = typed.rpartition('.')[2] if typed in self.by_id else out[-1] + '[x]'
                    cur = typed if typed in self.by_id else cur + '[x]'
                continue
            out.append(seg)
            cur = f'{cur}.{seg}'
        return '.'.join(out)

    def disc_wants(self, eid, segs):
        """Values fixed at segs below eid: on the element, from a fixed or pattern ancestor, or any of the slices of a sliced element on the way."""
        el = self.by_id.get(eid)
        if el is None:
            return []
        vals = [fixed_value(el)] if fixed_value(el) is not None else []
        for seg in segs if vals else ():
            vals = [x for y in vals if isinstance(y, dict) for x in as_list(choice(y, seg))]
        if vals or not segs:
            return vals
        nxt = self.by_id.get(f'{eid}.{segs[0]}') or self.by_id.get(f'{eid}.{segs[0]}[x]')
        if nxt is None:
            return []
        return self.disc_wants(nxt['id'], segs[1:]) or [w for c in self.kids.get(nxt['id'], []) if is_slice(c['id']) and c.get('max') != '0'
                                                        for w in self.disc_wants(c['id'], segs[1:])]

    def claimed_elsewhere(self, slice_id, rel, vs, c):
        """A coding that another slice's value set could also hold, when slices are told apart by value sets that cannot be listed."""
        for s in self.kids.get(parent_id(slice_id), []):
            if not is_slice(s['id']) or s['id'] == slice_id or s.get('max') == '0':
                continue
            el = s if not rel else self.by_id.get(f"{s['id']}.{rel}") or self.by_id.get(f"{s['id']}.{rel}[x]")
            other = (((el or {}).get('binding') or {}).get('valueSet') or '').split('|')[0]
            if not other or other == vs:
                continue
            exp = self.b.expansions.get(other) or self.b.package_expansion(other) or {}
            contained = flatten_contains(exp.get('expansion', {}).get('contains', []))
            if any((x.get('system'), x.get('code')) == (c.get('system'), c['code']) for x in contained) or (
                    (not contained or truncated(exp)) and c.get('system') in self.b.vs_systems(other)):
                return True
        return False

    def target_element(self, ref_el, rel):
        """The element at rel in the first target profile of a reference element that fixes or binds it."""
        for t in (ref_el or {}).get('type', []):
            for u in t.get('targetProfile', []):
                sd = self.b.sd_by_url(u.split('|')[0]) or {}
                ids = {f"{sd.get('type')}.{rel}", f"{sd.get('type')}.{rel}[x]"}
                x = next((x for x in sd.get('snapshot', {}).get('element', []) if x['id'] in ids), None)
                if x and (fixed_value(x) is not None or (x.get('binding') or {}).get('strength') == 'required'):
                    return x
        return None

    def slice_kinds(self, slice_id, d):
        """Resource or data types and profiles a type/profile discriminator asks of a slice: (types, profiles, segments, unloaded),
        unloaded being its profiles when none of them can be read."""
        segs = disc_path(d['path'].replace('[x]', ''))
        rel = self.disc_rel(slice_id, [x for x in segs if x != 'resolve()'])
        el = self.by_id.get(slice_id) if not rel else (self.by_id.get(f"{slice_id}.{rel}") or self.by_id.get(f"{slice_id}.{rel}[x]"))
        kinds = (el or {}).get('type', [])
        if d['type'] == 'profile' and rel and not any(t.get('profile') for t in kinds) and 'resolve()' not in segs and any(
                t.get('profile') for t in (self.by_id.get(slice_id) or {}).get('type', [])):
            # a profile asked of a primitive part (identifier.system) is the datatype profile of the slice itself
            kinds = self.by_id[slice_id]['type']
        if kinds and 'resolve()' not in segs and all(t.get('code') == 'Reference' for t in kinds):
            # a type or profile asked of a Reference is asked of what it points to
            segs = segs + ['resolve()']
        if 'resolve()' in segs:
            urls = [u.split('|')[0] for t in kinds for u in t.get('targetProfile', [])]
            types = {(self.b.sd_by_url(u) or {}).get('type') or u.rstrip('/').split('/')[-1] for u in urls}
        else:
            urls = [u.split('|')[0] for t in kinds for u in t.get('profile', [])]
            types = {t.get('code') for t in kinds}
            if types & {'Resource', 'DomainResource'}:
                # any resource, as its profiles constrain it (a Bundle entry's resource)
                types |= {(self.b.sd_by_url(u) or {}).get('type') for u in urls} - {None}
        profiles = {u for u in urls if (self.b.sd_by_url(u) or {}).get('derivation') == 'constraint'}
        return types, profiles, segs, set(urls) if urls and not any(map(self.b.sd_by_url, urls)) else set()

    def required_fixed(self, url):
        """(path, value) of every fixed or pattern element a profile requires, at any depth."""
        key = ('reqfixed', url)
        if key not in self.b.cache:
            els = (self.b.sd_by_url(url) or {}).get('snapshot', {}).get('element', [])
            mins = {x['id']: x.get('min', 0) for x in els}
            out = []
            for x in els:
                parts = x['id'].split('.')
                if len(parts) > 1 and fixed_value(x) is not None and all(
                        mins.get('.'.join(parts[:i]), 1) >= 1 for i in range(2, len(parts) + 1)):
                    out.append((x['path'].replace('[x]', '').split('.')[1:], fixed_value(x)))
            self.b.cache[key] = out
        return self.b.cache[key]

    @staticmethod
    def at(g, path):
        vals = [g]
        for seg in path:
            vals = [x for y in vals if isinstance(y, dict) for x in as_list(choice(y, seg))]
        return vals

    def conforms(self, g, url):
        fixed = self.required_fixed(url)
        return bool(fixed) and all(any(contains(y, want) for y in self.at(g, path)) for path, want in fixed)

    def lineage(self, url):
        """A profile and the constraint profiles it derives from."""
        out = []
        while url and url not in out and len(out) < 20:
            sd = self.b.sd_by_url(url)
            if not sd or sd.get('derivation') != 'constraint':
                break
            out.append(url)
            url = (sd.get('baseDefinition') or '').split('|')[0]
        return out

    def type_matches(self, v, slice_id, d):
        """A type or profile discriminator: the resource or choice type, or the profile the value claims or whose required fixed parts it carries."""
        types, profiles, segs, unloaded = self.slice_kinds(slice_id, d)
        parents, got = [v], [v]
        for key in segs:
            parents = got
            if key == 'resolve()':
                got = [self.resolve_ref(g) for g in got]
                got = [g for g in got if g]
            else:
                got = [x for g in got if isinstance(g, dict) for x in disc_step(g, key)]
        if segs and segs[-1] == 'resolve()' and not got:
            # a record outside the package: take it by the type its reference names, when no other slice could hold that type
            named = {m[1] for p in parents if isinstance(p, dict) for m in [re.search(
                r'(?:^|/)([A-Z][A-Za-z]+)/[^/]+$', p['type'] if isinstance(p.get('type'), str) else str(p.get('reference') or ''))] if m}
            others = [c for c in self.kids.get(parent_id(slice_id), []) if is_slice(c['id']) and c['id'] != slice_id]
            return bool(named & types) and not any(named & self.slice_kinds(c['id'], d)[0] for c in others)
        res = [g for g in got if isinstance(g, dict) and 'resourceType' in g]
        if not res and d['type'] == 'profile':
            # a profile discriminator on a primitive part (identifier.system) means the datatype profile of the whole value
            pool = [g for g in got if isinstance(g, dict)] or ([v] if got else [])
            return any(any(self.conforms(g, u) for u in profiles) for g in pool)
        if not res:
            return bool(segs) and any(
                isinstance(p, dict) and segs[-1] + c[:1].upper() + c[1:] in p for p in parents for c in types if c)
        res = [g for g in res if g['resourceType'] in types]
        if d['type'] == 'profile' and unloaded:
            return any(unloaded & {u.split('|')[0] for u in as_list((g.get('meta') or {}).get('profile'))} for g in res)
        if d['type'] == 'type' or not profiles:
            return bool(res)
        for g in res:
            claimed = {u.split('|')[0] for u in as_list((g.get('meta') or {}).get('profile'))}
            if claimed:
                # a profile derived from the slice's, or a base of it whose required fixed values the resource carries
                if any(set(self.lineage(u)) & profiles for u in claimed) or any(
                        claimed & set(self.lineage(u)) and all(any(contains(y, want) for y in self.at(g, path)) for path, want in self.required_fixed(u))
                        for u in profiles):
                    return True
                continue
            if any(self.conforms(g, u) for u in profiles):
                return True
            # nothing to check against: take it only when no other slice could hold this resource type
            others = [c for c in self.kids.get(parent_id(slice_id), []) if is_slice(c['id']) and c['id'] != slice_id]
            if not any(g['resourceType'] in self.slice_kinds(c['id'], d)[0] for c in others) and not any(
                    self.required_fixed(u) for u in profiles):
                return True
        return False

    def resolve_ref(self, g):
        ref = g.get('reference') if isinstance(g, dict) else None
        if not isinstance(ref, str):
            return None
        if ref.startswith('#'):
            return next((c for c in as_list((self.example or {}).get('contained')) if isinstance(c, dict) and c.get('id') == ref[1:]), None)
        return self.b.find_instance(ref, self.example)

def lang_display(c, res):
    """Display of a concept in the views' language: the base display when the resource is in it, else a designation in it."""
    if not same_lang(res.get('language') or 'en', LANG):
        d = designated(c)
        if d:
            return d
    return c.get('display')


def lang_text(r, key):
    """r[key], or its translation when the resource is written in another language than the views'."""
    return translation(r.get('_' + key)) or r.get(key)


def listing(vals, most=4, sep=None):
    """Example values for the data table, saying when there are more than it lists; repetitions are set apart more than the parts of one."""
    sep = sep or SEP
    return sep.join(vals) if len(vals) <= most + 1 else sep.join(vals[:most]) + sep + '...'


def prune(o, drop):
    """o without the list items whose ids are in drop, sharing what is left unchanged."""
    if isinstance(o, dict):
        new = {k: prune(v, drop) for k, v in o.items()}
        return o if all(new[k] is o[k] for k in o) else new
    if isinstance(o, list):
        new = [prune(v, drop) for v in o if id(v) not in drop]
        return o if len(new) == len(o) and all(a is b for a, b in zip(new, o)) else new
    return o


def replace(o, by):
    """o with the objects whose ids are keys of by put in their place, sharing what is left unchanged."""
    if id(o) in by:
        return by[id(o)]
    if isinstance(o, dict):
        new = {k: replace(v, by) for k, v in o.items()}
        return o if all(new[k] is o[k] for k in o) else new
    if isinstance(o, list):
        new = [replace(v, by) for v in o]
        return o if all(a is b for a, b in zip(new, o)) else new
    return o


def rep_values(n):
    """What the form fills in for one repetition of a group: the values of each part, and the repetitions of a repeating group inside it."""
    out = {}

    def go(c):
        for x in c.get('children', []):
            if x.get('children'):
                if x.get('fill') and x.get('path'):
                    out.setdefault(x['path'], x['fill'])
                else:
                    go(x)
            elif x.get('path') and (form_values(x) or x.get('exs') or x.get('ex')):
                # a repetition holds one of the group's items, so its first values are empty when an earlier item lost its own
                out.setdefault(x['path'], form_values(x) or x.get('exs') or [x['ex']])
            elif x.get('path') and x.get('exfix'):
                out.setdefault(x['path'], [v[7:] for v in x['values'] if v.startswith('Fixed: ')][:1])
    go(n)
    return out


def fields(r):
    """How many different fields an example fills, leaving out narrative."""
    def paths(v, at):
        if isinstance(v, dict):
            for k, x in v.items():
                if not (isinstance(x, dict) and 'div' in x):
                    yield from paths(x, f'{at}.{k}')
        elif isinstance(v, list):
            for x in v:
                yield from paths(x, at)
        else:
            yield at
    return len(set(paths(r, '')))


def walk_leaves(n, f):
    for c in n.get('children', []):
        walk_leaves(c, f) if c.get('children') else f(c)


def form_values(n):
    return n['fx'] if 'fx' in n else n.get('exs') or ([n['ex']] if n.get('ex') else [])


def references(v):
    """Every Reference.reference string inside a resource."""
    if isinstance(v, list):
        return {r for x in v for r in references(x)}
    if isinstance(v, dict):
        return ({re.sub(r'/_history/[^/]+$', '', v['reference'])} if isinstance(v.get('reference'), str) else set()) | {r for x in v.values() for r in references(x)}
    return set()


def addresses(v):
    if isinstance(v, list):
        for x in v:
            yield from addresses(x)
    elif isinstance(v, dict):
        if 'line' in v or 'city' in v or 'district' in v:
            yield v
        for x in v.values():
            if isinstance(x, (dict, list)):
                yield from addresses(x)


def own_display(c, lang):
    """An instance's own display of a coding when the instance is in the views' language; it outranks displays from elsewhere."""
    d = c.get('display')
    return d if isinstance(d, str) and same_lang(lang or 'en', LANG) and not foreign_script(d) else None


def lang_codings(v, lang=None):
    """all_codings, each with the language of the resource holding it: a Bundle entry or contained resource's own, else its container's."""
    if isinstance(v, list):
        for x in v:
            yield from lang_codings(x, lang)
    elif isinstance(v, dict):
        if isinstance(v.get('resourceType'), str) and isinstance(v.get('language'), str):
            lang = v['language']
        if isinstance(v.get('code'), str) and isinstance(v.get('system'), str):
            yield v, lang
        for x in v.values():
            if isinstance(x, (dict, list)):
                yield from lang_codings(x, lang)


def all_codings(v):
    if isinstance(v, list):
        for x in v:
            yield from all_codings(x)
    elif isinstance(v, dict):
        if isinstance(v.get('code'), str) and isinstance(v.get('system'), str):
            yield v
        for x in v.values():
            if isinstance(x, (dict, list)):
                yield from all_codings(x)


def semver_key(v):
    """Sort key for a package version: numeric parts, then a pre-release (5.3.0-ballot) before its release (5.3.0)."""
    main, _, pre = v.partition('-')
    return ([int(x) if x.isdigit() else 0 for x in main.split('.')], not pre,
            [(0, int(x), '') if x.isdigit() else (1, 0, x) for x in pre.replace('-', '.').split('.')] if pre else [])


def code_list(url, shown):
    """The name of the file holding a long value set's every option: the last part of its URL and a hash of the options, so that
    fields, profiles and languages with the same options share one file."""
    tail = re.sub(r'[^A-Za-z0-9]+', '-', url.rstrip('/').rpartition('/')[2]).strip('-')[:40]
    ref = (tail + '-' if tail else '') + hashlib.sha256('\n'.join(shown).encode('utf-8')).hexdigest()[:8]
    CODE_LISTS[ref] = shown
    return ref


def truncated(vs):
    """True when an expansion may not list every code (the publisher stops at its count limit)."""
    e = (vs or {}).get('expansion', {})
    unclosed = any(x.get('url', '').endswith('valueset-unclosed') and x.get('valueBoolean') for x in e.get('extension', []))
    n = len(flatten_contains(e.get('contains', [])))
    count = next((p.get('valueInteger') for p in e.get('parameter', []) if p.get('name') == 'count'), None)
    return unclosed and e.get('total') != n or (e.get('total') or 0) > n or (not e.get('total') and count is not None and n >= count)


def as_list(v):
    return v if isinstance(v, list) else [] if v is None else [v]


def additional_bindings(binding):
    """R5 binding.additional, plus the R4 additional-binding, maxValueSet and minValueSet extensions in the same shape."""
    out = list(binding.get('additional', []))
    for x in binding.get('extension', []):
        u = x.get('url', '')
        if u.endswith('/elementdefinition-maxValueSet') or u.endswith('/elementdefinition-minValueSet'):
            vs = x.get('valueCanonical') or x.get('valueUri') or (x.get('valueReference') or {}).get('reference')
            if vs:
                out.append({'purpose': 'maximum' if 'max' in u.rpartition('-')[2] else 'minimum', 'valueSet': vs})
        elif u == 'http://hl7.org/fhir/tools/StructureDefinition/additional-binding':
            a = {}
            for p in x.get('extension', []):
                k, v = p.get('url'), choice(p, 'value')
                if k == 'usage':
                    a.setdefault('usage', []).append(v)
                elif k in ('purpose', 'valueSet', 'documentation', 'shortDoco', 'any'):
                    a[k] = v
            out.append(a)
    return out


def disc_path(path):
    """A discriminator path's segments, keeping extension('url') and ofType(X) whole and dropping $this;
    target.reference.resolve() (STU3) resolves the Reference itself, as target.resolve() does."""
    segs = [x for x in re.findall(r"(?:[^.(]|\([^)]*\))+", path) if x != '$this']
    return [x for i, x in enumerate(segs) if not (x == 'reference' and segs[i + 1:i + 2] == ['resolve()'])]


def disc_step(o, key):
    """The values at one discriminator segment: a child, the extensions with a url, or the value itself for ofType()."""
    m = re.fullmatch(r"(\w+)\('([^']*)'\)", key)
    if m:
        return [x for x in as_list(o.get(m[1])) if isinstance(x, dict) and x.get('url') == m[2]]
    return [o] if key.startswith('ofType(') else as_list(choice(o, key))


def choice(o, key):
    """o[key], or for a choice element (value -> valueQuantity) the typed key."""
    if key in o:
        return o[key]
    return next((o[k] for k in o if k.startswith(key) and k[len(key):][:1].isupper()), None)


def concept_of(v):
    """The CodeableConcept a value is: itself, a CodeableReference's concept or an extension's value."""
    if isinstance(v, dict) and 'url' in v:
        v = v.get('valueCodeableConcept')
    elif isinstance(v, dict) and isinstance(v.get('concept'), dict) and not v.get('reference'):
        v = v['concept']
    if isinstance(v, dict) and isinstance(v.get('coding'), list) and not {k for k in v if k[:1] != '_'} - {'coding', 'text', 'id', 'extension'}:
        return v
    return None


def codings_in(v):
    if isinstance(v, list):
        for x in v:
            yield from codings_in(x)
    elif isinstance(v, dict):
        if isinstance(v.get('code'), str) and isinstance(v.get('system'), str):
            yield v
        for k in ('coding', 'concept', 'valueCodeableConcept', 'valueCoding', 'code'):
            if isinstance(v.get(k), (dict, list)):
                yield from codings_in(v[k])


def flatten_concepts(cs):
    out = []
    for c in cs:
        out.append(c)
        out.extend(flatten_concepts(c.get('concept', [])))
    return out


def unusable(c):
    """An expansion entry or code system concept that cannot be picked for new data: abstract, or inactive, deprecated or retired."""
    # a property is named by its code or, in some code systems, by its URI such as http://hl7.org/fhir/concept-properties#status
    return bool(c.get('abstract') or c.get('inactive') or any(
        k in ('notSelectable', 'abstract', 'inactive') and p.get('valueBoolean')
        or k == 'deprecated' and (p.get('valueDateTime') or p.get('valueBoolean'))
        or k == 'status' and str(p.get('valueCode') or p.get('valueString') or '').lower() in ('deprecated', 'retired', 'inactive')
        for p in c.get('property', []) if isinstance(p, dict) for k in [str(p.get('code') or '').rpartition('#')[2]]))


def flatten_contains(cs):
    out = []
    for c in cs:
        out.append(c)
        out.extend(flatten_contains(c.get('contains', [])))
    return out


def fmt(v, codes=None):
    codes = codes or {}
    if v is None:
        return ''
    if isinstance(v, bool):
        return 'true' if v else 'false'
    if isinstance(v, (int, float)):
        return str(v)
    if isinstance(v, str):
        if re.match(r'^\d{4}-\d\d-\d\dT\d\d:\d\d', v):
            return v[:10] + ' ' + v[11:16]
        if re.match(r'^\d\d:\d\d:\d\d$', v):
            return v[:5]
        if v.startswith('<div'):
            # a table read out as text is its header words run into its cells
            text = re.sub(r'\s+', ' ', unescape(re.sub(r'<[^>]+>', ' ', re.sub(r'(?is)<table\b.*?</table>', ' ', v)))).strip()
            return '' if text.startswith('Generated Narrative') else clip(text)
        return codes.get(v) or v
    if isinstance(v, list):
        return ', '.join(dict.fromkeys(filter(None, (fmt(x, codes) for x in v))))
    if 'url' in v and ('extension' in v or any(k.startswith('value') for k in v)):
        val = next((v[k] for k in v if k.startswith('value')), None)
        if val is not None:
            return fmt(val, codes)
        return ', '.join(filter(None, (fmt(x, codes) for x in v.get('extension', []))))
    if 'low' in v or 'high' in v:
        lo, hi = v.get('low') or {}, v.get('high') or {}
        if lo and hi and (lo.get('unit') or lo.get('code')) == (hi.get('unit') or hi.get('code')):
            return f"{lo.get('value', '')} - {fmt(hi, codes)}"
        return f"{fmt(lo, codes) or '...'} - {fmt(hi, codes) or '...'}" if lo and hi else (f"from {fmt(lo, codes)}" if lo else f"up to {fmt(hi, codes)}")
    if 'repeat' in v or 'event' in v:
        r = v.get('repeat') or {}
        parts = [fmt(v.get('code'), codes)] if v.get('code') else []
        if 'frequency' in r or 'period' in r:
            f, per = r.get('frequency', 1), r.get('period', 1)
            unit = UNIT_WORDS.get(r.get('periodUnit'), r.get('periodUnit', ''))
            times = (f"{f}-{r['frequencyMax']} times" if r.get('frequencyMax') and r['frequencyMax'] != f
                     else {1: 'once', 2: 'twice'}.get(f, f'{f} times'))
            every = ('' if not unit else f"every {per}-{r['periodMax']} {unit}s" if r.get('periodMax') and r['periodMax'] != per else
                     f"{'an' if unit[:1] in ('a', 'e', 'i', 'o', 'u', 'h') else 'a'} {unit}" if per == 1 else f'every {per} {unit}s')
            parts.append(f"{times} {every}".strip())
        if r.get('duration'):
            unit = UNIT_WORDS.get(r.get('durationUnit'), r.get('durationUnit', ''))
            parts.append(f"for {r['duration']}{'-' + str(r['durationMax']) if r.get('durationMax') else ''} {unit}{'' if r['duration'] == 1 and not r.get('durationMax') else 's'}".strip())
        if r.get('count'):
            parts.append(f"{r['count']}-{r['countMax']} times in total" if r.get('countMax') and r['countMax'] != r['count']
                         else 'once in total' if r['count'] == 1 else f"{r['count']} times in total")
        if r.get('timeOfDay'):
            parts.append('at ' + fmt(r['timeOfDay'], codes))
        if r.get('dayOfWeek'):
            parts.append('on ' + ', '.join(r['dayOfWeek']))
        if r.get('when'):
            parts.append(fmt(r['when'], codes))
        b = r.get('boundsDuration') or {}
        if b.get('value') is not None and UNIT_WORDS.get(b.get('code')):
            parts.append(f"for {b['value']} {UNIT_WORDS[b['code']]}{'' if b['value'] == 1 else 's'}")
        elif b:
            parts.append(f"for {fmt(b, codes)}")
        for k in ('boundsPeriod', 'boundsRange'):
            if r.get(k):
                parts.append(fmt(r[k], codes))
        if v.get('event'):
            parts.append(fmt(v['event'], codes))
        return ', '.join(filter(None, parts))
    if 'availableTime' in v or 'notAvailableTime' in v:
        return '; '.join(' '.join(filter(None, [', '.join(t.get('daysOfWeek', [])), 'all day' if t.get('allDay') else
                                                '-'.join(fmt(t[k]) for k in ('availableStartTime', 'availableEndTime') if k in t)]))
                         for t in v.get('availableTime', []))
    if 'who' in v and 'when' in v:
        return ', '.join(filter(None, (fmt(v.get('type'), codes), fmt(v['who'], codes), fmt(v['when']))))
    if 'currency' in v and 'value' in v:
        return f"{v['value']} {v['currency']}"
    if isinstance(v.get('type'), str) and 'amount' in v:
        return f"{(codes or {}).get(v['type']) or v['type']}: {fmt(v['amount'], codes)}"
    if 'dimensions' in v and ('origin' in v or 'data' in v):
        n = len(str(v.get('data', '')).split())
        step = f"{v['period']} ms" if 'period' in v else f"{v['interval']} {v.get('intervalUnit', 'ms')}" if 'interval' in v else ''
        return ', '.join(filter(None, [f"{n} samples" if n else 'samples', f"every {step}" if step else '',
                                       f"{v['dimensions']} channels" if v.get('dimensions', 1) > 1 else '']))
    if isinstance(v.get('language'), str) and ('expression' in v or 'reference' in v) and set(v) <= {'id', 'extension', 'description', 'name', 'language', 'expression', 'reference'}:
        # an Expression: what it is for, else its name, else the expression when it names a definition ("Has CKD"),
        # not code such as FHIRPath, queries or ELM, nor its language
        name = humanize(v['name']) if isinstance(v.get('name'), str) else ''
        expr = v['expression'].strip().strip('"') if isinstance(v.get('expression'), str) else ''
        named = re.fullmatch(r'text/cql[-.]identifier', v['language']) or len(expr) <= 80 and (
            not re.search(r'''[(){}\[\].:<>=,;'"%?\n]''', expr) or re.fullmatch(r"'[^'\n]*'", v['expression'].strip()))
        return lang_text(v, 'description') or name or (expr if named else '')
    if 'contentType' in v or 'data' in v or ('url' in v and ('title' in v or set(v) <= {'url', 'size', 'hash', 'creation', 'language', 'height', 'width', 'frames', 'duration', 'pages'})):
        return v.get('title') or attachment_text(v)
    if 'telecom' in v and ('name' in v or 'purpose' in v or 'organization' in v):
        return ', '.join(filter(None, [fmt(v.get('name'), codes) or fmt(v.get('purpose'), codes), fmt(v.get('telecom'), codes)]))
    if 'concept' in v or 'reference' in v and isinstance(v.get('reference'), dict):
        return fmt(v.get('concept'), codes) or fmt(v.get('reference'), codes)
    if isinstance(v.get('text'), str) and {k for k in v if k[:1] != '_'} - {'id', 'extension'} <= {'text', 'time', 'authorReference', 'authorString'} and len(v) > 1:
        # an Annotation: the note alone, as who wrote it and when are not part of what was written; its markdown as plain text
        return ' '.join(plain(lang_text(v, 'text')).split())
    if isinstance(v.get('linkId'), str):
        # a questionnaire item: its question, else the items in it, and any answer; not its link id, type or pictures
        return ', '.join(filter(None, [lang_text(v, 'text') if isinstance(v.get('text'), str) else fmt(v.get('item'), codes), fmt(v.get('answer'), codes)]))
    if 'coding' in v or (isinstance(v.get('text'), str) and len(v) <= 2 and not any(k.startswith('asNeeded') for k in v)):
        c = next((c for c in v.get('coding', []) if isinstance(c, dict) and c.get('code') in codes), next((c for c in v.get('coding', []) if isinstance(c, dict)), {}))
        name = codes.get(c.get('code')) or c.get('display')
        if v.get('text'):
            # the coded meaning, as the form lists it, with the example's own wording beside it when that says more
            text = lang_text(v, 'text')
            return f"{name} ({text})" if isinstance(name, str) and name and name.casefold() not in text.casefold() and text.casefold() not in name.casefold() else (
                name if isinstance(name, str) and name and text.casefold() in name.casefold() else text)
        return name or c.get('code', '')
    if 'code' in v and 'system' in v and 'value' not in v:
        return codes.get(v['code']) or v.get('display') or v['code']
    if isinstance(v.get('system'), str) and v['system'] in CONTACT_SYSTEMS and 'code' not in v:
        return v.get('value') or ' '.join(filter(None, [v.get('use'), v['system']]))
    if isinstance(v.get('code'), dict) and 'value' in v:
        return f"{fmt(v['code'], codes)}: {fmt(v['value'], codes)}".strip(': ')
    if 'value' in v and ('unit' in v or isinstance(v.get('code'), str)):
        word = not v.get('unit') and v.get('system') == 'http://unitsofmeasure.org' and UNIT_WORDS.get(v.get('code'))
        if word:
            return f"{v.get('comparator', '')}{v['value']} {word}{'' if v['value'] == 1 else 's'}"
        return f"{v.get('comparator', '')}{v['value']} {unit_text(v.get('unit') or v.get('code') or '')}".strip()
    if 'lowNumerator' in v or 'highNumerator' in v:
        lo, hi = fmt(v.get('lowNumerator')), fmt(v.get('highNumerator'))
        num = f"{lo.partition(' ')[0]}-{hi}" if lo and hi and lo.partition(' ')[2] == hi.partition(' ')[2] else f"{lo}-{hi}" if lo and hi else f"{lo} or more" if lo else f"up to {hi}"
        den = fmt(v.get('denominator'))
        return f"{num} / {den}" if den else num
    if 'numerator' in v:
        den = fmt(v.get('denominator'))
        return f"{fmt(v['numerator'])} / {den}" if den else fmt(v['numerator'])
    if 'start' in v or 'end' in v:
        return (f"{fmt(v['start'])} to {fmt(v['end'])}" if v.get('start') else f"until {fmt(v['end'])}") if v.get('end') else f"since {fmt(v['start'])}"
    if 'value' in v:
        return (v['comparator'] if isinstance(v.get('comparator'), str) else '') + fmt(v['value'])
    if 'display' in v or 'reference' in v:
        return v.get('display') or v.get('reference', '')
    if isinstance(v.get('identifier'), dict) and {k for k in v if k[:1] != '_'} - {'id', 'extension'} <= {'type', 'identifier'}:
        # a reference by identifier alone: the kind of record and its identifier
        return f"{humanize(v['type']) if isinstance(v.get('type'), str) else ''} {fmt(v['identifier'], codes)}".strip()
    if 'family' in v or 'given' in v:
        return v.get('text') or ' '.join(filter(None, v.get('prefix', []) + v.get('given', []) + [v.get('family', '')] + v.get('suffix', [])))
    keys = {k.lstrip('_') for k in v}
    if any(k in keys for k in ('line', 'city', 'district', 'postalCode')) or keys <= ADDRESS_KEYS and (isinstance(v.get('text'), str) or keys & {'country', 'state'}):
        # an Address; a part may be given only by an extension on it (_state: a region code), and its use alone is no address
        def part(k):
            if isinstance(v.get(k), str):
                return (codes or {}).get(v[k]) or v[k]
            return fmt((v.get('_' + k) or {}).get('extension'), codes) if isinstance(v.get('_' + k), dict) else ''
        return v.get('text') or ', '.join(filter(None, [x for x in v.get('line', []) if isinstance(x, str)] + [
            part(k) for k in ('city', 'district', 'state', 'postalCode', 'country')]))
    if 'div' in v:
        # a narrative the publisher generated only repeats the record's own data (fmt drops it); an authored one, as in a section, is content
        return '' if v.get('status') == 'empty' else fmt(v['div'])
    if isinstance(v.get('resourceType'), str):
        return f"{v['resourceType']}/{v['id']}" if isinstance(v.get('id'), str) else v['resourceType']
    if 'doseAndRate' in v or any(k.startswith('asNeeded') for k in v) or 'timing' in v and ('route' in v or 'sequence' in v):
        # a Dosage: the sequence number and a false as-needed flag say nothing; a dose carries its own type
        v = {k: x for k, x in v.items() if k != 'sequence' and not (k in ('asNeeded', 'asNeededBoolean') and x is False)}
        for k in ('asNeeded', 'asNeededBoolean'):
            if v.get(k) is True:
                v[k] = 'as needed'
        if v.get('asNeededFor'):
            v.pop('asNeeded', None)
            v['asNeededFor'] = 'as needed for ' + ' or '.join(filter(None, (fmt(x, codes) for x in v['asNeededFor'])))
        if v.get('asNeededCodeableConcept'):
            v['asNeededCodeableConcept'] = 'as needed for ' + fmt(v['asNeededCodeableConcept'], codes)
        if v.get('doseAndRate'):
            v['doseAndRate'] = [', '.join(filter(None, (
                f"{fmt(d[k], codes)} ({fmt(d['type'], codes)})" if d.get('type') else fmt(d[k], codes)
                for k in d if k.startswith(('dose', 'rate'))))) for d in v['doseAndRate']]
    parts = [f"{humanize(re.sub('Boolean$', '', k))}: {fmt(x)}" if isinstance(x, bool) else fmt(x, codes)
             for k, x in v.items() if k not in ('id', 'extension', 'modifierExtension', 'url', 'resourceType')]
    # parts of one value that read the same, as a section's narrative and its empty reason, are said once
    return clip(', '.join(dict.fromkeys(filter(None, parts))))


def attachment_text(v):
    """The text of an attachment holding plain text, else where it is, else its content type and size."""
    data = v.get('data') if isinstance(v.get('data'), str) else ''
    kind = v.get('contentType') if isinstance(v.get('contentType'), str) else ''
    # text to read, not a document's markup (a CDA document is XML) or structured data
    if data and re.match(r'text/(?:plain|markdown)\b|application/markdown\b', kind):
        try:
            text = base64.b64decode(data, validate=False).decode('utf-8')
        except (ValueError, UnicodeDecodeError):
            text = ''
        text = plain(text) if 'markdown' in kind else text
        if text.strip():
            return clip(re.sub(r'\s+', ' ', text).strip())
    if isinstance(v.get('url'), str) and not v['url'].startswith('urn:'):
        return v['url']
    size = v.get('size') if isinstance(v.get('size'), int) else len(data) * 3 // 4
    return f"{kind} ({data_size(size)})" if kind and size else kind


def data_size(n):
    return f'{n} bytes' if n < 1024 else f'{round(n / 1024)} kB'


def clip(text, most=200):
    return text if len(text) <= most else text[:most].rsplit(' ', 1)[0] + ' ...'


def walk(n, fn):
    fn(n)
    for c in n.get('children', []):
        walk(c, fn)


def undouble(tree, owner):
    """Drops a description that repeats one shown above it or an earlier sibling's of the same element, as slices and choice types
    inherit their element's: the part gets another text of its own, or none. One that repeats another element's beside it gets another text
    of its own if it has one, as with Bundle.entry.request.ifNoneMatch and ifModifiedSince, both 'For managing cache currency'."""
    def texts(n):
        p = owner.get(id(n), (None,))[0]
        e = p and p.by_id.get(n.get('path'))
        return p.desc_texts(e, n['label']) if e else []

    def base(n):
        """The texts an element inherits from the base resource's element, as Bundle.entry's 'Entry in the bundle'."""
        p = owner.get(id(n), (None,))[0]
        e = p and p.by_id.get(n.get('path'))
        core = p.core_element(e) if e and p.types(e) != ['Extension'] else {}
        return {text_key(core.get('short')), text_key(core.get('definition'))} - {''}

    def twins(n, above):
        """Slices of one element that all show one text show it once: on their element when it shows nothing or only its base text,
        nowhere when it or one above shows it or when it is the base text; else on every one, not just the first. Moved or dropped,
        each slice shows instead a text of its own that the others do not share, if it has one."""
        groups, kept = {}, set()
        for c in n.get('children', []):
            if ':' in (c.get('path') or '').rpartition('.')[2]:
                groups.setdefault(re.sub(r':[^.]+', '', c['path']), []).append(c)
        for element, cs in groups.items():
            said = [c for c in cs if text_key(c.get('desc'))]
            if len(said) < 2 or len({text_key(c['desc']) for c in said}) > 1 or any(c['desc'] not in [x for x, _ in texts(c)] for c in said):
                continue
            key, text, mine = text_key(said[0]['desc']), said[0]['desc'], text_key(n.get('desc'))
            inherited = all(key in base(c) for c in said)
            above_them = n.get('path') and re.sub(r':[^.]+', '', n['path']) == element
            if key in above | {mine}:
                pass
            elif above_them and (not mine or mine in base(n) and not inherited):
                n['desc'] = text
            elif not inherited:
                kept |= {id(c) for c in said}
                continue
            # each takes a text of its own that the others do not share, or none
            seen = above | {text_key(n.get('desc')), key} | {text_key(x) for x, own in texts(n) if own}
            alts = [next((x for x, own in texts(c) if own and text_key(x) not in seen | base(c)), '') for c in said]
            for c, x in zip(said, alts):
                c['desc'] = x if [text_key(a) for a in alts].count(text_key(x)) == 1 else ''
            kept |= {id(c) for c in said}
        return kept

    def visit(n, above):
        kept = twins(n, above)
        # only the descriptions this tree shows count as repeated: an element left out of it, such as a choice shown only as its
        # type slice, does not take its text from the part
        here = above | {text_key(n.get('desc'))} - {''}
        # the parent's other texts, not to be picked instead, as a slice inherits its element's short and definition
        inherited = {text_key(x) for x, own in texts(n) if own}
        sibs = {}
        for c in n.get('children', []):
            key, element = text_key(c.get('desc')), re.sub(r':[^.]+', '', c.get('path') or '')
            mine = texts(c)
            if key and id(c) not in kept and (not mine or c['desc'] in [x for x, _ in mine]):
                same = here | {k for k, e in sibs.items() if e & {element}}
                seen = same | inherited | set(sibs)
                if key in same:
                    c['desc'] = next((x for x, own in mine if own and text_key(x) not in seen), '')
                elif key in sibs:
                    c['desc'] = next((x for x, own in mine if own and text_key(x) not in seen), c['desc'])
            visit(c, here)
            if text_key(c.get('desc')):
                sibs.setdefault(text_key(c.get('desc')), set()).add(element)
    visit(tree, set())
    # a description that only names a value shown, as an identifier slice's 'Type: ...', or the value set, also after its 'Metadata:'
    def named(n):
        vs = [n['vs']] + n['vs'].get('also', []) if isinstance(n.get('vs'), dict) else []
        texts = [x.split(': ', 1)[1] for x in n.get('values', []) if isinstance(x, str) and ': ' in x]
        return {text_key(x) for x in texts + [t for v in vs for t in (v.get('title'), re.sub(r'^\w+:\s*', '', v.get('title') or ''))] if isinstance(x, str)}
    walk(tree, lambda n: text_key(n.get('desc')) in named(n) and n['desc'] in [x for x, _ in texts(n)] and n.update(desc=''))
    # a part of a slice that shows only its base text, as each component slice's code 'Describes what was observed', shows it once:
    # not when the element's own part shows it, else on the first slice's part only
    cousins = {}
    walk(tree, lambda n: text_key(n.get('desc')) and cousins.setdefault((re.sub(r':[^.]+', '', n.get('path') or ''), text_key(n['desc'])), []).append(n))
    for (path, key), ns in cousins.items():
        parts = [n for n in ns if ':' in (n.get('path') or '').rpartition('.')[0] and key in base(n)]
        for n in parts[len(parts) == len(ns):]:
            n['desc'] = ''


def build_view(b, view, shared=None):
    profiles = {}

    def config(pid):
        cfg = dict((shared or {}).get(pid, {}))
        for k, v in view.get('profiles', {}).get(pid, {}).items():
            if isinstance(v, dict) and isinstance(cfg.get(k), dict):
                v = {**cfg[k], **v}
            elif isinstance(v, list) and isinstance(cfg.get(k), list):
                v = cfg[k] + [x for x in v if x not in cfg[k]]
            cfg[k] = v
        return cfg

    def prof(pid):
        if pid not in profiles:
            profiles[pid] = Profile(b, pid, config(pid))
        return profiles[pid]

    main = prof(view['profile'])
    owner = {}

    def own(n, p):
        walk(n, lambda x: owner.setdefault(id(x), (p, x)))

    def top(p):
        out = []
        root = p.els[0]['id']
        for e in p.children(root):
            if p.visible(e):
                n = p.node(e['id'])
                p.prune_fx(n)
                out.append(n)
                own(n, p)
                if not n.get('children'):
                    for x in p.leaf_extensions(e['id']):
                        p.prune_fx(x)
                        out.append(x)
                        own(x, p)
        p.sibling_labels(out)
        return out
    sections = [] if view.get('sections') else top(main)
    for s in view.get('sections', []):
        p = prof(s.get('from', view['profile']))
        if p is not main and not s.get('element') and not p.cfg.get('example'):
            # no linking element: an instance that references the main example, or none
            target = main.example_ref
            ref = next((r for r in b.instances_of(p.sd.get('url')) if target and any(
                f"{x.get('resourceType')}/{x.get('id')}" == target for u in references(b.instance(r))
                for x in [b.find_instance(u, b.instance(r))] if isinstance(x, dict))), None)
            p.example = b.instance(ref) if ref else None
            p.example_ref = ref
        if p is not main and s.get('element') and not p.cfg.get('example'):
            # the instance the main example points to, so every section shows one consistent record
            vals = main.resolve([main.example], s['element'].split('.')[1:], s['element'].split('.')[0]) if main.example else []
            refs = [r.get('reference') if isinstance(r, dict) else r for v in vals if isinstance(v, dict) for r in [v.get('reference', v.get('valueReference'))]]
            rtype = p.sd.get('type')
            ref = next((r for r in refs if isinstance(r, str) and (
                any(isinstance(c, dict) and c.get('id') == r[1:] and c.get('resourceType') == rtype for c in as_list(main.example.get('contained')))
                if r.startswith('#') else (b.find_instance(r, main.example) or {}).get('resourceType') == rtype)), None)
            if ref and ref.startswith('#'):
                p.example = next((dict(c, contained=main.example.get('contained', []), language=c.get('language') or main.example.get('language'))
                                  for c in as_list(main.example.get('contained')) if isinstance(c, dict) and c.get('id') == ref[1:]), None)
                if p.example:
                    b.copies[id(p.example)] = main.example
                p.example_ref = main.example_ref if p.example else None
            else:
                p.example = b.find_instance(ref, main.example) if ref else None
                p.example_ref = p.example and b.ref_of(p.example)
        nodes = []
        for i in s.get('include', []):
            n = p.node(i)
            own(n, p)
            n['card'] = p.effective_card(i, stop=s.get('element') if not s.get('from') else None)
            if s.get('hoist') and n['type'] == 'group' and n.get('children'):
                nodes.extend(n['children'])
            else:
                nodes.append(n)
        anchor = s.get('element') or (s['include'][0] if s.get('hoist') and len(s.get('include', [])) == 1 else None)
        if anchor:
            ap = main if s.get('element') else p
            e = ap.by_id.get(anchor)
            if e is None:
                sys.exit(f'error: {anchor} is not an element of {ap.pid}')
            ap.used.add(anchor)
            sec = {'label': s['label'], 'type': 'link' if s.get('link') else 'group', 'card': f"{e['min']}..{e['max']}",
                   'path': anchor, 'desc': s.get('desc') or ap.descs.get(anchor) or plain(e.get('short', ''))}
            if e.get('mustSupport'):
                sec['ms'] = True
            if s.get('link'):
                tps = [t for ty in e.get('type', []) for t in ty.get('targetProfile', [])]
                sec['target'] = b.target_text(dict.fromkeys(b.title_for(t) for t in tps)) or b.title_for(p.sd['url'])
        else:
            sec = {'label': s['label'], 'type': 'group', 'card': s.get('card'), 'desc': s.get('desc', '')}
        if nodes:
            sec['children'] = nodes
        if s.get('collapsed'):
            sec['collapsed'] = True
        for sg in s.get('subgroups', []):
            pool = sec.setdefault('children', [])
            moved = []
            for i in sg['ids']:
                mine = [c for c in pool if c.get('path') == i] or [p.node(i)]
                for c in mine:
                    own(c, p)
                moved += mine + [c for c in pool if (c.get('path') or '').startswith(i + '.')]
            first = next((k for k, c in enumerate(pool) if c in moved), len(pool))
            sec['children'] = [c for c in pool if c not in moved]
            group = {'label': sg['label'], 'type': 'group', 'card': None, 'desc': sg.get('desc', ''), 'children': moved}
            if sg.get('collapsed'):
                group['collapsed'] = True
            sec['children'].insert(min(first, len(sec['children'])), group)
        p.prune_fx(sec)
        owner.setdefault(id(sec), (ap if anchor else p, sec))
        sections.append(sec)

    # anything Must Support or mandatory at the top level that no section placed
    leftovers = []
    for pid in ([view['profile']] if view.get('sections') else []) + view.get('coverage', []):
        p = prof(pid)
        root = p.els[0]['id']
        for e in p.children(root):
            if p.visible(e) and e['id'] not in p.used:
                leftovers.append(p.node(e['id']))
                p.prune_fx(leftovers[-1])
                own(leftovers[-1], p)
                print(f"warning: {view['id']}: {e['id']} is not placed in any section; added to 'Other'", file=sys.stderr)
    if leftovers:
        sections.append({'label': 'Other', 'type': 'group', 'card': None,
                         'desc': 'Elements not yet placed in a section in views.json.', 'children': leftovers})

    sd = main.sd
    model = {k: view[k] for k in ('id', 'title', 'sub', 'icon', 'kind', 'concept', 'purpose', 'use', 'misuse', 'keywords', 'featured') if k in view}
    model.update({
        'description': view.get('description') or plain(sd.get('description', '')),
        'purpose': view.get('purpose') or plain(sd.get('purpose', '')),
        'resource': view.get('resource') or sd.get('type') or main.els[0]['path'],
        'profile': sd['url'],
        'version': sd.get('version', ''),
        'status': sd.get('status', ''),
        'experimental': sd.get('experimental', False),
        'publisher': sd.get('publisher', ''),
        'igPage': view.get('igPage') or f"StructureDefinition-{sd['id']}.html",
        'base': b.base_of(sd),
        'example': main.example_ref,
        'examplePage': b.example_page(main.example_ref, main.example),
        # what the example is, for readers, in place of its Type/id
        'exampleName': main.example and clip(b.summarize(main.example) or '', 80) or None,
        'root': {'label': view.get('rootLabel', view['title']), 'type': 'group', 'card': '1..1', 'children': sections},
    })
    if view['kind'] != 'use-case':
        # every element of the profile, for those who want more than the supported ones
        whole = Profile(b, main.pid, config(main.pid), everything=True)
        whole.example, whole.example_ref = main.example, main.example_ref
        everything = top(whole)
        if everything != sections:
            model['all'] = dict(model['root'], children=everything)
    if view.get('steps'):
        model['steps'] = view['steps']
    if view['kind'] == 'use-case':
        model['uses'] = [[b.sd_title(profiles[pid].sd), f'StructureDefinition-{pid}.html'] for pid in profiles]
        refs = list(dict.fromkeys(r for r in [main.example_ref] + [p.example_ref for p in profiles.values()] if r))
        if len(refs) > 1:
            model['examples'] = [[r, b.example_page(r, main.example), clip(b.summarize(x) or '', 80) if x else None] for r in refs for x in [b.find_instance(r, main.example)]]
    trees = [model['root']] + ([model['all']] if 'all' in model else [])
    for t in trees:
        undouble(t, owner)
    shown = [{} for _ in trees]
    for t, sh in zip(trees, shown):
        walk(t, lambda n: n.get('path') and sh.setdefault((id(owner.get(id(n), (None,))[0]), n['path']), []).append(n))
    if 'all' in model:
        # the whole profile's nodes belong to its own Profile; rules are matched against the main one
        for k in [k for k in shown[1] if k[0] == id(whole)]:
            shown[1].setdefault((id(main), k[1]), []).extend(shown[1].pop(k))
    rules = []
    for p in [main] + [p for p in profiles.values() if p is not main]:
        head = '' if p is main else b.sd_title(p.sd) + ': '
        found = p.rules()
        root = p.els[0]['id']
        # the profile's own rules go on the overview, a field's on its row; a field rule the profile also states is shown once
        whole = {text for eid, text in found if eid == root}
        for eid, text in found:
            if eid != root and text in whole:
                continue
            # the field the element is drawn in: Patient.name for Patient.name.family, an extension for its value
            field = eid
            while field.count('.') > 1 and not re.search(r'\.(modifierE|e)xtension:[^.]*$', field) and [
                    t.get('code') for t in (p.by_id.get(field.rpartition('.')[0]) or {}).get('type', [])] not in ([], ['BackboneElement'], ['Element']):
                field = field.rpartition('.')[0]
            name = p.label(p.by_id[field]) if field in p.by_id else humanize(field.rpartition('.')[2].split(':')[-1])
            placed = False
            for sh in shown if eid != root else []:
                # Key elements leave out technical elements, and their rules with them
                if sh is shown[0] and eid in p.by_id and p.technical(p.by_id[eid]):
                    continue
                hit, at = hits(sh, p, eid)
                if not hit:
                    continue
                # a slice's rule is not shown above it, on the element it slices, where it would read as a rule on every repeat, e.g. a
                # Bundle's Observation entry rule on all its entries; a choice's type slices are the choice itself
                fsegs, asegs = field.split('.'), at.split('.')
                if len(asegs) <= len(fsegs) and any(':' in s and '[x]:' not in s for i, s in enumerate(fsegs[len(asegs) - 1:], len(asegs) - 1)
                                                    if i >= len(asegs) or s != asegs[i]):
                    continue
                # a choice drawn as a group with a part per type shares its path: the rule goes on the group
                inner = {id(c) for n in hit for c in n.get('children') or [] if c in hit}
                hit = [n for n in hit if id(n) not in inner]
                # shown on a row above its own field, a rule says what it is about
                note = 'Rule: ' + ('' if at == field or at.startswith((field + '.', field + ':')) else name + ': ') + text
                for n in hit:
                    placed = True
                    add_rule(n.setdefault('values', []), note)
            if not placed:
                at = '' if eid == root else name + ': '
                add_rule(rules, head + at + text)
    if rules:
        model['rules'] = rules
    for t in trees:
        # only a coded field offers options, and one whose options were cut down to a few, or fixed, has no more of them to load
        walk(t, lambda n: n.update(vs={k: v for k, v in n['vs'].items() if k != 'codes'})
             if (n.get('vs') or {}).get('codes') and not (n.get('more') and n.get('type') == 'coded') else None)
    uid = 0

    def assign(n):
        nonlocal uid
        n['uid'] = f"{view['id']}-{uid}"
        uid += 1
    for t in trees:
        walk(t, assign)
    return model


def add_rule(out, note):
    """Adds a rule to a list once: a rule stated both as a warning and as an error is listed once, as the error."""
    weak = note + ' (recommended)'
    if note in out or note.endswith(' (recommended)') and note[:-len(' (recommended)')] in out:
        return
    if weak in out:
        out[out.index(weak)] = note
    else:
        out.append(note)


def hits(shown, p, eid):
    """The nodes a rule on an element is shown at, and their element id: the element (or a choice's type slices), or else the nearest shown one above it."""
    cur = eid
    while '.' in cur:
        for at in [cur] + ([cur.rpartition(':')[0]] if ':' in cur.rpartition('.')[2] else []):
            if shown.get((id(p), at)):
                return shown[(id(p), at)], at
        if cur.endswith('[x]'):
            # a choice shown only as its type slices, e.g. effective[x]:effectiveDateTime
            typed = [n for (o, path), ns in shown.items() if o == id(p) and path.startswith(cur + ':') and '.' not in path[len(cur):] for n in ns]
            if typed:
                return typed, cur
        cur = cur.rpartition('.')[0]
    return [], None


def auto_view(b, sd):
    typ = sd.get('type') or sd['snapshot']['element'][0]['path'].split('.')[0]
    if sd.get('kind') == 'logical':
        # a logical model's type is its own address: its initials stand for it
        title = b.sd_title(sd)
        icon = ''.join(w[0] for w in re.findall(r'[^\W\d_]+', title)[:2]).upper() or 'LM'
        return {'id': sd['id'], 'title': title, 'sub': typ.rstrip('/').rpartition('/')[2], 'kind': 'logical', 'icon': icon,
                'profile': sd['id'], 'concept': title}
    return {'id': sd['id'], 'title': b.sd_title(sd), 'sub': typ, 'kind': 'profile',
            'icon': ''.join(c for c in typ if c.isupper())[:2] if sum(c.isupper() for c in typ) > 1 else typ[:2],
            'profile': sd['id'], 'concept': b.sd_title(sd)}


def views_for(b, cfg, args):
    """The views of one language and the page facts they share."""
    views = [dict(v, featured=True, kind=v.get('kind', 'profile')) for v in cfg.get('views', [])]

    def named(pid):
        sd = b.sds[pid]
        title = sd.get('title') or sd.get('name')
        return f'{title} ({pid})' if title and title != pid else pid
    keep = []
    for v in views:
        bare = [pid for pid in dict.fromkeys([v['profile']] + [s['from'] for s in v.get('sections', []) if s.get('from')] + v.get('coverage', []))
                if pid in b.sds and 'snapshot' not in b.sds[pid]]
        if bare:
            warn(f"view {v['id']} is left out: {', '.join(named(x) for x in bare)} has no snapshot (build the guide to make one)")
        else:
            keep.append(v)
    curated = {v['id'] for v in views} | {v['profile'] for v in views if v.get('kind') != 'use-case'}
    views = keep
    if not args.no_auto and cfg.get('autoProfiles', True):
        bare = []
        for sd in sorted(b.sds.values(), key=lambda x: (x.get('type', ''), x.get('title') or x.get('name', ''))):
            if ((sd.get('derivation') == 'constraint' and sd.get('kind') == 'resource' or sd.get('kind') == 'logical') and not sd.get('abstract')
                    and sd['id'] not in curated):
                if 'snapshot' in sd:
                    views.append(auto_view(b, sd))
                else:
                    bare.append((sd['id'], sd.get('kind') == 'logical'))
        bare = [x for x in bare if not args.only or x[0] in args.only.split(',')]
        if bare:
            logical = sum(x[1] for x in bare)
            what = ('logical model' if logical == len(bare) else 'resource profiles and logical model' if logical else 'resource profile') + (
                ' has no snapshot and gets' if len(bare) == 1 else 's have no snapshot and get')
            warn(f"{len(bare)} {what} no view (build the guide to make one):" + ''.join(f'\n  {named(x)}' for x, _ in sorted(bare)))
    if args.only:
        keep = set(args.only.split(','))
        views = [v for v in views if v['id'] in keep or v['profile'] in keep]
    if not views:
        if args.no_auto or not cfg.get('autoProfiles', True):
            sys.exit(f'error: no curated view matches --only {args.only}' if args.only else 'error: no curated views, and automatic views are off')
        sys.exit(f'error: no resource profiles or logical models with snapshots in {args.output_dir}' + (f' match --only {args.only}' if args.only else ''))
    models = [build_view(b, v, cfg.get('profiles')) for v in views]

    pkg = b.pkg
    guide = cfg.get('guideName') or b.ig.get('title') or b.ig.get('name') or pkg.get('title') or package_words(pkg.get('name'), pkg.get('description')) or 'this guide'
    meta = {
        'title': cfg.get('title') or (f'{guide} clinical views' if same_lang(LANG, 'en') else ''),
        'intro': cfg.get('intro', ''),
        'guideName': guide,
        'languages': cfg.get('languages', []),
        'igUrl': cfg['igUrl'].rstrip('/') + '/' if cfg.get('igUrl') else '',
        'igVersion': pkg.get('version') or b.ig.get('version', ''),
        'built': re.sub(r'^(\d{4})(\d\d)(\d\d).*', r'\1-\2-\3', pkg.get('date', '')),
        'lang': LANG,
    }
    if cfg.get('strings'):
        meta['strings'] = cfg['strings']
    return models, meta


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('--output-dir', default='output', help='IG publisher output folder (default: output)')
    ap.add_argument('--config', help='curated views and wording, e.g. views.json; optional')
    ap.add_argument('-o', '--out', default='temp/clinical-views/clinical-views.html')
    ap.add_argument('--packages', action='append', metavar='DIR',
                    help='FHIR package cache to read dependency value sets from; repeatable (default: ~/.fhir/packages)')
    ap.add_argument('--only', help='comma-separated view or profile ids to include')
    ap.add_argument('--no-auto', action='store_true', help='only the curated views, no view per profile')
    ap.add_argument('--ig', metavar='ASSETS',
                    help='write the views for use inside the guide: the script, styles and per-profile data into ASSETS '
                         '(e.g. input/images/clinical-views) and Jekyll includes into --includes')
    ap.add_argument('--page', action='store_true',
                    help="with --ig, also write the clinical-views.html include for a page listing every view, "
                         "linked from each profile's tab")
    ap.add_argument('--includes', default='input/includes', help='where --ig writes its includes (default: input/includes)')
    ap.add_argument('--pagecontent', default='input/pagecontent',
                    help="where --ig adds each profile's clinical view to its intro (default: input/pagecontent)")
    ap.add_argument('--fragment', action='store_true', help='omit the html/head/body skeleton (for hosts that add their own)')
    ap.add_argument('--external-script', action='store_true',
                    help='write the script to a .js file beside the page (the IG publisher rejects inline scripts)')
    ap.add_argument('--lang', help="comma-separated languages to write, the guide's own first, e.g. en,sv "
                                   "(default: the guide's languages from its i18n parameters)")
    args = ap.parse_args()

    global LANG, DEFAULT_LANG
    raw = load(Path(args.config)) if args.config else {}
    b = Build(args.output_dir, raw.get('titlePrefix', ''), args.packages)
    langs = [x.strip() for x in args.lang.split(',') if x.strip()] if args.lang else guide_languages(b.ig)
    built = []
    for lang in langs:
        LANG, DEFAULT_LANG = lang, langs[0]
        if lang != 'en' or DEFAULT_LANG != 'en':
            b = Build(args.output_dir, raw.get('titlePrefix', ''), args.packages)
        cfg = dict(in_language({k: v for k, v in raw.items() if k != 'strings'}, langs), strings=raw.get('strings'))
        built.append((lang, *views_for(b, cfg, args)))
    if args.ig:
        write_ig(built, Path(args.ig), Path(args.includes), Path(args.pagecontent), args.page)
        return
    # the options of long value sets, in files beside the page that its form loads when such a field is first used
    codes = Path(args.out).with_name(Path(args.out).stem + '-codes')
    refs = write_codes(codes, [m for _, ms, _ in built for m in ms])
    for lang, models, meta in built:
        out = Path(args.out) if lang == langs[0] else Path(args.out).with_name(f"{Path(args.out).stem}.{lang}{Path(args.out).suffix}")
        write_page(models, dict(meta, codes=codes.name + '/') if refs else meta, out, args)


def write_codes(folder, models):
    """Writes a script per long value set the models' fields refer to, which adds its options to window.CV_CODES, and removes
    the folder's other scripts. Returns the names written."""
    refs = []
    for m in models:
        for t in ('root', 'all'):
            if m.get(t):
                walk(m[t], lambda n: refs.append(n['vs']['codes']) if (n.get('vs') or {}).get('codes') else None)
    refs = sorted(set(refs))
    if refs:
        folder.mkdir(parents=True, exist_ok=True)
    for ref in refs:
        text = f"(window.CV_CODES = window.CV_CODES || {{}})[{json.dumps(ref)}] = {json.dumps(CODE_LISTS[ref], ensure_ascii=False, separators=(',', ':'))};\n"
        f = folder / f'{ref}.js'
        if not f.exists() or f.read_text(encoding='utf-8') != text:
            f.write_text(text, encoding='utf-8')
    if folder.is_dir():
        for f in folder.glob('*.js'):
            if f.stem not in refs:
                f.unlink()
        if not any(folder.iterdir()):
            folder.rmdir()
    if refs:
        size = sum((folder / f'{r}.js').stat().st_size for r in refs)
        print(f"wrote {folder}/: {len(refs)} code lists, {size // 1024} KB")
    return refs


def write_page(models, meta, out, args):
    html = (HERE / 'template.html').read_text(encoding='utf-8')
    html = html.replace('<title>Clinical views</title>', f"<title>{escape(meta['title'] or meta['guideName'])}</title>")
    data = json.dumps({'models': models, 'meta': meta}, ensure_ascii=False).replace('<', '\\u003c')
    html = html.replace('/*__DATA__*/null', data)
    if not args.fragment:
        head, sep, body = html.partition('</style>')
        html = (f'<!doctype html>\n<html lang="{escape(meta["lang"])}">\n<head>\n<meta charset="utf-8" />\n'
                '<meta name="viewport" content="width=device-width, initial-scale=1" />\n'
                f'{head}{sep}\n</head>\n<body>{body}</body>\n</html>\n')
    out.parent.mkdir(parents=True, exist_ok=True)
    if args.external_script:
        before, _, rest = html.rpartition('<script>')
        script, _, after = rest.partition('</script>')
        script = script.lstrip('\n')
        out.with_suffix('.js').write_text(script, encoding='utf-8')
        html = f'{before}<script src="{out.with_suffix(".js").name}"></script>{after}'
    out.write_text(html, encoding='utf-8')
    featured = ', '.join(f"{m['id']}: {sum(1 for _ in iter_leaves(m['root']))} elements" for m in models if m.get('featured'))
    size = f"{len(html) // 1024} KB" + (f" + {out.with_suffix('.js').name} {len(script) // 1024} KB" if args.external_script else '')
    print(f"wrote {out}: {len(models)} views ({featured or 'none curated'}), {size}")

IG_VARS = """
  --bg: transparent; --panel: #ffffff; --bar: #f2f2f2; --bar-ink: #333333; --line: #dddddd;
  --accent: var(--navbar-bg-color, #2c5d8f); --accent-ink: #ffffff; --accent-soft: color-mix(in srgb, var(--accent) 10%, #ffffff);
  --link: var(--link-color, #1a6fb5); --link-soft: color-mix(in srgb, var(--link) 10%, #ffffff);
  --shadow: none; --font: inherit; --font-cond: inherit;
"""
IG_BASE = """
.cv h1, .cv h2, .cv h3, .cv h4 { counter-reset: none; border: 0; padding: 0; margin: 0; font-family: inherit; line-height: 1.3; }
.cv h1::before, .cv h2::before, .cv h3::before, .cv h4::before { content: none; }
.cv label { font-weight: inherit; margin: 0; max-width: none; }
.cv code { color: inherit; background: none; padding: 0; }
.cv a { color: var(--link-color, #1a6fb5); }
.cv [hidden] { display: none !important; }
.cv-host { contain: inline-size; }
.cv .side code { white-space: normal; overflow-wrap: anywhere; }
#tabs-clinical { container: cv-tab / inline-size; }
@container cv-tab (max-width: 640px) { #tabs-clinical .cv { margin-inline: -13px; } }
"""


def scope_css(css):
    """The template's page styles, scoped to .cv and taking the guide's colours and fonts; no dark mode, since the guide has none."""
    css = re.sub(r'/\*.*?\*/', '', re.sub(r'@import url\([^)]*\);', '', css), flags=re.S)
    out, i = [], 0
    while i < len(css):
        j = css.find('{', i)
        if j < 0:
            break
        head = css[i:j].strip()
        depth, k = 1, j + 1
        while depth:
            depth += {'{': 1, '}': -1}.get(css[k], 0)
            k += 1
        body = css[j + 1:k - 1]
        i = k
        if head.startswith(('@media', '@container')):
            if 'prefers-color-scheme' not in head:
                out.append(f'{head} {{\n{scope_css(body)}\n}}')
        elif head == ':root':
            out.append('.cv {' + body.rstrip() + IG_VARS + '}')
        elif head.startswith(':root') or head == '.wrap':
            continue
        else:
            sels = []
            for sel in head.split(','):
                sel = sel.strip()
                sels.append({'*': '.cv, .cv *', 'body': '.cv'}.get(sel, f'.cv {sel}'))
            out.append(f"{', '.join(sels)} {{{body}}}")
    return '\n'.join(out)


def app_files():
    """The app's stylesheet and script for use inside a guide, the same for every guide and language."""
    tpl = (HERE / 'template.html').read_text(encoding='utf-8')
    css = tpl[tpl.index('<style>') + 7:tpl.index('</style>')]
    script = tpl[tpl.rindex('<script>') + 8:tpl.rindex('</script>')].lstrip('\n')
    script = script.replace('const DATA = /*__DATA__*/null;', 'const DATA = window.CV_DATA;')
    # the stylesheet sits beside the script; a script tag with data-cv-data loads the data file for the page's language first
    loader = ("(() => {\n"
              "const s = document.currentScript;\n"
              "if (s && !document.getElementById('cv-css')) {\n"
              "  const l = document.createElement('link'); l.id = 'cv-css'; l.rel = 'stylesheet'; l.href = s.src.replace(/[^/]*$/, 'app.css');\n"
              "  document.head.appendChild(l); }\n"
              "const run = () => {\n")
    starter = ("};\n"
               "const file = s && s.dataset.cvData;\n"
               "if (!file) return run();\n"
               "const page = (document.documentElement.lang || '').toLowerCase(), langs = (s.dataset.cvLangs || '').split(',').filter(Boolean);\n"
               "const sub = langs.find(x => x.toLowerCase() === page) || langs.find(x => x.toLowerCase() === page.split('-')[0]);\n"
               "const add = (dir, fallback) => { const d = document.createElement('script'); d.src = s.src.replace(/[^/]*$/, dir + file);\n"
               "  d.onload = run; if (fallback) d.onerror = () => add('', false); document.head.appendChild(d); };\n"
               "add(sub ? sub + '/' : '', !!sub);\n"
               "})();\n")
    return scope_css(css) + IG_BASE, loader + script + starter


def write_ig(built, assets, includes, pagecontent, page=False):
    """The views for use inside the guide: a Clinical View tab on each profile's page and, with page, the include of a page
    listing every view. A language other than the guide's own gets its data files in ASSETS/<lang>/."""
    assets.mkdir(parents=True, exist_ok=True)
    includes.mkdir(parents=True, exist_ok=True)
    css, js = app_files()
    (assets / 'app.css').write_text(css, encoding='utf-8')
    (assets / 'app.js').write_text(js, encoding='utf-8')
    langs = [lang for lang, _, _ in built]
    models = built[0][1]
    rel = assets.name
    # the options of long value sets, for every language, loaded by the form when such a field is first used
    codes = write_codes(assets / 'codes', [m for _, ms, _ in built for m in ms])
    for lang, ms, meta in built:
        folder = assets if lang == langs[0] else assets / lang
        folder.mkdir(parents=True, exist_ok=True)
        # the build date would change the committed files on every rebuild
        meta = {k: v for k, v in meta.items() if k != 'built'}
        if codes:
            meta['codes'] = f'{rel}/codes/'
        data = lambda xs: 'window.CV_DATA = ' + json.dumps({'models': xs, 'meta': meta}, ensure_ascii=False).replace('<', '\\u003c') + ';\n'
        if page:
            (folder / 'all.js').write_text(data(ms), encoding='utf-8')
        for m in ms:
            (folder / f"{m['id']}.js").write_text(data([m]), encoding='utf-8')
        keep = {'app.js', *(['all.js'] if page else [])} | {f"{m['id']}.js" for m in ms}
        for f in folder.glob('*.js'):
            if f.name not in keep:
                f.unlink()
                print(f"removed {f}")
    others = ','.join(langs[1:])
    scripts = (lambda f: f'<script src="{rel}/app.js" data-cv-data="{escape(f)}" data-cv-langs="{escape(others)}"></script>\n') if others else (
        lambda f: f'<script src="{rel}/{escape(f)}"></script>\n<script src="{rel}/app.js"></script>\n')
    shell = ('<div class="sheet">\n  <div class="titlebar" id="titlebar"{hide}></div>\n'
             '  <nav class="views" role="tablist" aria-label="View" id="views"></nav>\n  <div class="pane" id="pane"></div>\n</div>')
    listing = includes / 'clinical-views.html'
    if page:
        listing.write_text(
            '<div class="cv-host">\n<div class="cv" data-cv="page">\n'
            '<nav class="models" role="tablist" aria-label="Clinical model" id="models"></nav>\n' + shell.format(hide='') + '\n</div>\n'
            + scripts('all.js') + '</div>\n', encoding='utf-8')
    elif listing.exists():
        listing.unlink()
        print(f"removed {listing}; pass --page to keep the page listing every view")
    link = ' data-cv-all="clinical-views.html"' if page else ''
    for m in models:
        (includes / f"clinical-view-{m['id']}.html").write_text(
            '<div class="cv-host">\n<h3 id="clinical-view" data-cv-t="heading">Clinical view</h3>\n'
            '<p data-cv-t="profileIntro">The elements of this profile as clinicians see them: a data table, a mind map and a form preview.</p>\n'
            f'<div class="cv" data-cv="profile" data-cv-model="{escape(m["id"])}"{link}>\n'
            '<nav id="models" hidden="hidden"></nav>\n' + shell.format(hide=' hidden="hidden"') + '\n</div>\n'
            + scripts(f"{m['id']}.js") + '</div>\n', encoding='utf-8')
    print(f"wrote {assets}/ (app.js, app.css, {'all.js, ' if page else ''}{len(models)} profile data files"
          + (f", the same in {', '.join(f'{x}/' for x in langs[1:])}" if others else '') + ") and "
          f"{includes}/{'clinical-views.html + ' if page else ''}{len(models)} clinical-view-*.html includes")
    keep = {f"clinical-view-{m['id']}.html" for m in models}
    for f in includes.glob('clinical-view-*.html'):
        if f.name not in keep:
            f.unlink()
            print(f"removed {f}")
    for m in models:
        if m.get('igPage') != f"StructureDefinition-{m['id']}.html":
            continue
        intro, line = pagecontent / f"StructureDefinition-{m['id']}-intro.md", f"{{% include clinical-view-{m['id']}.html %}}"
        text = intro.read_text(encoding='utf-8') if intro.exists() else ''
        if line not in text:
            intro.write_text(text + ('\n' if text and not text.endswith('\n') else '') + ('\n' if text else '') + line + '\n', encoding='utf-8')
            print(f"added the clinical view to {intro}")

def iter_leaves(n):
    if n.get('children'):
        for c in n['children']:
            yield from iter_leaves(c)
    else:
        yield n


if __name__ == '__main__':
    main()
