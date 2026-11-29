#!/usr/bin/env python3
"""Installed daily journey: remembered original → preparation → cold return → Run recovery."""
import asyncio
import json
import os
from pathlib import Path
from unittest.mock import patch

import codex_desk
from codex_desk import server as product
from codex_desk.evidence_reference import parse_evidence_blocks, format_evidence_block, COMMAND_OUTPUT_PROJECTION
from codex_desk.followups import edit_followup
from playwright.async_api import async_playwright
from native_workbench_fixture import (
    WorkbenchFixture, SOURCE, TURN, ITEM, QUOTE, NEWER, CWD_ITEM, CWD_COMMAND, CWD_QUOTE,
    INSTRUCTION_ITEM, RESPONSE_ITEM, INSTRUCTION, INSTRUCTION_CLUE, RESPONSE, OUTPUT, FIND_CLUE, RAW_FIND_CLUE, ANSWER_CLUE, ANSWER_RAW,
    PARAGRAPH_ITEM, PARAGRAPH_CLUE, PARAGRAPH_RAW,
    MULTIWORD_ITEM, FIRST_CLUE, FIRST_RAW, FIRST_QUOTE,
    CONTINUED_TURN, CONTINUED_INSTRUCTION_ITEM, CONTINUED_RESPONSE_ITEM, CONTINUED_RESPONSE,
    LINKED_ITEM, LINKED_THREAD,
)


async def frames(page):
    await page.evaluate('()=>new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r)))')


async def ready(page):
    await page.wait_for_function("$('history-reader').open&&$('history-reader-body').getAttribute('aria-busy')==='false'")


async def backward_quote(page, target, quote=QUOTE):
    mark = target.locator('mark')
    await mark.scroll_into_view_if_needed()
    rects = await mark.evaluate('n=>[...n.getClientRects()].map(r=>({left:r.left,right:r.right,top:r.top,bottom:r.bottom}))')
    first, last = rects[0], rects[-1]
    await page.mouse.move(last['right']-.5, (last['top']+last['bottom'])/2)
    await page.mouse.down()
    await page.mouse.move(first['left']+.5, (first['top']+first['bottom'])/2, steps=12)
    await page.mouse.up()
    assert await page.evaluate('getSelection().toString()') == quote


