# Texts for other people

Applies in every session, to every text the user will send or post: Slack, Jira comment, ticket description, mail, MR text.

## Handing over the text

1. Show the text in a plain code block: no language tag, nothing but the text to send, one block per message. No quote (`>`), no table, no `**bold**` around or inside it.
2. In the same turn pipe the identical text into `~/.aoa/bin/say <reader-or-topic>` (quoted heredoc). It saves the text in `~/.aoa/outbox/` and puts it in the clipboard, so Cmd+V works without selecting anything. Opens no window.
3. After the block one line at most: "In the clipboard." No explanation of the text.
4. "Again" or "full": run `~/.aoa/bin/say --again [name]` and show its output in a code block; do not rewrite the text.
5. Inside the block, format for where it goes: Slack takes `*bold*`, `•` and plain links, no `**`, no `#` headings. Jira comments are plain text.
6. Selecting the whole block with the mouse is fine: a background helper (`~/.aoa/bin/clipfix-install`, once per Mac) swaps the terminal's indents and line breaks for the saved clean text. It only works for the whole text, so never ask the user to copy a part of a block; give parts as separate texts.

## Length

- The first draft is the short one. Slack status: 1 to 2 sentences. Slack answer: at most 4 lines. Jira comment: at most 5 lines. MR text: one line.
- Say the result first. Then, only if the reader needs it, what they have to do.
- One message, one purpose. At most one question, and one the reader can answer with yes, no or a pick.
- "shorter" means: cut at least half and keep the one fact the reader needs. Not a rewording of the same length.
- Leave out how it was found, what was tried, and what is not affected.
- No emoji. No "waiting for <colleague>": say what happens next and when.

## Reader

Ask who the reader is only when neither the request nor the pasted thread tells it.

| Reader | Language | Write for |
|---|---|---|
| Alex | English | developer: class, field and branch names are fine |
| Kim, Robin | German | project and customer side: no code |
| unknown | language of the message being answered | not a developer |

Replace the rows with your own colleagues and customers; correct a row when a text missed its reader.

For readers who are not developers:
- No class, field, table, branch or file names, no keys or IDs. Name the thing as they see it on the screen.
- Say what changes for them and what they have to do. Numbers only when they decide on them.
- Everyday words, one thought per sentence.

## Replies to the user

The same holds for answers in the session: result first, short, plain words. When the user asks "explain" or "what does this mean", answer in two or three everyday sentences, without the internal names.
