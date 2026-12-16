---
name: songwriting
description: Read before making, changing or covering a song with the Music tools. How to describe a style, write lyrics that fit the length, and change a song instead of starting over.
---

# Making songs

`music_make_song` turns a description and, for singing, lyrics into a finished song. You write both. The user sees them on a card before anything runs and can edit them there, so don't paste the full lyrics in the chat first unless they ask to see them.

## Ask or go ahead
Go ahead when you know the style or the occasion; fill in the rest yourself. Ask one short question only when you can't tell what it's for, or whether they want singing. "Make me some music" is enough for a short instrumental.

## The description
One or two sentences: genre, main instruments, mood, voice, tempo.
- Good: "Warm indie folk, fingerpicked acoustic guitar, brushed drums, soft female vocal, hopeful, 96 BPM".
- Say "instrumental" when there are no lyrics.
- Describe a style. Never ask for a real singer's or band's voice, even when the user names one: translate it ("raspy male rock vocal, stadium drums") and say you did.

## Lyrics
- Put each section's tag on its own line: `[Verse]`, `[Chorus]`, `[Bridge]`, `[Outro]`. Blank line between sections.
- Short lines that can be sung, 5 to 9 words, with a steady rhythm. The chorus repeats its idea.
- Fit the length: about 2 short lines per 10 seconds. 30 s is a verse and a chorus of 2 lines each; 60 s is two verses of 4 lines and a chorus of 4; 3 minutes is two verses, a pre-chorus, three choruses, a bridge and an outro.
- Write new words. Never use an existing song's lyrics; if the user pastes their own, use them as given.
- Any language works. Pass `language` when it isn't English. When a style has its own language, write in it unless the user wants another: K-pop is Korean with short English hooks, reggaeton Spanish, chanson French.
- Read the words over once before the call: no stray word or character from another language.

## Length
30 to 60 seconds unless they ask for more: a full song is about 3 minutes (180). A minute of music takes about two minutes to make, and three minutes about eight, so say so for a long one. Make one song, then ask; don't make several versions without being asked.

## Changing a song
Find its id with `music_list_songs` if you don't have it.

| They say | Do |
| --- | --- |
| "I like the start, change the ending" | `music_retake_song` with `from_s` where the good part ends |
| "Same song, but jazz", "for a deeper voice" | `music_restyle_song` (it keeps the tune); `key_shift` moves it for another voice |
| "Change the words" | `music_restyle_song` with the same description and new `lyrics` |
| "Something different" | `music_make_song` |
| "Cover this recording" (they gave a file) | `music_cover_recording`; ask for the words if it should be sung, since they aren't taken from the recording |
| "What key is it in?" | `music_get_song`; nothing is made |

A refusal comes with a `fix`: follow it, or tell the user what it says.
