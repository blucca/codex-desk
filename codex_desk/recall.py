"""Literal local recall of opened Desk evidence and saved task preparation."""
from bisect import bisect_left, bisect_right
from contextlib import contextmanager
import json
import math
import os
from pathlib import Path
import re
import time
import unicodedata

from .handoff import visible_text
from .evidence import recall_tool_text
from .turn_records import unresolved_request_query


TOOL_PROJECTION = 1
TOOL_TYPES = ('mcpToolCall', 'dynamicToolCall')
MAX_ITEM_CHARS = 200_000
SNIPPET_CHARS = 420
VISIBLE_TYPES = frozenset(('userMessage', 'agentMessage', 'plan', 'commandExecution',
    'fileChange', 'mcpToolCall', 'dynamicToolCall', 'collabAgentToolCall', 'subAgentActivity'))
DELTA_TYPES = {'item/agentMessage/delta': 'agentMessage',
               'item/plan/delta': 'plan',
               'item/commandExecution/outputDelta': 'commandExecution'}
_ASCII_RUN = re.compile(r'[\x00-\x0c\x0e-\x7f]+')
_SGR = re.compile(r'\x1b\[[0-9;]*m')


def normalize(value):
    return unicodedata.normalize('NFKC', unicodedata.normalize('NFKC', value).casefold())


def lookup_normalize(value):
    return normalize(value.replace('\r\n', '\n'))


def _lookup_text(column, needle):
    # Only multiline lookups need CRLF equivalence; stored source text and
    # folded cache rows remain untouched, including preexisting indexes.
    return f'replace({column},char(13)||char(10),char(10))' if '\n' in needle else column


def _sgr_projection(value):
    """Recognize lower-case CSI SGR on original text, before case folding."""
    parts, positions, removed, start, size, total = [], [], [], 0, 0, 0
    for token in _SGR.finditer(value):
        part = value[start:token.start()]
        parts.append(part)
        size += len(part)
        total += token.end() - token.start()
        positions.append(size)
        removed.append(total)
        start = token.end()
    if not positions:
        return None
    parts.append(value[start:])
    return ''.join(parts), positions, removed


def _sgr_lookup(value):
    projected = _sgr_projection(value)
    return lookup_normalize(projected[0]) if projected is not None else None


_STRONG_PAIR = re.compile(r'(?<![\\*])\*\*([^*`<>\\\r\n]+?)\*\*(?!\*)')
_CONTAINER = re.compile(r'^ {0,3}(?:>[ \t]?|(?:[-+*]|[0-9]+[.)])[ \t])')
_FENCE = re.compile(r'^[ \t]*(`{3,}|~{3,})([^\r\n]*)')
_HTML = re.compile(r'<!--|<!|<\?|</?[A-Za-z][\w:-]*(?=[\s/>])')
_VOID_TAGS = frozenset(('area', 'base', 'br', 'col', 'embed', 'hr', 'img',
    'input', 'link', 'meta', 'param', 'source', 'track', 'wbr'))


def _merge_spans(spans):
    merged = []
    for left, right in sorted(spans):
        if merged and left <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(right, merged[-1][1]))
        else:
            merged.append((left, right))
    return merged


