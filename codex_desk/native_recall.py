"""Bounded literal recall of native histories, independent of Desk bindings."""
import time

from .recall import (MAX_ITEM_CHARS, VISIBLE_TYPES, PAGE_ORDER, _desk_query,
                     _item_text, _search_result, _timestamp, _validate_page,
                     _query_cwds, _read_snapshot, canonical_cwd, normalize, TOOL_PROJECTION, lookup_normalize, _lookup_match, _sgr_lookup, _strong_lookup, _link_lookup, _code_lookup, _paragraph_lookup)


MAX_THREAD_CHARS = 2_000_000
MAX_THREAD_ITEMS = 5_000
_COUNT_FIELDS = ('source_turns', 'source_items', 'readable_items', 'indexed_items',
                 'indexed_chars', 'omitted_items', 'unsupported_items', 'invalid_items',
                 'shortened_items', 'item_limit_hits')


def _string(value, limit):
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        value.encode('utf-8')
    except UnicodeEncodeError:
        return None
    return value[:limit]


def _identifier(value):
    return _string(value, 200) == value and isinstance(value, str) and bool(value.strip())


def _scope(cwd):
    if cwd is None:
        return None
    if _string(cwd, 4096) != cwd:
        raise ValueError('Choose a project folder')
    return canonical_cwd(cwd)


def _native_timestamp(value, fallback):
    try:
        return _timestamp(value, fallback)
    except (OverflowError, ValueError, TypeError):
        return fallback


def _metadata(thread, previous=None):
    previous = previous or (None, thread['id'], None, 0)
    cwd = _string(thread.get('cwd'), 4096)
    title = next((value for key in ('name', 'title', 'preview')
                  if (value := _string(thread.get(key), 240)) is not None), None)
    provider = next((value for key in ('modelProvider', 'provider')
                     if (value := _string(thread.get(key), 160)) is not None), None)
    return (canonical_cwd(cwd) if cwd is not None else previous[0],
            title if title is not None else previous[1],
            provider if provider is not None else previous[2],
            _native_timestamp(thread.get('updatedAt'), previous[3]))


def _known_active(thread):
    status = thread.get('status')
    if isinstance(status, dict) and status.get('type') == 'active':
        return True
    turns = thread.get('turns')
    return isinstance(turns, list) and any(
        isinstance(turn, dict) and turn.get('status') == 'inProgress' for turn in turns)


def _terminal_item(item, turn):
    status = item.get('status')
    if isinstance(status, str) and status:
        return status in ('completed', 'failed', 'interrupted', 'declined')
    return turn.get('status') in ('completed', 'failed', 'interrupted')


