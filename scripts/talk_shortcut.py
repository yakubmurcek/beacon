# pyright: strict
"""Build the talk-mode iOS Shortcut (spike, docs/reference.md "Talk mode"): wake the own voice, dictate, then speak back what was
heard plus the brief, one sentence per /api/talk/say call (a whole brief in one call jams the single-GPU voice).

    python3 scripts/talk_shortcut.py <hub-url> out/unsigned.shortcut
    shortcuts sign --mode people-who-know-me --input out/unsigned.shortcut --output out/Talk.shortcut
    open out/Talk.shortcut        # imports it; iCloud carries it to the phone

No token inside: the hub knows the owner's phone by its tailnet login (`task_writer`).
"""
import plistlib
import sys
import uuid
from typing import Any

HUB = sys.argv[1].rstrip('/')
OBJ = '￼'


def uid() -> str:
    return str(uuid.uuid4()).upper()


def out(u: str, name: str) -> dict[str, Any]:
    return {'OutputUUID': u, 'OutputName': name, 'Type': 'ActionOutput'}


def attach(ref: dict[str, Any]) -> dict[str, Any]:
    return {'Value': ref, 'WFSerializationType': 'WFTextTokenAttachment'}


def text(s: str, refs: dict[int, dict[str, Any]] | None = None) -> dict[str, Any]:
    """A text field; refs = {index: ref} for each placeholder in s."""
    v: dict[str, Any] = {'string': s}
    if refs:
        v['attachmentsByRange'] = {f'{{{i}, 1}}': r for i, r in refs.items()}
    return {'Value': v, 'WFSerializationType': 'WFTextTokenString'}


def json_body(items: list[dict[str, Any]]) -> dict[str, Any]:
    return {'Value': {'WFDictionaryFieldValueItems': items}, 'WFSerializationType': 'WFDictionaryFieldValue'}


def post(u: str, path: str, items: tuple[dict[str, Any], ...] = ()) -> dict[str, Any]:
    return {'WFWorkflowActionIdentifier': 'is.workflow.actions.downloadurl',
            'WFWorkflowActionParameters': {'UUID': u, 'WFURL': HUB + path, 'WFHTTPMethod': 'POST',
                                           'WFHTTPBodyType': 'JSON', 'WFJSONValues': json_body(list(items)),
                                           'ShowHeaders': True,
                                           'WFHTTPHeaders': json_body([{'WFItemType': 0, 'WFKey': text('X-Talk-Device'),
                                                                        'WFValue': text('siri')}])}}


u_warm, u_dict, u_brief, u_say, u_all, u_lines, u_split, u_clip = (uid() for _ in range(8))
g_each = uid()
repeat_item: dict[str, Any] = {'Type': 'Variable', 'VariableName': 'Repeat Item'}

actions: list[dict[str, Any]] = [
    post(u_warm, '/api/talk/warm'),
    {'WFWorkflowActionIdentifier': 'is.workflow.actions.dictatetext',
     'WFWorkflowActionParameters': {'UUID': u_dict, 'WFDictateTextStopListening': 'After Pause'}},
    post(u_brief, '/api/talk/brief'),
    {'WFWorkflowActionIdentifier': 'is.workflow.actions.getvalueforkey',
     'WFWorkflowActionParameters': {'UUID': u_say, 'WFInput': attach(out(u_brief, 'Contents of URL')),
                                    'WFDictionaryKey': 'say'}},
    # "You said: <dictated>. <brief>"  (placeholders at UTF-16 index 10 and 13)
    {'WFWorkflowActionIdentifier': 'is.workflow.actions.gettext',
     'WFWorkflowActionParameters': {'UUID': u_all, 'WFTextActionText': text(
         f'You said: {OBJ}. {OBJ}', {10: out(u_dict, 'Dictated Text'), 13: out(u_say, 'Dictionary Value')})}},
    {'WFWorkflowActionIdentifier': 'is.workflow.actions.text.replace',
     'WFWorkflowActionParameters': {'UUID': u_lines, 'WFInput': text(OBJ, {0: out(u_all, 'Text')}),
                                    'WFReplaceTextFind': r'([.?!])\s+', 'WFReplaceTextReplace': '$1\n',
                                    'WFReplaceTextRegularExpression': True}},
    {'WFWorkflowActionIdentifier': 'is.workflow.actions.text.split',
     'WFWorkflowActionParameters': {'UUID': u_split, 'text': text(OBJ, {0: out(u_lines, 'Updated Text')}),
                                    'WFTextSeparator': 'New Lines'}},
    {'WFWorkflowActionIdentifier': 'is.workflow.actions.repeat.each',
     'WFWorkflowActionParameters': {'GroupingIdentifier': g_each, 'WFControlFlowMode': 0,
                                    'WFInput': attach(out(u_split, 'Split Text'))}},
    post(u_clip, '/api/talk/say', ({'WFItemType': 0, 'WFKey': text('text'), 'WFValue': text(OBJ, {0: repeat_item})},)),
    {'WFWorkflowActionIdentifier': 'is.workflow.actions.playsound',
     'WFWorkflowActionParameters': {'WFInput': attach(out(u_clip, 'Contents of URL'))}},
    {'WFWorkflowActionIdentifier': 'is.workflow.actions.repeat.each',
     'WFWorkflowActionParameters': {'GroupingIdentifier': g_each, 'WFControlFlowMode': 2}},
]

shortcut: dict[str, Any] = {
    'WFWorkflowClientVersion': '2607.0.2',
    'WFWorkflowMinimumClientVersion': 900,
    'WFWorkflowMinimumClientVersionString': '900',
    'WFWorkflowIcon': {'WFWorkflowIconStartColor': 4282601983, 'WFWorkflowIconGlyphNumber': 59511},
    'WFWorkflowImportQuestions': [],
    'WFWorkflowTypes': [],
    'WFWorkflowInputContentItemClasses': ['WFStringContentItem'],
    'WFWorkflowHasShortcutInputVariables': False,
    'WFWorkflowActions': actions,
}
# NOSONAR(S8707) on the next line: the output path is the operator's own CLI argument (local script)
with open(sys.argv[2], 'wb') as f:  # NOSONAR
    plistlib.dump(shortcut, f, fmt=plistlib.FMT_BINARY)