def _markup_regions(value):
    """Keep original inline pairs separate from other protected origins."""
    blocked, fence, base = [], None, 0
    for source_line in re.finditer(r'[^\n]*(?:\n|$)', value):
        line = source_line[0]
        if not line:
            continue
        body = line
        while match := _CONTAINER.match(body):
            body = body[match.end():]
        token = _FENCE.match(body)
        if fence is not None:
            blocked.append((base, base + len(line)))
            if (token and token[1][0] == fence[0] and len(token[1]) >= len(fence)
                    and not token[2].strip()):
                fence = None
        elif token:
            blocked.append((base, base + len(line)))
            fence = token[1]
        else:
            indent = 0
            for char in body:
                if char == ' ':
                    indent += 1
                elif char == '\t':
                    indent += 4 - indent % 4
                else:
                    break
            if indent >= 4:
                blocked.append((base, base + len(line)))
        base += len(line)
    starts = [span[0] for span in blocked]
    def inside(position):
        at = bisect_right(starts, position) - 1
        return at >= 0 and position < blocked[at][1]
    # Exact-length backtick pairs may span lines. Unclosed runs shield their
    # remaining line conservatively, without changing literal lookup.
    non_inline, inline = list(blocked), []
    ticks = [token for token in re.finditer(r'`+', value) if not inside(token.start())]
    following, latest = {}, {}
    for index in range(len(ticks) - 1, -1, -1):
        size = len(ticks[index][0])
        if size in latest:
            following[index] = latest[size]
        latest[size] = index
    index = 0
    while index < len(ticks):
        token = ticks[index]
        if index in following:
            end = following[index]
            blocked.append((token.start(), ticks[end].end()))
            inline.append((token.start(), ticks[end].end(), len(token[0])))
            index = end + 1
        else:
            end = value.find('\n', token.end())
            span = (token.start(), len(value) if end < 0 else end)
            blocked.append(span)
            non_inline.append(span)
            index += 1
    blocked.sort()
    blocked = _merge_spans(blocked)
    starts = [span[0] for span in blocked]
    # Raw elements, comments and declarations are shielded through their
    # matching close. An unfinished raw element keeps the rest literal.
    html_until, html = 0, []
    for token in _HTML.finditer(value):
        if token.start() < html_until or inside(token.start()):
            continue
        marker = token[0]
        if marker == '<!--':
            close = value.find('-->', token.end())
            end = len(value) if close < 0 else close + 3
        else:
            end, quote = token.end(), None
            while end < len(value):
                char = value[end]
                if quote:
                    if char == quote:
                        quote = None
                elif char in ('"', "'"):
                    quote = char
                elif char == '>':
                    end += 1
                    break
                end += 1
            if marker.startswith('<') and marker[1:2].isalpha():
                name = marker[1:].casefold()
                if name not in _VOID_TAGS and value[end - 2:end] != '/>':
                    depth, close = 1, re.compile(r'</?' + re.escape(name) + r'(?=[\s/>])[^>]*>', re.I)
                    for tag in close.finditer(value, end):
                        depth += -1 if tag[0].startswith('</') else 0 if tag[0].endswith('/>') else 1
                        if depth == 0:
                            end = tag.end()
                            break
                    else:
                        end = len(value)
        prefix = value[value.rfind('\n', 0, token.start()) + 1:token.start()]
        while container := _CONTAINER.match(prefix):
            prefix = prefix[container.end():]
        if not prefix.strip():
            # At block start even <hr> / <div/> keeps following source HTML
            # until a blank line. Conservatively preserve the whole block.
            blank = re.search(r'\n[ \t\r]*\n', value[token.start():])
            end = max(end, token.start() + blank.end() if blank else len(value))
        html.append((token.start(), end))
        html_until = end
    blocked = _merge_spans([*blocked, *html])
    return blocked, inline, _merge_spans([*non_inline, *html])


def _protected_markup(value):
    return _markup_regions(value)[0]


def _strong_deletions(value, blocked):
    starts = [span[0] for span in blocked]
    def inside(position):
        at = bisect_right(starts, position) - 1
        return at >= 0 and position < blocked[at][1]
    deletions = []
    word = lambda char: char.isalnum() or char == '_'
    for token in _STRONG_PAIR.finditer(value):
        left, right, payload = token.start(), token.end(), token[1]
        if (inside(left) or payload.strip() != payload
                or (left and word(value[left - 1]))
                or (right < len(value) and word(value[right]))):
            continue
        deletions.extend(((left, left + 2), (right - 2, right)))
    return deletions


# Only plain, nonempty labels and simple HTTPS destinations already rendered
# as anchors. Bounds are syntax-local; existing item/query bounds are unchanged.
_SIMPLE_LINK = re.compile(
    r'\[([^\[\]\\`*_~<>&\x00-\x1f\x7f-\x9f\ufeff]{1,512})\]\('
    r'([Hh][Tt][Tt][Pp][Ss]://([A-Za-z0-9.-]{1,253})(?::([0-9]{1,5}))?'
    r'(?:[/?#][^\s\\()\[\]<>`"\'\x00-\x1f\x7f-\x9f\ufeff]{0,2048})?)\)')
_HOST_LABEL = re.compile(r'[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?\Z')


def _balanced_inline_end(value, start, opening, closing):
    depth, at = 1, start + 1
    while at < len(value) and value[at] != '\n':
        char = value[at]
        if char == '\\':
            at += 2
            continue
        if char == opening:
            depth += 1
        elif char == closing:
            depth -= 1
            if depth == 0:
                return at + 1
        at += 1
    return None


def _link_candidates(value, blocked, *, groups=False):
    # Consume broad bracket groups before admission. Unsupported outer/image
    # labels never expose an inner-looking link to this narrow projection.
    scanner_blocks = _merge_spans([*blocked, *((token.start(), token.end()) for token in _SGR.finditer(value))])
    starts, cursor = [span[0] for span in scanner_blocks], 0
    while (left := value.find('[', cursor)) >= 0:
        at = bisect_right(starts, left) - 1
        if at >= 0 and left < scanner_blocks[at][1]:
            cursor = scanner_blocks[at][1]
            continue
        label_end = _balanced_inline_end(value, left, '[', ']')
        right = (_balanced_inline_end(value, label_end, '(', ')')
                 if label_end is not None and value[label_end:label_end + 1] == '(' else label_end)
        if groups and label_end is not None and value[label_end:label_end + 1] == ':':
            newline = value.find('\n', label_end)
            right = len(value) if newline < 0 else newline + 1
        if right is None:
            newline = value.find('\n', left)
            cursor = len(value) if newline < 0 else newline + 1
            if groups:
                yield left, cursor
            continue
        cursor = right
        if groups or label_end is not None and right != label_end:
            yield left, right


