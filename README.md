# MediaVideo

A video editor that opens in your browser and runs on your own computer. It works the same on **Windows and Mac**. Your videos stay on your computer and in your own Google Drive.

It replaces the old *Mayas Auto Promo* app and keeps all of its features. On first start it copies over your old settings, voice key and scripts if the old app is on the same computer.

## Start
**First time on a computer:** follow [INSTALL.md](INSTALL.md). It covers Mac, Windows, Google Drive and updates. On Windows, `Install-Windows.bat` does everything for you.

**After that:** double-click `Start-Mac.command` (Mac) or `Start-Windows.bat` (Windows). Your browser opens at `http://127.0.0.1:8765`. Keep the small window open while you work. Close it to stop.

## What it does

| Part | What you can do |
|---|---|
| **Timeline** | Six tracks: text, overlay, main video, voice, sound effects, music. Drag, trim, split, copy, undo, zoom, snap. The magnet closes gaps, and text and voice follow their clip. |
| **Picture** | 13 transitions, 7 looks, light and colour, enhance (less grain, crisper), slow or fast motion, zoom movements, picture on top, blurred sides |
| **Sound** | Remove background noise and even out the voice, sound effects (whoosh, pop, ding), music that goes quieter while someone speaks, Reels/TikTok loudness |
| **Text** | Nepali and English captions with correct letters, highlight words, box, entrances |
| **Auto promo** | Pick raw videos and a type of video, and get a finished edit in HOOK > Problem > Curiosity > Education > Proof > Benefit > CTA order. **Interview** (no voice-over): umm, long pauses and repeats are cut out, the best sentences are put in order, and captions follow the speech. **Training, Offers, Services**: a Nepali voice-over with feeling reads the script. Every type gets light fix, clean sound, sound effects, music, logo, phone and address, and frames. |
| **Voice** | ElevenLabs with your own voice, or the free Microsoft Nepali voices |
| **Brand** | Logo on every frame, matching opening and closing frames, post text |
| **Links** | Bring in a file from Google Drive, Dropbox or a direct link, and keep your own list of links |
| **Watch folder** | New videos in `1_Raw_Upload` become finished promos in `2_Ready_to_Post` |
| **Final check** | Finds text that is too short, too low or covered, black gaps, dark clips, cut voice lines and wrong loudness. Claude Desktop can do the final touch-up. |
| **Make video** | 9:16, 1:1, 16:9 or 4:5, with cover picture and post text |

### Keys
Space: play. S: split. Delete: remove. Ctrl or Cmd with Z, C, V, D: undo, copy, paste, duplicate. Arrow keys: one frame, with Shift one second.

### What needs the internet
Making a new voice line, reading the words of an interview (speech to text), bringing in a link, and updates. Everything else works offline.

**Interviews and privacy:** to find the words, MediaVideo sends the *sound* of the interview (not the picture) to ElevenLabs, with your own API key. The answer is kept on your computer, so the same video is never sent twice. Only use it for interviews where the person agreed to this. Without a key, only the pauses are cut and no captions are made.

## Claude does the final touch-up
Claude Desktop can check a video, look at it, correct it and make the finished file. MediaVideo does all the video work on your computer.

1. Quit Claude Desktop completely.
2. In MediaVideo open **Final check** and press **Connect Claude Desktop**.
3. Open Claude Desktop and write, for example: *Do the final touch-up of my newest MediaVideo project.*

Claude asks before it uses a tool the first time. Every change shows up in the open editor at once and can be undone. Under **What Claude may do** you can switch off changes or making videos.

**Privacy:** the video files and the sound stay on your computer. Still pictures from the video, captions and project details are sent to Claude so that it can look at them. Only use it for videos where the people in them agreed to this.

**Through Google Drive instead:** when a video is finished, MediaVideo puts the video (in parts under 10 MB, which Claude can open), pictures and the project in `3_For_Claude_Review` (or press **Send to Google Drive for Claude**). Ask Claude in any chat with your Google Drive to check it. Claude saves its corrections as `claude_changes.json` in the same folder. MediaVideo shows them under **Final check**, and nothing changes until you press **Use these corrections**.

## Several computers

MediaVideo keeps projects, their files and the working copies in Google Drive, in `4_MediaVideo_Projects` next to `1_Raw_Upload`. Install MediaVideo on each computer and sign in to the same Google Drive account there. When MediaVideo starts it looks in Drive first and uses what another computer already made, and after that every 15 seconds. The panel **Your computers** shows who takes part.

- The same video changed on two computers at once: the newest keeps its name, the other one is saved as a copy. Nothing is lost.
- New raw videos are made once, also when several computers watch the folder.
- Keys and passwords stay on their own computer.

## The connector

The connector is `claude_connector.py`, a small local MCP server without extra parts. It only talks to MediaVideo on the same computer.

## Updates
In GitHub Desktop press **Pull origin** and start MediaVideo again. If Git itself is installed and signed in, you can also use **Features & updates > Check for updates > Update now**. If only features changed, they are in use at once. If the program itself changed, it restarts by itself and the page continues. Your projects, videos and settings are kept in a separate folder (`MediaVideo` in your user folder) and are never touched.

## Good to know
- **Watch folder:** "start by itself" may be on for several computers; each new video is made once. Close the old Mayas Auto Promo app, because it does not know about the other computers.
- **ElevenLabs:** paste the API key in *Voice > Voice settings*. It is stored only on this computer. ElevenLabs asks for a paid plan for business use.
- **Colours** in the preview are very close to the finished video, but not identical. Use *Quick test* quality to check.
- The page is only reachable from your own computer, not from the network.

## Add a feature
A feature is a small folder. Put it in `MediaVideo/features` in your user folder and press **Load features again**. No restart is needed.

```
hello/
  feature.json   {"name": "Hello", "version": "1.0", "description": "My first feature", "settings": []}
  feature.py     def register(api):
                     api.route("say", lambda body: {"text": "नमस्ते"})
  ui.js          import {h, call, toast} from '/web/lib.js';
                 export default (app, root) => root.append(
                   h('button', {onclick: async () => toast((await call('hello/say')).text)}, 'Say hello'));
```

A feature's Python code can do anything on your computer, so only add features you trust.

## For developers
```
run.py               starts everything, installs parts into .venv
mediavideo/          engine: server, library, render, text, features, updater
claude_connector.py  what Claude Desktop starts (local MCP server)
features/            built-in features
web/                 the editor (no build step)
tests/               python -m unittest -v tests.test_mediavideo
```
Every push is checked on Windows, macOS and Linux.

The font is [Poppins](https://fonts.google.com/specimen/Poppins) (SIL Open Font License). FFmpeg is installed through `imageio-ffmpeg`.
