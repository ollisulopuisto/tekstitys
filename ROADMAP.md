# Roadmap

## Done
- Export shape choice with Fit (letterbox) or Crop (centred fill) when the export's aspect differs from the source's. Editor preview, render and caption placement follow it. (v26.10.22.2; see CHANGELOG.)

## Done (verified)
- Crop render checked end to end: a 1920x1080 clip to 4:5 has black bars in Fit and fills the frame in Fill. The burn test passes with the libass ffmpeg (`/opt/homebrew/opt/ffmpeg-full/bin`); the plain Homebrew ffmpeg lacks libass and fails it.

## Done (verified)
- Crop position. Crop can be centred ("fill"), from the start (top/left, "start") or from the end (bottom/right, "end"). The Rust side implements all three in `build_fitpad_filter_with_options`/`build_gpu_fitpad_filter`, and the editor offers them in the crop combo; the choice reaches the render and the caption placement.

## Done
- Export progress stays visibly active when the input duration is unknown. FFmpeg's elapsed output time cannot form a percentage without a total duration, so the progress bar uses its indeterminate state until it can report a percentage.

## Done (verified)
- **Agent-driven CLI/API:** Expand the current CLI beyond the timecoded clip launcher so an LLM or other agent can drive the full captioning workflow without GUI automation. Subcommands `info`, `transcribe`, `edit`, `render`, and `workflow` provide machine-readable inputs, NDJSON progress events (`--json-events`), JSON outputs (`--json`), and clean error reporting alongside the Python programmatic API (`app.api`). See `docs/api.md`.

## Done, not released
- **Transcripts made elsewhere:** SRT, WebVTT, Whisper and whisper.cpp JSON, in the app and with `tekstitys import`.
- **Several clips from one video:** tabs in the app, `edit --clip` and `render --all-clips` on the command line. A project file has a `clips` list beside `trimStartMs` and `trimEndMs`, which hold the open clip's range for older versions.
- **Progress bar and Schibsted Grotesk:** a bar over each render, from its start to its end, on or off with the caption style; and Vikasietotila's headline font.
- **End text:** a text over the last seconds of each render, set with the caption style.
- **Fonts by their menu name:** a font whose menu name libass does not know was burned in Helvetica (`libass_name`).

## Open
- Punakynä's own repo still has the bug patched here: "Minä eivät" is not found, and "He ei" suggests "eivat" (`_PRON_KIELTO` in its `rules.py`).
- `render-alpha` draws no progress bar and no end text.
- The window texts of clips, transcript import, progress bar and end text wait for Olli's review.
- The glow around the letters shows in the preview but is not sent to the video render (`glowEffect` is missing from both the window's and the API's `burn` call).
- Suggested for Vikasietotila, not decided: a style with captions flush left and in lower case, and a saved place for them.
- An older version of the app opens a project with clips, but saving there drops the list of clips. The open clip's trim stays.
- The caption style, caption positions and the thumbnail are the video's, not each clip's.
- Clips have not been tried with a real hour-long episode video, only with a generated one.
- The picture stays black from opening a video until Play is pressed for the first time, also when seeking (measured with the player off screen, with every video tried; not checked in a real window).
- A rolling YouTube WebVTT, where each caption repeats the one before, is imported with the repeats.