def _link_deletions(value, blocked):
    deletions = []
    starts = [span[0] for span in blocked]
    for left, right in _link_candidates(value, blocked):
        if left and value[left - 1] in '\\![':
            continue
        token = _SIMPLE_LINK.fullmatch(value[left:right])
        if token is None:
            continue
        label, destination, host, port = token.groups()
        at = bisect_left(starts, right) - 1
        if (at >= 0 and blocked[at][1] > left or label.strip() != label
                or len(destination) > 2048 or host.endswith('.')
                or not re.match(r'[A-Za-z]', host.split('.')[-1])
                or any(not _HOST_LABEL.fullmatch(part) for part in host.split('.'))
                or port is not None and int(port) > 65535):
            continue
        label_end = left + 1 + len(label)
        deletions.extend(((left, left + 1), (label_end, right)))
    return deletions


_CODE_IDENTIFIER = re.compile(r'[A-Za-z][A-Za-z0-9_]*\Z')
_CODE_WORDS = re.compile(r'[A-Za-z0-9]+(?: [A-Za-z0-9]+)+\Z')


def _code_deletions(value, inline, hard):
    # Broad labels/destinations, including unsupported links/images/references,
    # stay literal. Never infer inline origin from a merged protected span.
    excluded = _merge_spans([*hard, *_link_candidates(value, hard, groups=True)])
    starts = [span[0] for span in excluded]
    deletions = []
    for left, right, ticks in inline:
        at = bisect_left(starts, right) - 1
        if (ticks != 1 or not (_CODE_IDENTIFIER.fullmatch(value[left + 1:right - 1])
                or _CODE_WORDS.fullmatch(value[left + 1:right - 1]))
                or left and value[left - 1] not in ' \t\r\n'
                or right < len(value) and value[right] not in ' \t\r\n'
                or at >= 0 and excluded[at][1] > left):
            continue
        deletions.extend(((left, left + 1), (right - 1, right)))
    return deletions


def _inline_projection(value, *, links=False, code=False):
    if code:
        if '`' not in value:
            return None
    elif links:
        if '](' not in value:
            return None
    elif '**' not in value:
        return None
    blocked, inline, hard = _markup_regions(value)
    deletions = _code_deletions(value, inline, hard) if code else []
    if code and not deletions:
        return None
    if links or code:
        deletions.extend(_link_deletions(value, blocked))
    if links and not deletions:
        return None
    # Keep the independent existing strong view as well as this composed view.
    deletions.extend(_strong_deletions(value, blocked))
    if not deletions:
        return None
    # Compose already-supported SGR removal on original coordinates, then fold.
    deletions.extend((token.start(), token.end()) for token in _SGR.finditer(value))
    parts, positions, removed, start, size, total = [], [], [], 0, 0, 0
    for begin, end in _merge_spans(deletions):
        part = value[start:begin]
        parts.append(part)
        size += len(part)
        total += end - begin
        positions.append(size)
        removed.append(total)
        start = end
    parts.append(value[start:])
    return ''.join(parts), positions, removed


def _strong_projection(value):
    return _inline_projection(value)


def _link_projection(value):
    """Simple HTTPS labels plus existing strong/SGR, in original coordinates."""
    return _inline_projection(value, links=True)


def _code_projection(value):
    """Identifiers/plain word phrases plus delivered strong/HTTPS/SGR, in raw coords."""
    return _inline_projection(value, code=True)


def _strong_lookup(value):
    projected = _strong_projection(value)
    return lookup_normalize(projected[0]) if projected is not None else None


def _link_lookup(value):
    projected = _link_projection(value)
    return lookup_normalize(projected[0]) if projected is not None else None


def _code_lookup(value):
    projected = _code_projection(value)
    return lookup_normalize(projected[0]) if projected is not None else None


_PLAIN_PARAGRAPH = re.compile(r'[A-Za-z0-9]+(?: [A-Za-z0-9]+)*(?:\n[A-Za-z0-9]+(?: [A-Za-z0-9]+)*)+\Z')


def _paragraph_projection(value):
    """Plain ASCII paragraph soft LFs only; retain the reader/cache prelude."""
    prefix = 'Codex\n' if value.startswith('Codex\n') else ''
    body = value[len(prefix):]
    if not _PLAIN_PARAGRAPH.fullmatch(body):
        return None
    # LF -> space is same-length; original offsets need no deletion deltas.
    return prefix + body.replace('\n', ' '), [], []


