"""Build an editable handoff from visible native task evidence."""
import json

from .evidence import collaboration_text, review_json, tool_text

def visible_text(item):
    kind = item.get('type')
    if kind == 'userMessage':
        return 'User\n' + '\n'.join(c.get('text', '') for c in item.get('content', []) if c.get('type') == 'text')
    if kind == 'agentMessage':
        return 'Codex\n' + item.get('text', '')
    if kind == 'plan':
        return 'Proposed plan\n' + item.get('text', '')
    if kind == 'commandExecution':
        output, exit_code = item.get('aggregatedOutput'), item.get('exitCode')
        return ('Command\n' + item.get('command', '')
                + '\nStatus: ' + (item.get('status') or 'unknown')
                + '\nExit: ' + (str(exit_code) if exit_code is not None else 'not reported')
                + '\n' + (output if isinstance(output, str) else '[No command output reported.]'))
    if kind in ('mcpToolCall', 'dynamicToolCall'):
        return tool_text(item)
    if kind in ('collabAgentToolCall', 'subAgentActivity'):
        return collaboration_text(item)
    if kind == 'fileChange':
        return 'File changes\n' + '\n'.join(c.get('path', '') + '\n' + c.get('diff', '') for c in item.get('changes', []))
    return ''


def turn_text(turn):
    """Keep the reported outcome after a turn's partial messages and tools."""
    status, error = turn.get('status'), turn.get('error')
    fields = {key: error[key] for key in ('message', 'codexErrorInfo', 'additionalDetails')
              if key in error and error[key] is not None} if isinstance(error, dict) else {}
    if not (isinstance(status, str) and status) and not fields:
        return ''
    lines = ['Turn ' + str(turn.get('id') or 'unreported')]
    if isinstance(status, str) and status:
        lines.append('Status: ' + status)
    if fields:
        lines.extend(['Native error:', review_json(fields)])
    return '\n'.join(lines)


def _command_cwd_context(item):
    cwd = item.get('cwd')
    if item.get('type') != 'commandExecution' or not isinstance(cwd, str) or not cwd:
        return ''
    quoted = json.dumps(cwd, ensure_ascii=False).translate(
        {0x85: '\\u0085', 0x2028: '\\u2028', 0x2029: '\\u2029'})
    return 'Command working directory: ' + quoted


def build_handoff(thread, max_chars=24000):
    header = ('Continue the project task using this reviewed handoff. Check the current workspace before making further changes.\n\n'
              + 'Source thread: ' + thread['id'] + '\nWorking directory: ' + thread.get('cwd', '')
              + '\nSource provider: ' + thread.get('modelProvider', '') + '\n\n'
              + 'Goal / current request:\n[Edit this to state what you want completed next.]\n\n'
              + 'Completed:\n[Review the evidence below and record the useful completed work.]\n\n'
              + 'Remaining / constraints:\n[Edit before running.]\n\nVisible task evidence:\n')
    blocks = []
    for turn in thread.get('turns', []):
        for item in turn.get('items', []):
            text = visible_text(item)
            if text:
                context = _command_cwd_context(item)
                blocks.append(('Item ' + item['id'] + '\n' + (context + '\n\n' if context else '') + text))
        outcome = turn_text(turn)
        if outcome:
            blocks.append(outcome)
    kept, size, omitted = [], len(header), 0
    # Keep recent evidence in its original order, with an explicit cutoff.
    for block in reversed(blocks):
        available = max_chars - size - 240
        if available <= 0:
            omitted += 1
            continue
        if len(block) > available:
            block = block[:available] + '\n[This item was shortened at the handoff character limit.]'
        kept.insert(0, block)
        size += len(block) + 8
    cutoff = '\n\nEarlier visible items omitted: ' + str(omitted) + '. Character budget: ' + str(max_chars) + '.\n'
    return header + '\n\n---\n\n'.join(kept) + cutoff
