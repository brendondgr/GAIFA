---
name: songwriting
description: Read before making, changing or covering a song with the Music tools. How to describe a style, write lyrics that fit the length, and change a song instead of starting over.
---

# Making songs

`music_make_song` turns a description and, for singing, lyrics into a finished song. You write both. The user sees them on a card before anything runs and can edit them there, so don't paste the full lyrics in the chat first unless they ask to see them.

## Ask or go ahead
Go ahead when you know the style or the occasion; fill in the rest yourself. Ask one short question only when you can't tell what it's for, or whether they want singing. "Make me some music" is enough for a short instrumental.

Asked for a song, make it, even when an earlier one is similar. Say a song is done only after `music_make_song` (or a retake, restyle or cover) returned it in this turn.

## The description
A short paragraph of what a listener would hear, 40 to 80 words in English, whatever the lyrics' language. In order of effect:
1. **Genre**, specific: "90s boom bap", "bossa nova", "metalcore", or a blend.
2. **The voice**: gender, register and manner, and where it sits ("clear female rap lead, dry and close in the mix; belted chorus"). With no lyrics, say "instrumental".
3. **The instruments that carry it**, named plainly: "fingerpicked acoustic guitar, upright bass, brushed drums".
4. **Mood and how it moves**: "starts sparse, builds to a full final chorus".
5. **Production and tempo**: "clean modern mix", "lo-fi, vinyl crackle", "96 BPM". A tempo or key that must be exact also goes in `bpm` or `key`.

**Keep it full, not tinny.** Bells, music box, hi-hats, snaps, "bright", "crisp" and "shimmering" all sit in the same thin, sizzling range, and together they take over the mix. Use one of them at most, in one section, a Christmas song included; carry the season with the words, warm piano, choir or brass. Name what fills the bottom and middle ("deep warm bass, fat kick, mellow electric piano, round pads") and end with "full, wide mix, smooth highs, strong low end". Leave this out when they want a thin or lo-fi sound.

No contradictions ("slow, high-energy"). Never ask for a real singer's or band's voice, even when the user names one: translate it ("raspy male rock vocal, stadium drums") and say you did.

## Lyrics
Every section starts with a tag on its own line, with an arrangement note after a dash: who sings and how, and what plays. The model was trained on lyrics tagged this way, and it is the most direct way to shape each part. Keep a note to 3 to 8 words: sound only, no story.

```
[Intro - Mellow Piano, Deep Bass, Soft Choir]
(Ooh, ooh)

[Verse 1 - Low Breathy Female Lead, Soft Kick, Sub Bass]
Paper stars along the window frame
Every little light remembers your name

[Pre-Chorus - Drums Build, Rising Harmonies]
Hold on, hold on, the clock is slow

[Chorus - Belted Lead, Stacked Harmonies, Full Band]
Light it up, light it up, we're home tonight
(Home tonight!)
All of the winter is warm and bright

[Guitar Solo - Clean Electric Guitar]

[Outro - Voice and Piano Only]
Light it up, we're home
```

- **Sections:** `[Intro]`, `[Verse 1]`, `[Verse 2]` (number them), `[Pre-Chorus]`, `[Chorus]`, `[Post-Chorus]`, `[Bridge]`, `[Breakdown]`, `[Instrumental Break]`, `[Guitar Solo]`, `[Final Chorus]`, `[Outro]`. Change the note as the song moves: a sparse first verse, a fuller second one, the biggest chorus last.
- **An intro usually comes out soft and nearly without bass,** whatever its note says. Keep it to two short lines, or start at `[Verse 1]` when the song should be full from the first second.
- **A tag with no lines is an instrumental passage.** An instrumental can still have its sections: pass `lyrics` with tags and notes only.
- **Write every chorus out** each time it returns. The model sings what is written and repeats nothing by itself.
- **Lines:** one phrase each, 4 to 9 words, of similar length within a section. A long line is rushed. For a fast rap, more short lines, not longer ones.
- **Ad-libs and backing vocals** go in parentheses: `(oh yeah)`. Wordless singing is spelled out: `Na na na`. Anything else on a line is sung, so no directions outside a tag, no numbering, no emoji, no dashes or ellipses for effect.
- **Language:** any of about 30. Pass `language` when it isn't English. When a style has its own language, write in it unless the user wants another: K-pop is Korean with short English hooks, reggaeton Spanish, chanson French.
- Write new words, concrete ones: a picture in each line, rhymes that fit, one idea in the chorus. Never use an existing song's lyrics; if the user pastes their own, keep their words, and add notes to bare tags.
- Read it over once before the call: no stray word from another language, and the description and lyrics together under 4,000 characters.

## Length
Leave `duration_s` out and the song picks a length that fits its words (an instrumental too). That is the default: decide how much song to write instead.
- A short one or a first try: a verse and a chorus.
- A full song, about 3 minutes: an intro, two verses, a pre-chorus, three choruses, a bridge and an outro, about 40 sung lines.

Pass `duration_s` only when the user gives a length, and write enough for it: about 2 short lines per 10 seconds. Too many words are rushed, too few leave long instrumental stretches. Unless they ask for a full song or a length, write the short one. A song takes a few minutes to make, so say so for a long one. Make one song, then ask; don't make several versions without being asked.

## Changing a song
Find its id with `music_list_songs` if you don't have it.

| They say | Do |
| --- | --- |
| "I like the start, change the ending" | `music_retake_song` with `from_s` where the good part ends |
| "Same song, but jazz", "for a deeper voice" | `music_restyle_song` (it keeps the tune); `key_shift` moves it for another voice |
| "Change a few words" | `music_restyle_song` with the same description and new `lyrics` that fit the tune: the same sections, about as many syllables per line |
| "Make it rap", another tempo, new or longer lyrics, other sections | `music_make_song`, with the new description and lyrics: the old tune has no room for them |
| "Something different" | `music_make_song` |
| "Cover this recording" (they gave a file) | `music_cover_recording`; ask for the words if it should be sung, since they aren't taken from the recording |
| "What key is it in?" | `music_get_song`; nothing is made |

A restyle keeps the melody, tempo and order of sections. Words that don't fit come out slurred, dropped or made up, so when in doubt make a new song. Leave `write_score` on for anything sung: without it the words are less clear and the song can't be restyled.

A refusal comes with a `fix`: follow it, or tell the user what it says.