def _paragraph_lookup(value):
    projected = _paragraph_projection(value)
    return lookup_normalize(projected[0]) if projected is not None else None


def _lookup_match(folded, raw, needle, item_type=None):
    literal = f'instr({_lookup_text(folded, needle)},?)>0'
    if '\x1b' in needle:
        return literal, (needle,)
    matching = literal + f' OR (instr({raw},char(27))>0 AND instr(recall_sgr_lookup({raw}),?)>0)'
    needles = (needle, needle)
    if item_type is not None:
        matching += f" OR ({item_type}='agentMessage' AND instr({raw},'**')>0 AND instr(recall_strong_lookup({raw}),?)>0)"
        matching += f" OR ({item_type}='agentMessage' AND instr({raw},'](')>0 AND instr(recall_link_lookup({raw}),?)>0)"
        matching += f" OR ({item_type}='agentMessage' AND instr({raw},char(96))>0 AND instr(recall_code_lookup({raw}),?)>0)"
        matching += f" OR ({item_type}='agentMessage' AND instr({raw},char(10))>0 AND instr(recall_paragraph_lookup({raw}),?)>0)"
        needles += (needle, needle, needle, needle)
    return '(' + matching + ')', needles


def canonical_cwd(value):
    return os.path.normcase(str(Path(value).expanduser().resolve()))


def _identifier(value):
    return isinstance(value, str) and 0 < len(value) <= 200


def _item_text(item):
    if not isinstance(item, dict) or item.get('type') not in VISIBLE_TYPES:
        return ''
    try:
        return (recall_tool_text(item) if item.get('type') in TOOL_TYPES else visible_text(item))[:MAX_ITEM_CHARS]
    except (TypeError, ValueError, AttributeError):
        # An unsupported native item shape must not break the activity reader.
        return ''


def _timestamp(value, fallback):
    if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) and value > 0:
        return value / 1000 if value > 100_000_000_000 else value
    return fallback


def _put(store, session, turn_id, item, updated, complete=False):
    if not _identifier(turn_id) or not isinstance(item, dict) or not _identifier(item.get('id')):
        return
    if not complete and _ended(store, session, turn_id):
        return
    text = _item_text(item)
    if not text:
        return
    store.db.execute('''INSERT INTO recall_items
        (session_id,turn_id,item_id,item_type,visible_text,normalized_text,updated,complete,tool_projection)
        VALUES(?,?,?,?,?,?,?,?,?) ON CONFLICT(session_id,turn_id,item_id) DO UPDATE SET
        item_type=excluded.item_type,visible_text=excluded.visible_text,
        normalized_text=excluded.normalized_text,
        updated=CASE WHEN visible_text=excluded.visible_text THEN updated
                     ELSE max(updated,excluded.updated) END,
        complete=max(complete,excluded.complete),tool_projection=excluded.tool_projection
        WHERE recall_items.complete=0 OR excluded.complete=1''',
        (session, turn_id, item['id'], item['type'], text, normalize(text), updated, int(complete),
         TOOL_PROJECTION if item['type'] in TOOL_TYPES else 0))


def _ended(store, session, turn_id):
    return store.db.execute('SELECT 1 FROM recall_turns WHERE session_id=? AND turn_id=?',
                            (session, turn_id)).fetchone() is not None


def _turn(store, session, turn, updated, complete=False):
    if not isinstance(turn, dict) or not _identifier(turn.get('id')):
        return
    updated = _timestamp(turn.get('completedAt') or turn.get('startedAt'), updated)
    items = turn.get('items')
    if isinstance(items, list):
        for item in items:
            _put(store, session, turn['id'], item, updated, complete)
    if complete:
        store.db.execute('INSERT OR IGNORE INTO recall_turns VALUES(?,?)', (session, turn['id']))
        store.db.execute('UPDATE recall_items SET complete=1 WHERE session_id=? AND turn_id=?',
                         (session, turn['id']))