async def run():
    source = Path(os.environ['DESK_SOURCE']).resolve()
    assert not Path(codex_desk.__file__).resolve().is_relative_to(source)
    evidence = Path(os.environ['DESK_TEST_EVIDENCE']); evidence.mkdir(parents=True, exist_ok=True)
    fixture = WorkbenchFixture(); fixture.start(); result = {'result': 'RUNNING'}
    errors = []
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        context = await browser.new_context(viewport={'width': 1250, 'height': 900}, permissions=['clipboard-read', 'clipboard-write'])
        page = await context.new_page(); page.set_default_timeout(12000)
        page.on('pageerror', lambda error: errors.append(str(error)))
        with patch.object(product, '_NativeReader', fixture.reader_type):
            try:
                await page.goto(fixture.url)
                await page.locator('#home-content').wait_for(state='visible')
                assert 'which check to change or skip today' in await page.locator('#welcome').inner_text()
                await page.locator('#home-content').click()
                assert await page.locator('#recall').evaluate('node=>node.open')
                await page.locator('#recall-close').click()
                await page.locator(f'.session-row[data-session="{fixture.identifier}"] .session').click()
                await page.wait_for_function('id=>selected===id&&!opening', arg=fixture.identifier)
                original_preparation = fixture.prepared()
                # Keep an ordinary later-passage checkpoint for the existing real cold return.
                await page.locator('#browse').click()
                await page.locator('#history-id').fill(SOURCE)
                await page.locator('#history-id-read').click(); await ready(page)
                # Recover the supplied build directory without changing the quoted result.
                source_directory = fixture.original['cwd']
                command_directory = str(Path(source_directory) / 'dashboard')
                command_context = 'Command working directory: '+json.dumps(command_directory, ensure_ascii=False)
                await page.locator('#history-reader-find-query').fill(CWD_QUOTE)
                await page.locator('#history-reader-find-query').press('Enter')
                await page.wait_for_function("$('history-reader-find-status').textContent.includes('Match 1 of 1')")
                command = page.locator(f'.history-reader-target[data-item-id="{CWD_ITEM}"]')
                command_text = f'Command\n{CWD_COMMAND}\nStatus: failed\nExit: 1\n{CWD_QUOTE}\n'
                assert await command.locator('.history-reader-text').text_content() == command_text
                assert command_directory not in command_text
                cwd = command.locator('.history-reader-command-cwd')
                assert await cwd.text_content() == command_context
                assert await cwd.evaluate('n=>!n.closest(".history-reader-text")')
                assert source_directory in await page.locator('#history-reader-binding').inner_text()
                reads = len(fixture.history_calls); changes = fixture.desk.store.db.total_changes
                await command.locator('.history-reader-copy-source').click()
                await command.get_by_text('Source reference copied.', exact=True).wait_for()
                command_source = await page.evaluate('navigator.clipboard.readText()')
                assert '\nProject folder: '+source_directory+'\n'+command_context in command_source
                await backward_quote(page, command, CWD_QUOTE)
                await command.locator('.history-reader-copy-excerpt').click()
                await command.get_by_text('Excerpt with source copied.', exact=True).wait_for()
                command_artifact = await page.evaluate('navigator.clipboard.readText()')
                command_block, = parse_evidence_blocks(command_artifact)
                command_reference = command_block['reference']
                assert command_artifact == command_context+'\n\n'+format_evidence_block(command_reference)
                assert (command_reference['thread_id'], command_reference['turn_id'], command_reference['item_id'],
                        command_reference['quote_start'], command_reference['quote_end']) == (SOURCE, TURN, CWD_ITEM, 0, len(CWD_QUOTE))
                assert command_reference['quote'] == CWD_QUOTE and command_reference['cwd'] == source_directory
                assert command_reference['projection'] == COMMAND_OUTPUT_PROJECTION
                assert fixture.prepared() == original_preparation and not fixture.requests
                assert len(fixture.history_calls) == reads and fixture.desk.store.db.total_changes == changes
                # Review this loaded command's editable context before one local append.
                await backward_quote(page, command, CWD_QUOTE)
                await command.locator('.history-reader-review-evidence').click()
                await page.wait_for_function("DeskEvidencePreparation.state()?.status==='review'")
                note = page.locator('#evidence-preparation-note')
                assert await note.input_value() == command_context and await note.is_editable()
                reviewed_command = await page.evaluate('DeskEvidencePreparation.state().reference')
                assert reviewed_command == command_reference
                command_note = command_context+'\nCheck this build result before changing the next task.'
                await note.fill(command_note)
                assert await page.evaluate('DeskEvidencePreparation.state().note') == command_note
                before_command_append = original_preparation
                boundary = len(fixture.http)
                await page.locator('#evidence-preparation-append').click()
                await page.wait_for_function("!$('evidence-preparation').open")
                original_preparation = fixture.prepared()
                command_saved, = parse_evidence_blocks(original_preparation['draft']['text'])
                assert command_saved['reference'] == command_reference
                expected_command_draft = (before_command_append['draft']['text']+'\n\nNext-step note:\n'
                                          +command_note+'\n\n'+format_evidence_block(command_reference))
                assert original_preparation['draft']['text'] == expected_command_draft
                assert original_preparation['draft']['mode'] == 'plan'
                assert original_preparation['draft']['revision'] == before_command_append['draft']['revision']+1
                assert original_preparation['queue'] == before_command_append['queue'] and original_preparation['other'] == before_command_append['other']
                assert [path for method, path in fixture.http[boundary:] if method == 'POST'] == ['/api/draft']
                assert not fixture.requests
                await page.locator('#history-reader-find-query').fill(QUOTE)
                await page.locator('#history-reader-find-query').press('Enter')
                await page.wait_for_function("$('history-reader-find-status').textContent.includes('Match 1 of 1')")
                await frames(page)
                original_item = page.locator(f'.history-reader-item[data-item-id="{ITEM}"]')
                later_place = await original_item.evaluate('n=>({start:Number(n.dataset.windowStart),scroll:n.querySelector("pre").scrollTop})')
                assert later_place['start'] > 0
                await page.locator('#history-reader-close').click(); await page.locator('#history-close').click()
                ordinary_checkpoint = await page.evaluate('localStorage.getItem(DeskReadingCheckpoint.ORIGINAL_STORAGE_KEY)')
                assert ordinary_checkpoint is not None
                continued_instruction = fixture.add_continued_instruction()
                assert command_reference == fixture.continued_command_reference
                # Review this original's late build command, then return to B without sending.
                await page.locator('#show-recent').click()
                await page.wait_for_function("$('home-list').getAttribute('aria-busy')==='false'")
                await page.get_by_role('button', name='Browse all conversations', exact=True).click()
                source_row = page.locator(f'#native-list .native-row[data-thread="{SOURCE}"]')
                review_handoff = source_row.get_by_role('button', name='Review handoff', exact=True)
                await review_handoff.wait_for()
                reads = len(fixture.history_calls); changes = fixture.desk.store.db.total_changes
                boundary = len(fixture.http)
                await review_handoff.click()
                await page.locator('#handoff-text').wait_for(state='visible')
                handoff_text = await page.locator('#handoff-text').input_value()
                handoff_block = handoff_text.split('Item '+CWD_ITEM+'\n', 1)[1].split('\n\n---\n\n', 1)[0]
                assert handoff_block == command_context+'\n\n'+command_text
                assert handoff_text.count(command_context) == 1
                assert '\nWorking directory: '+source_directory+'\nSource provider:' in handoff_text
                assert await page.locator('#handoff-cwd').input_value() == source_directory
                assert await page.evaluate('selected') == fixture.identifier
                assert fixture.prepared() == original_preparation and not fixture.requests
                assert fixture.desk.store.db.total_changes == changes
                assert fixture.history_calls[reads:] == [{'method': 'thread/read', 'params': {'threadId': SOURCE, 'includeTurns': True}}]
                review_posts = [path for method, path in fixture.http[boundary:] if method == 'POST']
                assert review_posts == ['/api/handoff']
                await page.locator('#preview-close').click()
                assert not await page.locator('#preview').evaluate('n=>n.open')
                await page.locator('#recent-return').click()
                assert not await page.locator('#recent-work').evaluate('n=>n.open')
                assert await page.locator('#prompt').input_value() == original_preparation['draft']['text']
                assert await page.evaluate('selected') == fixture.identifier
                assert fixture.prepared() == original_preparation and not fixture.requests
                assert fixture.desk.store.db.total_changes == changes
                handoff_review = {'source_thread': SOURCE, 'command_item': CWD_ITEM,
                                  'source_folder': source_directory, 'command_folder': command_directory,
                                  'target_folder': source_directory, 'context': command_context,
                                  'command_body': command_text, 'handoff_command_block': handoff_block,
                                  'command_body_unchanged': True, 'root_kept': True,
                                  'preparation_unchanged': True, 'native_sends': 0,
                                  'review_requests': len(review_posts), 'cancelled': True}
                await page.locator('#search-saved-content').click()
                await page.locator('#recall-query').fill(FIRST_CLUE)
                await page.locator('#recall-query').press('Enter')
                await page.wait_for_function("$('recall-summary').textContent.includes('not indexed yet')")
                fixture.fail_history_once = True
                await page.locator('#recall-index').click()
                await page.wait_for_function("$('recall-index-error').textContent.includes('Original history temporarily unavailable')")
                assert SOURCE in await page.locator('#recall-index-error').inner_text()
                assert fixture.prepared() == original_preparation and fixture.requests == []
                # Reopening checks the durable failure; only explicit Retry rereads it.
                await page.locator('#recall-close').click()
                reads = len(fixture.history_calls)
                await page.locator('#search-saved-content').click()
                await page.wait_for_function("!$('recall-index-error').hidden")
                assert len(fixture.history_calls) == reads
                await page.locator('#recall-query').fill(FIRST_CLUE)
                await page.locator('#recall-query').press('Enter')
                await page.locator('#recall-index-retry').click()
                await page.wait_for_function("$('recall-index-error').hidden&&$('recall-results').querySelector('.recall-read')")
                await page.locator('#recall-grouped').check()
                await page.locator('#recall-search').click()
                group = page.locator('#recall-results .recall-group').first
                await group.focus(); await page.keyboard.press('Enter')
                read = page.locator('#recall-results .recall-read').first
                await read.wait_for()
                assert await read.evaluate('node=>node===document.activeElement')
                await page.keyboard.press('Enter'); await ready(page)
                assert fixture.prepared() == original_preparation and fixture.requests == []
                assert await page.locator('#history-reader-find-query').input_value() == FIRST_QUOTE
                first_target = page.locator(f'.history-reader-target[data-item-id="{MULTIWORD_ITEM}"]')
                assert await first_target.locator('.history-reader-text').text_content() == 'Codex\n'+FIRST_RAW
                assert await first_target.locator('mark').text_content() == FIRST_QUOTE
                await page.locator('#history-reader-find-query').fill(FIRST_CLUE)
                await page.locator('#history-reader-find-query').press('Enter')
                await page.wait_for_function("$('history-reader-find-status').textContent.includes('Match 1 of 1')")
                assert await page.locator(f'.history-reader-item[data-item-id="{MULTIWORD_ITEM}"] mark').text_content() == FIRST_QUOTE
                # Earlier paragraph, identifier and terminal clues remain in this same original.
                await page.locator('#history-reader-find-query').fill(PARAGRAPH_CLUE)
                await page.locator('#history-reader-find-query').press('Enter')
                await page.wait_for_function("$('history-reader-find-status').textContent.includes('Match 1 of 1')")
                assert await page.locator(f'.history-reader-item[data-item-id="{PARAGRAPH_ITEM}"] mark').text_content() == PARAGRAPH_RAW
                await page.locator('#history-reader-find-query').fill(ANSWER_CLUE)
                await page.locator('#history-reader-find-query').press('Enter')
                await page.wait_for_function("$('history-reader-find-status').textContent.includes('Match 1 of 1')")
                assert await page.locator(f'.history-reader-item[data-item-id="{RESPONSE_ITEM}"] mark').inner_text() == ANSWER_RAW
                await page.locator('#history-reader-find-query').fill(FIND_CLUE)
                await page.locator('#history-reader-find-query').press('Enter')
                await page.wait_for_function("$('history-reader-find-status').textContent.includes('Match 1 of 1')")
                original_mark = page.locator(f'.history-reader-item[data-item-id="{ITEM}"] mark')
                assert await original_mark.text_content() == RAW_FIND_CLUE
                # The native-terminal plain clue finds raw SGR plus CRLF in the first result block.
                # The two-block output and its later exact Unicode passage stay intact.
                # Read its own instruction, response and full result before reusing it.
                reads = len(fixture.history_calls); changes = fixture.desk.store.db.total_changes
                await page.locator(f'.history-reader-item[data-item-id="{ITEM}"] .history-reader-task-open').click()
                task = page.locator('.history-reader-task-context')
                assert f'Turn {TURN}' in await task.inner_text()
                # An adjacent-line user clue identifies this same task before its own response.
                query = page.locator('#history-reader-instruction-query')
                first, second = INSTRUCTION_CLUE.split('\n')
                await query.fill(first); await query.press('Shift+Enter')
                await query.type(second)
                assert await query.input_value() == INSTRUCTION_CLUE
                await query.dispatch_event('keydown', {'key': 'Enter', 'isComposing': True})
                assert not await page.locator('.history-reader-instruction-match-status').count()
                await query.press('Enter')
                match = page.locator('.history-reader-instruction-match')
                assert await match.count() == 1
                assert json.loads(await match.get_attribute('data-instruction-match')) == [SOURCE, TURN, INSTRUCTION_ITEM]
                await match.get_by_role('button', name='Read task for this instruction', exact=True).click()
                await task.get_by_role('button', name='Read full instruction', exact=True).click()
                instruction = page.locator(f'.history-reader-target[data-item-id="{INSTRUCTION_ITEM}"]')
                assert await instruction.locator('.history-reader-text').inner_text() == 'User\n'+INSTRUCTION
                assert await instruction.locator('mark').inner_text() == INSTRUCTION_CLUE
                await page.locator('#history-reader-task-return').click()
                await task.get_by_role('button', name='Read this task response', exact=True).click()
                response = page.locator(f'.history-reader-target[data-item-id="{RESPONSE_ITEM}"]')
                assert await response.locator('.history-reader-text').inner_text() == 'Codex\n'+RESPONSE
                await page.locator('#history-reader-task-return').click()
                await task.get_by_role('button', name='Read this task’s evidence', exact=True).click()
                rows = page.locator('.history-reader-task-evidence-row')
                assert await rows.evaluate_all('ns=>ns.map(n=>[n.dataset.turnId,n.dataset.itemId])') == [
                    [TURN, INSTRUCTION_ITEM], [TURN, ITEM], [TURN, CWD_ITEM], [TURN, PARAGRAPH_ITEM], [TURN, MULTIWORD_ITEM], [TURN, RESPONSE_ITEM]]
                await page.locator(f'.history-reader-task-evidence-row[data-item-id="{ITEM}"]').get_by_role('button', name='Read full original item', exact=True).click()
                supplied = page.locator(f'.history-reader-target[data-item-id="{ITEM}"] .history-reader-text')
                text = await supplied.text_content()
                assert text.startswith('MCP · fixture / inspect_retry\nStatus: completed\nArguments\n')
                prefix = 'MCP · fixture / inspect_retry\nStatus: completed\nArguments\n{\n  \"task\": \"checkout\"\n}\n'
                assert text == (prefix + OUTPUT)[:len(text)]
                assert len(text) > len(prefix) + len('Original beginning')
                assert fixture.prepared() == original_preparation and fixture.requests == []
                assert len(fixture.history_calls) == reads and fixture.desk.store.db.total_changes == changes
                await page.locator('#history-reader-find-query').fill(QUOTE)
                await page.locator('#history-reader-find-query').press('Enter')
                await page.wait_for_function("$('history-reader-find-status').textContent.includes('Match 1 of 1')")
                target = page.locator(f'.history-reader-item[data-item-id="{ITEM}"]')
                await backward_quote(page, target)
                await page.set_viewport_size({'width': 390, 'height': 844}); await frames(page)
                assert await page.evaluate('getSelection().toString()') == QUOTE
                # Save the first recalled inline phrase: full raw body 24, selected quote 23.
                await page.locator('#history-reader-task-evidence-return').click()
                await page.locator(f'.history-reader-task-evidence-row[data-item-id="{MULTIWORD_ITEM}"]').get_by_role('button', name='Read full original item', exact=True).click()
                target = page.locator(f'.history-reader-target[data-item-id="{MULTIWORD_ITEM}"]')
                assert await target.locator('.history-reader-text').text_content() == 'Codex\n'+FIRST_RAW
                await page.locator('#history-reader-find-query').fill(FIRST_CLUE)
                await page.locator('#history-reader-find-query').press('Enter')
                await page.wait_for_function("$('history-reader-find-status').textContent.includes('Match 1 of 1')")
                assert await target.locator('mark').text_content() == FIRST_QUOTE
                assert fixture.prepared() == original_preparation and not fixture.requests
                assert len(fixture.history_calls) == reads and fixture.desk.store.db.total_changes == changes
                await backward_quote(page, target, FIRST_QUOTE)
                review = target.locator('.history-reader-review-evidence')
                for _ in range(16):
                    await page.keyboard.press('Tab')
                    if await review.evaluate('n=>n===document.activeElement'): break
                assert await review.evaluate('n=>n===document.activeElement')
                await page.keyboard.press('Enter')
                await page.wait_for_function("DeskEvidencePreparation.state()?.status==='review'")
                await page.locator('#evidence-preparation-note').fill('Use this check:\n~~~sh\npytest -q')
                changes = fixture.desk.store.db.total_changes; boundary = len(fixture.http)
                await page.locator('#evidence-preparation-append').click()
                assert 'Close the unfinished' in await page.locator('#evidence-preparation-status').inner_text()
                assert fixture.desk.store.db.total_changes == changes
                assert not [method for method, _ in fixture.http[boundary:] if method == 'POST']
                await page.locator('#evidence-preparation-note').fill('Use this check:\n~~~sh\npytest -q\n~~~')
                await page.locator('#evidence-preparation-append').click()
                await page.wait_for_function("!$('evidence-preparation').open")
                saved = fixture.prepared(); blocks = parse_evidence_blocks(saved['draft']['text'])
                assert len(blocks) == 2 and blocks[0]['reference'] == command_reference
                assert blocks[1]['reference']['quote'] == FIRST_QUOTE
                reference = blocks[1]['reference']
                assert (reference['thread_id'], reference['turn_id'], reference['item_id'],
                        reference['quote_start'], reference['quote_end']) == (SOURCE, TURN, MULTIWORD_ITEM, 6, 29)
                assert saved['queue'] == original_preparation['queue']
                await page.locator('#history-reader-back').click(); await page.locator('#recall-close').click()
                storage = await context.storage_state(); await context.close()
                context = await browser.new_context(viewport={'width': 390, 'height': 844}, storage_state=storage)
                page = await context.new_page(); page.set_default_timeout(12000)
                page.on('pageerror', lambda error: errors.append(str(error)))
                reads = len(fixture.history_calls); changes = fixture.desk.store.db.total_changes
                await page.goto(fixture.url)
                await page.wait_for_function('id=>selected===id&&!opening', arg=fixture.identifier)
                assert not [c for c in fixture.history_calls[reads:] if c['method'] == 'thread/read']
                assert fixture.desk.store.db.total_changes == changes
                assert await page.locator('#prompt').input_value() == saved['draft']['text']
                assert command_note+'\n\n'+format_evidence_block(command_reference) in saved['draft']['text']
                await page.locator('#draft-evidence > summary').click()
                references = page.locator('#draft-evidence-list button')
                assert await references.count() == 2
                await references.nth(0).click(); await ready(page)
                assert await page.locator('#history-reader-saved-evidence-quote').text_content() == CWD_QUOTE
                command = page.locator(f'.history-reader-target[data-item-id="{CWD_ITEM}"]')
                assert await command.locator('.history-reader-command-cwd').text_content() == command_context
                assert await command.locator('.history-reader-text').text_content() == command_text
                assert fixture.history_calls[reads:] == [{'method': 'thread/read', 'params': {'threadId': SOURCE, 'includeTurns': True}}]
                # A later supplied instruction references this same earlier command.
                await command.locator('.history-reader-task-open').click()
                task = page.locator('.history-reader-task-context')
                await task.get_by_role('button', name='Next task', exact=True).click()
                assert f'Turn {CONTINUED_TURN}' in await task.inner_text()
                await task.get_by_role('button', name='Read full instruction', exact=True).click()
                instruction = page.locator(f'.history-reader-target[data-item-id="{CONTINUED_INSTRUCTION_ITEM}"]')
                assert await instruction.locator('.history-reader-text').text_content() == 'User\n'+continued_instruction
                before_embedded = fixture.prepared(); embedded_boundary = len(fixture.http)
                fixture.history_reply_entered.clear(); fixture.history_reply_release.clear()
                fixture.hold_next_history_read = True
                await instruction.locator('.history-reader-read-reference').click()
                assert await asyncio.to_thread(fixture.history_reply_entered.wait, 10)
                assert await instruction.locator('.history-reader-read-reference').is_disabled()
                # Deliberately read the later task's own response while that original read waits.
                await instruction.locator('.history-reader-task-open').click()
                await task.get_by_role('button', name='Read this task response', exact=True).click()
                response = page.locator(f'.history-reader-target[data-item-id="{CONTINUED_RESPONSE_ITEM}"]')
                assert await response.locator('.history-reader-text').text_content() == 'Codex\n'+CONTINUED_RESPONSE
                assert f'Turn {CONTINUED_TURN}' in await page.locator('#history-reader-task-status').text_content()
                assert 'Phase: final_answer' in await page.locator('#history-reader-task-status').text_content()
                await frames(page)
                response_view = await page.evaluate("""() => {
                    const item=document.querySelector('.history-reader-target'),pre=item.querySelector('.history-reader-text');
                    const range=document.createRange();range.selectNodeContents(pre);const selection=getSelection();selection.removeAllRanges();selection.addRange(range);
                    return {thread:$('history-reader-binding').textContent,turn:item.dataset.turnId,item:item.dataset.itemId,
                        status:$('history-reader-task-status').textContent,find:$('history-reader-find-query').value,
                        bodyScroll:$('history-reader-body').scrollTop,selection:selection.toString()};
                }""")
                async with page.expect_request_finished(predicate=lambda r: '/api/native/evidence-source?' in r.url):
                    fixture.history_reply_release.set()
                await frames(page)
                after_response = await page.evaluate("""() => {
                    const item=document.querySelector('.history-reader-target');
                    return {thread:$('history-reader-binding').textContent,turn:item.dataset.turnId,item:item.dataset.itemId,
                        status:$('history-reader-task-status').textContent,find:$('history-reader-find-query').value,
                        bodyScroll:$('history-reader-body').scrollTop,selection:getSelection().toString()};
                }""")
                assert after_response == response_view, {'chosen': response_view, 'after': after_response}
                assert await response.locator('.history-reader-text').text_content() == 'Codex\n'+CONTINUED_RESPONSE
                assert fixture.prepared() == before_embedded == saved and fixture.desk.store.db.total_changes == changes
                assert not fixture.requests and not [path for method,path in fixture.http[embedded_boundary:] if method=='POST']
                # The same embedded link still opens normally when it owns the current instruction.
                await page.locator('#history-reader-task-return').click()
                await task.get_by_role('button', name='Read full instruction', exact=True).click()
                await instruction.locator('.history-reader-read-reference').click(); await ready(page)
                assert await page.locator('#history-reader-saved-evidence-quote').text_content() == CWD_QUOTE
                assert await command.locator('.history-reader-text').text_content() == command_text
                assert await command.locator('.history-reader-command-cwd').text_content() == command_context
                await page.get_by_role('button', name='Return to source instruction', exact=True).click(); await ready(page)
                assert await instruction.locator('.history-reader-text').text_content() == 'User\n'+continued_instruction
                assert await page.locator('#history-reader-back').text_content() == 'Return to prepared task'
                embedded_return = {'thread':SOURCE,'instruction_turn':CONTINUED_TURN,'instruction_item':CONTINUED_INSTRUCTION_ITEM,
                    'response_item':CONTINUED_RESPONSE_ITEM,'response_phase':'final_answer','response_text':CONTINUED_RESPONSE,
                    'reference':command_reference,'delayed_reads':1,'later_response_kept':True,'response_view_kept':True,
                    'normal_owned_read':True,'source_instruction_return':True,'prepared_task_return':True,
                    'preparation_unchanged':True,'native_sends':0}
                await page.locator('#history-reader-back').click()
                assert fixture.prepared() == saved and fixture.desk.store.db.total_changes == changes
                await references.nth(1).click(); await ready(page)
                assert await page.locator('#history-reader-saved-evidence-quote').text_content() == FIRST_QUOTE
                assert fixture.history_calls[reads:] == [{'method': 'thread/read', 'params': {'threadId': SOURCE, 'includeTurns': True}}]*4
                await page.locator('#history-reader-back').click()
                assert await page.evaluate('localStorage.getItem(DeskReadingCheckpoint.ORIGINAL_STORAGE_KEY)') == ordinary_checkpoint
                assert fixture.prepared() == saved
                # The already-existing cold browser also restores the ordinary original checkpoint.
                await page.locator('#browse').click()
                await page.locator('#history-id').fill(SOURCE)
                await page.locator('#history-id-read').click(); await ready(page); await frames(page)
                returned_place = await page.locator(f'.history-reader-item[data-item-id="{ITEM}"]').evaluate('n=>({start:Number(n.dataset.windowStart),scroll:n.querySelector("pre").scrollTop})')
                assert returned_place['start'] == later_place['start']
                assert QUOTE in await page.locator(f'.history-reader-item[data-item-id="{ITEM}"] .history-reader-text').text_content()
                await page.locator('#history-reader-close').click(); await page.locator('#history-close').click()
                assert fixture.prepared() == saved and not fixture.requests
                assert fixture.desk.store.db.total_changes == changes
                # The same saved evidence remains reachable after an unrelated ordinary queue poll.
                entry, other = saved['queue']['entries']
                edit_followup(fixture.desk.store, fixture.identifier, entry['id'], 'Follow the original\n\n'+format_evidence_block(reference), 'plan', entry['revision'])
                if not await page.locator('#followups').evaluate('n=>n.open'): await page.locator('#followups > summary').click()
                control = page.locator(f'.followup-entry[data-followup="{entry["id"]}"] .followup-evidence-references button')
                await control.wait_for(); await control.press('Enter'); await ready(page)
                edit_followup(fixture.desk.store, fixture.identifier, other['id'], 'Other tab updated the later instruction', 'plan', other['revision'])
                expected = fixture.prepared(); reads = len(fixture.history_calls); changes = fixture.desk.store.db.total_changes
                await page.wait_for_function('id=>document.querySelector(`.followup-entry[data-followup="${id}"]`).textContent.includes("Other tab updated")', arg=other['id'])
                await page.locator('#history-reader-back').click(); await frames(page)
                assert await control.evaluate('n=>n===document.activeElement')
                assert fixture.prepared() == expected and len(fixture.history_calls) == reads and fixture.desk.store.db.total_changes == changes
                # The same next Run supplies one explicit linked-agent original, not a replay-inferred link.
                fixture.add_linked_original()
                # Completed native admission with a lost local reply must not consume newer typing or run twice.
                fixture.hold_reply = fixture.drop_reply = True; fixture.reply_release.clear()
                await page.locator('#send').click()
                assert await asyncio.to_thread(fixture.reply_entered.wait, 10)
                await page.locator('#prompt').fill(NEWER)
                for _ in range(80):
                    if fixture.prepared()['draft']['text'] == NEWER: break
                    await asyncio.sleep(.025)
                assert fixture.prepared()['draft']['text'] == NEWER
                fixture.reply_release.set()
                await page.wait_for_function('id=>!submitting.has(id)', arg=fixture.identifier)
                assert len(fixture.requests) == 1 and fixture.requests[0]['params']['input'][0]['text'] == saved['draft']['text']
                assert [block['reference'] for block in parse_evidence_blocks(fixture.requests[0]['params']['input'][0]['text'])] == [command_reference, reference]
                # A pending linked read yields to keyboard-opened Prepared work and C's local editor.
                linked = page.locator(f'#activity .linked-agent-original[data-child-thread="{LINKED_THREAD}"]')
                await linked.wait_for(state='attached')
                group = linked.locator('xpath=ancestor::details[contains(@class,"activity-collaboration")]')
                if await group.count() and not await group.evaluate('n=>n.open'):
                    await group.locator(':scope > summary').click()
                await linked.wait_for(state='visible')
                before_linked = fixture.prepared(); changes = fixture.desk.store.db.total_changes
                linked_reads = len(fixture.history_calls); linked_boundary = len(fixture.http)
                fixture.linked_reply_entered.clear(); fixture.linked_reply_release.clear()
                fixture.hold_next_linked_read = True
                await linked.focus(); await page.keyboard.press('Enter')
                assert await asyncio.to_thread(fixture.linked_reply_entered.wait, 10)
                assert await page.evaluate('DeskLinkedAgentView.state().reading.pending')
                parent_intent = await page.evaluate('DeskSessionReading.intent()')
                async def tab_to(control):
                    for _ in range(80):
                        if await control.evaluate('n=>n===document.activeElement'): return
                        await page.keyboard.press('Tab')
                    raise AssertionError('Tab did not reach '+str(control))
                await tab_to(page.locator('#show-preparation'))
                await page.keyboard.press('Enter')
                await page.wait_for_function("$('preparation').open&&$('preparation-list').querySelector('[data-control=review]')")
                other_review = page.locator(f'#preparation-list button[data-session="{fixture.other}"][data-control="review"]')
                await tab_to(other_review)
                await page.keyboard.press('Enter')
                other_text = page.locator('#preparation-text')
                await page.wait_for_function("expected=>$('preparation-text').value===expected", arg=before_linked['other']['text'])
                await tab_to(other_text)
                await page.keyboard.press('Control+a'); await frames(page)
                assert await page.evaluate('DeskSessionReading.intent()') == parent_intent
                prepared_view = """() => ({open:$('preparation').open,reader:$('history-reader').open,
                    selected,generation,focus:document.activeElement.id,text:$('preparation-text').value,mode:$('preparation-mode').value,
                    binding:$('preparation-editor-binding').textContent,start:$('preparation-text').selectionStart,
                    end:$('preparation-text').selectionEnd,direction:$('preparation-text').selectionDirection,
                    editorScroll:$('preparation-text').scrollTop,modalScroll:$('preparation').scrollTop,intent:DeskSessionReading.intent()})"""
                chosen_preparation = await page.evaluate(prepared_view)
                assert chosen_preparation['selected'] == fixture.identifier and chosen_preparation['focus'] == 'preparation-text'
                assert chosen_preparation['text'] == before_linked['other']['text'] and chosen_preparation['mode'] == 'plan'
                assert chosen_preparation['start'] == 0 and chosen_preparation['end'] == len(before_linked['other']['text'])
                async with page.expect_request_finished(predicate=lambda request: '/api/native/evidence-source?' in request.url and 'thread='+LINKED_THREAD in request.url):
                    fixture.linked_reply_release.set()
                await frames(page)
                returned_preparation = await page.evaluate(prepared_view)
                assert returned_preparation == chosen_preparation, {'chosen':chosen_preparation,'after':returned_preparation}
                assert chosen_preparation['open'] and not chosen_preparation['reader']
                assert not await page.evaluate('DeskLinkedAgentView.state().reading.pending')
                assert await page.evaluate('DeskLinkedAgentView.state().reading.target') is None
                assert fixture.prepared() == before_linked and fixture.desk.store.db.total_changes == changes
                assert len(fixture.requests) == 1 and not [path for method,path in fixture.http[linked_boundary:] if method=='POST']
                assert fixture.history_calls[linked_reads:] == [{'method':'thread/read','params':{'threadId':LINKED_THREAD,'includeTurns':True}}]
                linked_modal_return = {'parent_thread':'native-original','parent_turn':'completed-task','parent_item':LINKED_ITEM,
                    'child_thread':LINKED_THREAD,'prepared_session':fixture.other,'delayed_reads':1,'keyboard_prepared_entry':True,
                    'parent_reading_intent_unchanged':True,'chosen_preparation':chosen_preparation,
                    'returned_preparation':returned_preparation,'pending_read_retired':True,'late_child_not_opened':True,
                    'preparation_unchanged':True,'native_sends_added':0,'completed_run_tasks':1}
                await tab_to(page.locator('#preparation-close'))
                await page.keyboard.press('Enter')
                assert not await page.locator('#preparation').evaluate('n=>n.open')
                assert fixture.prepared() == before_linked and len(fixture.requests) == 1
                await page.reload(); await page.wait_for_function('id=>selected===id&&!opening', arg=fixture.identifier)
                assert await page.locator('#prompt').input_value() == NEWER and len(fixture.requests) == 1
                assert fixture.prepared()['queue'] == expected['queue'] and fixture.prepared()['other'] == original_preparation['other']
                # The same completed Run supplies a new bound answer with the
                # retained clue; returning to its rendered activity sends nothing.
                live_preparation = fixture.prepared(); live_reads = len(fixture.history_calls)
                await page.locator('#search-saved-content').click()
                await page.locator('#recall-grouped').uncheck()
                await page.locator('#recall-query').fill(FIRST_CLUE)
                await page.locator('#recall-query').press('Enter')
                live_result = page.locator(f'#recall-results .recall-result[data-session="{fixture.identifier}"][data-item="answer"]')
                await live_result.locator('.recall-open').wait_for(state='visible')
                assert await live_result.locator('mark').text_content() == FIRST_QUOTE
                await live_result.locator('.recall-open').click()
                await page.wait_for_function("!$('recall').open&&document.activeElement===nodes.get('answer')&&nodes.get('answer').classList.contains('recall-target')")
                bound_return = await page.evaluate("""() => ({thread:nativeThreadId,turn:itemTurns.get('answer'),
                    raw:DeskActivity.sourceText(nodes.get('answer')),visible:nodes.get('answer').textContent})""")
                assert bound_return['thread'] == 'native-original' and bound_return['turn'] == 'completed-task'
                assert bound_return['raw'] == 'Completed native result. ' + FIRST_RAW
                assert bound_return['visible'] == 'Completed native result. ' + FIRST_CLUE
                assert fixture.prepared() == live_preparation and len(fixture.requests) == 1 and len(fixture.history_calls) == live_reads
                assert not errors and await page.evaluate('document.documentElement.scrollWidth<=innerWidth')
                await page.screenshot(path=str(evidence/'core-workflow.png'))
                result = {'result': 'PASS', 'journey': 'Recall Example of Inline code from the exact single-backtick multiword source, Find its raw prefix excluding the closing delimiter, inspect its own task response/tool evidence, retain that quote through preparation, cold exact-source return and one completed Run without replay; keep earlier paragraph/identifier/SGR clues and ordinary later-passage return in the same cold browser; keep a deliberately chosen later task response when its instruction’s earlier embedded reference read settles, then use that same reference and Return normally; copy supplied build cwd as separate portable context and retain its editable reviewed note through one programmatic append and cold exact-source return; keep keyboard-opened Prepared work and C’s selected local draft when that same Run’s linked original reply arrives; return to the same completed Run’s bound rendered answer without sending again; review the original’s late build command with separate supplied cwd and unchanged body/root, then cancel back to B’s unsent preparation without a native send',
                          'first_clue': FIRST_CLUE, 'first_source_text': FIRST_RAW, 'first_source_quote': FIRST_QUOTE, 'saved_reference': reference,
                          'ordinary_reading_return': {'later_place': later_place, 'cold_returned_place': returned_place, 'explicit_source_kept_checkpoint': True},
                          'command_cwd_artifact': {'source_folder': source_directory, 'command_folder': command_directory,
                                                   'context': command_context, 'reference': command_reference,
                                                   'canonical_block_retained': True},
                          'command_cwd_append': {'source_folder': source_directory, 'command_folder': command_directory,
                                                 'context': command_context, 'note': command_note, 'reference': command_reference,
                                                 'destination_session': fixture.identifier, 'mode': 'plan', 'seeded_note_editable': True,
                                                 'append_draft_saves': 1, 'programmatic_append_cold_return': True},
                          'embedded_reference_return': embedded_return, 'linked_modal_return': linked_modal_return,
                          'bound_activity_return': bound_return, 'ordinary_handoff_review': handoff_review}
            except Exception as error:
                result = {'result': 'FAIL', 'error': str(error)}
                await page.screenshot(path=str(evidence/'failed.png'))
                raise
            finally:
                fixture.linked_reply_release.set(); fixture.history_reply_release.set(); fixture.reply_release.set(); await context.close(); await browser.close(); fixture.stop()
                (evidence/'result.json').write_text(json.dumps(result, indent=2)+'\n')
    print(result['journey'])


if __name__ == '__main__':
    asyncio.run(run())
