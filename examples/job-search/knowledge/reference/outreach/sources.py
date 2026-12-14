"""An example of the file Beacon's Outreach page reads a deployment's lead lists through, here for a job search.

Beacon keeps only the generic page (hub/outreach.py); each deployment keeps this file in its own notes checkout at
knowledge/reference/outreach/sources.py, next to its lists, so the code holds no one's leads. Beacon loads it fresh
whenever it changes and calls:
  LABELS      group id -> the name the page shows, in the order the groups show
  FEEDS       group id -> the jobs that keep the list fresh ({job, what}; job = its name on /machines)
  WATCHED     paths (relative to the notes checkout) whose change rebuilds the page
  watched(o)  absolute paths in other checkouts (o.repo('<repo>/<path>')) whose change rebuilds the page
  readers(o)  the list readers, in order; each returns leads built with o.lead(...)

Run the page on this example: OUTREACH_BRAIN=examples/job-search (see README "Outreach and the job search").
Everything here is made up.
"""
import json
import re

LIST = 'knowledge/reference/outreach/roles.json'

LABELS = {'job-search': 'Job search'}
FEEDS = {'job-search': [
    {'job': 'job-scout', 'what': 'Every night: finds new roles on the boards, a model rates the fit'},
    {'job': 'job-ad-check', 'what': 'Every morning: opens every ad, marks closed ones, reads when each went up'},
]}
WATCHED = [LIST]

AI_RANK = ['native', 'daily', 'mentioned', 'none']  # how much AI an ad asks for, read from the ad itself
AI_WORD = {'native': 'AI-native', 'daily': 'AI daily', 'mentioned': 'AI mentioned', 'none': 'No AI'}
FIT_WORD = {'high': 'Fits well', 'mid': 'Fits partly', 'low': 'Weak fit'}


def readers(o):
    return [lambda: jobs(o)]


def _facets(firm):
    """The chip rows the page filters by: where, which field, whether a role is open (a card can hold several)."""
    text = ' '.join([firm['town'], *[r.get('where', '') for r in firm['roles']]]).lower()
    where = [w for w, pat in (('Remote', r'remote'), ('Rivertown', r'rivertown')) if re.search(pat, text)] or ['Elsewhere']
    titles = ' '.join(r['title'] for r in firm['roles']).lower()
    field = ['Economy & business' if re.search(r'financ|controll|account', titles) else 'IT' if titles else 'Other']
    open_ = [r for r in firm['roles'] if r.get('live') != 'closed']
    role = ['Open role'] if open_ else ['Ad closed'] if firm['roles'] else ['No open role']
    ai = sorted({AI_WORD[r['ai']] for r in firm['roles'] if r.get('ai')}, key=list(AI_WORD.values()).index)
    return {'Where': where, 'Field': field, 'Open role': role, 'AI': ai or (['Not rated'] if firm['roles'] else [])}


def _moves(firm, ad_closed):
    """The buttons a card offers; a tap files the brief as a task for the task agent (it drafts, never sends)."""
    if ad_closed:
        return [{'id': 'drop', 'label': 'Drop it', 'icon': 'x', 'task': f"Drop {firm['name']}: the ad closed",
                 'brief': '## Goal\nTake the firm off the to-do list: its ad closed.'}]
    if firm['status'] == 'not contacted':
        return [{'id': 'draft', 'label': 'Write the draft', 'icon': 'pen', 'primary': True,
                 'task': f"Write the application draft for {firm['name']}", 'brief': '## Goal\nA ready-to-send application.'}]
    if firm['status'] == 'drafted':
        return [{'id': 'redraft', 'label': 'Rewrite the draft', 'icon': 'pen', 'task': f"Rewrite the draft for {firm['name']}",
                 'brief': '## Goal\nA better draft, from his note on the card.'}]
    return []


def jobs(o):
    """One card per firm: what it does, the chance and why, its open roles with fit, AI level and whether the ad is
    still open, and the drafted mail when there is one."""
    out = []
    for firm in json.loads(o.read(o.p(LIST)))['firms']:
        roles = firm['roles']
        ad_closed = bool(roles) and all(r.get('live') == 'closed' for r in roles)
        detail = []
        if firm.get('draft'):  # a 'mail' section draws as the mail itself, with copy buttons
            d = firm['draft']
            detail.append({'title': 'The mail', 'rows': [], 'mail': {'firm': firm['name'], 'where': '', **d}})
        if roles:
            detail.append({'title': 'Open roles', 'rows': [
                {'text': r['title'], 'url': r.get('url', ''), 'fit': r.get('fit', ''), 'ai': r.get('ai', ''),
                 'ai_quote': r.get('ai_quote', ''), 'posted': r.get('posted', ''), 'live': r.get('live', ''),
                 'closed_since': r.get('closed_since', ''), 'checked': r.get('checked', ''),
                 'field': _facets({**firm, 'roles': [r]})['Field'][0],
                 'note': ' · '.join(filter(None, [FIT_WORD.get(r.get('fit'), ''), r.get('where'), r.get('source')]))}
                for r in roles]})
        if firm.get('person'):
            detail.append({'title': 'Contact', 'rows': [{'label': 'Person', 'text': firm['person']}]})
        rated = sorted((r for r in roles if r.get('ai')), key=lambda r: AI_RANK.index(r['ai']))
        live = [r['posted'] for r in roles if r.get('posted') and r.get('live') != 'closed']
        out.append(o.lead(
            name=firm['name'], project='job-search', town=firm['town'], web=firm['web'],
            segment=roles[0]['title'] if roles else 'no open role', know=o.clip(firm['know'], 140),
            status=firm['status'], touched=firm['touched'], person=firm['person'],
            next="Don't send: the ad closed" if ad_closed and firm['status'] != 'sent' else '',
            chance=firm['chance'], chance_why=firm['chance_why'], detail=detail,
            ad='closed' if ad_closed else '', facets=_facets(firm),
            ai=rated[0]['ai'] if rated else '', ai_why=rated[0]['ai_quote'] if rated else '',
            posted=max(live, default='unknown' if roles else ''),
            moves=_moves(firm, ad_closed)))
    return out