def record_event(store, session, event, seq, fallback=None):
    """The same parent-scoped reducer handles live events and legacy backfill."""
    row = store.db.execute('SELECT thread_id,updated FROM sessions WHERE id=?', (session,)).fetchone()
    if row is None or session == 'native-catalog':
        return
    if isinstance(event, dict) and isinstance(event.get('params'), dict) and row[0]:
        params = event['params']
        scope = params.get('threadId')
        if not scope and isinstance(params.get('thread'), dict):
            scope = params['thread'].get('id')
        if not scope or scope == row[0]:
            updated = _timestamp(event.get('emittedAtMs'), fallback if fallback is not None else time.time())
            method = event.get('method')
            if method in ('item/started', 'item/completed') and 'id' not in event:
                _put(store, session, params.get('turnId'), params.get('item'), updated, method == 'item/completed')
            elif method in ('turn/started', 'turn/completed') and 'id' not in event:
                _turn(store, session, params.get('turn'), updated, method == 'turn/completed')
            elif method in DELTA_TYPES and 'id' not in event:
                turn_id, item_id, delta = params.get('turnId'), params.get('itemId'), params.get('delta')
                if (_identifier(turn_id) and _identifier(item_id) and isinstance(delta, str) and delta
                        and not _ended(store, session, turn_id)):
                    current = store.db.execute('''SELECT visible_text,complete,item_type FROM recall_items
                        WHERE session_id=? AND turn_id=? AND item_id=?''', (session, turn_id, item_id)).fetchone()
                    kind = DELTA_TYPES[method]
                    if current is None:
                        _put(store, session, turn_id, {'id': item_id, 'type': kind}, updated)
                        current = store.db.execute('''SELECT visible_text,complete,item_type FROM recall_items
                            WHERE session_id=? AND turn_id=? AND item_id=?''', (session, turn_id, item_id)).fetchone()
                    if current and not current[1] and current[2] == kind:
                        text = (current[0] + delta)[:MAX_ITEM_CHARS]
                        store.db.execute('''UPDATE recall_items SET visible_text=?,normalized_text=?,updated=?
                            WHERE session_id=? AND turn_id=? AND item_id=?''',
                            (text, normalize(text), updated, session, turn_id, item_id))
    store.db.execute('''INSERT INTO recall_checkpoints VALUES(?,?)
        ON CONFLICT(session_id) DO UPDATE SET last_seq=max(last_seq,excluded.last_seq)''', (session, seq))


def initialize(store):
    store.db.create_function('recall_normalize', 1, normalize, deterministic=True)
    store.db.create_function('recall_sgr_lookup', 1, _sgr_lookup, deterministic=True)
    store.db.create_function('recall_strong_lookup', 1, _strong_lookup, deterministic=True)
    store.db.create_function('recall_link_lookup', 1, _link_lookup, deterministic=True)
    store.db.create_function('recall_code_lookup', 1, _code_lookup, deterministic=True)
    store.db.create_function('recall_paragraph_lookup', 1, _paragraph_lookup, deterministic=True)
    def recall_cwd(value):
        cache = getattr(store, '_recall_cwds', None)
        if cache is None:
            return canonical_cwd(value)
        if value not in cache:
            cache[value] = canonical_cwd(value)
        return cache[value]
    store.db.create_function('recall_cwd', 1, recall_cwd, deterministic=True)
    store.db.executescript('''CREATE TABLE IF NOT EXISTS recall_items(
        session_id TEXT NOT NULL, turn_id TEXT NOT NULL, item_id TEXT NOT NULL,
        item_type TEXT NOT NULL, visible_text TEXT NOT NULL, normalized_text TEXT NOT NULL,
        updated REAL NOT NULL, complete INTEGER NOT NULL DEFAULT 0,
        tool_projection INTEGER NOT NULL DEFAULT 0,
        PRIMARY KEY(session_id,turn_id,item_id));
        CREATE TABLE IF NOT EXISTS recall_checkpoints(
        session_id TEXT PRIMARY KEY NOT NULL,last_seq INTEGER NOT NULL);
        CREATE TABLE IF NOT EXISTS recall_turns(
        session_id TEXT NOT NULL,turn_id TEXT NOT NULL,PRIMARY KEY(session_id,turn_id));
        CREATE INDEX IF NOT EXISTS recall_recent ON recall_items(updated DESC,session_id);''')
    columns = {row[1] for row in store.db.execute('PRAGMA table_info(recall_items)')}
    if 'tool_projection' not in columns:
        store.db.execute('ALTER TABLE recall_items ADD COLUMN tool_projection INTEGER NOT NULL DEFAULT 0')
    _reproject_tools(store)
    cursor = store.db.execute('''SELECT e.seq,e.session_id,e.payload,s.updated FROM events e
        JOIN sessions s ON s.id=e.session_id LEFT JOIN recall_checkpoints c ON c.session_id=e.session_id
        WHERE e.seq>coalesce(c.last_seq,0) ORDER BY e.seq''')
    while rows := cursor.fetchmany(100):
        for seq, session, payload, updated in rows:
            try:
                event = json.loads(payload)
            except (ValueError, TypeError):
                event = {}
            record_event(store, session, event, seq, updated or 0)


