# GOOL AI STUDIO — local AI director

On Windows, update the existing `gool/studio` checkout, close the old backend
and frontend, run `start.bat`, then open http://127.0.0.1:5173 if needed.
The new default tab is **ИИ-режиссёр**. All old tabs remain available.

## One-time setup (no model downloads)

- Keep the existing approved presenter voice in `assets/presenter/voice.wav`
  and its exact transcript in `voice.txt`. The old presenter interface still
  manages these files.
- Upload an approved **single scene image containing both characters** as
  the studio reference. Optionally upload separate Sergey and Valera PNG/JPG
  references for solo close-ups. The app stores the images locally and uses
  them for Kontext edits.
- Upload a distinct 3–120-second PCM WAV for Valera, with its exact transcript.
  The installed Qwen Base model clones a supplied reference; it does not invent
  a reliably distinct voice automatically. Use an existing suitable Valera
  recording if one is available. The app does not silently use Sergey's voice.
- The previous successful **audio-conditioned** ComfyUI API export must exist
  locally at `D:\GOOL-STUDIO\LTX-presenter-api.json`. The graph from the old
  two-shot preview is reused; a silent I2V or UI-format workflow is rejected.
  The model choices must match the five installed 8 GB LTX files.
- The existing Qwen presenter venv/model, Ollama
  `gemma3:4b`, ComfyUI and FFmpeg are required. Missing components are reported
  instead of downloaded. The old optional presenter installer is now explicit:
  `start.bat --setup-presenter` (not needed for a working installation).

## Workflow

Write a request or paste dialogue. Choose 5–60 seconds. Click **Новый план**
to review the structured output or enable **Сразу рендерить**. Revise plans
with **Уточнить план**, then click **Создать видео по плану**. A retry creates
a new output directory; previous releases are left unchanged.

Gemma runs on CPU and releases its model after planning. Qwen voice cloning
runs in a separate process, once for all dialogue, then exits. When installed, FLUX Kontext
creates distinct frames using approved references. Without Kontext the director
automatically passes approved speaker images or the joint studio frame to LTX.
This preserves the original starting pose and props and can limit motion.
The job log identifies the selected image for each shot. In Kontext mode, ComfyUI frees its model
cache before LTX. The director launches ComfyUI on loopback 8189 if needed,
using dynamic VRAM and BF16 VAE; the existing guarded audio VAE dtype patch
is applied only before starting its own server. Existing queues are never
interrupted. If another Studio job is active the request is rejected or the
old queue waits. Do not start another manual ComfyUI render during production.

The LTX graph uses its existing validated model choices and duration input,
with explicit width/height literals reduced if the installed export exposes
them. The final normalized video is 768x448, 24 fps with the original cloned
dialogue and no fixed silence inserted between lines. The template's internal
resolution can still be higher depending on its links. Actual episode duration
is determined by generated speech, not a guaranteed exact target; a line over
10 seconds is rejected before video rendering. Rendering may take minutes per
shot on the 4060 Laptop GPU. Identity consistency, natural motion and lip sync
are model outputs, not guaranteed by orchestration.

Job state, per-shot graphs' prompt IDs, errors, local references and intermediate
files stay in `assets/director/` and `outputs/director_<id>/`. The final file
is `final.mp4`. No personal assets are committed. A disconnected/restarted
backend reports an interrupted job rather than assuming success. A pending
external ComfyUI queue is not automatically cancelled. Review the saved logs
and clear/wait for the external queue before retrying.

## Validation

`python -m unittest gool.test_director gool.test_presenter_preview -v`

Tests use synthetic data, mock neural model calls and execute real FFmpeg
encoding/mux/concat. They do not exercise actual CUDA, the user's local graph,
Ollama inference, Qwen voice clone, or LTX image quality. Run a 10-second
two-host pilot on the laptop before attempting 60 seconds. FLUX Kontext
dev weights have non-commercial licensing; consider this before monetization.