class NativeRecallIndex:
    """Copies only shared-sanitizer visible text; never creates a Desk session.

    A list-valued ``turns`` is an authoritative full history read. Metadata-only
    snapshots preserve all cached items and the last full-read freshness marker.
    Known-active full reads retain text but stay refreshable after completion.
    Native turns/items are supplied oldest first; storage retains newest items.
    """

    def __init__(self, store, *, max_thread_chars=MAX_THREAD_CHARS,
                 max_thread_items=MAX_THREAD_ITEMS):
        if type(max_thread_chars) is not int or not 1 <= max_thread_chars <= MAX_THREAD_CHARS:
            raise ValueError('Choose a native recall character limit from 1 to 2000000')
        if type(max_thread_items) is not int or not 1 <= max_thread_items <= MAX_THREAD_ITEMS:
            raise ValueError('Choose a native recall item limit from 1 to 5000')
        self.store = store
        self.max_thread_chars, self.max_thread_items = max_thread_chars, max_thread_items
        self.ensure_schema()

    def ensure_schema(self):
        self.store.db.create_function('recall_sgr_lookup', 1, _sgr_lookup, deterministic=True)
        self.store.db.create_function('recall_strong_lookup', 1, _strong_lookup, deterministic=True)
        self.store.db.create_function('recall_link_lookup', 1, _link_lookup, deterministic=True)
        self.store.db.create_function('recall_code_lookup', 1, _code_lookup, deterministic=True)
        self.store.db.create_function('recall_paragraph_lookup', 1, _paragraph_lookup, deterministic=True)
        with self.store.lock, self.store.db:
            self.store.db.execute('''CREATE TABLE IF NOT EXISTS native_recall_threads(
                thread_id TEXT PRIMARY KEY NOT NULL, cwd TEXT, title TEXT NOT NULL,
                provider TEXT, updated REAL NOT NULL,
                snapshot_updated REAL, snapshot_cwd TEXT, snapshot_title TEXT,
                snapshot_provider TEXT, indexed_at REAL,
                char_limit INTEGER NOT NULL DEFAULT 0, item_limit INTEGER NOT NULL DEFAULT 0,
                source_turns INTEGER NOT NULL DEFAULT 0, source_items INTEGER NOT NULL DEFAULT 0,
                readable_items INTEGER NOT NULL DEFAULT 0, indexed_items INTEGER NOT NULL DEFAULT 0,
                indexed_chars INTEGER NOT NULL DEFAULT 0, omitted_items INTEGER NOT NULL DEFAULT 0,
                unsupported_items INTEGER NOT NULL DEFAULT 0, invalid_items INTEGER NOT NULL DEFAULT 0,
                shortened_items INTEGER NOT NULL DEFAULT 0, item_limit_hits INTEGER NOT NULL DEFAULT 0,
                tool_projection INTEGER NOT NULL DEFAULT 0)''')
            self.store.db.execute('''CREATE TABLE IF NOT EXISTS native_recall_items(
                thread_id TEXT NOT NULL, turn_id TEXT NOT NULL, item_id TEXT NOT NULL,
                item_type TEXT NOT NULL, visible_text TEXT NOT NULL, normalized_text TEXT NOT NULL,
                updated REAL NOT NULL, position INTEGER NOT NULL,
                complete INTEGER NOT NULL DEFAULT 0,
                PRIMARY KEY(thread_id,turn_id,item_id))''')
            thread_columns = {row[1] for row in self.store.db.execute('PRAGMA table_info(native_recall_threads)')}
            if 'tool_projection' not in thread_columns:
                self.store.db.execute('ALTER TABLE native_recall_threads ADD COLUMN tool_projection INTEGER NOT NULL DEFAULT 0')
            columns = {row[1] for row in self.store.db.execute('PRAGMA table_info(native_recall_items)')}
            if 'complete' not in columns:
                self.store.db.execute('ALTER TABLE native_recall_items ADD COLUMN complete INTEGER NOT NULL DEFAULT 0')
                # Old cached text has no terminal-state information. Retain it,
                # but let the next explicit scan acquire that information once.
                self.store.db.execute('UPDATE native_recall_threads SET snapshot_updated=NULL')
            self.store.db.execute('CREATE INDEX IF NOT EXISTS native_recall_cwd ON native_recall_threads(cwd)')
            self.store.db.execute('''CREATE INDEX IF NOT EXISTS native_recall_recent
                ON native_recall_items(updated DESC,thread_id,position)''')

    def _previous(self, thread_id):
        return self.store.db.execute('''SELECT cwd,title,provider,updated FROM native_recall_threads
            WHERE thread_id=?''', (thread_id,)).fetchone()

    def needs_snapshot(self, metadata):
        """Whether metadata differs from the last full read; survives cold reopen."""
        if not isinstance(metadata, dict) or not _identifier(metadata.get('id')):
            raise ValueError('Choose a native thread')
        if _known_active(metadata):
            return True
        timestamp = _native_timestamp(metadata.get('updatedAt'), None)
        if timestamp is None:
            return True
        with self.store.lock:
            previous = self._previous(metadata['id'])
            row = self.store.db.execute('''SELECT snapshot_cwd,snapshot_title,snapshot_provider,
                snapshot_updated,indexed_at,char_limit,item_limit FROM native_recall_threads
                WHERE thread_id=?''', (metadata['id'],)).fetchone()
            current = _metadata(metadata, previous)
            legacy_tool = self.store.db.execute('''SELECT 1 FROM native_recall_threads t
                WHERE t.thread_id=? AND t.tool_projection<? AND EXISTS (
                    SELECT 1 FROM native_recall_items i WHERE i.thread_id=t.thread_id
                    AND i.item_type IN ('mcpToolCall','dynamicToolCall'))''',
                (metadata['id'], TOOL_PROJECTION)).fetchone()
            return (row is None or row[4] is None or current != row[:4] or legacy_tool is not None
                    or row[5:] != (self.max_thread_chars, self.max_thread_items))

    def replace_snapshot(self, thread):
        """Atomically replace a full read, or update metadata without erasing text."""
        if not isinstance(thread, dict) or not _identifier(thread.get('id')):
            raise ValueError('Choose a native thread')
        thread_id = thread['id']
        with self.store.lock, self.store.db:
            metadata = _metadata(thread, self._previous(thread_id))
            self.store.db.execute('''INSERT INTO native_recall_threads
                (thread_id,cwd,title,provider,updated) VALUES(?,?,?,?,?)
                ON CONFLICT(thread_id) DO UPDATE SET cwd=excluded.cwd,title=excluded.title,
                provider=excluded.provider,updated=excluded.updated''', (thread_id, *metadata))
            turns = thread.get('turns')
            if isinstance(turns, list):
                rows, counts = self._readable_rows(thread_id, turns, metadata[3])
                self.store.db.execute('DELETE FROM native_recall_items WHERE thread_id=?', (thread_id,))
                self.store.db.executemany('''INSERT INTO native_recall_items
                    (thread_id,turn_id,item_id,item_type,visible_text,normalized_text,updated,position,complete)
                    VALUES(?,?,?,?,?,?,?,?,?)''', rows)
                assignments = ','.join(field + '=?' for field in _COUNT_FIELDS)
                # Native timestamps are integer seconds: an unfinished
                # read can grow/complete without its timestamp changing.
                snapshot_updated = (None if _known_active(thread) else
                                    _native_timestamp(thread.get('updatedAt'), None))
                self.store.db.execute('''UPDATE native_recall_threads SET
                    snapshot_cwd=?,snapshot_title=?,snapshot_provider=?,snapshot_updated=?,
                    indexed_at=?,char_limit=?,item_limit=?,tool_projection=?,''' + assignments + ' WHERE thread_id=?',
                    (*metadata[:3], snapshot_updated, time.time(),
                     self.max_thread_chars, self.max_thread_items, TOOL_PROJECTION,
                     *(counts[field] for field in _COUNT_FIELDS), thread_id))
            return self._thread_stats(thread_id)

    def _readable_rows(self, thread_id, turns, updated):
        rows, seen = [], set()
        counts = dict.fromkeys(_COUNT_FIELDS, 0)
        for turn in reversed(turns):
            if not isinstance(turn, dict) or not _identifier(turn.get('id')):
                continue
            counts['source_turns'] += 1
            items = turn.get('items')
            if not isinstance(items, list):
                continue
            stamp = _native_timestamp(turn.get('completedAt') or turn.get('startedAt'), updated)
            for item in reversed(items):
                counts['source_items'] += 1
                if not isinstance(item, dict) or not isinstance(item.get('type'), str) or item['type'] not in VISIBLE_TYPES:
                    counts['unsupported_items'] += 1
                    continue
                if not _identifier(item.get('id')):
                    counts['invalid_items'] += 1
                    continue
                key = (turn['id'], item['id'])
                if key in seen:
                    continue
                seen.add(key)
                text = _item_text(item)
                try:
                    text.encode('utf-8')
                except UnicodeEncodeError:
                    counts['invalid_items'] += 1
                    continue
                if not text:
                    counts['invalid_items'] += 1
                    continue
                counts['readable_items'] += 1
                at_item_limit = len(text) == MAX_ITEM_CHARS
                remaining = self.max_thread_chars - counts['indexed_chars']
                if remaining <= 0 or len(rows) >= self.max_thread_items:
                    counts['omitted_items'] += 1
                    continue
                shortened = len(text) > remaining
                text = text[:remaining]
                counts['shortened_items'] += int(shortened)
                counts['item_limit_hits'] += int(at_item_limit)
                counts['indexed_chars'] += len(text)
                rows.append((thread_id, turn['id'], item['id'], item['type'], text,
                             normalize(text), stamp, len(rows),
                             int(_terminal_item(item, turn) and not shortened and not at_item_limit)))
        counts['indexed_items'] = len(rows)
        return rows, counts

    def catch_up_bindings(self, thread_id):
        """Copy missing cached identities to saved Desk bindings during a scan.

        Existing local rows are unchanged. Copied rows remain incomplete until
        an ordinary bound snapshot/event supplies completion; final native
        evidence can be selected by recall without rewriting live delta state.
        Standalone native indexes have no Desk tables and need no catch-up.
        """
        if not _identifier(thread_id):
            raise ValueError('Choose a native thread')
        with self.store.lock, self.store.db:
            tables = {row[0] for row in self.store.db.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name IN ('sessions','recall_items')")}
            if tables != {'sessions', 'recall_items'}:
                return 0
            cursor = self.store.db.execute('''INSERT INTO recall_items
                (session_id,turn_id,item_id,item_type,visible_text,normalized_text,updated,complete,tool_projection)
                SELECT s.id,i.turn_id,i.item_id,i.item_type,i.visible_text,i.normalized_text,i.updated,0,
                    CASE WHEN i.item_type IN ('mcpToolCall','dynamicToolCall') THEN t.tool_projection ELSE 0 END
                FROM native_recall_items i JOIN native_recall_threads t ON t.thread_id=i.thread_id
                JOIN sessions s ON s.thread_id=i.thread_id
                WHERE i.thread_id=? AND s.id<>'native-catalog'
                ON CONFLICT(session_id,turn_id,item_id) DO NOTHING''', (thread_id,))
            inserted = cursor.rowcount
            # Event-free old imported tools retain their cache until an explicit
            # fresh complete original supplies that exact item again.
            self.store.db.execute('''UPDATE recall_items AS r SET
                visible_text=n.visible_text,normalized_text=n.normalized_text,tool_projection=?
                FROM native_recall_items n JOIN native_recall_threads t ON t.thread_id=n.thread_id
                JOIN sessions s ON s.thread_id=n.thread_id
                WHERE n.thread_id=? AND s.id=r.session_id AND r.turn_id=n.turn_id AND r.item_id=n.item_id
                AND r.item_type=n.item_type AND r.item_type IN ('mcpToolCall','dynamicToolCall')
                AND r.tool_projection<? AND t.tool_projection>=? AND n.complete=1
                AND max(n.updated,t.indexed_at)>=r.updated''',
                (TOOL_PROJECTION, thread_id, TOOL_PROJECTION, TOOL_PROJECTION))
            return inserted

    def _thread_stats(self, thread_id):
        row = self.store.db.execute('SELECT indexed_at,char_limit,item_limit,' + ','.join(_COUNT_FIELDS)
                                   + ' FROM native_recall_threads WHERE thread_id=?', (thread_id,)).fetchone()
        result = dict(zip(_COUNT_FIELDS, row[3:]))
        result.update(thread_id=thread_id, indexed_at=row[0], char_limit=row[1], item_limit=row[2],
                      indexed=row[0] is not None,
                      truncated=bool(result['omitted_items'] or result['shortened_items'] or result['item_limit_hits']))
        return result

    def _stats(self, scoped):
        where = ' WHERE (? IS NULL OR cwd=?)'
        counts = ','.join('coalesce(sum(' + field + '),0)' for field in _COUNT_FIELDS)
        row = self.store.db.execute('''SELECT count(*),coalesce(sum(indexed_at IS NOT NULL),0),
            coalesce(sum(omitted_items>0 OR shortened_items>0 OR item_limit_hits>0),0),'''
            + counts + ' FROM native_recall_threads' + where, (scoped, scoped)).fetchone()
        return {'threads': row[0], 'indexed_threads': row[1], 'metadata_only_threads': row[0] - row[1],
                'truncated_threads': row[2], **dict(zip(_COUNT_FIELDS, row[3:])),
                'max_thread_chars': self.max_thread_chars, 'max_thread_items': self.max_thread_items,
                'max_item_chars': MAX_ITEM_CHARS,
                'text': 'Cached visible text from native history reads, newest items first; '
                        'coverage counts describe the supplied native snapshots.'}

    def stats(self, cwd=None):
        scoped = _scope(cwd)
        with self.store.lock:
            return self._stats(scoped)

    def projects(self):
        """Exact retained native folders, independent of query or result page."""
        with self.store.lock:
            return [row[0] for row in self.store.db.execute(
                '''SELECT DISTINCT cwd FROM native_recall_threads
                   WHERE indexed_at IS NOT NULL AND cwd IS NOT NULL ORDER BY cwd''')]

    def _search_options(self, query, cwd, limit, offset):
        if not isinstance(query, str) or not 2 <= len(query.strip()) <= 200:
            raise ValueError('Enter a recall phrase of 2–200 characters')
        query = query.strip()
        try:
            query.encode('utf-8')
        except UnicodeEncodeError:
            raise ValueError('Enter valid Unicode recall text') from None
        _validate_page(limit, offset)
        return query, _scope(cwd), lookup_normalize(query)

    def _search_query(self, scoped, needle, excluded=(), *, exclude_bound=False):
        joined = '''FROM native_recall_items i JOIN native_recall_threads t ON t.thread_id=i.thread_id
            WHERE '''
        # A submitted exact folder can use the retained cwd index before
        # reading item bodies; an optional-OR predicate scans every project.
        joined += 't.cwd=? AND ' if scoped is not None else ''
        matching, needles = _lookup_match('i.normalized_text', 'i.visible_text', needle, 'i.item_type')
        joined += matching
        options = (scoped, *needles) if scoped is not None else needles
        if excluded:
            joined += ' AND t.thread_id NOT IN (' + ','.join('?' for _ in excluded) + ')'
            options += excluded
        if exclude_bound:
            # Every local binding owns visibility of its native evidence, even
            # when archived or currently outside the selected project scope.
            joined += ' AND NOT EXISTS (SELECT 1 FROM sessions b WHERE b.thread_id=t.thread_id)'
        total = self.store.db.execute('SELECT count(*) ' + joined, options).fetchone()[0]
        sql = '''SELECT NULL session_id,t.title name,t.cwd cwd,'default' profile,
            0 archived,'native-activity' kind,t.thread_id thread_id,i.turn_id turn_id,
            i.item_id item_id,NULL followup_id,i.visible_text text,i.updated updated,
            i.item_type item_type,t.provider provider,1 source,t.thread_id sort_id,
            i.position position,NULL token,NULL request_status,NULL request_mode ''' + joined
        return sql, options, total

    def search(self, query, cwd=None, limit=30, offset=0, *, exclude_thread_ids=()):
        query, scoped, needle = self._search_options(query, cwd, limit, offset)
        if isinstance(exclude_thread_ids, (str, bytes)):
            raise ValueError('Choose original thread identifiers to exclude')
        excluded = tuple(dict.fromkeys(exclude_thread_ids))
        if any(not isinstance(v, str) or not 0 < len(v) <= 200 for v in excluded):
            raise ValueError('Choose original thread identifiers to exclude')
        with _read_snapshot(self.store):
            sql, options, total = self._search_query(scoped, needle, excluded)
            cursor = self.store.db.execute(sql + PAGE_ORDER, (*options, limit, offset))
            results = [_search_result(row, needle) for row in cursor]
            return {'query': query, 'cwd': scoped, 'limit': limit, 'offset': offset,
                    'total': total, 'truncated': total > len(results),
                    'has_more': offset + len(results) < total,
                    'results': results, 'coverage': self._stats(scoped)}

    def search_combined(self, query, cwd=None, include_archived=False, limit=30, offset=0,
                        *, view='items', source_session=None, source_thread=None):
        """Page once across Desk preparation/evidence and unbound native history."""
        query, scoped, needle = self._search_options(query, cwd, limit, offset)
        if type(include_archived) is not bool:
            raise ValueError('Choose whether to include archived sessions')
        if view not in ('items', 'conversations'):
            raise ValueError('Choose items or conversations')
        if source_session is not None and source_thread is not None:
            raise ValueError('Choose one exact conversation source')
        for value in (source_session, source_thread):
            if value is not None and not _identifier(value):
                raise ValueError('Choose an exact conversation source')
        if view != 'items' and (source_session is not None or source_thread is not None):
            raise ValueError('Choose item matches within a conversation')
        with _read_snapshot(self.store), _query_cwds(self.store):
            desk_sql, desk_options, desk_total, coverage = _desk_query(
                self.store, scoped, include_archived, needle)
            native_sql, native_options, native_total = self._search_query(
                scoped, needle, exclude_bound=True)
            corpus = desk_sql + ' UNION ALL ' + native_sql
            params = (*desk_options, *native_options)
            total = desk_total + native_total
            if source_session is not None or source_thread is not None:
                condition = 'session_id=?' if source_session is not None else 'session_id IS NULL AND thread_id=?'
                corpus = 'SELECT * FROM (' + corpus + ') WHERE ' + condition
                params += (source_session if source_session is not None else source_thread,)
                total = self.store.db.execute('SELECT count(*) FROM (' + corpus + ')', params).fetchone()[0]
            item_total = total
            if view == 'conversations':
                # Keep each saved binding's preparation and archive/profile ownership.
                # Only unbound originals group by native thread; the existing union
                # already suppresses native duplicates of every saved binding.
                grouped = '''WITH matches AS (''' + corpus + '''), ranked AS (
                    SELECT *,count(*) OVER (PARTITION BY source,sort_id) match_count,
                    row_number() OVER (PARTITION BY source,sort_id ORDER BY updated DESC,
                        kind,position,turn_id,item_id,followup_id) choice FROM matches)
                    SELECT * FROM ranked WHERE choice=1'''
                total = self.store.db.execute('SELECT count(*) FROM (' + grouped + ')', params).fetchone()[0]
                cursor = self.store.db.execute(grouped + PAGE_ORDER, (*params, limit, offset))
                results = []
                for row in cursor:
                    result = _search_result(row[:-2], needle, combined=True)
                    result.update(group_kind='session' if row[0] is not None else 'native',
                                  group_id=row[0] if row[0] is not None else row[6], match_count=row[-2])
                    results.append(result)
            else:
                cursor = self.store.db.execute(corpus + PAGE_ORDER, (*params, limit, offset))
                results = [_search_result(row, needle, combined=True) for row in cursor]
            coverage['native'] = self._stats(scoped)
            return {'query': query, 'cwd': scoped, 'archived': include_archived, 'view': view,
                    'source_session': source_session, 'source_thread': source_thread, 'item_total': item_total,
                    'limit': limit, 'offset': offset, 'total': total,
                    'truncated': total > len(results), 'has_more': offset + len(results) < total,
                    'results': results, 'coverage': coverage}