def _reproject_tools(store):
    """Only legacy tool text with an exact retained original event is rebuilt."""
    pending = {(session, turn, item): (kind, text, thread)
               for session, turn, item, kind, text, thread in store.db.execute('''
        SELECT r.session_id,r.turn_id,r.item_id,r.item_type,r.visible_text,s.thread_id
        FROM recall_items r JOIN sessions s ON s.id=r.session_id
        WHERE r.item_type IN ('mcpToolCall','dynamicToolCall') AND r.tool_projection<?''', (TOOL_PROJECTION,))}
    if not pending:
        return
    rows = store.db.execute('''SELECT session_id,payload FROM events
        WHERE session_id IN (SELECT DISTINCT session_id FROM recall_items
            WHERE item_type IN ('mcpToolCall','dynamicToolCall') AND tool_projection<?)
        AND CASE WHEN json_valid(payload) THEN json_extract(payload,'$.method') END
            IN ('item/started','item/completed','turn/started','turn/completed')
        ORDER BY seq DESC''', (TOOL_PROJECTION,))
    for session, payload in rows:
        event = json.loads(payload)
        params = event.get('params')
        if not isinstance(params, dict) or 'id' in event:
            continue
        scope = params.get('threadId')
        if not scope and isinstance(params.get('thread'), dict):
            scope = params['thread'].get('id')
        if event['method'].startswith('item/'):
            turn, items = params.get('turnId'), [params.get('item')]
        else:
            value = params.get('turn')
            if not isinstance(value, dict):
                continue
            turn, items = value.get('id'), value.get('items')
        if not isinstance(items, list):
            continue
        for item in items:
            if not isinstance(item, dict) or not _identifier(item.get('id')) or not _identifier(turn):
                continue
            key = (session, turn, item['id'])
            retained = pending.get(key)
            if not retained or item.get('type') != retained[0] or (scope and scope != retained[2]):
                continue
            try:
                matches = visible_text(item)[:MAX_ITEM_CHARS] == retained[1]
            except (TypeError, ValueError, AttributeError):
                continue
            text = _item_text(item)
            if not matches or not text:
                continue
            store.db.execute('''UPDATE recall_items SET visible_text=?,normalized_text=?,tool_projection=?
                WHERE session_id=? AND turn_id=? AND item_id=?''', (text, normalize(text), TOOL_PROJECTION, *key))
            del pending[key]

def save_snapshot(store, session, thread):
    row = store.db.execute('SELECT thread_id FROM sessions WHERE id=?', (session,)).fetchone()
    if (row is None or session == 'native-catalog' or not isinstance(thread, dict)
            or not row[0] or thread.get('id') != row[0]):
        return
    turns = thread.get('turns')
    if isinstance(turns, list):
        updated = _timestamp(thread.get('updatedAt'), time.time())
        for turn in turns:
            _turn(store, session, turn, updated,
                  isinstance(turn, dict) and turn.get('status') in ('completed', 'failed', 'interrupted'))
    # Native summary/read responses can omit turns/items; never erase known evidence.


def _folded_chunks(text):
    start = 0
    while start < len(text):
        if text.startswith('\r\n', start):
            yield '\n', start, start + 2, False
            start += 2
            continue
        ascii_run = _ASCII_RUN.match(text, start)
        if ascii_run:
            end = ascii_run.end()
            # A following combining mark belongs with the last ASCII base.
            if end < len(text) and unicodedata.combining(text[end]):
                end -= 1
            if end > start:
                yield text[start:end].casefold(), start, end, True
                start = end
                continue
        end = start + 1
        while end < len(text) and (unicodedata.combining(text[end])
                or (0x1100 <= ord(text[end]) <= 0x11ff and 0x1100 <= ord(text[end - 1]) <= 0x11ff)):
            end += 1
        yield normalize(text[start:end]), start, end, False
        start = end


def _snippet_span(text, needle):
    # ASCII normalization only changes case, so folded offsets stay exact.
    if text.isascii() and '\r\n' not in text:
        position = text.casefold().find(needle)
        if position < 0:
            return None
        return position, min(len(text), position + len(needle))
    # ASCII spans have unit-stride offsets; Unicode spans retain whole clusters.
    chunks = list(_folded_chunks(text))
    position = ''.join(chunk[0] for chunk in chunks).find(needle)
    if position < 0:
        # Rare cross-cluster compatibility composition still has a literal hit.
        position = lookup_normalize(text).find(needle)
        if position < 0:
            return None
        left = min(max(position, 0), max(len(text) - 1, 0))
        right = min(len(text), left + len(needle))
    else:
        offset, left, last = 0, None, position + len(needle) - 1
        for folded, start, end, ascii_span in chunks:
            following = offset + len(folded)
            if left is None and position < following:
                left = start + position - offset if ascii_span else start
            if last < following:
                right = start + last - offset + 1 if ascii_span else end
                break
            offset = following
    return left, right


def _snippet(text, needle, item_type=None):
    hits = []
    literal = _snippet_span(text, needle)
    if literal is not None:
        hits.append(literal)
    projections = []
    if '\x1b' not in needle:
        projections.append(_sgr_projection(text))
        if item_type == 'agentMessage':
            projections.extend((_strong_projection(text), _link_projection(text), _code_projection(text),
                                _paragraph_projection(text)))
    for projected in projections:
        if projected is None:
            continue
        plain, positions, removed = projected
        span = _snippet_span(plain, needle)
        if span is not None:
            left, right = span
            before = bisect_right(positions, left) - 1
            after = bisect_left(positions, right) - 1
            hits.append((left + (removed[before] if before >= 0 else 0),
                         right + (removed[after] if after >= 0 else 0)))
    left, right = min(hits) if hits else (0, 0)
    return _snippet_range(text, left, right)


def _snippet_range(text, left, right):
    begin = max(0, left - 80)
    end = min(len(text), max(right, begin + SNIPPET_CHARS))
    if end - begin > SNIPPET_CHARS:
        begin, end = left, min(len(text), left + SNIPPET_CHARS)
    snippet = ('…' if begin else '') + text[begin:end] + ('…' if end < len(text) else '')
    return snippet, text[left:min(right, end)]


def _validate_page(limit, offset):
    if type(limit) is not int or not 1 <= limit <= 50:
        raise ValueError('Choose a recall limit from 1 to 50')
    if type(offset) is not int or not 0 <= offset <= 9_223_372_036_854_775_807:
        raise ValueError('Choose a recall offset of zero or more')


@contextmanager
def _query_cwds(store):
    """Reuse each stored folder identity only until the locked page is read."""
    previous = getattr(store, '_recall_cwds', None)
    store._recall_cwds = {}
    try:
        yield
    finally:
        store._recall_cwds = previous


@contextmanager
def _read_snapshot(store):
    """Keep recall counts, page and coverage on one caller-safe read snapshot."""
    with store.lock:
        store.db.execute('SAVEPOINT recall_read_snapshot')
        try:
            yield
        finally:
            store.db.execute('RELEASE SAVEPOINT recall_read_snapshot')


def _desk_query(store, scoped, include_archived, needle):
    """The filtered Desk corpus, shared by standalone and mixed-source pages."""
    tables = {row[0] for row in store.db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    activity = """SELECT session_id,'activity' kind,turn_id,item_id,NULL followup_id,
        visible_text text,normalized_text folded,updated,NULL token,NULL status,NULL mode,item_type FROM recall_items"""
    if 'native_recall_items' in tables:
        # A scan can finish an item previously copied while it was running.
        # Reply text grows by prefix; command/tool/Plan completion also changes
        # status and structured output. Select one final native result without
        # rewriting the stored row ahead of delayed live delta delivery.
        # Capture time also covers completed tools whose active turn still
        # reports its old startedAt. Later local evidence retains ownership.
        activity = """SELECT i.session_id,'activity' kind,i.turn_id,i.item_id,NULL followup_id,
            coalesce(n.visible_text,i.visible_text) text,
            coalesce(n.normalized_text,i.normalized_text) folded,
            coalesce(max(n.updated,i.updated),i.updated) updated,NULL token,NULL status,NULL mode,i.item_type
            FROM recall_items i JOIN sessions b ON b.id=i.session_id
            LEFT JOIN native_recall_items n ON n.thread_id=b.thread_id
            AND n.turn_id=i.turn_id AND n.item_id=i.item_id AND n.item_type=i.item_type
            AND i.complete=0 AND n.visible_text<>i.visible_text AND (
                (i.item_type='agentMessage' AND instr(n.visible_text,i.visible_text)=1)
                OR (i.item_type NOT IN ('agentMessage','userMessage','subAgentActivity')
                    AND n.complete=1 AND EXISTS (
                        SELECT 1 FROM native_recall_threads c WHERE c.thread_id=n.thread_id
                        AND max(n.updated,c.indexed_at)>=i.updated)))"""
    parts = [activity]
    if 'drafts' in tables:
        parts.append("""SELECT session_id,'draft',NULL,NULL,NULL,text,recall_normalize(text),NULL,NULL,NULL,NULL,NULL
            FROM drafts WHERE revision>0 AND trim(text)<>''""")
    if 'followups' in tables:
        parts.append("""SELECT session_id,'followup',NULL,NULL,id,text,recall_normalize(text),NULL,NULL,NULL,NULL,NULL
            FROM followups""")
    corpus_options = ()
    if 'events' in tables:
        requests, corpus_options = unresolved_request_query(scoped, include_archived)
        parts.append("""SELECT session_id,'turn_request',NULL,NULL,NULL,text,
            recall_normalize(text),NULL,token,status,mode,NULL FROM (""" + requests + ')')
    scope = "s.id<>'native-catalog' AND (? OR s.archived=0) AND (? IS NULL OR recall_cwd(s.cwd)=?)"
    scope_options = (int(include_archived), scoped, scoped)
    options = (*corpus_options, *scope_options)
    corpus = ' UNION ALL '.join(parts)
    joined = f'''FROM ({corpus}) r JOIN sessions s ON s.id=r.session_id WHERE {scope}'''
    counts = {kind: count for kind, count in store.db.execute(
        'SELECT kind,count(*) ' + joined + ' GROUP BY kind', options)}
    sessions = store.db.execute('SELECT count(*) FROM sessions s WHERE ' + scope, scope_options).fetchone()[0]
    matching, needles = _lookup_match('r.folded', 'r.text', needle, 'r.item_type')
    total = store.db.execute('SELECT count(*) ' + joined + ' AND ' + matching,
                             (*options, *needles)).fetchone()[0]
    sql = '''SELECT s.id session_id,s.name name,recall_cwd(s.cwd) cwd,s.profile profile,
        s.archived archived,r.kind kind,s.thread_id thread_id,r.turn_id turn_id,
        r.item_id item_id,r.followup_id followup_id,r.text text,
        coalesce(r.updated,s.updated,0) updated,r.item_type item_type,NULL provider,
        0 source,s.id sort_id,0 position,r.token token,r.status request_status,r.mode request_mode ''' + joined + ' AND ' + matching
    coverage = {'text': 'Cached evidence from imported/opened Desk sessions and saved drafts/follow-ups; '
                'not whole native history. Visible activity is cached up to 200,000 characters per item.',
        'sessions': sessions, 'activity_items': counts.get('activity', 0),
        'drafts': counts.get('draft', 0), 'followups': counts.get('followup', 0)}
    if counts.get('turn_request'):
        coverage['turn_requests'] = counts['turn_request']
        coverage['text'] = coverage['text'].replace('saved drafts/follow-ups;',
            'saved drafts/follow-ups and unresolved captured task requests;')
    return sql, (*options, *needles), total, coverage


PAGE_ORDER = ' ORDER BY updated DESC,source,sort_id,kind,position,turn_id,item_id,followup_id LIMIT ? OFFSET ?'


def _search_result(row, needle, *, combined=False):
    (session, name, project, profile, archived, kind, thread, turn, item,
     followup, text, updated, item_type, provider, *_) = row
    snippet, match = _snippet(text, needle, item_type)
    if kind == 'native-activity':
        result = {'kind': kind, 'thread_id': thread, 'cwd': project, 'title': name,
                  'provider': provider, 'turn_id': turn, 'item_id': item,
                  'item_type': item_type, 'snippet': snippet, 'match_text': match, 'updated': updated}
        if combined:
            result.update(name=name, profile='default', archived=False)
    elif kind == 'turn_request':
        token, status, mode = _[-3:]
        result = {'session_id': session, 'session_name': name, 'cwd': project,
                  'profile': profile, 'archived': bool(archived), 'kind': kind,
                  'token': token, 'status': status, 'mode': mode, 'snippet': snippet,
                  'match_text': match, 'updated': updated}
    else:
        result = {'session_id': session, 'session_name': name, 'cwd': project,
                  'profile': profile, 'archived': bool(archived), 'kind': kind, 'turn_id': turn,
                  'item_id': item, 'followup_id': followup, 'snippet': snippet,
                  'match_text': match, 'updated': updated}
        if combined and kind == 'activity' and thread is not None:
            result['thread_id'] = thread
    return result


def search(store, q, cwd=None, include_archived=False, limit=30, offset=0):
    if not isinstance(q, str) or not 2 <= len(q.strip()) <= 200:
        raise ValueError('Enter a recall phrase of 2–200 characters')
    q = q.strip()
    try:
        q.encode('utf-8')
    except UnicodeEncodeError:
        raise ValueError('Enter valid Unicode recall text') from None
    _validate_page(limit, offset)
    if type(include_archived) is not bool:
        raise ValueError('Choose whether to include archived sessions')
    if cwd is not None and (not isinstance(cwd, str) or not cwd.strip()):
        raise ValueError('Choose a project folder')
    scoped = canonical_cwd(cwd) if cwd is not None else None
    needle = lookup_normalize(q)
    with _read_snapshot(store), _query_cwds(store):
        sql, options, total, coverage = _desk_query(store, scoped, include_archived, needle)
        cursor = store.db.execute(sql + PAGE_ORDER, (*options, limit, offset))
        results = [_search_result(row, needle) for row in cursor]
    return {'query': q, 'cwd': scoped, 'archived': include_archived, 'limit': limit,
        'offset': offset, 'total': total, 'truncated': total > len(results),
        'has_more': offset + len(results) < total, 'results': results, 'coverage': coverage}
